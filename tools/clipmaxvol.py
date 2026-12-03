#!/usr/bin/env python3
"""clipmaxvol - clamps any volume louder than specified to a specific level."""

import sys
from vgmlib import out, atoi
from vgmlib.single import skip_dash_args, load_single, save_single

RENAME = ".clipmaxvol.old"


def main(argv):
    out("VGMComp2 Volume Clamping Tool - v20201008 (Python)\n\n")

    if len(argv) < 2:
        out("clipmaxvol <max> <channel input>\n")
        out("Clamps any volume louder than max (1-254). 0 is mute, 255 is maximum.\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    arg, rc = skip_dash_args(argv, 1)
    if rc is not None:
        return rc
    if arg >= len(argv):
        out("Not enough arguments for maximum volume.\n")
        return 1
    maxVol = atoi(argv[arg])
    if maxVol < 1 or maxVol > 255:
        out("MaxVol of %s doesn't make sense.\n" % argv[arg])
        return 1
    arg += 1
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return 1

    r = load_single(argv, arg, RENAME)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    out("Imported %d rows\n" % row)

    # now walk through, and clamp any loud volumes
    clipped = 0
    for idx in range(row):
        if vol[idx] > maxVol:
            vol[idx] = maxVol
            clipped += 1
    out("%d volumes clipped (lossy)\n" % clipped)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
