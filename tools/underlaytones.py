#!/usr/bin/env python3
"""underlaytones - merge a channel into another, but only when that channel is silent."""

import sys
from vgmlib import out, open_inputs, read_channels, rename_all, write_channel, muted

RENAME = ".underlay.old"


def main(argv):
    out("VGMComp2 Underlay Tool - v20260723 (Python)\n\n")

    if len(argv) < 3:
        out("underlaytones <chan1> <chan2>\n")
        out("Merges chan1 into chan2, but chan2 always gets priority.\n")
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

    # merge the first channel into the second one. Second channel /always/ gets priority.
    movedNotes = 0
    lostNotes = 0
    for idx in range(row):
        if not muted(dat[0][idx], vol[0][idx]):
            if muted(dat[1][idx], vol[1][idx]):
                movedNotes += 1
                vol[1][idx] = vol[0][idx]
                dat[1][idx] = dat[0][idx]
            else:
                # can't move it, it's lost
                lostNotes += 1

    out("%d tones moved   (non-lossy)\n" % movedNotes)
    out("%d tones lost    (lossy)\n" % lostNotes)

    if not write_channel(names[1], dat[1], vol[1], row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
