#!/usr/bin/env python3
"""scalevolume - scales all volume in a channel by a user-specified amount. Clips at top or bottom."""

import math
import sys
from vgmlib import out, scan_float, f32, cint
from vgmlib.single import skip_dash_args, load_single, save_single

RENAME = ".volume.old"


def main(argv):
    out("VGMComp2 Volume Scaling Tool - v20200924 (Python)\n\n")

    if len(argv) < 2:
        out("scalevolume (-maximize|<scale>) <channel input>\n")
        out("Scales the volume of the input channel. Volumes are\n")
        out("stored linearly from 0 (silent) to 255 (maximum)\n")
        out("Be careful with maximize, if all channels are not scaled\n")
        out("the same you may end up sounding worse!\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    opts = {'maximize': False}

    def opt(a):
        if a == '-maximize':
            opts['maximize'] = True
        return None

    arg, rc = skip_dash_args(argv, 1, opt)
    if rc is not None:
        return rc
    maximize = opts['maximize']
    scale = 0.0
    if not maximize:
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
    maxVolRead = max([0] + vol)

    # if we are maximizing, then use the maximum read volume to calculate scale
    if maximize:
        out("Maximum volume read %d/255\n" % maxVolRead)
        scale = f32(255.0 / maxVolRead) if maxVolRead else math.inf

    out("Imported %d rows, scaling volume by %f\n" % (row, scale))

    # we just apply the scale, however, clip on maximum of 255.
    # also warn on any counts that hit 0
    clipped = 0
    zeroed = 0
    for idx in range(row):
        wasZero = vol[idx] == 0     # zero is legal, after all!
        prod = vol[idx] * scale
        vol[idx] = cint(f32(prod) + 0.5) if prod == prod else cint(prod)
        if (not wasZero) and vol[idx] == 0:
            zeroed += 1
        elif vol[idx] > 255:
            clipped += 1
            vol[idx] = 255
    out("%d volumes clipped (lossy)\n" % clipped)
    out("%d volumes zeroed (lossy)\n" % zeroed)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
