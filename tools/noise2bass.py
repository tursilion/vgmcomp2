#!/usr/bin/env python3
"""noise2bass - moves periodic noise out of the noise channel and onto a new tone channel.

This only has meaning when the input was an SN VGM file. Every noise channel
will thus generate a new tone channel, unless it has no periodic noise. This
one does the entire song because multiple channels need to be dealt with."""

import sys
from vgmlib import (out, NOISEFLAGS, NOISE_PERIODIC, parse_song_name, load_song,
                    rename_song, write_song, song_rows, SongChannel)

RENAME = ".noise2bass.old"


def main(argv):
    out("VGMComp2 SN Noise to bass conversion Tool - v20260723 (Python)\n\n")

    if len(argv) < 2:
        out("noise2bass [-q] [-mute] <song>\n")
        out("Converts periodic noise back to tone channels.\n")
        out("A /new/ tone channel is written to support this for each noise channel.\n")
        out("(Unless there is no periodic noise found on that noise channel.)\n")
        out("This is intended for converting SN tunes to other chips.\n")
        out("-q - quiet verbose output\n")
        out("song - pass in the entire name of ONE channel, the entire song will be found and updated.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    verbose = True
    mute = False
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-q':
            verbose = False
        elif argv[arg] == '-mute':
            mute = True
            out("Will mute out of range noise instead of clipping.\n")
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
    chans = load_song(prefix, hz, (lambda i, f: out("Opened channel %d: %s\n" % (i, f))) if verbose else None,
                      maxchannels=99)
    if chans is None:
        return -1
    if len(chans) < 1:
        out("No channels found!\n")
        return -1
    # new tone channel(s) go after the highest index in use
    highestIdx = max(ch.idx for ch in chans) + 1
    if highestIdx >= 100:
        out("Highest channel index is too high, please make room at 99 or lower.\n")
        return -1
    row = song_rows(chans)

    if not rename_song(chans, prefix, hz, RENAME):
        return 1

    # for the rare case where we have multiple noise channels, we'll loop
    firstNew = len(chans)
    nextIdx = highestIdx
    for noise in list(chans):
        if not noise.isNoise:
            continue
        if verbose:
            out("Processing noise on channel %d to tone channel %d\n" % (chans.index(noise), len(chans)))
        # create the new tone channel, all muted of course
        if nextIdx >= 100:
            out("Highest channel index is too high, please make room at 99 or lower.\n")
            return -1
        new = SongChannel(False, nextIdx, [1] * row, [0] * row)
        nextIdx += 1
        chans.append(new)
        chancnt = len(chans)

        # now run through the song, moving periodic noise to the new bass channel.
        # No chance of conflict since it's 1:1 (the user can later resolve conflicts
        # merging it to tone channel 2, which usually will have room).
        moved = 0
        clips = 0
        for idx in range(row):
            if noise.dat[idx] & NOISE_PERIODIC:
                # we are assuming a TI SN with a 15 bit shift register, so we
                # multiply the frequency by 15 before writing it. This /CAN/
                # exceed our maximum of 0xfff, so we clip by default with the
                # option to mute instead (at that point it's not really a tone anymore...)
                val = (noise.dat[idx] & ~NOISEFLAGS) * 15
                if val > 0xfff:
                    clips += 1
                    val = 1 if mute else 0xfff
                new.dat[idx] = val
                new.vol[idx] = 0 if val <= 1 else noise.vol[idx]
                # now zero the one we moved
                noise.dat[idx] = 1
                noise.vol[idx] = 0
                moved += 1

        if verbose:
            out("\n")
            if clips > 0:
                out("%d notes clipped\n" % clips)
            if moved > 0:
                out("%d/%d notes moved (non-lossy)\n" % (moved, chancnt * row))
            if clips > 0:
                out("%d/%d notes clipped or muted (lossy).\n" % (clips, chancnt * row))
            out("\n")

    if not write_song(chans, prefix, hz, row, newfrom=firstNew):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
