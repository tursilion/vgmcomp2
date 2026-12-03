#!/usr/bin/env python3
"""reducevolumecnt - reduces the resolution of the volume on a channel from 256
levels to the number specified by the user."""

import sys
from vgmlib import out, atoi, open_inputs, read_channels, rename_all, cint
from vgmlib.single import skip_dash_args, save_single

RENAME = ".reducevol.old"


def main(argv):
    out("VGMComp2 Volume Resolution Reduction Tool - v20200919 (Python)\n\n")

    if len(argv) < 2:
        out("reducevolumecnt <channel input> <new cnt>\n")
        out("Reduces the number of distinct volume levels from 256 to 'new cnt'\n")
        out("Note that values greater than or equal to 16 are unlikely to affect the final file.\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    arg, rc = skip_dash_args(argv, 1)
    if rc is not None:
        return rc
    if arg >= len(argv):
        out("Out of filename arguments.\n")
        return 1
    name = argv[arg]
    lines = open_inputs([name])
    if lines is None:
        return 1
    arg += 1
    dat, vol, row = read_channels(lines)
    dat, vol = dat[0], vol[0]

    # check this before reporting on the load or renaming anything
    if arg >= len(argv):
        out("Missing count argument.\n")
        return 1
    newSize = atoi(argv[arg])
    if newSize < 2 or newSize > 255:
        # honestly, 255 is meaningless too, but whatever
        out("New size of %d is meaningless, must be 2-255\n" % newSize)
        return 1
    if newSize >= 16:
        out("Warning: New size greater than 16 will probably not impact final output.\n")

    if not rename_all([name], RENAME):
        return 1
    out("Imported %d rows\n" % row)

    # calculate a divider for the volume - we'll use floats. We might end up
    # with off-by-ones in some cases, but it'll work well enough most of the time.
    volDivider = 255.0 / newSize
    # to avoid the integer rounding just making everything really quiet,
    # also calculate a new multiplier
    volMultiplier = 255.0 / cint(255.0 / volDivider)

    clipped = 0
    seen = set()
    for idx in range(row):
        newVol = cint(cint(vol[idx] / volDivider) * volMultiplier + 0.5)
        if newVol > 255:
            clipped += 1
            newVol = 255
        if newVol < 0:
            clipped += 1
            newVol = 0
        vol[idx] = newVol
        seen.add(newVol)

    out("%d volume levels in output\n" % len(seen))
    out("%d volumes clipped\n" % clipped)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
