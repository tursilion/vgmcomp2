#!/usr/bin/env python3
"""vgm_id - reads in a VGM file, and lists the recognized sound chips and other
basic data, with warnings for anything the converters can't reproduce.

TODO (from the original): gameboy can have notes too low AND noises with too
fast a shift rate, we should warn on both."""

import sys

from vgmlib import out
from vgmlib.vgm import VgmImporter, Fatal, SKIP_TABLE, WARN_GROUP


class VgmId(VgmImporter):
    def __init__(self):
        VgmImporter.__init__(self)
        for op in (0x52, 0x53, 0xa0, 0xb3, 0xb4, 0xbb) + tuple(range(0x80, 0x90)):
            self.skips.pop(op, None)
        self.flags = set()
        self.psg_lastidx = -1
        self.psg_tone = [[0, 0], [0, 0]]
        self.psg_writes = 0
        self.ay_env = [0, 0]
        self.ay_tone = [[0, 0, 0], [0, 0, 0]]
        self.ay_writes = 0

    def once(self, key):
        if key in self.flags:
            return False
        self.flags.add(key)
        return True

    def chip_report(self, name, short, off, nominal):
        nClock = self.u32(off)
        if nClock == 0:
            return
        out("\n* Detected %s with clock of %dHz\n" % (name, nClock & 0x0fffffff))
        if nClock & 0x40000000:
            out("  Dual %s output specified.\n" % short)
        nClock &= 0x0FFFFFFF
        if nClock != 0 and (nClock < nominal - 10 or nClock > nominal + 10):
            out("  Unusual %s clock rate %dHz. Scale factor %f.\n" % (short, nClock, float(nominal) / nClock))
        return nClock

    def run(self, name):
        self.load(name)
        b = self.buffer
        if len(b) < 4 or bytes(b[0:4]) != b'Vgm ':
            self.tryvgz()
            if len(self.buffer) < 4 or bytes(self.buffer[0:4]) != b'Vgm ':
                out("\rFailed to find VGM tag.\n")
                raise Fatal(-1)
        nEOF = (4 + self.u32(4)) & 0xffffffff
        if nEOF > len(self.buffer):
            out("Warning: EOF in header past end of file! Truncating.\n")
            nEOF = len(self.buffer)
        nVersion = self.u32(8)
        self.myprintf("\nReading version 0x%X\n" % nVersion)
        self.buffer += bytes(64)
        b = self.buffer
        nRate = 60
        samplesPerTick = 735
        if nVersion > 0x100:
            nRate = self.u32(0x24)
            if nRate == 0:
                out("Warning: rate set to zero - treating as 60hz\n")
                nRate = 60
            if nRate != 50 and nRate != 60:
                out("Weird refresh rate %d - only 50hz or 60hz supported\n" % nRate)
        if nRate != 60:
            samplesPerTick = int(float(samplesPerTick) * (60.0 / nRate))
        self.myprintf("Refresh rate %d Hz (%d samples per tick)\n" % (nRate, samplesPerTick))

        # detect PSG
        nClock = self.u32(12)
        if nClock != 0:
            out("\n* Detected PSG with clock of %dHz\n" % (nClock & 0x0fffffff))
            if nClock & 0x40000000:
                out("  Dual PSG output specified.\n")
            nClock &= 0x0FFFFFFF
            if nClock < 3579545 - 10 or nClock > 3579545 + 10:
                out("  Unusual PSG clock rate %dHz. Scale factor %f.\n" % (nClock, 3579545.0 / nClock if nClock else float('inf')))
            nShiftRegister = 16
            if nVersion >= 0x110:
                nShiftRegister = b[0x2a]
                if nShiftRegister not in (0, 16, 15):
                    out("  Weird shift register %d - only 15 or 16 bit supported\n" % nShiftRegister)
                    raise Fatal(-1)
            out("  Shift register size: %d\n" % nShiftRegister)
        # detect AY
        if nVersion >= 0x151:
            if self.chip_report("AY", "AY", 0x74, 1789772):
                subtypes = {0: "  Subtype AY8910...\n", 1: "  Subtype AY8912 (untested)...\n",
                            2: "  Subtype AY8913 (untested)...\n", 3: "  Subtype AY8930 (untested)...\n",
                            0x10: "  Subtype YM2149 (untested)...\n", 0x11: "  Subtype YM3439 (untested)...\n",
                            0x12: "  Subtype YMZ284 (untested)...\n", 0x13: "  Subtype YMZ294 (untested)...\n"}
                out(subtypes.get(b[0x78], "  Subtype unknown AY variant (untested)\n"))
        if nVersion >= 0x161:
            self.chip_report("DMG (Gameboy)", "DMG", 0x80, 4194304)
            self.chip_report("APU (NES)", "APU", 0x84, 1789772)
            self.chip_report("POKEY", "POKEY", 0xb0, 1789772)
        # detect YM2612 (Genesis/MegaDrive) - version 1.01 files could have the clock
        # on the YM2413 slot, but those older files are not supported
        if nVersion >= 0x110:
            self.chip_report("YM2612 (MD)", "YM2612", 0x2c, 7670454)
        out("\n")

        # look for anything in the data that might throw us off...
        nOffset = self.data_offset(nVersion)
        while nOffset < nEOF:
            op = b[nOffset]
            if op in (0x50, 0x30):
                self.check_psg(b[nOffset + 1], 1 if op == 0x30 else 0)
                nOffset += 2
            elif op == 0x61:
                nTmp = b[nOffset + 1] | (b[nOffset + 2] << 8)
                if nTmp % samplesPerTick and self.once('delay'):
                    out("Warning: Uses non-frame sized wait values, timing may be off.\n")
                nOffset += 3
            elif op in (0x62, 0x63):
                nOffset += 1
            elif op == 0x66:
                nOffset = nEOF + 1
            elif 0x70 <= op <= 0x7f:
                if self.once('fine'):
                    out("\rWarning: Using fine timing which can't be tracked.\n")
                nOffset += 1
            elif op in (0x52, 0x53, 0xa2, 0xa3, 0xb3, 0xb4, 0xbb):
                nOffset += 3    # YM2612, second YM2612, gameboy, NES, POKEY
            elif 0x80 <= op <= 0x8f:
                nOffset += 1    # YM2612 port data - skip quietly
            elif op == 0xa0:
                self.check_ay(b[nOffset + 1], b[nOffset + 2])
                nOffset += 3
            elif op in self.skips:
                msg, size = self.skips[op]
                if msg is not None:
                    self.warn_once(msg, WARN_GROUP.get(op, op))
                nOffset += size(b, nOffset) if callable(size) else size
            else:
                out("\rUnsupported command byte 0x%02X at offset 0x%04X\n" % (op, nOffset))
                out("Will not be able to process file.\n")
                raise Fatal(-1)
        out("\n** DONE **\n")

    def check_psg(self, val, chip):
        # check for low noises - AY can't do them
        if 'psgnoise' not in self.flags:
            tone = self.psg_tone
            if (val & 0x80) == 0:
                # not a command, update last reg
                if self.psg_lastidx == 2:
                    tone[chip][0] = (tone[chip][0] & 0xf) | ((val & 0x3f) << 4)
                    self.psg_writes += 1
            elif (val & 0x10) == 0:
                # tone (or noise) command
                self.psg_lastidx = (val & 0x60) >> 5
                if self.psg_lastidx == 2:
                    tone[chip][0] = (tone[chip][0] & 0x3f0) | (val & 0x0f)
                elif self.psg_lastidx == 3:
                    tone[chip][1] = val & 0x0f
                    self.psg_writes += 1
            if self.psg_writes >= 2:
                self.psg_writes = 0
                if (tone[chip][1] & 3) == 3 and tone[chip][0] > 0x1f:
                    out("Warning: user-defined noise rate too low for accurate AY replay (%03X)\n" % tone[chip][1])
                    self.flags.add('psgnoise')
        # check for lowest fixed shift noise
        if (val & 0xf3) == 0xe2 and self.once('lownoise'):
            out("Warning: low frequency fixed noise too low for accurate AY replay (%02X)\n" % val)
        # check for periodic noise
        if (val & 0xf4) == 0xe0 and self.once('periodic'):
            out("Warning: periodic noise not available for accurate AY replay (%02X)\n" % val)

    def check_ay(self, reg, val):
        chip = 1 if reg & 0x80 else 0
        reg &= 0x7f
        # check for fast envelopes
        if 'ayenv' not in self.flags:
            env = self.ay_env
            if reg == 11:
                env[chip] = (env[chip] & 0xf00) | val      # envelope 8-bit fine tune
            if reg == 12:
                env[chip] = (env[chip] & 0xff) | ((val & 0xf) << 8)   # envelope 4 bit coarse tune
            # only need to check when the envelope is triggered
            if reg == 13 and env[chip] < 1000:
                out("Warning: AY Envelope may be too fast for accurate PSG replay (%03X)\n" % env[chip])
                self.flags.add('ayenv')
        # check for low pitches - only check every other write to give the code
        # a chance to write both registers
        if 'aytone' not in self.flags:
            tone = self.ay_tone[chip]
            if reg in (0, 2, 4):
                tone[reg // 2] = (tone[reg // 2] & 0xf00) | val
            elif reg in (1, 3, 5):
                tone[reg // 2] = (tone[reg // 2] & 0x0ff) | ((val & 0xf) << 8)
            if reg < 6:
                self.ay_writes += 1
                if (self.ay_writes & 1) == 0 and (tone[0] > 0x3ff or tone[1] > 0x3ff or tone[2] > 0x3ff):
                    out("Warning: AY frequency may be too low for accurate PSG replay ")
                    out("(%03X %03X %03X)\n" % tuple(tone))
                    self.flags.add('aytone')


def main(argv):
    out("VGM_ID - v20201001 (Python)\n\n")
    if len(argv) < 2:
        out("vgm_id <filename>\n")
        out(" <filename> - VGM file to read.\n")
        return -1
    v = VgmId()
    v.verbose = True
    arg = 1
    while arg < len(argv) - 1 and argv[arg][:1] == '-':
        if argv[arg] == '-q':
            v.verbose = False
        else:
            out("\rUnknown command '%s'\n" % argv[arg])
            return -1
        arg += 1
    try:
        v.run(argv[arg])
    except Fatal as e:
        return e.code
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
