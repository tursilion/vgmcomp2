#!/usr/bin/env python3
"""vgm_md2psg - reads in a VGM file, and outputs raw 60hz streams for the TI PSG
sound chip. It will input MegaDrive (MD) YM2612 input streams, and uses the
GensKMod 2612 emulation, which we then decimate to the output here. ;) It will
grab both the YM and the SN PSG at the same time to ensure synchronization.
Only one system is supported. ;)

It's a little difficult to determine what an output frequency on an FM chip
actually is, so for now we are treating the system as having six channels with
a master (maybe tuned) frequency each. A lot of the real sound chip data is
necessarily thrown away. The DAC is always treated as noise since otherwise we
have no way to get a frequency for it - that's channel 7. The SN PSG follows.
"""

import math
import struct
import sys

from vgmlib import out, atoi, scan_float
from vgmlib.vgm import (VgmImporter, Fatal, volumeTable, NOISE_MASK, NOISE_TRIGGER,
                        NOISE_PERIODIC, NOISE_MAPCHAN3, SN_SKIP)
from vgmlib.ym2612 import YM2612, S0, S1, S2, S3

# 12 channels for the FM, the optional DAC as noise on 13/14, then the SN PSG
# taking another 8 channels, from 15/16 through 21/22 (subtract 1 for indexes)
FIRSTPSG = 14


class MdImporter(VgmImporter):
    TITLE = "Import VGM MD (MegaDrive/Genesis) - v20201003"
    NAME = "vgm_md2psg"
    MAXCHANNELS = 22
    SKIP_OVERRIDES = {0x30: SN_SKIP, 0xb3: ("Unsupported gameboy DMG skipped", 3)}
    EXTRA_OPTS = {'-noscalealgo': 'noScaleAlgo', '-notunenoise': 'noTuneNoise'}

    def __init__(self):
        VgmImporter.__init__(self)
        for op in (0x50, 0x52, 0x53, 0x67, 0xa2, 0xa3, 0xe0) + tuple(range(0x80, 0x90)):
            self.skips.pop(op, None)
        self.debug2 = False
        self.snFreqClockScale = 1.0
        self.dataBank = bytearray(65536)     # for PCM data (signed 8 bit)
        self.dataBankPtr = 0
        self.dataBankLen = 0
        self.dacAvg = 0
        self.dacAvgCnt = 0
        self.dacOld = 0
        self.dacVol = 1.0
        self.carrierMul = False  # -carriermul: pitch from the carrier operator's frequency
        self.retrig = False     # -retrig: dip the volume on a re-strike (key off->on while sounding)
        self.keyState = [0] * 6     # last key-on slot bits written per FM channel
        self.reStrike = [False] * 6 # a key off->on happened this tick
        self.dacNoise = None    # (low, high) crossings/sec thresholds when -dacnoise is set
        self.dacZC = 0          # zero crossings of the DAC output this tick
        self.dacSamp = 0        # output samples covered by DAC writes this tick
        self.dacSign = 0
        self.dacHit = False     # a new sample started (pcm seek) this tick
        self.dacPrevLevel = 0   # DAC level of the previous tick (hit detection)
        self.fmVol = 1.3
        self.snVol = 0.57
        self.lastCmd = 0
        self.ym = None
        self.secs = 0
        self.seccnt = 0
        self.warns = set()
        self.volmax = 0
        self.volmin = 0

    def usage(self):
        out("vgm_md2psg [-q] [-d] [-o <n>] [-add <n>] [-ignoreweird] [-dacvol <n>] [-fmvol <n>]\n"
            "           [-snvol <n>] [-noscalealgo] [-notunenoise] [-noscalefreq] [-dacnoise [<lo>,<hi>]]\n"
            "           [-carriermul] [-retrig] <filename>\n")
        out(" -q - quieter verbose data\n")
        out(" -d - enable parser debug output\n")
        out(" -o <n> - output only channel <n> (1-5)\n")
        out(" -add <n> - add 'n' to the output channel number (use for multiple chips, otherwise starts at zero)\n")
        out(" -ignoreweird - ignore anything else unexpected and treat as default\n")
        out(" -dacvol <n> - modify DAC volume (1.0=original, 1.1=louder, 0.9=softer, def=%f)\n" % self.dacVol)
        out(" -fmvol <n> - modify FM volume (1.0=original, 1.1=louder, 0.9=softer, def=%f)\n" % self.fmVol)
        out(" -snvol <n> - modify SN PSG volume (1.0=original, 1.1=louder, 0.9=softer, def=%f)\n" % self.snVol)
        out(" -noscalealgo - do not scale FM volume by algorithm\n")
        out(" -notunenoise - Do not retune SN for noise (normally autodetected)\n")
        out(" -noscalefreq - do not apply frequency scaling to SN if non-NTSC (normally automatic)\n")
        out(" -carriermul - include the octave of the carrier operator's multiplier (MUL) in the\n"
            "                pitch: MUL 2 = +1 octave, 4-7 = +2, 0 (x0.5) = -1 ... Without it a voice with a\n"
            "                carrier MUL of 2 or 4 imports one or two octaves low. Only the octave part is\n"
            "                used (x3/x5/x6 would also shift the note name). With several carriers the\n"
            "                loudest (lowest TL) one decides.\n")
        out(" -retrig - mark FM re-strikes: when a sounding channel is keyed off and on again (the\n"
            "                same note repeated), that row's volume dips to 25%. The FM attack is instant,\n"
            "                so a once-per-frame volume sample doesn't see the re-strike and repeated\n"
            "                notes blur into one. Only off->on transitions count (some drivers rewrite\n"
            "                key-on every frame).\n")
        out(" -dacnoise [<lo>,<hi>] - DAC drums: pick the SN noise rate from how bright each tick of DAC\n"
            "                sound is (zero crossings per second): below lo = 64 (kick, toms), below hi\n"
            "                = 32 (snare), else 16. A new sample (pcm seek) retriggers. Default 1500,6000.\n"
            "                Without it the DAC is level only, at one fixed rate.\n")
        out(" <filename> - VGM file to read.\n")

    def pre_arg(self, argv, arg):
        a = argv[arg]
        if a == '-retrig':
            self.retrig = True
            out("Marking FM re-strikes\n")
            return arg, None
        if a == '-carriermul':
            self.carrierMul = True
            out("FM pitch includes the carrier operator multiplier\n")
            return arg, None
        if a == '-dacnoise':
            self.dacNoise = (1500, 6000)
            if arg + 2 < len(argv) and ',' in argv[arg + 1]:
                arg += 1
                try:
                    lo, hi = argv[arg].split(',')
                    self.dacNoise = (int(lo), int(hi))
                except ValueError:
                    out("Failed to parse dacnoise thresholds\n")
                    return arg, -1
            out("DAC noise rates by brightness: <%d=64, <%d=32, else 16\n" % self.dacNoise)
            return arg, None
        if a == '-dd':
            self.debug2 = True
            out("Warning: in debug2 mode the output files are useless, but sndout.raw should be right (44.1k, 16-bit stereo signed)\n")
            return arg, None
        for opt, attr, label in (('-dacvol', 'dacVol', 'DAC'), ('-fmvol', 'fmVol', 'FM'), ('-snvol', 'snVol', 'SN PSG')):
            if a == opt:
                arg += 1
                if arg + 1 >= len(argv):
                    out("Not enough arguments for '%s' option\n" % opt[1:])
                    return arg, -1
                v = scan_float(argv[arg], single=False)
                if v is None:
                    out("Failed to parse %s\n" % opt[1:])
                    return arg, -1
                setattr(self, attr, v)
                out("Setting %s volume scale to %f\n" % (label, v))
                return arg, None
        return None

    def check_output(self):
        if self.output > 14 or self.output < 1:
            out("output channel must be 1-6 (FM) or 7 (DAC), or 8-14 for second chip.\n")
            return False
        out("Output ONLY channel %d\n" % self.output)
        return True

    def warn_once_plain(self, key, msg):
        if key not in self.warns:
            self.warns.add(key)
            out(msg)

    def getVolume(self, ch):
        """should be 0-0x3fff before the final shift"""
        algoScale = [1, 1, 1, 1, 2, 3, 3, 4]
        c = self.ym.CHANNEL[ch]
        ret = c.OUTd
        # algorithms 4-7 can exceed the max of 0x3fff. Here we are adding flat lines,
        # so it's very likely. So, depending on the algorithm, we do a very incorrect division.
        if not self.noScaleAlgo:
            q = abs(ret) // algoScale[c.ALGO & 0x7]
            ret = q if ret >= 0 else -q
        if self.debug and ret > self.volmax:
            self.volmax = ret
            out("New volume max of 0x%04x\n" % ret)
        if self.debug and ret < self.volmin:
            self.volmin = ret
            out("New volume min of 0x%04x\n" % (ret & 0xFFFFFFFF))
        ret = int(ret * self.fmVol + 0.5)
        if ret < 0:
            ret = -ret      # I don't expect this
        if ret > 0x3fff:
            self.warn_once_plain('volclip', "Warning: Maximum volume clipped.\n")
            ret = 0x3fff
        return ret >> 6     # reclaim the top two bits

    # carrier operators per algorithm, as (S0, S1, S2, S3) positions
    CARRIERS = {0: (3,), 1: (3,), 2: (3,), 3: (3,), 4: (1, 3), 5: (1, 2, 3), 6: (1, 2, 3), 7: (0, 1, 2, 3)}

    def carrier_mul(self, idx):
        """frequency multiplier of the channel's loudest carrier (MUL register: 0 = x0.5, n = xn)"""
        c = self.ym.CHANNEL[idx]
        slots = [c.SLOT[k] for k in (S0, S1, S2, S3)]
        car = min((slots[i] for i in self.CARRIERS[c.ALGO & 7]), key=lambda s: (s.TLL, s.MUL))
        # Gens stores MUL doubled (1 = x0.5, 2 = x1, 4 = x2 ...). Only the octave part is used:
        # a x3/x5/x6 carrier sits a fifth or third off the base note, and whether that interval
        # or the base note is heard depends on the rest of the patch.
        m = car.MUL / 2.0
        return 2.0 ** int(math.floor(math.log2(m)))

    def runEmulation(self):
        """run one 60hz tick of emulation"""
        numSamp = self.samplesPerTick
        ym = self.ym
        buf = None
        if self.debug or self.debug2:
            buf = [[0] * numSamp, [0] * numSamp]
        ym.update(numSamp, buf)
        if buf is not None:
            # log the sound chip - interleave the channels and make 16-bit
            try:
                with open("sndout.raw", "ab") as fp:
                    data = bytearray()
                    for idx in range(numSamp):
                        for side in (0, 1):
                            v = max(-0x7fff, min(0x7fff, buf[side][idx]))
                            data += struct.pack('<h', v)
                    fp.write(data)
            except OSError:
                out("** write fail\n")
        if self.verbose:
            self.seccnt += 1
            if self.seccnt >= 60:
                self.seccnt = 0
                self.secs += 1
                out("\r%d seconds..." % self.secs)

        cur = self.nCurrentTone
        # noise is faked on this side. Only chip 0 DAC is supported in the VGMs.
        if ym.dacActive():
            if self.dacAvgCnt > 0:
                q = abs(self.dacAvg) // abs(self.dacAvgCnt)
                q = q if (self.dacAvg >= 0) == (self.dacAvgCnt >= 0) else -q
                cur[13] = int(q * self.dacVol + 0.5)
                if self.debug2:
                    out("DEBUG: got %d samples with a level of %d out of one tick\n" % (self.dacAvgCnt, cur[13]))
            else:
                cur[13] = 0     # no DAC if no change either
            if cur[13] > 0:
                cur[12] = 16    # just any noise pitch
                if self.dacNoise is not None:
                    # brightness of what the DAC played this tick picks the noise rate
                    zps = self.dacZC * 44100.0 / self.dacSamp if self.dacSamp else 0
                    cur[12] = 64 if zps < self.dacNoise[0] else (32 if zps < self.dacNoise[1] else 16)
                    # a new hit: a pcm seek, sound after a silent tick, or a jump in level.
                    # (VGM optimizers drop the seek when the next sample follows straight on
                    # in the data bank, so a seek alone misses hits.)
                    if self.dacHit or self.dacPrevLevel == 0 or cur[13] > self.dacPrevLevel * 1.5 + 4:
                        cur[12] |= NOISE_TRIGGER
                    self.dacHit = False     # kept until a tick with sound uses it
            if self.dacNoise is not None:
                self.dacPrevLevel = cur[13]
            self.dacZC = 0
            self.dacSamp = 0
        else:
            cur[13] = 0         # not on, so mute the DAC

        # then get every channel's frequency and current volume
        for idx in range(6):
            # DAC on first chip only - if the song is trying to do both in the same tick, we have to choose. ;)
            if idx == 5 and ym.dacActive():
                cur[idx * 2 + 1] = 0
                continue
            tmpTone = ym.getFrequency(idx)
            # this gives us a value from 0 (off, low) to 0x3ffff (high, but about 6655hz).
            # YM2612 is roughly hz = cnt/39.389650, SN count is 111860.8/hz
            if tmpTone == 0:
                cur[idx * 2 + 1] = 0    # mute, but leave frequency the same
            else:
                tmpTone = int(tmpTone * self.freqClockScale + 0.5)
                if self.carrierMul:
                    tmpTone = int(tmpTone * self.carrier_mul(idx) + 0.5)
                cur[idx * 2] = int(111860.8 / (tmpTone / 39.389650) + 0.5)
                vol = self.getVolume(idx)
                if self.retrig and self.reStrike[idx] and cur[idx * 2 + 1] > 0:
                    vol = vol // 4      # a re-strike of a sounding note: make it audible
                cur[idx * 2 + 1] = vol
                # The YM can do down to about 0.02Hz, we can manage up to 4096 in this toolchain.
                if cur[idx * 2] > 0xfff:
                    self.warn_once_plain('bass', "\nWarning: clipping bass outside of range.\n")
                    cur[idx * 2] = 0xfff
                # check volume too - if this is hit, it's probably a bug
                if cur[idx * 2 + 1] > 0xff:
                    self.warn_once_plain('vol', "\nWarning: clipping excessive volume.\n")
                    cur[idx * 2 + 1] = 0xff
        self.reStrike = [False] * 6

    def emit_row(self, nWork):
        for idx in range(self.MAXCHANNELS):
            if nWork[idx] == -1:
                if idx < FIRSTPSG:
                    k = idx % 14
                    if k in (0, 2, 4, 6, 8, 10):
                        nWork[idx] = 1      # tones
                    elif k == 12:
                        nWork[idx] = 16     # noise (DAC)
                        nWork[idx + 1] = 0
                    else:
                        nWork[idx] = 0      # volumes
                else:
                    k = (idx - FIRSTPSG) % 8
                    if k in (0, 2, 4):
                        nWork[idx] = 1
                    elif k == 6:
                        nWork[idx] = 16
                        nWork[idx + 1] = 0
                    else:
                        nWork[idx] = 0
            if (idx & 1) == 0 and nWork[idx] == 0:
                nWork[idx] = 1
            self.stream[idx].append(nWork[idx])
        self.nTicks += 1
        if self.nTicks > 432000:
            out("\rtoo many ticks (%d), can not process. Need a shorter song.\n" % 432000)
            raise Fatal(-1)

    def outputData(self):
        for _ in range(self.rows_out()):
            nWork = list(self.nCurrentTone)
            for base in range(FIRSTPSG, self.MAXCHANNELS, 8):
                if nWork[base + 6] == -1:
                    continue
                if nWork[base + 6] & NOISE_MAPCHAN3:
                    nWork[base + 6] = (nWork[base + 6] & ~NOISE_MASK) | (nWork[base + 4] & NOISE_MASK) | NOISE_MAPCHAN3
            self.emit_row(nWork)
            # now that it's output, clear any noise triggers
            for idx in range(self.MAXCHANNELS):
                if self.nCurrentTone[idx] != -1:
                    self.nCurrentTone[idx] &= ~NOISE_TRIGGER
            # and run the YM sound chip emulator
            self.runEmulation()
        self.dacAvg = 0     # zeroed here in case we need it twice
        self.dacAvgCnt = 0

    def sn_volume(self, c):
        """SN volume nibble to 8-bit linear, scaled by -snvol"""
        v = int(volumeTable[c] * self.snVol + 0.5)
        if v > 0xff:
            if 'snclip' not in self.warns:
                self.warns.add('snclip')
                out("SN volume clipping\n")
            v = 0xff
        return v

    def handle(self, op, nOffset):
        b = self.buffer
        cur = self.nCurrentTone
        if op == 0x50:
            chipoff = FIRSTPSG
            c = b[nOffset + 1]
            if c & 0x80:
                nCmd = (c & 0x70) >> 4
                c &= 0x0f
                self.lastCmd = nCmd
                i = nCmd + chipoff
                if nCmd in (1, 3, 5, 7):
                    cur[i] = self.sn_volume(c)
                elif nCmd == 6:
                    cur[i] = NOISE_TRIGGER
                    if (c & 0x4) == 0:
                        cur[i] |= NOISE_PERIODIC
                    t = c & 0x3
                    if t == 0:
                        cur[i] |= int(111860.9 / 6991 + .5)
                    elif t == 1:
                        cur[i] |= int(111860.9 / 3496 + .5)
                    elif t == 2:
                        cur[i] |= int(111860.9 / 1748 + .5)
                    else:
                        cur[i] |= NOISE_MAPCHAN3
                else:
                    if cur[i] == -1:
                        cur[i] = 0
                    cur[i] &= 0xff0
                    cur[i] |= c
            else:
                nCmd = self.lastCmd
                i = nCmd + chipoff
                if cur[i] == -1:
                    cur[i] = 0
                if nCmd & 0x01:
                    cur[i] = self.sn_volume(c & 0x0f)
                else:
                    cur[i] &= 0x00f
                    cur[i] |= (c & 0xff) << 4
            return nOffset + 2
        if op == 0x52:
            # YM2612 port 0 (first 3 channels and globals)
            if b[nOffset + 1] == 0x28 and self.retrig:
                v = b[nOffset + 2]
                ch = (v & 3) + (3 if v & 4 else 0)
                if (v & 3) != 3 and ch < 6:
                    if (v & 0xF0) and not self.keyState[ch]:
                        self.reStrike[ch] = True
                    self.keyState[ch] = v & 0xF0
            self.ym.write(0, b[nOffset + 1])
            self.ym.write(1, b[nOffset + 2])
            return nOffset + 3
        if op == 0x53:
            # YM2612 port 1 (second 3 channels)
            self.ym.write(2, b[nOffset + 1])
            self.ym.write(3, b[nOffset + 2])
            return nOffset + 3
        if op in (0xa2, 0xa3):
            return nOffset + 3      # second chip - not supported
        if op == 0x67:
            # data block - copy into dataBank
            typ = b[nOffset + 2]
            size = self.u32(nOffset + 3)
            if typ == 0:
                # YM2612 PCM data - not supporting 0x40, which is compressed
                if self.dataBankLen + size > len(self.dataBank):
                    out("Too much PCM data, unable to parse.\n")
                    raise Fatal(-1)
                self.dataBank[self.dataBankLen:self.dataBankLen + size] = b[nOffset + 7:nOffset + 7 + size]
                self.dataBankLen += size
            return nOffset + size + 7
        if 0x80 <= op <= 0x8f:
            # YM2612 DAC - write from data bank, then wait n samples. Fake the dac
            # level, but only if it's actually meaningful. Take the write regardless of enable.
            raw = self.dataBank[self.dataBankPtr]
            # YM2612 DAC data is unsigned 8 bit, centred on 0x80. (The C version read it as
            # signed, so quiet samples near 0x80 came out loud and peaks quiet - every DAC
            # hit's volume curve was inverted.)
            val = raw - 128
            if val != 0:
                sign = 1 if val > 0 else -1
                if self.dacSign and sign != self.dacSign:
                    self.dacZC += 1
                self.dacSign = sign
            self.dacSamp += op - 0x80
            if val < 0:
                val = -val
            # if the value doesn't change, then it's not sound
            if val != self.dacOld:
                self.dacAvg += val
                self.dacAvgCnt += op - 0x80     # how many ticks we expect to hold it
                self.dacOld = val
            self.ym.write(0, 0x2a)
            self.ym.write(1, raw)
            self.dataBankPtr += 1
            if self.dataBankPtr >= len(self.dataBank):
                out("WARNING: PCM buffer exceeded\n")
                self.dataBankPtr = 0
            # We MUST do the timing here for many songs to work
            self.nRunningOffset += op - 0x80    # note: NOT +1 this time, docs call out explicitly
            if self.nRunningOffset > self.samplesPerTick:
                self.nRunningOffset -= self.samplesPerTick
                self.outputData()
            if self.nRunningOffset == 0:
                out("\rWarning: fine timing (%d samples) lost.\n" % (op - 0x70 + 1))
            return nOffset + 1
        if op == 0xe0:
            # pcm seek - normally the start of a new drum sample
            self.dataBankPtr = self.u32(nOffset + 1)
            self.dacHit = True
            return nOffset + 5
        return None

    def before_write(self):
        if self.debug:
            # report the algorithm volume stats
            self.ym.report_stats()

    def is_noise_channel(self, ch):
        if ch < FIRSTPSG:
            return (ch % 14) == 12
        return ((ch - FIRSTPSG) & 7) == 6

    def run(self, name):
        if self.debug2 or self.debug:
            try:
                open("sndout.raw", "wb").close()
            except OSError:
                pass
        self.load(name)
        nEOF, nVersion = self.common_header()
        if nVersion < 0x110:
            out("Failure - MD not supported earlier than version 1.10\n")
            raise Fatal(1)
        # SN clock is optional
        nClock = self.u32(12)
        if nClock & 0x80000000:
            out("Warning: ignoring T6W28 (NGP) specific PSG settings.\n")
        if nClock & 0x40000000:
            self.myprintf("Dual PSG output specified (NOT SUPPORTED!)\n")
            if not self.ignoreWeird:
                out("Use -ignoreweird to process the first SN anyway.\n")
                raise Fatal(-1)
        nClock &= 0x0FFFFFFF
        nNoiseRatio = 1.0       # for SN only
        if nClock == 0:
            out("\rThis VGM does not appear to contain a PSG. This is okay here.\n")
        elif nClock < 3579545 - 50 or nClock > 3579545 + 50:
            self.snFreqClockScale = 3579545.0 / nClock
            out("\rUnusual SN PSG clock rate %dHz. Scale factor %f.\n" % (nClock, self.snFreqClockScale))
        # YM clock is mandatory, else use psg2psg
        nClock = self.u32(0x2c)
        if nClock & 0x40000000:
            self.myprintf("Dual MD output specified (NOT SUPPORTED!)\n")
            if not self.ignoreWeird:
                out("Use -ignoreWeird to process the first YM anyway.\n")
                raise Fatal(-1)
        nClock &= 0x0FFFFFFF
        if nClock == 0:
            out("\rThis VGM does not appear to contain a YM2612 (MegaDrive). This tool extracts only YM2612 (MegaDrive) data.\n")
            raise Fatal(-1)
        if nClock < 7670454 - 50 or nClock > 7670454 + 50:
            self.freqClockScale = 7670454.0 / nClock
            out("\rUnusual YM2612 clock rate %dHz. Scale factor %f.\n" % (nClock, self.freqClockScale))
        if self.debug:
            self.myprintf("\rYM2612 clock scale factor %f\n" % self.freqClockScale)
        self.read_rate(nVersion)
        nShiftRegister = 16
        if nVersion >= 0x110:
            nShiftRegister = self.buffer[0x2a]
            if nShiftRegister not in (0, 16, 15):
                out("\rweird shift register %d - only 15 or 16 bit supported\n" % nShiftRegister)
                if self.ignoreWeird:
                    out("  .. ignoring as requested - treating as 16 bit\n")
                    nShiftRegister = 16
                else:
                    raise Fatal(-1)
        if nShiftRegister == 16:
            nNoiseRatio *= 15.0 / 16.0
            self.myprintf("Selecting 16-bit shift register.\n")

        # set up the sound chip - sample at 44.1khz, no interpolation
        self.ym = YM2612(nClock, 44100, self.debug, self.debug2)
        nOffset = self.data_offset(nVersion)

        # start up the chip emulation
        self.runEmulation()
        self.run_commands(nOffset, nEOF)
        self.myprintf("\nFile %d parsed! Processed %d ticks (%f seconds)\n" % (1, self.nTicks, self.nTicks / 60.0))

        # This is only done for the SN, we scale the YM as we read it
        if nShiftRegister != 15 and not self.noTuneNoise:
            warned = False
            cnt = 0
            self.myprintf("Adapting user-defined shift rates...")
            for chip in range(FIRSTPSG, self.MAXCHANNELS, 8):
                n = self.stream[6 + chip]
                for idx in range(self.nTicks):
                    if n[idx] & NOISE_MAPCHAN3:
                        if self.stream[5 + chip][idx] != 0 and not warned and self.stream[7 + chip][idx] != 0:
                            warned = True
                            out("\nSong employs user-tuned noise channel, but both noise and voice are audible.\n")
                            out("Noise and voice will be at different shift rates and one may sound off. Use\n")
                            out("a 15-bit noise channel if your tracker supports it!\n")
                        n[idx] = int(((n[idx] & NOISE_MASK) / nNoiseRatio) + 0.5) | (n[idx] & (NOISE_PERIODIC | NOISE_TRIGGER))
                        cnt += 1
            self.myprintf("%d notes tuned.\n" % cnt)

        if self.scaleFreqClock:
            clip = 0
            if self.snFreqClockScale != 1.0:
                self.myprintf("Adapting tones for PSG clock rate... ")
                for chip in range(FIRSTPSG, self.MAXCHANNELS - 2, 2):     # -2 to not process the noise channel
                    s = self.stream[chip]
                    for idx in range(self.nTicks):
                        if s[idx] > 1:
                            v = int(s[idx] * self.snFreqClockScale + 0.5)
                            if v == 0:
                                v = 1
                                clip += 1
                            if v > 0xfff:
                                v = 0xfff
                                clip += 1
                            s[idx] = v
                if clip > 0:
                    self.myprintf("%d tones clipped" % clip)
                self.myprintf("\n")
        else:
            self.myprintf("Skipping frequency scale...")


def main(argv):
    imp = MdImporter()
    out(imp.TITLE + " (Python)\n")
    if len(argv) < 2:
        imp.usage()
        return -1
    arg, rc = imp.parse_args(argv)
    if rc is not None:
        return rc
    try:
        imp.run(argv[arg])
        if imp.verbose:
            out("\n")
        imp.write_outputs(argv[arg], deleting=True)
    except Fatal as e:
        return e.code
    imp.myprintf("done %s.\n" % imp.NAME)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
