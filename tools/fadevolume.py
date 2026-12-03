#!/usr/bin/env python3
"""fadevolume - fades out a channel over a set number of rows."""

import sys
from vgmlib import out, atoi
from vgmlib.single import load_single, save_single

RENAME = ".fadevolume.old"


def main(argv):
    out("VGMComp2 Song Volume Fading Tool - v20260611 (Python)\n\n")

    if len(argv) < 2:
        out("fadevolume [-v] [-lines <n>] <channel>\n")
        out("Fades out the end of a song.\n")
        out("-v - verbose output\n")
        out("-lines <n> - sets the number of lines to fade out over (default 30)\n")
        out("song - pass in the name of one channel.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    verbose = False
    nLines = 30
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-v':
            verbose = True
        elif argv[arg] == '-lines':
            if arg + 1 >= len(argv):
                out("Not enough arguments for lines\n")
                return 1
            arg += 1
            nLines = atoi(argv[arg])
            if nLines < 1:
                out("Invalid line count.\n")
                return 1
        else:
            out("Unrecognized option '%s'\n" % argv[arg])
            return -1
        arg += 1

    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return -1

    r = load_single(argv, arg, RENAME)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    if nLines > row:
        out("* WARNING: Requested %d lines, but song only has %d. Trimming value.\n" % (nLines, row))
        nLines = row
    out("Imported %d rows, fading last %d lines\n" % (row, nLines))

    # fix all the volumes
    nStartRow = row - nLines
    if verbose:
        out("Start row %d, rows to fade %d\n" % (nStartRow, nLines))
    for i2 in range(max(nStartRow, 0), row):
        scale = 1.0 - (float(i2 - nStartRow) / nLines)
        vol[i2] = int(vol[i2] * scale)
        if verbose:
            out("%3d - 0x%08X,0x%02X (%f)\n" % (i2, dat[i2] & 0xFFFFFFFF, vol[i2] & 0xFFFFFFFF, scale))

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
