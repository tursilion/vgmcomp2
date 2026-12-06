#!/usr/bin/env python3
"""bass2noise - moves bass of a lower pitch than the SN supports to periodic noise.

This has no analog on the SID and the AY both has better bass and does not
support periodic noise, so there are no flags for those chips. This one does
the entire song because multiple channels need to be dealt with. A new noise
channel is always written, to allow you to use other tools to decide how to
merge it, if necessary."""

import sys
from vgmlib import (out, atof, TONEMASK, NOISE_TRIGGER, NOISE_PERIODIC, cint, parse_song_name,
                    load_song, rename_song, write_channel, song_rows, SongChannel)

RENAME = ".bass2noise.old"


def main(argv):
    out("VGMComp2 Bass to SN Noise conversion Tool - v20260723 (Python)\n\n")

    if len(argv) < 2:
        out("bass2noise [-q] [-nomute] [-volscale <f>] <song>\n")
        out("Converts tones lower in frequency than supported on the SN chip\n")
        out("into periodic noise. A /new/ noise channel is written to support this.\n")
        out("-q - quiet verbose output\n")
        out("-nomute - in case of multiple basslines, the loudest one will be moved.\n")
        out("          Quieter ones are /muted/ unless you pass this line.\n")
        out("-volscale <f> - scale the moved bass volume (default 1.0, max 255). Periodic noise is a\n")
        out("          narrow pulse (one bit in 15): at the same volume it is about 12dB quieter than\n")
        out("          a square wave, so a bass moved as-is drops out of the mix - 2.0-4.0 restores it.\n")
        out("song - pass in the entire name of ONE channel, the entire song will be found and updated.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    verbose = True
    nomute = False      # when true, don't mute un-movable basslines
    volscale = 1.0      # periodic noise is much quieter than a square at the same volume
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-q':
            verbose = False
        elif argv[arg] == '-nomute':
            nomute = True
            out("Will not mute or move quieter bass noise if there is a conflict.\n")
        elif argv[arg] == '-volscale' and arg + 1 < len(argv):
            arg += 1
            volscale = atof(argv[arg])
            out("Scaling moved bass volume by %f\n" % volscale)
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
                      maxchannels=99)   # -1 because we will need room to add one
    if chans is None:
        return -1
    if len(chans) < 1:
        out("No channels found!\n")
        return -1
    # the new noise channel goes after the highest index in use
    highestIdx = max(ch.idx for ch in chans) + 1
    if highestIdx >= 100:
        out("Highest channel index is too high, please make room at 99 or lower.\n")
        return -1
    row = song_rows(chans)

    if not rename_song(chans, prefix, hz, RENAME):
        return 1

    # create the new noise channel, all muted of course
    newch = SongChannel(True, highestIdx, [1] * row, [0] * row)
    chans.append(newch)
    chancnt = len(chans)
    nd, nv = newch.dat, newch.vol

    # now run through the song, moving bass to the new noise channel. In case
    # of conflict, take the loudest, then either mute the other one or leave
    # it, per command line. Only tone channels are checked.
    moved = 0
    mutedcnt = 0        # or left behind if nomute is set
    for idx in range(row):
        loudest = None
        loudestVol = 0
        loudestCnt = 0
        for ch in chans[:-1]:
            if not ch.isNoise and ch.dat[idx] > 0x3ff and ch.vol[idx] > loudestVol:
                loudest = ch
                loudestVol = ch.vol[idx]
                loudestCnt += 1
        if loudest is not None:
            # we are assuming a TI SN with a 15 bit shift register, so we divide
            # the frequency by 15 before writing it. Since the input is limited
            # to 0xfff, this can NEVER exceed 0x3ff.
            nd[idx] = cint(loudest.dat[idx] / 15.0 + 0.5) | NOISE_PERIODIC
            nv[idx] = min(255, int(loudest.vol[idx] * volscale + 0.5)) if volscale != 1.0 else loudest.vol[idx]
            # check if it's a new trigger
            if idx == 0 or (nd[idx] & TONEMASK) != (nd[idx - 1] & TONEMASK):
                nd[idx] |= NOISE_TRIGGER
            # now zero the one we moved
            loudest.dat[idx] = 1
            loudest.vol[idx] = 0
            moved += 1
        # count how many other channels there were...
        mutedcnt += loudestCnt - 1
        if (not nomute) and loudestCnt > 1:
            # there was conflict, so mute any remaining basses
            for ch in chans[:-1]:
                if not ch.isNoise and ch.dat[idx] > 0x3ff:
                    ch.dat[idx] = 1
                    ch.vol[idx] = 0

    if verbose:
        out("\n")
        if moved > 0:
            out("%d/%d notes moved (non-lossy)\n" % (moved, chancnt * row))
        if mutedcnt > 0:
            if nomute:
                out("WARNING:: %d bass notes remain - run again or process with another tool.\n" % mutedcnt)
            else:
                out("%d/%d notes muted (lossy).\n" % (mutedcnt, chancnt * row))
        out("\n")

    for ch in chans:
        fn = ch.filename(prefix, hz)
        msg = ("Writing NEW: %s\n" if ch is newch else "Writing: %s\n") % fn
        if not write_channel(fn, ch.dat, ch.vol, row, msg):
            return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
