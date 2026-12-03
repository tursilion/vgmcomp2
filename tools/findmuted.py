#!/usr/bin/env python3
"""findmuted - analyzes an entire song, and reports if any channels are completely
mute (so they can be deleted)."""

import sys
from vgmlib import out, muted, parse_song_name, load_song


def main(argv):
    out("VGMComp2 Mute Channel Finding Tool - v20201006 (Python)\n\n")

    if len(argv) < 2:
        out("findmuted [-q] <song>\n")
        out("Reports if there are any muted channels in a song that can be deleted.\n")
        out("-q - quiet verbose output\n")
        out("song - pass in the entire name of ONE channel, the entire song will be found and checked.\n")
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
        out("Not enough arguments for filename.\n")
        return -1

    r = parse_song_name(argv[arg])
    if r is None:
        return -1
    prefix, hz = r

    def report(ch):
        row = len(ch.dat)
        dataLines = sum(1 for d, v in zip(ch.dat, ch.vol) if not muted(d, v))
        if dataLines > 0:
            out("%d notes / %d total (%2d %%)\n" % (dataLines, row, dataLines * 100 // max(row, 1)))
        else:
            out("No data - can be deleted.\n")

    chans = load_song(prefix, hz, (lambda i, f: out("%s: " % f)) if verbose else None, chanhook=report)
    if chans is None:
        return -1
    if len(chans) < 1:
        out("No channels found!\n")
        return -1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
