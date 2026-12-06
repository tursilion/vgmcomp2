#!/usr/bin/env python3
"""underlaytones - merge a channel into another, but only when that channel is silent."""

import sys
from vgmlib import out, open_inputs, read_channels, rename_all, write_channel, muted, atoi

RENAME = ".underlay.old"


def main(argv):
    out("VGMComp2 Underlay Tool - v20260723 (Python)\n\n")

    minrest = 1     # shortest rest in chan2 that may be filled
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-minrest' and arg + 1 < len(argv):
            arg += 1
            minrest = max(1, atoi(argv[arg]))
        else:
            out("Unrecognized option '%s'\n" % argv[arg])
            return -1
        arg += 1

    if len(argv) - arg < 2:
        out("underlaytones [-minrest <n>] <chan1> <chan2>\n")
        out("Merges chan1 into chan2, but chan2 always gets priority.\n")
        out("-minrest <n> - only fill rests in chan2 that are n or more rows long (default 1).\n")
        out("               Short rests are articulation: filling them drops fragments of the\n")
        out("               other part between notes, heard as blips (6 is a good start).\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    names = argv[arg:arg + 2]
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
    # length of the rest (run of muted rows) each chan2 row belongs to
    restlen = [0] * row
    idx = 0
    while idx < row:
        if muted(dat[1][idx], vol[1][idx]):
            end = idx
            while end < row and muted(dat[1][end], vol[1][end]):
                end += 1
            for j in range(idx, end):
                restlen[j] = end - idx
            idx = end
        else:
            idx += 1

    for idx in range(row):
        if not muted(dat[0][idx], vol[0][idx]):
            if muted(dat[1][idx], vol[1][idx]) and restlen[idx] >= minrest:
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
