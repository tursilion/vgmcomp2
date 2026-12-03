#!/usr/bin/env python3
"""vgm_psg2psg - reads in a VGM file, and outputs raw 60hz streams for the TI PSG
sound chip. It will input PSG (SN76489) input streams, up to two chips.

All channels (even noise) are set to countdown values compatible with the SN
clock. All volume is set to 8 bit values. Noise is stored as its frequency count."""

import sys

from vgmlib import out
from vgmlib.vgm import (VgmImporter, Fatal, volumeTable, NOISE_MASK, NOISE_TRIGGER,
                        NOISE_PERIODIC, NOISE_MAPCHAN3)


class PsgImporter(VgmImporter):
    TITLE = "Import VGM PSG - v20240414"
    NAME = "vgm_psg2psg"
    EXTRA_OPTS = {'-notunenoise': 'noTuneNoise'}     # don't retune channel three for noises
    USAGE = [
        "vgm_psg2psg [-q] [-d] [-o <n>] [-add <n>] [-notunenoise] [-noscalefreq] [-ignoreweird] <filename>",
        " -q - quieter verbose data",
        " -d - enable parser debug output",
        " -o <n> - output only channel <n> (1-5)",
        " -add <n> - add 'n' to the output channel number (use for multiple chips, otherwise starts at zero)",
        " -notunenoise - Do not retune for noise (normally autodetected)",
        " -noscalefreq - do not apply frequency scaling if non-NTSC (normally automatic)",
        " -ignoreweird - ignore anything else unexpected and treat as default",
        " <filename> - VGM file to read.",
    ]

    def __init__(self):
        VgmImporter.__init__(self)
        self.lastCmd = [0, 0]

    def outputData(self):
        for _ in range(self.rows_out()):
            nWork = list(self.nCurrentTone)
            for base in range(0, self.MAXCHANNELS, 8):
                # don't process if it's never been set
                if nWork[base + 6] == -1:
                    continue
                # if the noise channel needs to use channel 3 for frequency...
                if nWork[base + 6] & NOISE_MAPCHAN3:
                    # remember the flag - we do final tuning at the end if needed
                    nWork[base + 6] = (nWork[base + 6] & ~NOISE_MASK) | (nWork[base + 4] & NOISE_MASK) | NOISE_MAPCHAN3
            self.emit_row(nWork)
            # now that it's output, clear any noise triggers
            for idx in range(self.MAXCHANNELS):
                if self.nCurrentTone[idx] != -1:
                    self.nCurrentTone[idx] &= ~NOISE_TRIGGER

    def handle(self, op, nOffset):
        if op not in (0x50, 0x30):
            return None
        # second chip check...
        chipoff = 8 if op == 0x30 else 0
        c = self.buffer[nOffset + 1]
        cur = self.nCurrentTone
        if self.debug:
            out("[%d]=%02x " % (chipoff, c))
        if c & 0x80:
            # it's a command byte - update the byte data
            nCmd = (c & 0x70) >> 4
            c &= 0x0f
            self.lastCmd[1 if chipoff else 0] = nCmd
            i = nCmd + chipoff
            if nCmd in (1, 3, 5, 7):
                cur[i] = volumeTable[c]
            elif nCmd == 6:
                # noise - masked to indicate a retrigger, put in the actual countdown clock
                cur[i] = NOISE_TRIGGER
                if (c & 0x4) == 0:
                    cur[i] |= NOISE_PERIODIC
                t = c & 0x3
                if t == 0:
                    cur[i] |= int(111860.9 / 6991 + .5)     # 6991Hz - 16
                elif t == 1:
                    cur[i] |= int(111860.9 / 3496 + .5)     # 3496Hz - 32
                elif t == 2:
                    cur[i] |= int(111860.9 / 1748 + .5)     # 1748Hz - 64
                else:
                    cur[i] |= NOISE_MAPCHAN3                 # map to channel 3
            else:
                # tone command, least significant nibble
                if cur[i] == -1:
                    cur[i] = 0
                cur[i] &= 0xff0
                cur[i] |= c
        else:
            # non-command byte, use the previous command (from the right chip) and update
            nCmd = self.lastCmd[1 if chipoff else 0]
            i = nCmd + chipoff
            if cur[i] == -1:
                cur[i] = 0
            if nCmd & 0x01:
                cur[i] = volumeTable[c & 0x0f]
            else:
                cur[i] &= 0x00f
                cur[i] |= (c & 0xff) << 4
        return nOffset + 2

    def run(self, name):
        self.load(name)
        nEOF, nVersion = self.common_header()

        nClock = self.u32(12)
        if nClock & 0x80000000:
            # high bit indicates NeoGeo Pocket version?
            out("Warning: ignoring T6W28 (NGP) specific PSG settings.\n")
        if nClock & 0x40000000:
            # bit indicates dual PSG chips - the format assumes that all PSGs are identical
            self.myprintf("Dual PSG output specified (we shall see!)\n")
        nClock &= 0x0FFFFFFF
        nNoiseRatio = 1.0
        if nClock == 0:
            out("\rThis VGM does not appear to contain a PSG. This tool extracts only PSG data.\n")
            raise Fatal(-1)
        if nClock < 3579545 - 50 or nClock > 3579545 + 50:
            self.freqClockScale = 3579545.0 / nClock
            out("\rUnusual PSG clock rate %dHz. Scale factor %f.\n" % (nClock, self.freqClockScale))
        self.read_rate(nVersion)
        nShiftRegister = 16     # default if not specified
        if nVersion >= 0x110:
            nShiftRegister = self.buffer[0x2a]
            if nShiftRegister not in (0, 16, 15):
                out("\rweird shift register %d - only 15 or 16 bit supported\n" % nShiftRegister)
                if self.ignoreWeird:
                    out("  .. ignoring as requested - treating as 16 bit\n")
                    nShiftRegister = 16
                else:
                    raise Fatal(-1)
        # TI/Coleco has a 15 bit shift register, so if it's 16 (default), scale it down
        if nShiftRegister == 16:
            nNoiseRatio *= 15.0 / 16.0
            self.myprintf("Selecting 16-bit shift register.\n")
        # check the extra flags. The only one we might care about is bit 0 - frequency 0 is 0x400
        if nVersion >= 0x151 and self.buffer[0x2b] != 0:
            out("Warning: ignoring SN76489 flags\n")

        nOffset = self.data_offset(nVersion)
        self.run_commands(nOffset, nEOF)

        self.myprintf("File %d parsed! Processed %d ticks (%f seconds)\n" % (1, self.nTicks, self.nTicks / 60.0))

        if nShiftRegister != 15 and not self.noTuneNoise:
            cnt = 0
            warned = False
            self.myprintf("Adapting user-defined shift rates...")
            # go through every frame -- if the noise channel is user defined, adapt the tone
            # by nRatio. We don't NEED to retune channel 3 now, so we don't, just the noise
            # channel. Reconciling this is the output tool's job.
            for chip in range(0, self.MAXCHANNELS, 8):
                n = self.stream[6 + chip]
                for idx in range(self.nTicks):
                    if n[idx] & NOISE_MAPCHAN3:
                        if self.stream[5 + chip][idx] != 0:
                            # we can hear it! Will still tune, warn the user
                            if not warned and self.stream[7 + chip][idx] != 0:
                                warned = True
                                out("\nSong employs user-tuned noise channel, but both noise and voice are audible.\n")
                                out("Noise and voice will be at different shift rates and one may sound off. Use\n")
                                out("a 15-bit noise channel if your tracker supports it!\n")
                        # tune it on the noise channel only - this scale is verified on hardware!
                        # We remove the map flag, but preserve the trigger and periodic flags
                        n[idx] = int(((n[idx] & NOISE_MASK) / nNoiseRatio) + 0.5) | (n[idx] & (NOISE_PERIODIC | NOISE_TRIGGER))
                        cnt += 1
            self.myprintf("%d notes tuned.\n" % cnt)

        # a programmable sound chip rate could play back at the correct frequencies,
        # otherwise we'll just live with the detune
        self.scale_tones([0, 2, 4, 8, 10, 12])


def main(argv):
    imp = PsgImporter()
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
        imp.write_outputs(argv[arg])
    except Fatal as e:
        return e.code
    imp.myprintf("done %s.\n" % imp.NAME)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
