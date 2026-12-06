#!/usr/bin/env python3
"""cleardupes - clear duplicate notes from two channels."""

import sys
from vgmlib import out, open_inputs, read_channels, rename_all, write_channel, muted, atoi

RENAME = ".dupes.old"


def usage():
    out("cleardupes [-tol <n>] [-minrun <n>] <chan1> <chan2>\n")
    out("Mutes channel 2 any time both channels have the same note.\n")
    out("If chan2 was louder, its volume is transfered to chan1.\n")
    out("-tol <n> - notes up to n counts apart are the same note (default 0 = exact).\n")
    out("           1-2 suits parts from different sources whose tuning differs slightly\n")
    out("           (FM vs PSG) - on the SN a near unison drifts slowly in and out of\n")
    out("           phase and cancels just like an exact one.\n")
    out("-minrun <n> - only clear where the notes match for n or more rows in a row\n")
    out("              (default 1). 3 or more leaves a vibrato note that briefly crosses a\n")
    out("              steady note alone - that is a deliberate sound, not a duplicate.\n")
    out("Original files are renamed to " + RENAME + "\n")


def main(argv):
    out("VGMComp2 Duplicates Tool - v20201005 (Python)\n\n")

    tol = 0         # counts apart that still count as the same note
    minrun = 1      # matching rows in a row needed before they are cleared
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-tol' and arg + 1 < len(argv):
            arg += 1
            tol = max(0, atoi(argv[arg]))
        elif argv[arg] == '-minrun' and arg + 1 < len(argv):
            arg += 1
            minrun = max(1, atoi(argv[arg]))
        else:
            out("Unrecognized option '%s'\n" % argv[arg])
            return -1
        arg += 1

    if len(argv) - arg < 2:
        usage()
        return 1

    names = argv[arg:arg + 2]
    lines = open_inputs(names)
    if lines is None:
        return 1
    dat, vol, row = read_channels(lines)
    if not rename_all(names, RENAME):
        return 1
    out("Imported %d rows\n" % row)

    def same(idx):
        if tol == 0:
            return dat[0][idx] == dat[1][idx]
        # with a tolerance both rows must be sounding notes - a muted row has no pitch
        return (not muted(dat[0][idx], vol[0][idx])) and (not muted(dat[1][idx], vol[1][idx])) and \
            abs(dat[0][idx] - dat[1][idx]) <= tol

    # handle the duplicate check
    chan2mutes = 0
    chan1vols = 0
    idx = 0
    while idx < row:
        if not same(idx):
            idx += 1
            continue
        end = idx
        while end < row and same(end):
            end += 1
        if end - idx >= minrun:
            for j in range(idx, end):
                # notes are the same, check volume only
                if vol[1][j] > vol[0][j]:
                    vol[0][j] = vol[1][j]
                    chan1vols += 1
                vol[1][j] = 0
                chan2mutes += 1
        idx = end

    out("%d volume updates to channel 1\n" % chan1vols)
    out("%d mutes on channel 2\n" % chan2mutes)

    for idx in range(2):
        if not write_channel(names[idx], dat[idx], vol[idx], row):
            return 1

    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
