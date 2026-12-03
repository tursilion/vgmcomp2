#!/usr/bin/env python3
"""despeckle - removes any single-tick notes from a channel and paints over any single-tick mutes."""

import sys
from vgmlib import out, muted
from vgmlib.single import skip_dash_args, load_single, save_single

RENAME = ".despeckle.old"


def main(argv):
    out("VGMComp2 Despeckle Tool - v20260723 (Python)\n\n")

    if len(argv) < 2:
        out("despeckle <channel input>\n")
        out("Mutes any single-tick sound in the passed-in channel.\n")
        out("Single tick mutes with the same data on either side are also filled in.\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    arg, rc = skip_dash_args(argv, 1)
    if rc is not None:
        return rc
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return 1

    r = load_single(argv, arg, RENAME)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    out("Imported %d rows\n" % row)

    # now walk through it, and if the previous and next volumes are muted, mute this one
    # (this works in place, so earlier changes affect later decisions)
    cleared = 0
    filled = 0
    for idx in range(row):
        prevMute = idx == 0 or muted(dat[idx - 1], vol[idx - 1])
        nextMute = idx == row - 1 or muted(dat[idx + 1], vol[idx + 1])
        thisMute = muted(dat[idx], vol[idx])

        # check for single tick note
        if prevMute and nextMute and not thisMute:
            cleared += 1
            dat[idx] = 1
            vol[idx] = 0

        # check for single tick mute (values on either side must be the same)
        if (not prevMute) and (not nextMute) and thisMute:
            if idx != 0 and idx != row - 1:
                if dat[idx - 1] == dat[idx + 1] and vol[idx - 1] == vol[idx + 1]:
                    filled += 1
                    dat[idx] = dat[idx - 1]
                    vol[idx] = vol[idx - 1]

    out("%d single-tick notes muted (lossy)\n" % cleared)
    out("%d single-tick muted filled (lossy)\n" % filled)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
