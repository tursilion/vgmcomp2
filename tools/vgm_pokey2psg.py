#!/usr/bin/env python3
"""vgm_pokey2psg - reads in a VGM file, and outputs raw 60hz streams for the TI
PSG sound chip. It will input Atari Pokey input streams, up to two chips.

Each Pokey channel is split into a tone and a noise output channel, since the
Pokey can switch a channel between them at any time."""

import sys

from vgmlib import out
from vgmlib.vgm import VgmImporter, Fatal, NOISE_MASK, NOISE_TRIGGER, NOISE_PERIODIC, SN_SKIP

# The Pokey can feed audio with the source clock, or the source clock divided
# by 28 (64Khz) or 114 (16khz).
CLKDIV_64K = 28
CLKDIV_15K = 114

# Pokey is apparently linear
volumeTable = [240, 224, 208, 192, 176, 160, 144, 128, 112, 96, 80, 64, 48, 32, 16, 0]


class PokeyImporter(VgmImporter):
    TITLE = "Import VGM Pokey - v20201001"
    NAME = "vgm_pokey2psg"
    MAXCHANNELS = 32        # each chip uses up 16 channels (because tone and noise are split)
    SKIP_OVERRIDES = {0x50: SN_SKIP, 0x30: SN_SKIP, 0xb3: ("Unsupported chip PWM skipped", 3)}
    EXTRA_OPTS = {'-disableperiodic': 'disablePeriodic', '-ignorehighpass': 'ignoreHighpass'}
    USAGE = [
        "vgm_pokey2psg [-q] [-d] [-o <n>] [-disableperiodic] [-ignorehighpass] [-ignoreweird] <filename>",
        " -ignorehighpass - ignores the high pass filter bits",
        " -q - quieter verbose data",
        " -d - enable parser debug output",
        " -disableperiodic - disables periodic noise, only white noise output",
        " -ignorehighpass - ignore the highpass bit and output all frequencies",
        " -ignoreweird - ignore anything else unexpected and treat as default",
        " <filename> - VGM file to read.",
    ]

    def __init__(self):
        VgmImporter.__init__(self)
        self.skips.pop(0xbb, None)
        self.nReg = [0] * self.MAXCHANNELS      # pokey registers, 2 chips
        self.nClk = [0, 0, 0, 0]
        self.regwarn = False

    def check_output(self):
        if self.output > 16 or self.output < 1:
            out("output channel must be 1-8. (9-16 for second chip).\nTones and noises are split: odd channels are tone, even channels are noise.\n")
            return False
        out("Output ONLY channel %d: %s%d" % (self.output, "Tone" if self.output & 1 else "Noise", self.output // 2))
        return True

    def runEmulation(self):
        """get the registers into nCurrentTone"""
        nReg = self.nReg
        cur = self.nCurrentTone
        for chip in range(0, self.MAXCHANNELS, 16):
            nClk = [0, 0, 0, 0]     # (a channel in DAC mode has no frequency)
            ctl = nReg[8 + chip]
            # AUDCTL:
            # 1xxxxxxx -- 17-bit noise becomes only 8-bit noise (PSG ignore)
            # x1xxxxxx -- channel one clock is 1.79MHz (override main clock)
            # xx1xxxxx -- channel three clock is 1.79MHz (override main clock)
            # xxx1xxxx -- joins 2 to 1 for 16-bit resolution (little endian)
            # xxxx1xxx -- joins channel 4 to 3 for 16-bit resolution (little endian)
            # xxxxx1xx -- channel 1 high pass filter (only freqs higher than 3 play (more or less))
            # xxxxxx1x -- channel 2 high pass filter (only freqs higher than 4 play (more or less))
            # xxxxxxx1 -- main clock changes from 64Khz (default clock) to 15Khz
            div = [CLKDIV_15K] * 4 if ctl & 0x01 else [CLKDIV_64K] * 4
            if ctl & 0x40:
                div[0] = 1          # clock 1 is full rate
                if ctl & 0x10:
                    div[1] = 1      # clock 2 slaves to clock 1
            if ctl & 0x20:
                div[2] = 1          # clock 3 is full rate
                if ctl & 0x08:
                    div[3] = 1      # clock 4 slaves to clock 3

            nVol = [0, 0, 0, 0]
            # Channel 1
            if nReg[1 + chip] & 0x10:
                nVol[0] = 0         # DAC mode - we mute that
            else:
                nClk[0] = nReg[0 + chip]
                # 16-bit mode - TODO: so does it mute automatically?
                nVol[0] = 0 if ctl & 0x10 else nReg[1 + chip] & 0x0f
                nClk[0] *= div[0]
            # Channel 2
            if nReg[3 + chip] & 0x10:
                nVol[1] = 0
            else:
                if ctl & 0x10:
                    nClk[1] = nReg[0 + chip] | (nReg[2 + chip] << 8)    # 16-bit mode - LSB from chan 1
                else:
                    nClk[1] = nReg[2 + chip]
                nVol[1] = nReg[3 + chip] & 0x0f
                nClk[1] *= div[1]
            # Channel 3
            if nReg[5 + chip] & 0x10:
                nVol[2] = 0
            else:
                nClk[2] = nReg[4 + chip]
                nVol[2] = 0 if ctl & 0x08 else nReg[5 + chip] & 0x0f
                nClk[2] *= div[2]
            # Channel 4
            if nReg[7 + chip] & 0x10:
                nVol[3] = 0
            else:
                if ctl & 0x08:
                    nClk[3] = nReg[4 + chip] | (nReg[6 + chip] << 8)    # 16-bit mode - LSB from chan 3
                else:
                    nClk[3] = nReg[6 + chip]
                nVol[3] = nReg[7 + chip] & 0x0f
                nClk[3] *= div[3]

            # apply the high pass filters, if they are enabled
            if not self.ignoreHighpass:
                if ctl & 0x04 and nClk[0] < nClk[2]:
                    nVol[0] = 0     # channel 1 must be higher than 3
                if ctl & 0x02 and nClk[1] < nClk[3]:
                    nVol[1] = 0     # channel 2 must be higher than 4

            # apply each channel to tone or noise as needed
            for idx in range(4):
                offset = idx * 4
                regCtrl = nReg[idx * 2 + 1 + chip]
                if (regCtrl & 0xa0) == 0xa0:
                    # this is a pure tone, no need to preserve the trigger
                    cur[offset + chip] = nClk[idx]
                    cur[offset + chip + 1] = volumeTable[15 - (nVol[idx] & 0xf)]
                    cur[offset + chip + 2] = -1
                    cur[offset + chip + 3] = -1
                else:
                    # this is a noise, maybe periodic
                    cur[offset + chip] = -1
                    cur[offset + chip + 1] = -1
                    if cur[offset + chip + 2] == -1:
                        cur[offset + chip + 2] = 0
                    cur[offset + chip + 2] &= ~NOISE_MASK
                    cur[offset + chip + 2] |= nClk[idx] & 0xfff
                    cur[offset + chip + 3] = volumeTable[15 - (nVol[idx] & 0x0f)]
                    if self.disablePeriodic or (regCtrl & 0xe0) == 0 or (regCtrl & 0xe0) == 0x80:
                        pass    # white noise
                    else:
                        # periodic noise
                        cur[offset + chip + 2] &= ~NOISE_MASK
                        cur[offset + chip + 2] |= NOISE_PERIODIC
                        cur[offset + chip + 2] |= (nClk[idx] // 16) & 0xfff

    def emit_row(self, nWork):
        for idx in range(self.MAXCHANNELS):
            if nWork[idx] == -1:
                k = idx % 16
                if k in (0, 2, 4, 6):
                    nWork[idx] = 1          # tones
                elif k in (8, 10, 12, 14):
                    nWork[idx] = 16         # noise
                    nWork[idx + 1] = 0
                else:
                    nWork[idx] = 0          # volumes
            if (idx & 1) == 0 and nWork[idx] == 0:
                nWork[idx] = 1
            self.stream[idx].append(nWork[idx])
        self.nTicks += 1
        if self.nTicks > 432000:
            out("\rtoo many ticks (%d), can not process. Need a shorter song.\n" % 432000)
            raise Fatal(-1)

    def outputData(self):
        for _ in range(self.rows_out()):
            if self.debug:
                out("tick\n")
            # update the emulation - need to run it early because of where we set the noise trigger
            self.runEmulation()
            self.emit_row(list(self.nCurrentTone))
            # now that it's output, clear any noise triggers
            for idx in range(self.MAXCHANNELS):
                if self.nCurrentTone[idx] != -1:
                    self.nCurrentTone[idx] &= ~NOISE_TRIGGER

    def handle(self, op, nOffset):
        if op != 0xbb:
            return None
        # Pokey: 0xBB AA DD - AA is the register, +0x80 for chip 2, DD is the byte to write
        b = self.buffer
        chipoff = 16 if b[nOffset + 1] > 0x7f else 0
        ad = b[nOffset + 1] & 0x7f
        da = b[nOffset + 2]
        if ad in (0, 2, 4, 6, 8):
            # audio frequency 1-4, Pokey control
            self.nReg[ad + chipoff] = da
        elif ad in (1, 3, 5, 7):
            # audio control - nnnDvvvv - trigger if the noise changes
            if (da & 0xe0) != (self.nReg[ad + chipoff] & 0xe0):
                self.nCurrentTone[chipoff + (ad - 1) * 2 + 2] = NOISE_TRIGGER
            self.nReg[ad + chipoff] = da
        else:
            if not self.debug:
                if not self.regwarn:
                    self.regwarn = True
                    self.myprintf("Warning: ignoring writes to unsupported registers.\n")
            else:
                out("Warning: ignoring write to unsupported register: 0x%2X = 0x%02X\n" % (ad, da))
        return nOffset + 3

    def is_noise_channel(self, ch):
        return (ch & 3) == 2

    def run(self, name):
        self.load(name)
        nEOF, nVersion = self.common_header()
        if nVersion < 0x161:
            out("Failure - Pokey not supported earlier than version 1.61\n")
            raise Fatal(1)
        nClock = self.u32(0xB0)
        if nClock & 0x40000000:
            self.myprintf("Dual Pokey output specified (we shall see!)\n")
        nClock &= 0x0FFFFFFF
        if nClock == 0:
            out("\rThis VGM does not appear to contain a Pokey. This tool extracts only Pokey data.\n")
            raise Fatal(-1)
        if nClock < 1789772 - 50 or nClock > 1789772 + 50:
            self.freqClockScale = 1789772.0 / nClock
            out("\rUnusual Pokey clock rate %dHz. Scale factor %f.\n" % (nClock, self.freqClockScale))
        # now adapt for the ratio between Pokey and PSG. The PSG counts at 111860.8Hz
        # after a divide by 32, while the Pokey is capable of counting at full clock
        # rate (on two channels anyway.) Multiply by 2 cause it's 2 clocks per cycle. ;)
        self.freqClockScale *= (111860.8 * 2) / 1789772
        self.myprintf("\rPSG clock scale factor %f\n" % self.freqClockScale)
        self.read_rate(nVersion)
        # The shift register for noise is quite complex on this chip, so... we
        # are just going to futz it quite a lot, I fear.
        nOffset = self.data_offset(nVersion)

        self.runEmulation()
        self.run_commands(nOffset, nEOF)
        self.myprintf("File %d parsed! Processed %d ticks (%f seconds)\n" % (1, self.nTicks, self.nTicks / 60.0))

        if self.scaleFreqClock:
            clip = 0
            if self.freqClockScale != 1.0:
                self.myprintf("Adapting tones for PSG clock rate... ")
                # every 4 channels is one physical channel: tone, vol, noise, vol
                for chip in range(0, self.MAXCHANNELS, 4):
                    s = self.stream[chip]
                    n = self.stream[chip + 2]
                    for idx in range(self.nTicks):
                        if s[idx] > 1:
                            v = int(s[idx] * self.freqClockScale + 0.5)
                            if v == 0:
                                v = 1
                                clip += 1
                            if v > 0xfff:
                                v = 0xfff
                                clip += 1
                            s[idx] = v
                        if n[idx] > 1:
                            flags = n[idx] & (NOISE_TRIGGER | NOISE_PERIODIC)
                            v = int((n[idx] & NOISE_MASK) * self.freqClockScale + 0.5)
                            if v == 0:
                                v = 1
                                clip += 1
                            if v > 0xfff:
                                v = 0xfff
                                clip += 1
                            n[idx] = v | flags
                if clip > 0:
                    self.myprintf("%d tones clipped" % clip)
                self.myprintf("\n")
        else:
            self.myprintf("Skipping frequency scale...")


def main(argv):
    imp = PokeyImporter()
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
