#!/usr/bin/env python3
"""vgm_nes2psg - reads in a VGM file, and outputs raw 60hz streams for the TI PSG
sound chip. It will input NES APU input streams, and more or less emulate the
NES hardware to get PSG data. Up to two chips.

  Square: Okay
  Triangle: Okay
  Noise: Okay
  DMC: Okay? Some limitations maybe can't be overcome? SMB3 for instance.
  Length: Okay
  Sweep: Maybe?
  Envelope: Okay
"""

import sys

from vgmlib import out, atoi, f32
from vgmlib.vgm import VgmImporter, Fatal, NOISE_MASK, NOISE_TRIGGER, NOISE_PERIODIC, SN_SKIP

# the APU divides the input clock by 12 to get the VGM clock of 1789772. There is
# then a 240hz feature clock (roughly), which divides that again by 7457.5. We'll
# use the integer value which should be correct
SEQUENCECLK = 7457
MAXCHIP = 5 * 2     # max number of chip channels (5 each)

# length table (bit 3, bits 4-7) from apu_ref.txt - pre-multiplied by 2 for the inbuilt shifter
lengthData = [0x0A, 0xFE, 0x14, 0x02, 0x28, 0x04, 0x50, 0x06, 0xA0, 0x08, 0x3C, 0x0A,
              0x0E, 0x0C, 0x1A, 0x0E, 0x0C, 0x10, 0x18, 0x12, 0x30, 0x14, 0x60, 0x16,
              0xC0, 0x18, 0x48, 0x1A, 0x10, 0x1C, 0x20, 0x1E]
# noise frequency table
noiseData = [0x002, 0x004, 0x008, 0x010, 0x020, 0x030, 0x040, 0x050,
             0x065, 0x07f, 0x0be, 0x0fe, 0x17d, 0x1fc, 0x3f9, 0x7f2]
# dmc frequency table
dmcData = [0xd60, 0xbe0, 0xaa0, 0xa00, 0x8f0, 0x7f0, 0x710, 0x6b0,
           0x5f0, 0x500, 0x470, 0x400, 0x350, 0x2a8, 0x240, 0x1b0]
# function generator: 0x01 = run length and sweep, 0x02 = run envelope and linear counter
Seq4Step = [2, 3, 2, 3]
Seq5Step = [3, 2, 3, 2, 0]
# I think the NES is meant to be linear
volumeTable = [240, 224, 208, 192, 176, 160, 144, 128, 112, 96, 80, 64, 48, 32, 16, 0]


class Channel:
    def __init__(self):
        self.sweepEn = False
        self.sweepPer = 0
        self.sweepPerWork = 0
        self.sweepNeg = False
        self.sweepShift = 0
        self.lengthEnable = False
        self.length = 0
        self.linear = 0
        self.linearreload = 0
        self.linearreloadflag = True
        self.clearreloadflag = False    # only need clear cause I don't save the registers
        self.volumeEn = False
        self.volumeLoop = False
        self.volume = 0
        self.volumeDecay = 0xf
        self.volumePer = 0
        self.volumePerWork = 0
        self.dmcLoop = False
        self.dmcBase = 0
        self.dmcAdr = 0
        self.dmcCnt = 0
        self.dmcCntRaw = 0
        self.dmcPer = 0.0
        self.dmcPerWork = 0.0
        self.dmcOutput = 0
        self.dmcDelta = 0
        self.dmcBuffer = 0
        self.dmcBitsLeft = 0
        self.frequency = 0xfff


class NesImporter(VgmImporter):
    TITLE = "Import VGM NES - v20201001"
    NAME = "vgm_nes2psg"
    MAXCHANNELS = 20
    CHANS_PER_CHIP = 10
    SKIP_OVERRIDES = {0x50: SN_SKIP, 0x30: SN_SKIP, 0xb3: ("Unsupported chip GB skipped", 3)}
    EXTRA_OPTS = {'-enableperiodic': 'enableperiodic', '-disabledmcvolhack': 'disabledmcvolhack'}
    USAGE = [
        "vgm_nes2psg [-q] [-d <n>] [-o <n>] [-add <n>] [-triangle <n>] [-enableperiodic] [-disabledmcvolhack] [-dmcnoise|-dmcnone] [-ignoreweird] <filename>",
        " -q - quieter verbose data",
        " -d <n> - enable parser debug output for channel n (1-5) (use only with single chip)",
        " -o <n> - output only channel <n> (1-5)",
        " -add <n> - add 'n' to the output channel number (use for multiple chips, otherwise starts at zero)",
        " -triangle <n> - set triangle volume to <n> (0-15, default is 8)",
        " -enableperiodic - enable periodic noise when short mode set (usually not helpful)",
        " -disabledmcvolhack - don't reduce volume of triangle and noise as DMC volume increases",
        " -dmcnoise - treat the DMC channel as noise",
        " -dmcnone - ignore the DMC channel (if neither, treat as tone)",
        " -ignoreweird - ignore anything else unexpected and treat as default",
        " <filename> - VGM file to read.",
    ]
    NAMES = {1: "Square 1\n", 2: "Square 2\n", 3: "Triangle\n", 4: "Noise\n", 5: "DMC\n"}

    def __init__(self):
        VgmImporter.__init__(self)
        self.skips.pop(0xb4, None)
        self.skips.pop(0x67, None)
        self.debug = 0
        self.waveMode = 0           # 0 - treat as tone, 1 - treat as noise, 2 - ignore
        self.triangleVolume = 8     # average volume output of the triangle channel
        self.sampleRam = [bytearray(32 * 1024) for _ in range(2)]  # 32k of DMA sample RAM for 2 chips
        self.chan = [Channel() for _ in range(MAXCHIP)]   # tone, tone, triangle, noise, dmc, two chips
        self.sequence = [0, 0]      # sequence step for each chip
        self.seqlong = [False, False]  # whether it's the long (5step) sequence
        self.seqClock = 0.0         # one seqclock for all chips ;)
        self.nClock = 0
        self.dutywarn = False
        self.blockwarn = False

    def pre_arg(self, argv, arg):
        a = argv[arg]
        if a == '-d':
            if arg + 1 >= len(argv):
                out("Not enough arguments for -d parameter.\n")
                return arg, -1
            arg += 1
            self.debug = atoi(argv[arg])
            if self.debug > 5 or self.debug < 1:
                out("debug channel must be 1 (sq), 2 (sq), 3 (tri), 4 (noise) or 5 (dmc)\n")
                return arg, -1
            out("Debug for channel %d: " % self.debug)
            out(self.NAMES.get(self.debug, ""))
            return arg, None
        if a == '-triangle':
            if arg + 1 >= len(argv):
                out("Not enough arguments for -triangle parameter.\n")
                return arg, -1
            arg += 1
            self.triangleVolume = atoi(argv[arg])
            if self.triangleVolume > 15 or self.triangleVolume < 0:
                out("Triangle volume must be from 0 (mute) to 15 (loudest). Default is 8.\n")
                return arg, -1
            if self.triangleVolume == 0:
                out("Warning: Triangle channel muted at command line.\n")
            return arg, None
        if a == '-dmcnoise':
            self.waveMode = 1
            return arg, None
        if a == '-dmcnone':
            self.waveMode = 2
            return arg, None
        return None

    def check_output(self):
        if self.output > 10 or self.output < 1:
            out("output channel must be 1 (sq), 2 (sq), 3 (tri), 4 (noise) or 5 (dmc) (6-10 for second chip)\n")
            return False
        out("Output ONLY channel %d: " % self.output)
        out(self.NAMES.get(self.output, ""))
        return True

    def getVolume(self, ch):
        """return the 8-bit volume for channel 'ch'"""
        chip = ch // 5
        chanidx = ch % 5
        c = self.chan[ch]
        if chanidx == 4 and self.waveMode == 2:
            return 0        # user asked to ignore wave
        # square waves are muted when outside of valid frequency
        if chanidx in (0, 1):
            if c.frequency < 8 or c.frequency > 0x7ff:
                return 0
        # DMC is muted when out of data (only in our case, IRL it holds level)
        if chanidx == 4:
            if c.dmcCnt <= 0:
                return 0
            # DMC is from 0 to 127 - this gives to about 240
            return int(c.volume * 1.89 + .5)
        if chanidx == 2:
            # triangle has no volume - it is either on or off
            if c.length > 0 and c.linear > 0:
                return volumeTable[self.triangleVolume]
            return 0
        # for anyone else, check if the length generator has us muted
        if c.lengthEnable and c.length <= 0:
            return 0
        if c.volume == 0:
            return 0        # muted, no output
        ret = volumeTable[15 - (c.volume & 0xf)]
        # if noise or triangle, adjust with the DMC level - the fake volume control
        # on noise and triangle is worth about 50%. Apparently SMB3 actually USES this.
        if not self.disabledmcvolhack:
            if chanidx in (2, 3):
                ratio = 1.0 - (self.chan[chip * 5 + 4].dmcDelta / 240.0)
                ret = int(ret * ratio + 0.5)
        return ret

    def debug_seq(self, channel):
        c = self.chan[channel]
        if channel in (0, 1):
            out("DEBUG: SEQ: Freq: 0x%03X, length: %d(%d), sweep: (%d), vol: %d(%d,LP:%d)\n" %
                (c.frequency & 0xFFFFFFFF, c.length, c.lengthEnable, c.sweepEn, self.getVolume(channel), c.volumeEn, c.volumeLoop))
        elif channel == 2:
            out("DEBUG: SEQ: Freq: 0x%03X, length: %d(%d), linear: %d:%d(%d), vol: %d\n" %
                (c.frequency & 0xFFFFFFFF, c.length, c.lengthEnable, c.linear, c.linearreload, c.linearreloadflag, self.getVolume(channel)))
        elif channel == 3:
            out("DEBUG: SEQ: Freq: 0x%03X(%d), length: %d(%d), vol: %d(%d,LP:%d)\n" %
                (c.frequency & 0xfff, 1 if c.frequency & NOISE_PERIODIC else 0, c.length, c.lengthEnable,
                 self.getVolume(channel), c.volumeEn, c.volumeLoop))
        elif channel == 4:
            out("DEBUG: SEQ: Freq: 0x%03X, Adr: 0x%04X, Cnt: 0x%04X, Loop:(%d), Output: %d, Delta: %d, vol: %d\n" %
                (c.frequency & 0xFFFFFFFF, c.dmcAdr, c.dmcCnt & 0xFFFFFFFF, 1 if c.dmcLoop else 0,
                 c.dmcOutput, c.dmcDelta, self.getVolume(channel)))

    def runEmulation(self):
        """run the emulation - at this point we always assume 60hz.
        This needs to get the nCurrentTone array up to date"""
        voldmc = [0] * MAXCHIP
        cntdmc = [0] * MAXCHIP
        chans = self.chan
        # run frame sequencer for 1/60th of a second
        t = (self.nClock / 60.0) / SEQUENCECLK
        self.seqClock += t
        runL = runE = False
        while self.seqClock >= 1.0:
            self.seqClock -= 1.0
            for channel in range(MAXCHIP):
                chip = channel // 5
                sub = channel % 5       # channel within the chip
                c = chans[channel]
                if sub == 0:
                    # only update the sequencer once per chip
                    self.sequence[chip] += 1
                    if self.seqlong[chip]:
                        if self.sequence[chip] > 4:
                            self.sequence[chip] = 0
                        step = Seq5Step[self.sequence[chip]]
                    else:
                        if self.sequence[chip] > 3:
                            self.sequence[chip] = 0
                        step = Seq4Step[self.sequence[chip]]
                    runL = (step & 1) != 0
                    runE = (step & 2) != 0
                # Frequency sweep (square wave only)
                if runL and c.sweepEn:
                    if c.sweepPerWork:
                        c.sweepPerWork -= 1
                    if c.sweepPerWork <= 0:
                        c.sweepPerWork = c.sweepPer
                        # No shadow reg like the GB
                        cnt = c.frequency >> c.sweepShift
                        if c.sweepNeg:
                            cnt = -cnt
                        newFreq = c.frequency + cnt
                        # special case for the second square wave only
                        if sub == 1 and c.sweepNeg:
                            newFreq -= 1
                        # no update if we zero out or no length
                        if 0 < newFreq < 0x800 and c.length > 0:
                            c.frequency = newFreq & 0x7ff
                        # stop cases
                        if newFreq < 8 or newFreq > 0x7ff:
                            c.sweepEn = False
                # Envelope generator (square and noise) - decay counts even when not enabled
                if runE:
                    if c.volumePerWork > 0:
                        c.volumePerWork -= 1
                    if c.volumePerWork <= 0:
                        c.volumePerWork = c.volumePer
                        if c.volumeDecay >= 0:
                            c.volumeDecay -= 1
                            if c.volumeDecay < 0:
                                c.volumeDecay = 0xf if c.volumeLoop else 0
                        # apply it to the volume if enabled
                        if c.volumeEn:
                            c.volume = c.volumeDecay
                # Length counter (all channels but dmc)
                if runL and c.lengthEnable and c.length > 0:
                    c.length -= 1
                # Linear counter (triangle channel)
                if runE and sub == 2:
                    if c.linearreloadflag:
                        c.linear = c.linearreload
                        if c.clearreloadflag:
                            c.clearreloadflag = False
                            c.linearreloadflag = False
                    elif c.linear > 0:
                        c.linear -= 1
                # DMC channel - this is run every seqclock (roughly 240hz), not at 60hz
                if sub == 4:
                    c.dmcPerWork += self.nClock / 60.0
                    while c.dmcPerWork > c.dmcPer and c.dmcCnt > 0:
                        c.dmcPerWork -= c.dmcPer
                        # Sample RAM runs from 0x8000 to 0xFFFF, however, the start
                        # address is 0xC000. It will wrap around to 0x8000 if necessary.
                        if c.dmcBitsLeft <= 0:
                            c.dmcBuffer = self.sampleRam[0][c.dmcAdr & 0x7fff]
                            c.dmcBitsLeft = 7
                            c.dmcAdr += 1
                            if c.dmcAdr > 0xffff:
                                c.dmcAdr -= 0x8000
                            c.dmcCnt -= 1
                            if self.debug == 5:
                                out("  DEBUG: DMC byte: 0x%02X\n" % c.dmcBuffer)
                        else:
                            c.dmcBitsLeft -= 1
                        if c.dmcCnt < 0:
                            if c.dmcLoop:
                                c.dmcAdr = c.dmcBase
                                c.dmcCnt = c.dmcCntRaw
                            else:
                                c.dmcCnt = 0
                                break
                        if c.dmcBuffer & 0x01:
                            c.dmcOutput += 1
                            if c.dmcOutput > 0x3f:
                                c.dmcOutput = 0x3f
                        else:
                            c.dmcOutput -= 1
                            if c.dmcOutput < 0:
                                c.dmcOutput = 0
                        c.dmcBuffer >>= 1
                        # flat output
                        voldmc[channel] += c.dmcOutput
                        cntdmc[channel] += 1
                    if c.dmcCnt <= 0:
                        # if we aren't playing, don't accumulate time
                        c.dmcPerWork = 0
                if self.debug and channel == self.debug - 1:
                    self.debug_seq(channel)

        # finish off the DMC sample munging
        for channel in range(MAXCHIP):
            if cntdmc[channel] > 0:
                c = chans[channel]
                c.volume = int(voldmc[channel] / cntdmc[channel]) << 1     # volume times 2
                if c.volume > 0x7f:
                    c.volume = 0x7f
                if c.volume < 0:
                    c.volume = 0
                c.dmcDelta = c.volume       # overwrite it if valid

        # update nCurrentTone[]'s
        cur = self.nCurrentTone
        for ch in range(MAXCHIP):
            outch = ch * 2
            if ch % 5 == 2:
                cur[outch] = chans[ch].frequency * 2    # triangle wave runs roughly 50% lower frequency
            else:
                cur[outch] = chans[ch].frequency
            cur[outch + 1] = self.getVolume(ch)

    def outputData(self):
        for _ in range(self.rows_out()):
            self.emit_row(list(self.nCurrentTone))
            self.runEmulation()
            # now that it's output, clear any noise triggers
            for c in self.chan:
                if c.frequency != -1:
                    c.frequency &= ~NOISE_TRIGGER

    def wait_short(self, n):
        if self.nRunningOffset == 0:
            out("\rWarning: fine timing (%d samples) lost.\n" % n)
        if self.debug:
            out("  DEBUG: fine delay %d samples\n" % n)
        self.nRunningOffset += n
        if self.nRunningOffset > self.samplesPerTick:
            self.nRunningOffset -= self.samplesPerTick
            self.outputData()

    def handle(self, op, nOffset):
        b = self.buffer
        if op == 0x61:
            if self.debug:
                nTmp = b[nOffset + 1] | (b[nOffset + 2] << 8)
                out("  DEBUG: delay %f frames\n" % f32(nTmp / float(self.samplesPerTick)))
            return None
        if op in (0x62, 0x63):
            if self.debug:
                out("  DEBUG: delay 1 frame\n")
            return None
        if op == 0x67:
            return self.data_block(nOffset)
        if op != 0xb4:
            return None
        # NES APU: 0xb4 AA DD - AA is the register, +0x80 for chip 2, DD is the byte to write
        chipoff = 5 if b[nOffset + 1] > 0x7f else 0
        ad = b[nOffset + 1] & 0x7f
        da = b[nOffset + 2]
        chans = self.chan
        debug = self.debug
        if ad in (0x00, 0x04, 0x0c):
            # ddle nnnn   duty, loop env/disable length, env disable, vol/env period
            ch = ad // 4 + chipoff
            c = chans[ch]
            c.volumeEn = (da & 0x10) == 0       # bit is volume decay DISABLE
            c.volumeLoop = (da & 0x20) != 0
            c.lengthEnable = not c.volumeLoop   # you get looping, or length
            if c.volumeEn:
                c.volume = 0
                c.volumePer = c.volumePerWork = da & 0x0f
            else:
                c.volume = da & 0x0f
                c.volumePer = c.volumePerWork = 0
            if (da & 0xc0) != 0x80 and not self.dutywarn:
                self.dutywarn = True
                out("\rUnsupported duty cycle ignored.\n")
            if debug and ad == (debug - 1) * 4:
                out("  DEBUG: Volume:%d(%d), LengthEn: (%d)\n" % (c.volume, c.volumeEn, c.lengthEnable))
        elif ad in (0x01, 0x05):
            # eppp nsss   enable sweep, period, negative, shift
            ch = (ad - 1) // 4 + chipoff
            c = chans[ch]
            c.sweepEn = (da & 0x80) != 0
            c.sweepPer = c.sweepPerWork = (da & 0x70) >> 4
            c.sweepNeg = (da & 0x08) != 0
            c.sweepShift = da & 0x07
            if debug and ad - 1 == (debug - 1) * 4:
                out("  DEBUG:  Sweep:%d(%d), Neg: %d, Shift: %d\n" % (c.sweepPer, c.sweepEn, c.sweepNeg, c.sweepShift))
        elif ad in (0x02, 0x06, 0x0a):
            # pppp pppp   period low
            ch = (ad - 2) // 4 + chipoff
            c = chans[ch]
            c.frequency &= 0xf00
            c.frequency |= da
            if debug and ad - 2 == (debug - 1) * 4:
                out("  DEBUG:  Freq: 0x%03X (low)\n" % c.frequency)
        elif ad in (0x03, 0x07, 0x0b, 0x0f):
            # llll lppp   length index, period high (not used on noise)
            ch = (ad - 3) // 4 + chipoff
            c = chans[ch]
            c.volumeDecay = 0xf
            if ad != 0x0f:
                c.frequency &= 0xff
                c.frequency |= (da & 0x07) << 8
            bit3 = 1 if da & 0x08 else 0
            c.length = lengthData[((da & 0xf0) >> 4) * 2 + bit3]
            if ad == 0x0b:
                c.linearreloadflag = True   # triangle sets the reload flag
            if debug and ad - 3 == (debug - 1) * 4:
                out("  DEBUG: Frequency: 0x%03X  Length: %d\n" % (c.frequency & 0xFFFFFFFF, c.length))
        elif ad == 0x08:
            # clll llll   control, linear counter load
            c = chans[chipoff + 2]
            c.lengthEnable = (da & 0x80) == 0   # bit is a disable, uses linear counter then
            c.linearreload = da & 0x7f
            if c.lengthEnable:
                c.clearreloadflag = True
            if debug == 3:
                out("  DEBUG: Linear: %d(%d)\n" % (c.linearreload, 0 if c.lengthEnable else 1))
        elif ad == 0x0e:
            # s--- pppp   short mode, period index
            c = chans[chipoff + 3]
            c.frequency = noiseData[da & 0x0f] // 2     # do we need to divide by 2 for 'every other clock'?
            if self.enableperiodic and (da & 0x80):
                # short mode switches between 32768 bits long and 93 bits long noise
                c.frequency |= NOISE_PERIODIC
            if debug == 4:
                out("  DEBUG: Frequency: 0x%03X  Short: %d\n" % (c.frequency, 1 if da & 0x80 else 0))
        elif ad == 0x10:
            # il-- ffff   IRQ enable (ignored), loop, frequency index
            c = chans[chipoff + 4]
            c.dmcLoop = (da & 0x40) != 0
            c.dmcPer = c.dmcPerWork = float(dmcData[da & 0x0f])
            c.frequency = dmcData[da & 0x0f]    # also copy to frequency for conversion
            if debug == 5:
                out("  DEBUG: DMC Period: %f  Loop: %d\n" % (c.dmcPer, 1 if c.dmcLoop else 0))
        elif ad == 0x11:
            # dmc delta - the only side effect we bother with is the fakey volume control
            c = chans[chipoff + 4]
            c.dmcDelta = da & 0x7f
            if debug == 5:
                out("  DEBUG: DMC Delta: %d\n" % c.dmcDelta)
        elif ad == 0x12:
            # dmc address load
            c = chans[chipoff + 4]
            c.dmcAdr = c.dmcBase = (da << 6) | 0xc000
            c.dmcBitsLeft = 0   # IRL the bits play out, then reload
            if debug == 5:
                out("  DEBUG: DMC Address: 0x%04X\n" % c.dmcAdr)
        elif ad == 0x13:
            # dmc length
            c = chans[chipoff + 4]
            c.dmcCntRaw = (da << 4) + 1
            if debug == 5:
                out("  DEBUG: DMC Length: 0x%04X\n" % c.dmcCntRaw)
        elif ad == 0x15:
            # ---d nt21   length ctr enable: DMC, noise, triangle, pulse 2, 1
            for k in range(5):
                chans[k + chipoff].lengthEnable = (da & (1 << k)) != 0
            for k in (3, 2, 1, 0):
                if not chans[k + chipoff].lengthEnable:
                    chans[k + chipoff].length = 0
            # special cases for DMC
            c = chans[4 + chipoff]
            if not c.lengthEnable:
                c.length = 0
                c.dmcCnt = 0
                c.dmcLoop = False
            elif c.dmcCnt == 0:
                c.dmcCnt = c.dmcCntRaw
            if debug:
                out("  DEBUG: Length Counter Enable: %d\n" % (1 if chans[chipoff + debug - 1].lengthEnable else 0))
        elif ad == 0x17:
            # fd-- ----   5-frame cycle, disable frame interrupt (ignored)
            self.sequence[chipoff // 5] = 0
            self.seqlong[chipoff // 5] = (da & 0x80) != 0
            if debug:
                out("  DEBUG: Frame length: %d\n" % (5 if self.seqlong[chipoff // 5] else 4))
        else:
            # note: 0D and 09 are unused in every doc I've seen, but some songs write to them...?
            out("Unknown NES register write: $40%02X = 0x%02X\n" % (ad, da))
        return nOffset + 3

    def data_block(self, nOffset):
        """data block: 0x67 0x66 tt ss ss ss ss /data/"""
        b = self.buffer
        typ = b[nOffset + 2]
        sz = self.u32(nOffset + 3)
        if typ != 0xc2:
            if not self.blockwarn:
                out("\rIgnoring unsupported data block type 0x%02X\n" % typ)
                self.blockwarn = True
        else:
            # populate NES DMA memory - the first two bytes are the start offset,
            # an address from 0x8000
            start = (b[nOffset + 7] | (b[nOffset + 8] << 8)) - 0x8000
            sz = (sz - 2) & 0xffffffff
            if start + sz > 0x8000 or sz < 1:
                out("\rNES DMC offset out of range: Start 0x%04X, length 0x%04X\n" % (start + 0x8000, sz))
            else:
                # VGM doesn't support multiple RAM blocks with multiple sound chips
                self.sampleRam[0][start:start + sz] = b[nOffset + 9:nOffset + 9 + sz]
                out("Copy DMC data to 0x%04X, length 0x%04X\n" % (start + 0x8000, sz))
                if self.debug == 5:
                    out("  DEBUG: " + ''.join("%02X " % b[nOffset + 9 + i] for i in range(min(8, sz))) + "...\n")
        return nOffset + self.u32(nOffset + 3) + 7

    def run(self, name):
        self.load(name)
        nEOF, nVersion = self.common_header()
        if nVersion < 0x161:
            out("Failure - NES not supported earlier than version 1.61\n")
            raise Fatal(1)
        nClock = self.u32(0x84)
        if nClock & 0x40000000:
            # bit indicates dual NES chips - the format assumes that all NESes are identical
            self.myprintf("Dual NES output specified (we shall see!)\n")
        nClock &= 0x0FFFFFFF
        self.nClock = nClock
        if nClock == 0:
            out("\rThis VGM does not appear to contain a NES APU. This tool extracts only NES data.\n")
            raise Fatal(-1)
        if nClock < 1789772 - 50 or nClock > 1789772 + 50:
            self.freqClockScale = 1789772.0 / nClock
            out("\rUnusual NES clock rate %dHz. Scale factor %f.\n" % (nClock, self.freqClockScale))
        # now adapt for the ratio between NES and PSG, which is faster at 3579545.0 Hz.
        # The NES clock is pre-divided by two, so we'll do the same.
        self.freqClockScale *= (3579545.0 / 2) / 1789772.0
        if self.debug:
            self.myprintf("\rPSG clock scale factor %f\n" % self.freqClockScale)
        self.read_rate(nVersion)
        nOffset = self.data_offset(nVersion)

        # start up the chip emulation
        self.runEmulation()
        self.run_commands(nOffset, nEOF)
        self.myprintf("File %d parsed! Processed %d ticks (%f seconds)\n" % (1, self.nTicks, self.nTicks / 60.0))

        if self.scaleFreqClock:
            clip = 0
            if self.freqClockScale != 1.0:
                self.myprintf("Adapting tones for PSG clock rate... ")
                for chip in range(0, self.MAXCHANNELS, 10):
                    for k in (0, 2, 4, 6, 8):
                        s = self.stream[chip + k]
                        for idx in range(self.nTicks):
                            if s[idx] > 1:
                                # the triangle and noise channels might have triggers in them
                                trig = (s[idx] & NOISE_TRIGGER) if k in (4, 6) else 0
                                v = s[idx] & NOISE_MASK if k in (4, 6) else s[idx]
                                v = int(v * self.freqClockScale + 0.5)
                                if v == 0:
                                    v = 1
                                    clip += 1
                                if v > 0xfff:
                                    v = 0xfff
                                    clip += 1
                                s[idx] = v | trig
                if clip > 0:
                    self.myprintf("%d tones clipped" % clip)
                self.myprintf("\n")
        else:
            self.myprintf("Skipping frequency scale...")

    def write_outputs(self, name, linefmt="0x%08X,0x%02X\n"):
        # every channel 6 is a noise channel, every channel 8 might be (for the filename)
        # 01 - square, 23 - square, 45 - triangle, 67 - noise, 89 - dmc
        self._fname_noise = lambda ch: (ch % 10) == 6 or ((ch % 10) == 8 and self.waveMode == 1)
        VgmImporter.write_outputs(self, name, linefmt)


def main(argv):
    imp = NesImporter()
    out(imp.TITLE + " (Python)\n")
    if len(argv) < 2:
        imp.usage()
        return -1
    arg, rc = imp.parse_args(argv)
    if rc is not None:
        return rc
    try:
        imp.run(argv[arg])
        imp.write_outputs(argv[arg])
    except Fatal as e:
        return e.code
    imp.myprintf("done %s.\n" % imp.NAME)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
