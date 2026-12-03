#!/usr/bin/env python3
"""scalepitch - scales all notes in a channel by a user-specified amount. Octaves
are usually double or half. This can bring out of range notes into range for a
chip without losing musical integrity."""

import sys
from vgmlib import out, scan_float, f32, cint
from vgmlib.single import skip_dash_args, load_single, save_single

RENAME = ".pitch.old"


def main(argv):
    out("VGMComp2 Pitch Scaling Tool - v20210707 (Python)\n\n")

    if len(argv) < 2:
        out("scalepitch <scale> <channel input>\n")
        out("Scales the frequency of the input channel. Whole octaves are\n")
        out("usually double (2.0, which on most chips is lower), or half\n")
        out("(0.5, which on most chips is higher).\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    arg, rc = skip_dash_args(argv, 1)
    if rc is not None:
        return rc
    if arg >= len(argv):
        out("Not enough arguments for scale.\n")
        return 1

    # get scale factor (single precision, like the original)
    scale = scan_float(argv[arg])
    if scale is None:
        out("Failed to parse scale factor.\n")
        return 1
    if scale == 0:
        out("Scale of 0 is illegal\n")
        return 1
    arg += 1
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return 1

    r = load_single(argv, arg, RENAME)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    out("Imported %d rows, scaling by %f\n" % (row, scale))

    # we just apply the scale, however, we have a hard maximum count of 4095
    # through much of the toolchain, so we'll still clip on that if we have to.
    # Also warn on any counts that hit 0
    clipped = 0
    zeroed = 0
    for idx in range(row):
        # in case of noise channel, mask off noise flags
        mask = dat[idx] & 0xfffff000
        v = cint(f32((dat[idx] & 0xfff) * scale) + 0.5)
        if v == 0:
            zeroed += 1
            v = 1       # disallow 0
        elif v > 0xfff:
            clipped += 1
            v = 0xfff
        dat[idx] = v | mask
    out("%d notes clipped (lossy)\n" % clipped)
    out("%d notes zeroed (lossy)\n" % zeroed)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
