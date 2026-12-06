#!/usr/bin/env python3
"""trimsilence - analyzes an entire song, and trims silence from the beginning and end."""

import sys
from vgmlib import out, muted, atoi, parse_song_name, load_song, rename_song, write_song, song_rows

RENAME = ".trimsilence.old"


def silent_row(chans, r, minvol=1):
    for ch in chans:
        if ch.isNoise:
            if ch.vol[r] >= minvol:
                return False
        elif not muted(ch.dat[r], ch.vol[r]) and ch.vol[r] >= minvol:
            return False
    return True


def main(argv):
    out("VGMComp2 Silence Trimming Tool - v20201008 (Python)\n\n")

    if len(argv) < 2:
        out("trimsilence [-q] [-skipstart] [-skipend] [-minvol <n>] <song>\n")
        out("Trims silence from beginning and end of a song.\n")
        out("-q - quiet verbose output\n")
        out("-skipstart - skip trimming the beginning\n")
        out("-skipend - skip trimming the end\n")
        out("-minvol <n> - rows where every channel is quieter than n (linear 0-255) count as\n")
        out("              silent too (default 1). 16 trims fade tails the SN can't play\n")
        out("              (below attenuation 13) - otherwise a song can end in seconds of dead air.\n")
        out("song - pass in the entire name of ONE channel, the entire song will be found and checked.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    verbose = True
    trimStart = True
    trimEnd = True
    minvol = 1
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-q':
            verbose = False
        elif argv[arg] == '-skipstart':
            trimStart = False
        elif argv[arg] == '-skipend':
            trimEnd = False
        elif argv[arg] == '-minvol' and arg + 1 < len(argv):
            arg += 1
            minvol = max(1, atoi(argv[arg]))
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

    if not rename_song(chans, prefix, hz, RENAME):
        return 1

    # now trim the beginning, if not skipped
    startTrims = 0
    if trimStart:
        while startTrims < row and silent_row(chans, startTrims, minvol):
            startTrims += 1
        for ch in chans:
            del ch.dat[:startTrims]
            del ch.vol[:startTrims]
        row -= startTrims

    # now trim the end
    endTrims = 0
    if trimEnd:
        while row > 0 and silent_row(chans, row - 1, minvol):
            row -= 1
            endTrims += 1

    if verbose:
        out("\n")
        out("%d rows trimmed from start\n" % startTrims)
        out("%d rows trimmed from end\n" % endTrims)
        out("\n")

    if not write_song(chans, prefix, hz, row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
