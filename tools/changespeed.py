#!/usr/bin/env python3
"""changespeed - changes the playback speed of a tune by resampling.

This is MOSTLY meant for going from 60hz to 30hz, but it can also do 60hz to
50hz or other useful rates. This is a lossy conversion - the original timing is
approximated. Only 2-note arpeggios and noise triggers are attempted to be
preserved. This one does the entire song because you never want to change
only one channel."""

import sys
from vgmlib import (out, atoi, cint, MAXTICKS, NOISE_TRIGGER, parse_song_name, song_filename,
                    rename_backup, write_channel)
from vgmlib.channel import _lines, read_one

RENAME = ".speed.old"


def main(argv):
    out("VGMComp2 Change Speed Tool - v20201005 (Python)\n\n")

    if len(argv) < 3:
        out("changespeed [-q] [-notrigger] [-noarp] [-novol] <song> <output HZ>\n")
        out("Changes the speed of an entire song in a lossy manner,\n")
        out("(meaning data is discarded, so don't repeat it on the same song)\n")
        out("-q - quiet verbose output\n")
        out("-notrigger - don't check removed rows for noise trigger\n")
        out("-noarp - don't check removed rows for arpeggio\n")
        out("-novol - don't check removed rows for maximum volume\n")
        out("song - pass in the entire name of ONE channel, the entire song will be found and updated.\n")
        out("output HZ - desired playback rate in HZ\n")
        out("  Note that testplayer today only supports 25,50,30 and 60hz\n")
        out("  Also note that the playback rate on the target is entirely up to you.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    verbose = True
    checkNoiseTrigger = True
    checkArpeggio = True
    saveVolume = True
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-q':
            verbose = False
        elif argv[arg] == '-notrigger':
            checkNoiseTrigger = False
        elif argv[arg] == '-noarp':
            checkArpeggio = False
        elif argv[arg] == '-novol':
            saveVolume = False
        else:
            out("Unrecognized option '%s'\n" % argv[arg])
            return -1
        arg += 1

    if arg + 2 > len(argv):
        out("Not enough arguments.\n")
        return -1

    name = argv[arg]
    arg += 1
    outputHz = atoi(argv[arg])
    if outputHz == 0:
        out("Failed to parse output HZ argument.\n")
        return -1

    r = parse_song_name(name, requireUnderscore=False)
    if r is None:
        return -1
    prefix, hz = r

    if hz == outputHz:
        out("File is already at target frequency.\n")
        return 0

    ratio = float(hz) / outputHz
    if verbose:
        out("Source file at %dHz\n" % hz)
        out("Desired rate   %dHz\n" % outputHz)
        out("Ratio: %f\n" % ratio)

    converted = 0
    for idx in range(200):
        kind = 'ton' if idx < 100 else 'noi'
        testFile = song_filename(prefix, kind, idx % 100, hz)
        try:
            lines = _lines(testFile)
        except OSError:
            continue        # in fact, most will fail
        if verbose:
            out("Opened channel %d: %s\n" % (idx % 100, testFile))

        dat, vol = read_one(lines, idx % 100, MAXTICKS - 4)
        row = len(dat)

        if not rename_backup(testFile, RENAME):
            return 1
        if verbose:
            out("Imported %d rows\n" % row)

        # now just resample the result
        odat = []
        ovol = []
        inrow = 0.0
        lastinrow = 0
        triggersadded = 0
        arpeggiosmoved = 0
        volumessaved = 0
        while len(odat) < MAXTICKS - 4 and cint(inrow + .5) < row:
            # check for arpeggio or noise trigger by scanning skipped rows
            nowinrow = cint(inrow + .5)
            if nowinrow - lastinrow > 1:
                # row was skipped, so check if it has any important information
                if idx >= 100:
                    if checkNoiseTrigger:
                        # noise, so only check for lost trigger
                        if (dat[nowinrow] & NOISE_TRIGGER) == 0:
                            for i2 in range(lastinrow + 1, nowinrow):
                                if dat[i2] & NOISE_TRIGGER:
                                    dat[nowinrow] |= NOISE_TRIGGER
                                    triggersadded += 1
                                    break
                else:
                    if checkArpeggio:
                        # tone, so check for missing arpeggio
                        if dat[lastinrow] == dat[nowinrow]:
                            for i2 in range(lastinrow + 1, nowinrow):
                                # just take the first one that differs
                                if dat[i2] != dat[lastinrow]:
                                    dat[nowinrow] = dat[i2]
                                    arpeggiosmoved += 1
                                    break
                if saveVolume:
                    # either one, keep the loudest volume
                    for i2 in range(lastinrow + 1, nowinrow):
                        if vol[i2] > vol[nowinrow]:
                            vol[nowinrow] = vol[i2]
                            volumessaved += 1
            lastinrow = nowinrow
            ovol.append(vol[nowinrow])
            odat.append(dat[nowinrow])
            inrow += ratio

        if verbose:
            out("Sampled %d rows\n" % len(odat))
            if triggersadded > 0:
                out("%d noise triggers inserted\n" % triggersadded)
            if arpeggiosmoved > 0:
                out("%d arpeggios moved\n" % arpeggiosmoved)
            if volumessaved > 0:
                out("%d volumes saved\n" % volumessaved)

        # now write it back out - it has a new filename, too!
        testFile = song_filename(prefix, kind, idx % 100, outputHz)
        if not write_channel(testFile, odat, ovol):
            return 1
        converted += 1

    out("%d channels converted to %dHz\n" % (converted, outputHz))
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
