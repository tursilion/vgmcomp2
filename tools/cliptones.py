#!/usr/bin/env python3
"""cliptones - clips any out-of-range frequencies to the min or max for a particular chip."""

import sys
from vgmlib import out
from vgmlib.single import skip_dash_args, load_single, save_single

RENAME = ".cliptone.old"

# Ranges per chip. The SID ones are a bit trickier, since the clock is so
# different. Our target is the TI SID Blaster, which uses an exactly 1MHZ clock,
# not the same as the real C64 at .985248 (PAL) or 1.022727 (NTSC).
#   SN HZ = 111860.8/code, SID code = hz * (256^3 / CLOCK)
# 29 works out to about 0xFCCA (28 is 0x105D1). 0xfff is only 0x1CA, but it's
# this toolchain's max.
CHIPS = {'-SN': (1, 0x3ff), '-AY': (1, 0xfff), '-SID': (29, 0xfff)}


def main(argv):
    out("VGMComp2 Tone Clipping Tool - v20200924 (Python)\n\n")

    if len(argv) < 2:
        out("cliptones (-SN|-AY|-SID) <channel input>\n")
        out("Based on the specified output chip, clips any out-of-range\n")
        out("tones to the minimum or maximum permitted.\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    chip = [None, 0, 0]

    def opt(a):
        if a in CHIPS:
            if chip[0] is not None and chip[0] != a:
                out("Specify only one chip type\n")
                return 1
            chip[0] = a
            chip[1], chip[2] = CHIPS[a]
        return None

    arg, rc = skip_dash_args(argv, 1, opt)
    if rc is not None:
        return rc
    if chip[0] is None:
        out("Must specify -SN, -AY or -SID for target range.\n")
        return 1
    minNote, maxNote = chip[1], chip[2]
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return 1

    r = load_single(argv, arg, RENAME, maxticks=432000)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    out("Imported %d rows\n" % row)

    # now just clip on minNote and maxNote
    clipped = 0
    for idx in range(row):
        # 0,0 means an uninitialized channel, no need to clip it
        if dat[idx] == 0 and vol[idx] == 0:
            continue
        if dat[idx] < minNote:
            dat[idx] = minNote
            clipped += 1
        elif dat[idx] > maxNote:
            dat[idx] = maxNote
            clipped += 1
    out("%d notes clipped (lossy)\n" % clipped)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
