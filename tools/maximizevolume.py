#!/usr/bin/env python3
"""maximizevolume - analyzes an entire song, and scales the volume of all
channels so that the peak is as requested."""

import sys
from vgmlib import out, atoi, cint, parse_song_name, load_song, rename_song, write_song, song_rows

RENAME = ".maximizevolume.old"


def main(argv):
    out("VGMComp2 Song Volume Maximize Tool - v20210707 (Python)\n\n")

    if len(argv) < 2:
        out("maximizevolume [-q] [-max <n>] <song>\n")
        out("Maximizes the volume of a song.\n")
        out("-q - quiet verbose output\n")
        out("-max <n> - sets the maximum volume to <n> percent (default 100)\n")
        out("song - pass in the entire name of ONE channel, the entire song will be found and checked.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    verbose = True
    maxPercent = 255        # cough... 8 bit percent ;)
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-q':
            verbose = False
        elif argv[arg] == '-max':
            if arg + 1 >= len(argv):
                out("Not enough arguments for max\n")
                return 1
            arg += 1
            maxPercent = atoi(argv[arg])
            if maxPercent < 1 or maxPercent > 255:
                out("Invalid max percentage (1-255)\n")
                return 1
        else:
            out("Unrecognized option '%s'\n" % argv[arg])
            return -1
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

    # calculate the current maximum volume - check this before we rename everything
    maxVol = max([0] + [max(ch.vol) for ch in chans if ch.vol])
    out("Current maximum volume: %d\n" % maxVol)
    out("Desired maximum volume: %d\n" % maxPercent)
    if maxVol == maxPercent:
        out("Nothing to do!\n")
        return 0
    scale = float(maxPercent) / maxVol if maxVol else float('inf')
    out("Scale percentage: %f\n" % scale)

    if not rename_song(chans, prefix, hz, RENAME):
        return 1

    # fix all the volumes
    clipped = 0
    for ch in chans:
        v = ch.vol
        for i2 in range(row):
            n = cint(v[i2] * scale + 0.5)
            if n < 0:
                n = 0
                clipped += 1
            if n > 255:
                n = 255
                clipped += 1
            v[i2] = n
    if clipped > 0:
        out("Warning: %d notes clipped.\n" % clipped)

    if not write_song(chans, prefix, hz, row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
