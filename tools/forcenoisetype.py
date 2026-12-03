#!/usr/bin/env python3
"""forcenoisetype - changes all noises in a channel to either white noise or periodic noise."""

import sys
from vgmlib import out, NOISE_PERIODIC
from vgmlib.single import skip_dash_args, load_single, save_single
from fixsnnoise import checknoise

RENAME = ".forcenoisetype.old"


def main(argv):
    out("VGMComp2 SN Noise Type Force Tool - v20201008 (Python)\n\n")

    if len(argv) < 2:
        out("forcenoisetype <-white|-periodic> <noise channel input>\n")
        out("Forces all noise in a channel to either white noise or periodic noise.\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    mode = {'white': False, 'periodic': False}

    def opt(a):
        if a == '-white':
            mode['white'] = True
            if mode['periodic']:
                out("Can't specify both white and periodic noise!\n")
                return 1
        elif a == '-periodic':
            mode['periodic'] = True
            if mode['white']:
                out("Can't specify both white and periodic noise!!\n")
                return 1
        return None

    arg, rc = skip_dash_args(argv, 1, opt)
    if rc is not None:
        return rc
    isWhite = mode['white']
    isPeriodic = mode['periodic']
    if not isWhite and not isPeriodic:
        out("Must specify either -white or -periodic for noise type!\n")
        return 1
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return 1

    r = load_single(argv, arg, RENAME, check=checknoise)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    out("Imported %d rows\n" % row)

    # now walk through it, and set the noise flag as appropriate
    changed = 0
    for idx in range(row):
        old = dat[idx]
        if isWhite:
            dat[idx] &= ~NOISE_PERIODIC
        elif isPeriodic:
            dat[idx] |= NOISE_PERIODIC
        if dat[idx] != old:
            changed += 1
    out("%d noises updated (lossy)\n" % changed)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
