#!/usr/bin/env python3
"""vgm_gb2psg - reads in a VGM file, and outputs raw 60hz streams for the TI PSG
sound chip. It will input GB DMG input streams, and more or less emulate the GB
hardware to get PSG data. Up to two chips."""

import sys

from vgmlib import out
from vgmlib.vgm import VgmImporter, Fatal, NOISE_MASK, NOISE_TRIGGER, SN_SKIP

# The DMG feature clocks use a 512Hz source clock and trigger at 256, 128, and
# 64 hz. But we run at 60hz or 50hz, so we count in microseconds to get as close
# as possible. These give us the number of microseconds each.
US60 = 16667
US64 = 15625
US128 = 7812
US256 = 3906

MAXCHIP = 4 * 2     # max number of chip channels (4 each)

# Gameboy is confirmed to meant to be linear (it's not quite on early models,
# but is not fully logarithmic either). We'll use linear. To account for the
# master volume multipliers, we run this from 0-31 instead of 0-255.
volumeTable = [30, 28, 26, 24, 22, 20, 18, 16, 14, 12, 10, 8, 6, 4, 2, 0]


class Channel:
    """DMG emulation"""
    def __init__(self):
        self.volumeReg = 0      # user volume register, needed for 'zombie' (not reset)
        self.reset()

    def reset(self):
        # set values as per GBSOUND
        self.enabled = False
        self.sweepPer = 0
        self.sweepPerWork = 0
        self.sweepFreq = 0
        self.sweepNeg = False
        self.sweepShift = 0
        self.sweepClock = 0     # runs at 128Hz
        self.sweeping = False
        self.length = 63
        self.lengthClock = 0    # runs at 256Hz
        self.volume = 0xf
        self.volumeAdd = False
        self.volumePer = 3
        self.volumePerWork = 0
        self.volumeClock = 0    # runs at 64Hz
        self.volumeDone = False  # true after a sweep or if sweep was interrupted, causes odd behaviour
        self.frequency = 0xfff
        self.lengthEnable = False
        self.volumeCode = 1     # for the DAC only


class GbImporter(VgmImporter):
    TITLE = "Import VGM DMG (Gameboy) - v20201001"
    NAME = "vgm_gb2psg"
    SKIP_OVERRIDES = {0x50: SN_SKIP, 0x30: SN_SKIP}
    EXTRA_OPTS = {'-enable7bitnoise': 'enable7bitnoise'}
    USAGE = [
        "vgm_gb2psg [-q] [-d] [-o <n>] [-add <n>] [-wavenoise|-wavenone] [-enable7bitnoise] [-ignoreweird] <filename>",
        " -q - quieter verbose data",
        " -d - enable parser debug output",
        " -o <n> - output only channel <n> (1-5)",
        " -add <n> - add 'n' to the output channel number (use for multiple chips, otherwise starts at zero)",
        " -wavenoise - treat the wave channel as noise",
        " -wavenone - ignore the wave channel (if neither, treat as tone)",
        " -enable7bitnoise - normally we don't try to retune 7-bit noise - enable this to try",
        " -ignoreweird - ignore anything else unexpected and treat as default",
        " <filename> - VGM file to read.",
    ]

    def __init__(self):
        VgmImporter.__init__(self)
        self.skips.pop(0xb3, None)
        self.waveMode = 0       # 0 - treat as tone, 1 - treat as noise, 2 - ignore
        self.NR50 = 0x77        # ALLL BRRR	Vin L enable, Left vol, Vin R enable, Right vol
        self.NR51 = 0xf3        # NW21 NW21	Left enables, Right enables
        self.NR52 = 0xf1        # P--- NW21	Power control/status, Channel length statuses
        self.chan = [Channel() for _ in range(MAXCHIP)]     # tone, tone, wave, noise, two chips
        self.sampleRam = [[0] * 32 for _ in range(2)]
        self.dutywarn = False
        self.regwarn = False
        self.shiftwarn = False

    def extra_arg(self, a):
        if a == '-wavenoise':
            self.waveMode = 1
        elif a == '-wavenone':
            self.waveMode = 2
        else:
            return False
        return True

    def check_output(self):
        if self.output > 8 or self.output < 1:
            out("output channel must be 1 (square), 2 (square), 3 (wave), or 4 (noise) (5-8 for second chip)\n")
            return False
        out("Output ONLY channel %d: " % self.output)
        out({1: "Tone 1\n", 2: "Tone 2\n", 3: "Wave\n", 4: "Noise\n"}.get(self.output, ""))
        return True

    def getVolume(self, ch):
        """return the 8-bit volume for channel 'ch'"""
        isWave = ch in (2, 6)
        chip = ch // 4
        c = self.chan[ch]
        # check master controls
        if (self.NR52 & 0x80) == 0:
            return 0                # power off
        if (self.NR51 & (0x11 << (ch & 3))) == 0:
            return 0                # not routed to either side
        if isWave and self.waveMode == 2:
            return 0                # user asked to ignore wave
        if not c.enabled:
            return 0                # not enabled, no output
        ret = 0
        if isWave:
            # get the average of the wavetable sample
            for idx in range(32):
                ret += volumeTable[15 - self.sampleRam[chip][idx]]
            ret //= 32
            if c.volumeCode == 0:
                ret = 0             # 0%
            elif c.volumeCode == 2:
                ret >>= 1           # 50%
            elif c.volumeCode == 3:
                ret >>= 2           # 25%
        else:
            if c.volume == 0:
                return 0            # muted, no output
            ret = volumeTable[15 - (c.volume & 0xf)]
        # now apply the master volume. These multiply the signal by (volume+1).
        # If the channel is on both sides, we take the louder.
        leftVol = ((self.NR50 & 0x70) >> 4) + 1
        rightVol = (self.NR50 & 0x07) + 1
        isLeft = (self.NR51 & (0x10 << (ch & 3))) != 0
        isRight = (self.NR51 & (0x1 << (ch & 3))) != 0
        outVol = 0
        if isLeft:
            outVol = leftVol
        if isRight and rightVol > outVol:
            outVol = rightVol
        return ret * outVol

    def runEmulation(self):
        """run the emulation - at this point we always assume 60hz. This
        needs to get the nCurrentTone array up to date"""
        chans = self.chan
        if self.NR52 & 0x80:
            # run frequency generator - channel 0 only - 128Hz
            for ch in (0, 4):
                c = chans[ch]
                if not c.enabled:
                    continue
                if c.sweepPer == 0 and c.sweepShift == 0:
                    continue
                if c.sweepPer == 0:
                    c.sweepPer = 8
                c.sweepClock += US60
                while c.sweepClock >= US128:
                    c.sweepClock -= US128
                    c.sweepPerWork -= 1
                    if c.sweepPerWork < 0:
                        c.sweepPerWork = c.sweepPer
                        if c.sweepShift == 0:
                            c.enabled = False       # stop now
                        else:
                            work = c.sweepFreq >> c.sweepShift
                            if c.sweepNeg:
                                work = -work
                            c.sweepFreq += work
                            if c.sweepFreq & ~0x7ff:
                                c.enabled = False
                                c.sweepFreq &= 0x7ff
                            else:
                                c.frequency = c.sweepFreq
                                c.sweeping = True   # only has to indicate that we started
                                # second test, not stored
                                work = c.sweepFreq >> c.sweepShift
                                work += c.sweepFreq
                                if work & ~0x7ff:
                                    c.enabled = False
            # run length generator - all channels - 256Hz (runs even if channel is disabled)
            for c in chans:
                if not c.lengthEnable:
                    continue
                if c.length == 0:
                    continue
                c.lengthClock += US60
                while c.lengthClock >= US256:
                    c.lengthClock -= US256
                    c.length -= 1
                    if c.length == 0:
                        c.volume = 0
                        c.enabled = False
            # run envelope generator - all channels - 64Hz
            for ch, c in enumerate(chans):
                if not c.enabled:
                    continue
                if ch in (2, 6):
                    continue        # not on wave channel
                if c.volumePer == 0:
                    c.volumePer = 8
                if not c.volumeDone:
                    c.volumeClock += US60
                    while c.volumeClock >= US64:
                        c.volumeClock -= US64
                        c.volumePerWork -= 1
                        if c.volumePerWork < 0:
                            c.volumePerWork = c.volumePer
                            if c.volumeAdd:
                                c.volume += 1
                                if c.volume > 15:
                                    c.volume = 15
                                    c.volumeDone = True
                            else:
                                c.volume -= 1
                                if c.volume < 0:
                                    c.volume = 0
                                    c.volumeDone = True
        else:
            # no power
            for c in chans:
                c.reset()
            self.NR50 = 0x77
            self.NR51 = 0xf3
            self.NR52 = 0x01

        # update nCurrentTone[]'s - the subtraction from 2048 is due to bitwise negation
        cur = self.nCurrentTone
        for ch in range(MAXCHIP):
            outch = ch * 2
            if (ch & 3) < 3:
                # tone frequencies are inverted (the wave channel seems about the same)
                cur[outch] = (2048 - chans[ch].frequency) & 0x7ff
            else:
                # we already did the math for noise...
                cur[outch] = chans[ch].frequency
            cur[outch + 1] = self.getVolume(ch)

    def triggerchan(self, ch):
        c = self.chan[ch]
        c.enabled = True
        c.sweepPerWork = c.sweepPer
        c.sweepFreq = c.frequency & 0xfff
        c.sweepClock = 0
        c.sweeping = False
        if c.length == 0:
            c.length = 64
            if ch in (2, 6):    # wave channel
                c.length = 256
        c.lengthClock = 0
        c.volumePerWork = c.volumePer
        c.volumeClock = 0
        c.volume = c.volumeReg
        c.volumeDone = False

    def outputData(self):
        for _ in range(self.rows_out()):
            if self.debug:
                out("tick\n")
            self.emit_row(list(self.nCurrentTone))
            # and run the sound chip emulator
            self.runEmulation()
            # now that it's output, clear any noise triggers
            for c in self.chan:
                if c.frequency != -1:
                    c.frequency &= ~NOISE_TRIGGER

    def length_trigger(self, ch, da):
        c = self.chan[ch]
        # we should process length first, and we need to count it down immediately
        if c.enabled and not c.lengthEnable and (da & 0x40):
            # rising edge on the length counter
            if c.length != 0:
                c.length -= 1
                if c.length == 0:
                    c.volume = 0
                    c.enabled = False
        c.lengthEnable = (da & 0x40) != 0

    def handle(self, op, nOffset):
        if op != 0xb3:
            return None
        # gameboy DMG: 0xB3 AA DD - AA is the register, +0x80 for chip 2, DD is the byte to write
        b = self.buffer
        chipoff = 4 if b[nOffset + 1] > 0x7f else 0
        # the VGM puts NR10 at 0, I've mapped to the register address, so add 0x10
        ad = ((b[nOffset + 1] & 0x7f) + 0x10) & 0xff
        da = b[nOffset + 2]
        chans = self.chan
        if ad == 0x10:      # NR10     -PPP NSSS	Sweep period, negate, shift
            c = chans[chipoff]
            c.sweepPer = (da & 0x70) >> 4
            c.sweepShift = da & 0x7
            neg = (da & 0x08) != 0
            if (not neg) and c.sweepNeg and c.sweeping:
                c.enabled = False
            c.sweepNeg = neg
        elif ad in (0x11, 0x16):    # NR11/NR21     DDLL LLLL	Duty, Length load (64-L)
            if not self.dutywarn and (da & 0xc0) != 0x80:
                self.dutywarn = True
                self.myprintf("Warning: ignoring unsupported duty cycle\n")
            ch = chipoff if ad == 0x11 else chipoff + 1
            # length is also inverted
            chans[ch].length = 63 - (da & 0x3f)
        elif ad in (0x12, 0x17, 0x21):  # NR12/22/42     VVVV APPP	Starting volume, Envelope add mode, period
            ch = (ad - 0x12) // 5 + chipoff
            c = chans[ch]
            if c.volumeDone and c.enabled:
                # "zombie" mode reacts oddly to changes, incrementing the volume
                diff = 0
                if c.volumePer != (da & 0x07):
                    diff += 1
                if c.volumeReg != ((da & 0xf0) >> 4):
                    diff += 1
                # if working register was zero, double it. Clear that if a non-zero
                # is written, but zeros written later do NOT unclear it
                if c.volumePerWork == 0:
                    diff *= 2
                    if da & 0x07:
                        c.volumePerWork = da & 0x07
                # and if the direction changed, double it again
                if c.volumeAdd != ((da & 0x08) != 0):
                    diff *= 2
                # add to the volume, wrapping around
                c.volume = (c.volume + diff) & 0x0f
            else:
                # stop everything if we were sweeping
                if c.volumePer != (da & 0x07):
                    c.volumeDone = True
                if c.volumeReg != ((da & 0xf0) >> 4):
                    c.volumeDone = True
                if c.volumeAdd != ((da & 0x08) != 0):
                    c.volumeDone = True
            # do the set anyway
            c.volumeReg = (da & 0xf0) >> 4
            # is this right? Seems so! Helps Guile's theme a lot.
            c.enabled = c.volumeReg != 0
            c.volumeAdd = (da & 0x08) != 0
            c.volumePer = da & 0x07
        elif ad in (0x13, 0x18, 0x1d):  # NR13/23/33     FFFF FFFF	Frequency LSB
            ch = (ad - 0x13) // 5 + chipoff
            chans[ch].frequency &= 0xFFff00
            chans[ch].frequency |= da
        elif ad in (0x14, 0x19, 0x1e):  # NR14/24/34     TL-- -FFF	Trigger, Length enable, Frequency MSB
            ch = (ad - 0x14) // 5 + chipoff
            chans[ch].frequency &= 0xFF00ff
            chans[ch].frequency |= (da & 0x07) << 8
            self.length_trigger(ch, da)
            # then the trigger - any positive write retriggers the channel
            if da & 0x80:
                # set the trigger flag on the wave channel if it's being used as noise
                if self.waveMode == 1 and ch in (2, 6):
                    chans[ch].frequency |= NOISE_TRIGGER
                self.triggerchan(ch)
        elif ad == 0x1a:    # NR30     E--- ----	DAC power
            chans[2 + chipoff].enabled = (da & 0x80) != 0
        elif ad == 0x1b:    # NR31     LLLL LLLL	Length load (256-L)
            chans[chipoff + 2].length = 255 - (da & 0xff)
        elif ad == 0x1c:    # NR32     -VV- ----	Volume code (00=0%, 01=100%, 10=50%, 11=25%)
            chans[chipoff + 2].volumeCode = (da & 0x60) >> 5
        elif ad == 0x20:    # NR41     --LL LLLL	Length load (64-L)
            chans[chipoff + 3].length = da & 0x3f
        elif ad == 0x22:    # NR43     SSSS WDDD	Clock shift, Width mode of LFSR, Divisor code
            shiftrate = (da & 0xf0) >> 4
            shift7bit = (da & 0x08) != 0
            shiftdiv = da & 0x07
            if shiftrate > 13:
                chans[chipoff + 3].frequency = 0
            else:
                # the initial clock divider is only divide-by-two, then we get the
                # configurable divider in shiftdiv, literally at shiftdiv+1. The period
                # is twice the shift rate. The shiftdiv clock outputs to the 16-bit
                # shiftrate, so the countdown is (shiftdiv+1)*shiftrate, but this is
                # based on a clock 16 times faster than the main clock, so /16.
                shiftrate = ((shiftdiv + 1) * shiftrate) // 16
                # check for the shorter shift rate
                if self.enable7bitnoise and shift7bit:
                    # the existing shift rate is for 15 bit, we need to make it higher pitched for 7 bit
                    oldrate = shiftrate
                    shiftrate = int(float(shiftrate) * (7.0 / 15.0) + 0.5)
                    if shiftrate == 0 and oldrate != 0 and not self.shiftwarn:
                        self.shiftwarn = True
                        out("Warning: 7-bit shift caused noise frequency to exceed PSG ability.\n")
                chans[chipoff + 3].frequency = shiftrate
        elif ad == 0x23:    # NR44     TL-- ----	Trigger, Length enable
            ch = chipoff + 3
            self.length_trigger(ch, da)
            if da & 0x80:
                # set the trigger flag on noise channels
                if ch in (3, 7):
                    chans[ch].frequency |= NOISE_TRIGGER
                self.triggerchan(ch)
        elif ad == 0x24:    # NR50
            self.NR50 = da
        elif ad == 0x25:    # NR51
            self.NR51 = da
        elif ad == 0x26:    # NR52
            self.NR52 = da
        elif 0x30 <= ad <= 0x3f:
            # wave table
            i = (ad - 0x30) * 2
            self.sampleRam[chipoff // 4][i] = (da & 0xf0) >> 4
            self.sampleRam[chipoff // 4][i + 1] = da & 0x0f
        else:
            if not self.debug:
                if not self.regwarn:
                    self.regwarn = True
                    self.myprintf("Warning: ignoring writes to unsupported registers.\n")
            else:
                out("Warning: ignoring write to unsupported register: 0x%2X = 0x%02X\n" % (ad, da))
        return nOffset + 3

    def is_noise_channel(self, ch):
        return (ch & 7) == 6

    def run(self, name):
        self.load(name)
        nEOF, nVersion = self.common_header()
        if nVersion < 0x161:
            out("Failure - Gameboy not supported earlier than version 1.61\n")
            raise Fatal(1)
        nClock = self.u32(0x80)
        if nClock & 0x40000000:
            # bit indicates dual GB chips - the format assumes that all GBs are identical
            self.myprintf("Dual GB output specified (we shall see!)\n")
        nClock &= 0x0FFFFFFF
        if nClock == 0:
            out("\rThis VGM does not appear to contain a DMG (Gameboy). This tool extracts only DMG (Gameboy) data.\n")
            raise Fatal(-1)
        if nClock < 4194304 - 50 or nClock > 4194304 + 50:
            self.freqClockScale = 4194304.0 / nClock
            out("\rUnusual GB clock rate %dHz. Scale factor %f.\n" % (nClock, self.freqClockScale))
        # now adapt for the ratio between GB and PSG, which is slower at 3579545.0 Hz.
        # Both of these clock the audio through a divide-by-32, giving the PSG counter
        # at 111860.8Hz and the GB counter at 131072.0Hz.
        self.freqClockScale *= 3579545.0 / 4194304.0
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
                for chip in range(0, self.MAXCHANNELS, 8):
                    for k in (0, 2, 4, 6):
                        s = self.stream[chip + k]
                        for idx in range(self.nTicks):
                            if s[idx] > 1:
                                # the wave and noise channels might have triggers in them
                                trig = (s[idx] & NOISE_TRIGGER) if k >= 4 else 0
                                v = s[idx] & NOISE_MASK if k >= 4 else s[idx]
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
        # every channel 6 is a noise channel, every channel 4 might be (for the filename only)
        self._fname_noise = lambda ch: (ch & 7) == 6 or ((ch & 7) == 4 and self.waveMode == 1)
        VgmImporter.write_outputs(self, name, linefmt)


def main(argv):
    imp = GbImporter()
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
