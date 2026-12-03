#!/usr/bin/env python3
"""vgm_ay2psg - reads in a VGM file, and outputs raw 60hz streams for the TI PSG
sound chip. It will input AY8910 and related input streams, up to two chips.

All channels are set to countdown values compatible with the SN clock, which is
assumed to be the same values as the PSG clock. AY noise is 16 bit but has only
31 steps, so it is left at the original shift rates.

Notes from testing an MSX: tone channels have the same pitch, but a range of
0-FFF. Noise channels (using programmed noise) are the same pitch, but only
have a range 0-1F. Envelope retrigger happens only when writing to the envelope
shape/cycle (13). Initial volume seems to be ignored - the envelope is always
full range. The envelope clock is the AY clock (1789750) / 16, so at 60hz the
envelope counts down at roughly 1864 per frame. Envelopes can go much faster
than we can record at 60hz. Volumes are 0-15 just like the PSG, but inverted.
"""

import sys

from vgmlib import out
from vgmlib.vgm import VgmImporter, Fatal, volumeTable

ENVELOPE_STEP = 1864


class AyImporter(VgmImporter):
    TITLE = "Import AY PSG - v20201001"
    NAME = "vgm_ay2psg"
    SKIP_OVERRIDES = {0x50: (None, 2), 0x30: (None, 2)}
    USAGE = [
        "vgm_ay2psg [-q] [-d] [-o <n>] [-add <n>] [-noscalefreq] [-ignoreweird] <filename>",
        " -q - quieter verbose data",
        " -d - enable parser debug output",
        " -o <n> - output only channel <n> (1-5)",
        " -add <n> - add 'n' to the output channel number (use for multiple chips, otherwise starts at zero)",
        " -noscalefreq - do not apply frequency scaling if non-NTSC (normally automatic)",
        " -ignoreweird - ignore anything else unexpected and treat as default",
        " <filename> - VGM file to read.",
    ]

    def __init__(self):
        VgmImporter.__init__(self)
        # ay specific stuff - hardcoded to two chips
        self.ayRegs = [[0xff, 0x0f, 0xff, 0x0f, 0xff, 0x0f, 0x1f, 0xff,
                        0x00, 0x00, 0x00, 0xff, 0x0f, 0x00, 0xff, 0xff] for _ in range(2)]
        self.envCountdown = [0, 0]  # how many cycles until we step? Includes error rollover
        self.envVolume = [0, 0]     # what volume are we currently at?
        self.envDir = [-1, -1]      # are we counting up or down? When we are at the end, we evaluate the flags
        self.mixwarn = False

    def outputData(self):
        for _ in range(self.rows_out()):
            if self.debug:
                out("tick\n")
            nWork = list(self.nCurrentTone)
            # update the envelopes
            for chipoff in range(0, self.MAXCHANNELS, 8):
                ci = chipoff // 8
                regs = self.ayRegs[ci]
                # first count down the counter
                self.envCountdown[ci] -= ENVELOPE_STEP
                if self.envCountdown[ci] < 0:
                    while self.envCountdown[ci] < 0:
                        # we only work with the final result of this - if it stepped multiple times too bad!
                        self.envCountdown[ci] += ENVELOPE_STEP
                        cont = regs[13] & 0x08  # whether we continue or not at rollover, else we mute
                        att = regs[13] & 0x04   # whether we attack (count up) or not (count down)
                        alt = regs[13] & 0x02   # whether we flip the attack bit each rollover
                        hold = regs[13] & 0x01  # whether we hold instead of muting at rollover
                        # check for rollover - this allows for the extra stuck frame each cycle
                        if (self.envDir[ci] > 0 and self.envVolume[ci] >= 15) or \
                                (self.envDir[ci] < 0 and self.envVolume[ci] <= 0):
                            if not cont:
                                # whatever else was set, we mute and stay there
                                self.envDir[ci] = -1
                                self.envVolume[ci] = 0
                            else:
                                if alt:
                                    att = not att
                                if att:
                                    self.envDir[ci] = 1
                                    self.envVolume[ci] = 0
                                    regs[13] |= 0x04
                                else:
                                    self.envDir[ci] = -1
                                    self.envVolume[ci] = 15
                                    regs[13] &= ~0x04
                                if hold:
                                    self.envDir[ci] = 0     # no change - hold (possibly new) volume
                        else:
                            # merrily chugging along
                            self.envVolume[ci] += self.envDir[ci]
                    # after catching up, re-add the countdown value from the regs
                    self.envCountdown[ci] += regs[11] + regs[12] * 256

                # apply AY mixer to work out each volume - mute if not enabled
                env = volumeTable[(15 - self.envVolume[ci]) & 0xf]
                if regs[7] & 0x04:
                    nWork[chipoff + 5] = 0      # mute tone C
                elif regs[10] & 0x10:
                    nWork[chipoff + 5] = env    # use the envelope instead
                if regs[7] & 0x02:
                    nWork[chipoff + 3] = 0      # mute tone B
                elif regs[9] & 0x10:
                    nWork[chipoff + 3] = env
                if regs[7] & 0x01:
                    nWork[chipoff + 1] = 0      # mute tone A
                elif regs[8] & 0x10:
                    nWork[chipoff + 1] = env

                # noise control - we'll take the loudest available
                vol = 0
                if not (regs[7] & 0x20) and nWork[chipoff + 5] > vol:
                    vol = nWork[chipoff + 5]
                if not (regs[7] & 0x10) and nWork[chipoff + 3] > vol:
                    vol = nWork[chipoff + 3]
                if not (regs[7] & 0x08) and nWork[chipoff + 1] > vol:
                    vol = nWork[chipoff + 1]
                nWork[chipoff + 7] = vol
            self.emit_row(nWork)

    def handle(self, op, nOffset):
        if op != 0xa0:
            return None
        # 0xa0 aa dd - write value dd to register aa
        b = self.buffer
        r = b[nOffset + 1]
        c = b[nOffset + 2]
        chipoff = 8 if r & 0x80 else 0      # bit 0x80 means go to second chip
        ci = chipoff // 8
        r &= 0x0f
        regs = self.ayRegs[ci]
        cur = self.nCurrentTone
        regs[r] = c
        if self.debug:
            out("[%d:%02X]=%02x " % (ci, r, c))
        if r in (0, 2, 4):
            # fine tune (lower 8 bits) -> 0,2,4
            if cur[chipoff + r] == -1:
                cur[chipoff + r] = 0
            cur[chipoff + r] &= 0xf00
            cur[chipoff + r] |= c
        elif r in (1, 3, 5):
            # coarse tune (upper 4 bits) -> 0,2,4
            idx = r - 1
            if cur[chipoff + idx] == -1:
                cur[chipoff + idx] = 0
            cur[chipoff + idx] &= 0x0ff
            cur[chipoff + idx] |= (c & 0xf) << 8
        elif r == 6:
            # noise frequency (5 bits) - no retrigger on this chip?
            cur[chipoff + 6] = c & 0x1f
        elif r == 7:
            # mixer control - 3 bits for noise control, and 3 for tones. If more
            # than one noise bit is set, we're just going to throw a warning for now.
            if (c & 0x38) not in (0x38, 0x28, 0x18, 0x30):
                if not self.mixwarn:
                    out("Warning: AY noise mapped to multiple channels.\n")
                    self.mixwarn = True
        elif r in (8, 9, 10):
            # volumes -> 1,3,5 (envelope flag is handled during outputData from the regs)
            cur[(r - 8) * 2 + 1 + chipoff] = volumeTable[15 - (c & 0xf)]
        elif r == 13:
            # envelope shape/cycle - this one causes a retrigger of the envelope
            self.envCountdown[ci] = regs[11] + (regs[12] << 8)
            self.envVolume[ci] = 0 if regs[13] & 0x04 else 15     # attack bit determines start
            self.envDir[ci] = 1 if regs[13] & 0x04 else -1          # and direction
            out("Envelope set(%d): %X, Cnt: %d, Vol: %d, Dir: %d\n" % (ci, c, self.envCountdown[ci],
                                                                        self.envVolume[ci], self.envDir[ci]))
        # 11, 12 (envelope period) and 14, 15 (I/O ports) need nothing here
        return nOffset + 3

    def run(self, name):
        self.load(name)
        nEOF, nVersion = self.common_header()
        b = self.buffer
        if nVersion < 0x151:
            out("\rAY8910 not available in VGM earlier than version 1.51\n")
            raise Fatal(-1)
        nClock = self.u32(0x74)
        if nClock == 0:
            out("\rThis VGM does not appear to contain an AY variant. This tool extracts only AY data.\n")
            raise Fatal(-1)
        if nClock & 0x40000000:
            # bit indicates dual chips - assumes that all chips are identical
            self.myprintf("Dual AY output specified (we shall see!)\n")
        subtypes = {0: "Subtype is AY8910...\n", 1: "Subtype is AY8912 (untested)...\n",
                    2: "Subtype is AY8913 (untested)...\n", 3: "Subtype is AY8930 (untested)...\n",
                    0x10: "Subtype is YM2149 (untested)...\n", 0x11: "Subtype is YM3439 (untested)...\n",
                    0x12: "Subtype is YMZ284 (untested)...\n", 0x13: "Subtype is YMZ294 (untested)...\n"}
        self.myprintf(subtypes.get(b[0x78], "Subtype is unknown AY variant (untested)\n"))
        if b[0x79] != 0 or b[0x7a] != 0 or b[0x7b] != 0:
            out("Non-zero AY flags ignored\n")
        nClock &= 0x0FFFFFFF
        # SMS Power says usually 1789750, but 1789772 was seen in the wild on Time Pilot,
        # and seems to be right for MSX too. 50 slop fits anyway.
        if nClock < 1789772 - 50 or nClock > 1789772 + 50:
            self.freqClockScale = 1789772.0 / nClock
            out("\rUnusual AY clock rate %dHz. Scale factor %f.\n" % (nClock, self.freqClockScale))
        self.read_rate(nVersion)

        nOffset = 0x40
        if nVersion >= 0x150:
            out("reading offset from file, got 0x%02X\n" % self.u32(0x34))
            nOffset = (self.u32(0x34) + 0x34) & 0xffffffff
            if nOffset == 0x34:
                nOffset = 0x40
        out("file data offset: 0x%02X\n" % nOffset)

        self.run_commands(nOffset, nEOF)
        self.myprintf("File %d parsed! Processed %d ticks (%f seconds)\n" % (1, self.nTicks, self.nTicks / 60.0))
        # TODO: technically this should affect noise and envelope timing too
        self.scale_tones([0, 2, 4, 8, 10, 12])


def main(argv):
    imp = AyImporter()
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
