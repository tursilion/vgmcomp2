#!/usr/bin/env python3
"""padsilence - loads an entire song, and adds silence to the beginning and end."""

import sys
from vgmlib import out, atoi, isdigit0, MAXTICKS, parse_song_name, load_song, rename_song, write_song, song_rows

RENAME = ".padsilence.old"


def main(argv):
    out("VGMComp2 Silence Adding Tool - v20201008 (Python)\n\n")

    if len(argv) < 2:
        out("padsilence [-q] <start rows> <end rows> <song>\n")
        out("Adds silence to the beginning and end of a song.\n")
        out("-q - quiet verbose output\n")
        out("song - pass in the entire name of ONE channel, the entire song will be found and checked.\n")
        out("Enter the number of rows for start and end, use 0 for no padding. 60 rows is 1 second.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    verbose = True
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-q':
            verbose = False
        else:
            out("Unrecognized option '%s'\n" % argv[arg])
            return -1
        arg += 1

    if arg >= len(argv):
        out("Not enough arguments for start rows.\n")
        return -1
    if not isdigit0(argv[arg]):
        out("Start rows is not numeric.\n")
        return -1
    startRows = atoi(argv[arg])
    arg += 1
    if arg >= len(argv):
        out("Not enough arguments for end rows.\n")
        return -1
    if not isdigit0(argv[arg]):
        out("End rows is not numeric.\n")
        return -1
    endRows = atoi(argv[arg])
    arg += 1
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return -1

    r = parse_song_name(argv[arg])
    if r is None:
        return -1
    prefix, hz = r
    chans = load_song(prefix, hz, (lambda i, f: out("Opened channel %d: %s\n" % (i, f))) if verbose else None)
    if chans is None:
        return -1
    if len(chans) < 1:
        out("No channels found!\n")
        return -1
    row = song_rows(chans)
    out("Imported %d rows...\n" % row)

    if row + startRows + endRows >= MAXTICKS:
        out("Resulting song will be too long.\n")
        return -1

    if not rename_song(chans, prefix, hz, RENAME):
        return 1

    if verbose:
        out("\n")
        out("%d rows will be added to start\n" % startRows)
        out("%d rows will be added to end\n" % endRows)
        out("\n")

    for ch in chans:
        ch.dat = [1] * startRows + ch.dat + [1] * endRows
        ch.vol = [0] * startRows + ch.vol + [0] * endRows
    if not write_song(chans, prefix, hz, startRows + row + endRows):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
