#!/usr/bin/env python3
"""cleardupes - clear duplicate notes from two channels."""

import sys
from vgmlib import out, open_inputs, read_channels, rename_all, write_channel

RENAME = ".dupes.old"


def main(argv):
    out("VGMComp2 Duplicates Tool - v20201005 (Python)\n\n")

    if len(argv) < 3:
        out("cleardupes <chan1> <chan2>\n")
        out("Mutes channel 2 any time both channels have the same note.\n")
        out("If chan2 was louder, its volume is transfered to chan1.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    names = argv[1:3]
    lines = open_inputs(names)
    if lines is None:
        return 1
    dat, vol, row = read_channels(lines)
    if not rename_all(names, RENAME):
        return 1
    out("Imported %d rows\n" % row)

    # handle the duplicate check
    chan2mutes = 0
    chan1vols = 0
    for idx in range(row):
        if dat[0][idx] == dat[1][idx]:
            # notes are the same, check volume only
            if vol[1][idx] > vol[0][idx]:
                vol[0][idx] = vol[1][idx]
                chan1vols += 1
            vol[1][idx] = 0
            chan2mutes += 1

    out("%d volume updates to channel 1\n" % chan1vols)
    out("%d mutes on channel 2\n" % chan2mutes)

    for idx in range(2):
        if not write_channel(names[idx], dat[idx], vol[idx], row):
            return 1

    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
