#!/usr/bin/env python3
"""reducetonecnt - lossy resample of frequencies, intended to get complex tunes
under 256 distinct frequencies. This one does the entire song because otherwise
we don't know that we have reached the limit."""

import sys
from vgmlib import (out, atoi, TONEMASK, NOISEFLAGS, parse_song_name, load_song,
                    rename_song, write_song, song_rows)

RENAME = ".reducetone.old"

# musical note table (from Editor/Assembler manual) - used in the lossy note reduction code
musicalnotes = [
    1017, 960, 906, 855, 807, 762, 719, 679, 641, 605, 571, 539,
    508, 480, 453, 428, 404, 381, 360, 339, 320, 302, 285, 269,
    254, 240, 226, 214, 202, 190, 180, 170, 160, 151, 143, 135,
    127, 120, 113, 107, 101, 95, 90, 85, 80, 76, 71, 67, 64, 60,
    57, 53, 50, 48, 45, 42, 40, 38, 36, 34, 32, 30, 28, 27, 25, 24,
    22, 21, 20,
]


def main(argv):
    noteTarget = 256
    noteTol = 1
    accept = False
    nonoise = False
    snap = True

    out("VGMComp2 Tone Count reduction Tool - v20210701 (Python)\n\n")

    if len(argv) < 2:
        out("reducetonecount [-q] [-nonoise] [-accept] [-notes <x>] [-notetol <x>] <song>\n")
        out("Removes less popular notes to reduce the total count in the song.\n")
        out("For compression, 256 notes or fewer are required.\n")
        out("-q - quiet verbose output\n")
        out("-accept - accept a too-large note count - specify before -notes\n")
        out("-notes <x> - reduce note count to 'x' or less. Set to 256 if not specified.\n")
        out("-notetol <x> - tolerance - notes within 'x' of the TI musical frequency are considered tuned (default 1).\n")
        out("-nosnap - do not snap notes within 'notetol' are to the musical frequency\n")
        out("-nonoise - do not include any noise channels in the conversion (helpful for SN)\n")
        out("song - pass in the entire name of ONE channel, the entire song will be found and updated.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    verbose = True
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        a = argv[arg]
        if a == '-q':
            verbose = False
        elif a == '-accept':
            accept = True
        elif a == '-nonoise':
            nonoise = True
        elif a == '-nosnap':
            snap = False
        elif a == '-notes':
            arg += 1
            if arg >= len(argv):
                out("Not enough arguments for -notes\n")
                return -1
            noteTarget = atoi(argv[arg])
            if noteTarget < 2:
                # though what's the point of 2, either?
                out("Invalid -notes count of %d\n" % noteTarget)
                return -1
            if noteTarget > 256:
                out("WARNING: note count of %d is more than a song can accept (max 256)\n" % noteTarget)
                if accept:
                    out("Assuming you know what you are doing...\n")
                else:
                    return -1
        elif a == '-notetol':
            arg += 1
            if arg >= len(argv):
                out("Not enough arguments for -notetol\n")
                return -1
            noteTol = atoi(argv[arg])
            if noteTol < 0:
                out("Invalid -notetol count of %d\n" % noteTol)
                return -1
            if noteTol > 25:
                out("WARNING: note tolerance of %d doesn't make much sense... (max 25)\n" % noteTol)
                if accept:
                    out("Assuming you know what you are doing...\n")
                else:
                    return -1
        else:
            out("Unrecognized option '%s'\n" % a)
            return -1
        arg += 1
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return -1

    if verbose:
        out("Using musical note tolerance of %d\n" % noteTol)

    r = parse_song_name(argv[arg])
    if r is None:
        return -1
    prefix, hz = r
    chans = load_song(prefix, hz, (lambda i, f: out("Opened channel %d: %s\n" % (i, f))) if verbose else None,
                      includeNoise=not nonoise)
    if chans is None:
        return -1
    if len(chans) < 1:
        out("No channels found!\n")
        return -1
    row = song_rows(chans)
    clips = 0       # the loader can't actually clip anything, (x&0xfff) is never > 0xfff
    snapped = 0

    if not rename_song(chans, prefix, hz, RENAME):
        return 1

    # notes within noteTol of a musical note snap to it, and musical notes
    # (and those near them) get their popularity tripled
    snapto = list(range(4096))
    nearmusical = [False] * 4096
    for m in musicalnotes:
        for f in range(m - noteTol, m + noteTol + 1):
            if 0 <= f < 4096:
                nearmusical[f] = True
                if snapto[f] == f or abs(f - m) < abs(f - snapto[f]):
                    snapto[f] = m

    # now do the reduction - each loop we re-count the number of frequencies
    nTotalFreqs = noteTarget + 1
    FreqCompress = 1        # how much difference we ignore
    converted = 0
    while nTotalFreqs > noteTarget:
        if verbose:
            out("Counting number of frequencies...")
        freqs = set()
        for ch in chans:
            for d in ch.dat:
                freqs.add(d & TONEMASK)
        nTotalFreqs = len(freqs)
        if nTotalFreqs >= 0xfff:
            # this should be impossible since we clipped on load...
            out("\rToo many frequencies to process tune (>4096!)\n")
            return -1
        if verbose:
            out("%d frequencies used (want %d).\n" % (nTotalFreqs, noteTarget))

        if nTotalFreqs > noteTarget:
            # do note removal by popularity instead of by stepping slides.
            # Actual musical notes get their popularity tripled automatically.
            pop = [0] * 4096
            FreqCompress += 1
            for ch in chans:
                d = ch.dat
                for idx in range(row):
                    freq = d[idx] & TONEMASK
                    if snap and snapto[freq] != freq:
                        # if it's close to a musical frequency, then snap it there
                        freq = snapto[freq]
                        d[idx] = (d[idx] & ~TONEMASK) | freq
                        snapped += 1
                    pop[freq] += 1

            # tripling popularity of real notes - this covers all within notetol, regardless of snap
            for f in range(4096):
                if nearmusical[f]:
                    pop[f] *= 3

            # go through the song and replace all the weakest notes
            cnt = 0
            half = FreqCompress // 2
            for ch in chans:
                d = ch.dat
                for idx in range(row):
                    note = d[idx] & TONEMASK
                    if note == 0:
                        continue
                    if pop[note] < FreqCompress:
                        # make it a rounded multiple of step (this sometimes reintroduces notes previously removed...)
                        noiseflags = d[idx] & NOISEFLAGS
                        d[idx] = ((note + half) // FreqCompress) * FreqCompress + noiseflags
                        cnt += 1
            if verbose:
                out("-Popularity adjusted %d ticks at step %d\n" % (cnt, FreqCompress))
            converted += cnt

    if verbose:
        if clips > 0:
            out("%d notes clipped\n" % clips)
        if snapped > 0:
            out("%d notes snapped\n" % snapped)
        if converted > 0:
            out("%d/%d notes adjusted\n" % (converted, len(chans) * row))
        out("%d frequencies in final.\n" % nTotalFreqs)

    if not write_song(chans, prefix, hz, row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
