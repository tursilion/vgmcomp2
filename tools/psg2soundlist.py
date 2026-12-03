#!/usr/bin/env python3
"""psg2soundlist - reads in the PSG data files and writes out a binary sound
list for the TI player ROM. There's no good reason for this save perhaps
comparing filesize.

We take all the same inputs as testPlayer, but you must have no more than 3
tone channels and 1 noise channel."""

import sys

from vgmlib import out, atoi, isdigit0
from vgmlib.psgload import SongData, NOISE_MASK, NOISE_TRIGGER, NOISE_PERIODIC


def devolveData(song, row, chanLookup, noiseLookup):
    """At this point, assume 4 channels, and prepare for SN output. We have three tasks:
    1) resample the volume to the appropriate logarithmic value
    2) Clip any bass notes with a greater shift than 0x3ff
    3) handle the noise channel - setting either a fixed shift rate or adapting with voice 3, if free"""
    D, V = song.dat, song.vol
    customNoises = 0
    noisesMapped = 0
    tonesMoved = 0
    tonesClipped = 0
    chans = [c for c in (chanLookup[0], chanLookup[1], chanLookup[2], noiseLookup)]

    def muted(ch, idx):
        # the volume table at this point has been adjusted to the TI volume values
        # (a missing channel counts as muted)
        if ch < 0:
            return True
        return D[ch][idx] <= 7 or V[ch][idx] == 0xf

    # to improve compression, any volume muted rows take the frequency above them
    mutemaps = 0
    for idx in range(1, row):
        for ch in chans:
            if ch == -1:
                continue
            if V[ch][idx] == 0:     # NOT converted yet
                if D[ch][idx - 1] != D[ch][idx]:
                    mutemaps += 1
                    D[ch][idx] = D[ch][idx - 1]

    n3 = D[noiseLookup] if noiseLookup >= 0 else None
    for idx in range(row):
        for ch in chans:
            if ch == -1:
                continue
            V[ch][idx] = song.mapVolume(V[ch][idx])
        # the clipping is simple enough too - we also clip the noise channel
        for ch in chans:
            if ch == -1:
                continue
            if (D[ch][idx] & NOISE_MASK) > 0x3ff:
                D[ch][idx] = (D[ch][idx] & ~NOISE_MASK) | 0x3ff
                tonesClipped += 1

        # now we try to map the noise. Three phases:
        # 1) Shift rate matches fixed value - just map directly
        # 2) Channel 3 is free (or can be moved) - apply to channel 3
        # 3) Map to nearest fixed shift rate
        n3v = n3[idx] if n3 is not None else 0
        noiseShift = n3v & NOISE_MASK
        bPeriodic = (n3v & NOISE_PERIODIC) != 0
        bTrigger = (n3v & NOISE_TRIGGER) != 0
        o = -1
        if noiseLookup != -1:
            if V[noiseLookup][idx] == 0xf:
                # we're muted, nothing to be mapped - save last note
                o = 1 if idx == 0 else D[noiseLookup][idx - 1] & 0x03
            else:
                if noiseShift == 16:
                    o = 0
                elif noiseShift == 32:
                    o = 1
                elif noiseShift == 64:
                    o = 2
                if o == -1:
                    c0, c1, c2 = chanLookup
                    # it wasn't fixed, so can we just copy it over into channel 2?
                    if muted(c2, idx) or muted(c1, idx) or muted(c0, idx):
                        if not muted(c2, idx):
                            # we need to move channel 2
                            if muted(c1, idx):
                                D[c1][idx] = D[c2][idx]
                                V[c1][idx] = V[c2][idx]
                                tonesMoved += 1
                            elif muted(c0, idx):
                                D[c0][idx] = D[c2][idx]
                                V[c0][idx] = V[c2][idx]
                                tonesMoved += 1
                            else:
                                out("Internal consistency error at row %d\n" % idx)
                                return
                        else:
                            customNoises += 1
                        if c2 >= 0:
                            # channel 2 is ready to use, overwrite it
                            D[c2][idx] = D[noiseLookup][idx] & NOISE_MASK
                            V[c2][idx] = 0xf    # keep it muted though
                        o = 3                   # custom shift mode
                if o == -1:
                    # we still don't have one, so map to the closest shift
                    diff16 = abs(16 - noiseShift)
                    diff32 = abs(32 - noiseShift)
                    diff64 = abs(64 - noiseShift)
                    if diff16 <= diff32 and diff16 <= diff64:
                        o = 0
                    elif diff32 <= diff16 and diff32 <= diff64:
                        o = 1
                    else:
                        o = 2
                    noisesMapped += 1
            if not bPeriodic:
                o += 4                  # make it white noise
            if bTrigger:
                o |= NOISE_TRIGGER      # save the trigger flag
            D[noiseLookup][idx] = o     # record the translated noise

    out("%d custom noises (non-lossy)\n" % customNoises)
    out("%d tones moved   (non-lossy)\n" % tonesMoved)
    out("%d mutes mapped  (non-lossy)\n" % mutemaps)
    out("%d tones clipped (lossy)\n" % tonesClipped)
    out("%d noises mapped (lossy)\n" % noisesMapped)


def main(argv):
    out("VGMComp VGM Test Output - v20240511 (Python)\n")
    argc = len(argv)
    if argc < 3:
        out("psg2playlist [-v] [-sbfsong x] (<file prefix> | <file.sbf> | <track1> <track2> ...) <outputfile.bin>\n")
        out(" -v - verbose output\n")
        out(" -sbfsong x - import SBF song 'x' instead of song 0\n")
        out(" <file prefix> - PSG file prefix or full psg file\n")
        out(" <track1> etc - instead of a prefix, you may explicitly list the files to play\n")
        out(" <outputfile.bin> - data file to write\n")
        out("Prefix will search for 60hz, 50hz, 30hz, and 25hz in that order.\n")
        out("Non-prefix can be a list of track files, or a single PSG file.\n")
        return -1

    verbose = False
    sbfsong = 0
    arg = 1
    while arg < argc - 2 and argv[arg][:1] == '-':
        a = argv[arg]
        if a == '-v':
            verbose = True
        elif a == '-sbfsong':
            arg += 1
            if arg >= argc - 1:
                out("\rInsufficient arguments for -sbfsong\n")
                return 1
            if not isdigit0(argv[arg]):
                out("\rArgument for -sbfsong must be numeric\n")
                return 1
            sbfsong = atoi(argv[arg])
            out("Importing SBF song %d (if SBF is loaded)\n" % sbfsong)
        else:
            out("\rUnknown command '%s'\n" % a)
            return -1
        arg += 1

    song = SongData(testpsg=True)
    if not song.load_args(argv[arg:argc - 1], sbfsong, "psg2soundlist"):
        return 1
    cnt = song.cnt
    outname = argv[argc - 1]
    D, V = song.dat, song.vol

    # to support random channel order, make a lookup table for channels.
    # custom tone channel 3 must still be channel 3 though, for SN (we only warn)
    chanLookup = [-1, -1, -1]
    noiseLookup = -1
    for idx in range(song.chan):
        if song.isNoise[idx]:
            if noiseLookup != -1:
                out("Too many noise channels (maximum = 1)\n")
                return 1
            noiseLookup = idx
        else:
            if chanLookup[0] == -1:
                chanLookup[0] = idx
            elif chanLookup[1] == -1:
                chanLookup[1] = idx
            elif chanLookup[2] == -1:
                if idx != 2:
                    out("Warning: tone channel 3 is not index 3 - may affect user defined noise\n")
                chanLookup[2] = idx
            else:
                out("Too many tone channels (maximum = 3)\n")
                return 1

    # figure out if it can be written out to a TI Playlist
    # maximum of 3 tone channels and 1 noise channels
    devolveData(song, cnt, chanLookup, noiseLookup)

    # TI Sound list format is very simple:
    # <number of bytes to load> <1-n sound bytes> <number of frames to delay>
    # A duration of 0 ends the sound list.
    out("Going to write TI Sound List format binary file '%s'\n" % outname)
    try:
        fp = open(outname, 'wb')
    except OSError:
        out("Can't open output file '%s'\n" % outname)
        return 1

    def muted(ch, row):
        return D[ch][row] <= 7 or V[ch][row] == 0xf

    o = bytearray()
    # we assume all four channels are muted to start
    lastNote = [-1, -1, -1, -1]
    lastVol = [0x0f, 0x0f, 0x0f, 0x0f]
    rowCnt = -1
    lookups = chanLookup + [noiseLookup]

    # now write out the song - we just write out changes
    for row in range(cnt):
        # first check if there are any audible differences on this row
        hasChange = False
        changeVol = [False] * 4
        changeTone = [False] * 4
        line = []
        for idx in range(4):
            rch = lookups[idx]
            if rch == -1:
                continue
            if V[rch][row] != lastVol[idx]:
                hasChange = True
                changeVol[idx] = True
            if idx < 3:
                if (not muted(rch, row)) and D[rch][row] != lastNote[idx]:
                    hasChange = True
                    changeTone[idx] = True
            else:
                # noise channel can't use muted() cause no frequency
                if V[rch][row] != 0xf and D[rch][row] != lastNote[idx]:
                    hasChange = True
                    changeTone[idx] = True
            if verbose:
                line.append("%02X %03X " % (V[rch][row] & 0xFFFFFFFF, D[rch][row] & 0xFFFFFFFF))
        if verbose:
            line.append(" -> ")

        if not hasChange:
            if rowCnt >= 0:
                rowCnt += 1
            if verbose:
                line.append("\n")
        else:
            # we found a change, so first write out the last length
            if rowCnt > 0:
                o.append(rowCnt & 0xff)
            rowCnt = 1      # start next count with this row

            nbytes = 0
            for idx in range(3):
                if changeVol[idx]:
                    nbytes += 1
                if changeTone[idx]:
                    nbytes += 2
            if changeVol[3]:
                nbytes += 1
            if changeTone[3]:
                nbytes += 1     # noise is just 1 byte
            if verbose:
                line.append("%02X " % nbytes)
            o.append(nbytes & 0xff)

            for idx in range(3):
                rch = chanLookup[idx]
                if changeVol[idx]:
                    outval = V[rch][row] + 0x20 * idx + 0x90
                    if verbose:
                        line.append("%02X " % outval)
                    o.append(outval & 0xff)
                    lastVol[idx] = V[rch][row]
                elif verbose:
                    line.append("   ")
                if changeTone[idx]:
                    out1 = (D[rch][row] & 0x0f) + 0x20 * idx + 0x80
                    out2 = (D[rch][row] & 0xff0) >> 4
                    if verbose:
                        line.append("%02X %02X " % (out1, out2))
                    o.append(out1 & 0xff)
                    o.append(out2 & 0xff)
                    lastNote[idx] = D[rch][row]
                elif verbose:
                    line.append("      ")
            if changeVol[3]:
                outval = V[noiseLookup][row] + 0xf0
                if verbose:
                    line.append("%02X " % outval)
                o.append(outval & 0xff)
                lastVol[3] = V[noiseLookup][row]
            elif verbose:
                line.append("   ")
            if changeTone[3]:
                outval = (D[noiseLookup][row] & 0x0f) + 0xe0
                if verbose:
                    line.append("%02X " % outval)
                o.append(outval & 0xff)
                lastNote[3] = D[noiseLookup][row] & 0x0f
            elif verbose:
                line.append("   ")
            if verbose:
                line.append("\n")
        if verbose:
            out(''.join(line))

    # finish the file
    if rowCnt > 0:
        o.append(rowCnt & 0xff)
    # mute all channels and end - need to terminate with a zero byte
    o += b"\x04\x9f\xbf\xdf\xff\x00"
    with fp:
        fp.write(o)
    out("- Wrote %d bytes\n" % len(o))
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
