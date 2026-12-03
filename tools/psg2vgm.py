#!/usr/bin/env python3
"""psg2vgm - reads in the PSG data files and writes out a VGM so you can hear
what it currently sounds like.

We take all the same inputs as testPlayer, but you must have no more than 3
tone channels and 1 noise channel."""

import struct
import sys

from vgmlib import out, atoi, isdigit0
from vgmlib.psgload import SongData, NOISE_MASK, NOISE_TRIGGER, NOISE_PERIODIC

# The format starts with a 256 byte header (1.70) - this is the header for PSG
VGM_HEADER = bytes([
    0x56, 0x67, 0x6D, 0x20, 0x0B, 0x1F, 0x00, 0x00, 0x70, 0x01, 0x00, 0x00, 0x94, 0x9E, 0x36, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x91, 0xD4, 0x12, 0x00, 0x40, 0x02, 0x00, 0x00,
    0x00, 0x3A, 0x11, 0x00, 0x3C, 0x00, 0x00, 0x00, 0x00, 0x00, 0x0f, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0xCC, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
]) + bytes(192)


def main(argv):
    out("VGMComp VGM Test Output - v20220919 (Python)\n")

    argc = len(argv)
    if argc < 3:
        out("psg2vgm [-ay|-sn] [-sbfsong x] (<file prefix> | <file.sbf> | <track1> <track2> ...) <outputfile.vgm>\n")
        out(" -ay - write as AY data (else will be SN)\n")
        out(" -sn - write as SN data (default)\n")
        out(" -sbfsong x - import SBF song 'x' instead of song 0\n")
        out(" <file prefix> - PSG file prefix (usually the name of the original VGM).\n")
        out(" <track1> etc - instead of a prefix, you may explicitly list the files to play\n")
        out(" <outputfile.vgm> - VGM output to write\n")
        out("Prefix will search for 60hz, 50hz, 30hz, and 25hz in that order.\n")
        out("Non-prefix can be a list of track files, or a single PSG file.\n")
        return -1

    testay = False
    testpsg = False
    sbfsong = 0
    arg = 1
    while arg < argc - 2 and argv[arg][:1] == '-':
        a = argv[arg]
        if a == '-ay':
            testay = True
            if testpsg:
                out("\rInvalid to specify both AY and SN restrictions\n")
                return 1
        elif a == '-sn':
            testpsg = True
            if testay:
                out("\rInvalid to specify both AY and SN restrictions\n")
                return 1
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

    song = SongData(testay=testay, testpsg=testpsg)
    if not song.load_args(argv[arg:argc - 1], sbfsong, "psg2vgm"):
        return 1
    cnt = song.cnt
    chan = song.chan
    outname = argv[argc - 1]

    # figure out if it can be written out to VGM - maximum of 3 tone channels and 1 noise
    # channel. To support random channel order, make a lookup table for channels.
    # Custom tone channel 3 must still be channel 3 though, for SN (we only warn)
    chanLookup = [-1, -1, -1]
    noiseLookup = -1
    for idx in range(chan):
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
                if idx != 2 and not testay:
                    out("Warning: tone channel 3 is not index 3 - may affect user defined noise\n")
                chanLookup[2] = idx
            else:
                out("Too many tone channels (maximum = 3)\n")
                return 1

    # missing channels are written as silence (the original read garbage)
    silent = ([1] * cnt, [0] * cnt)

    def chdata(c):
        if c < 0:
            return silent
        return song.dat[c], song.vol[c]

    out("Going to write VGM file '%s'\n" % outname)
    try:
        fp = open(outname, 'wb')
    except OSError:
        out("Can't open output file '%s'\n" % outname)
        return 1

    hdr = bytearray(VGM_HEADER)
    struct.pack_into('<I', hdr, 4, (cnt * 22) & 0xFFFFFFFF)     # set length (not actually correct!)
    struct.pack_into('<I', hdr, 0x18, cnt & 0xFFFFFFFF)         # set number of waits (this should be right!)
    if testay:
        # if it's not a PSG, then set it up for AY instead
        struct.pack_into('<I', hdr, 4, (cnt * 33) & 0xFFFFFFFF)     # (not actually correct, but it's bigger!)
        struct.pack_into('<I', hdr, 0xc, 0)                         # zero SN clock
        struct.pack_into('<I', hdr, 0x74, 1789772)                  # set AY clock
    o = bytearray(hdr)

    tones = [chdata(c) for c in chanLookup]
    noise = chdata(noiseLookup)
    mapVolume = song.mapVolume

    # now write out the song - we just write out every row. VGMs will
    # be big but easy to create.
    for row in range(cnt):
        for idx in range(4):
            if testay:
                # every sound byte command is 0xa0 aa dd - write value dd to register aa
                if idx < 3:
                    d, v = tones[idx][0][row], tones[idx][1][row]
                    o += bytes([0xa0, idx * 2, d & 0xff,
                                0xa0, idx * 2 + 1, (d & 0xf00) >> 8,
                                0xa0, 8 + idx, (15 - mapVolume(v)) & 0xff])
                else:
                    # noise (no trigger here), then noise volume (mixer command)
                    o += bytes([0xa0, 6, noise[0][row] & 0x1f,
                                0xa0, 8 + idx, (noise[1][row] << 2) & 0x3c])
            else:
                # every sound byte command is prefaced with 0x50
                if idx < 3:
                    d, v = tones[idx][0][row], tones[idx][1][row]
                    o += bytes([0x50, ((d & 0xf) + (0x80 + idx * 0x20)) & 0xff,
                                0x50, ((d & 0xff0) >> 4) & 0xff,
                                0x50, (mapVolume(v) + (0x90 + idx * 0x20)) & 0xff])
                else:
                    d, v = noise[0][row], noise[1][row]
                    if d & NOISE_TRIGGER:
                        # we need to convert it down
                        n = d & NOISE_MASK
                        if n == 0x10:
                            nb = 0
                        elif n == 0x20:
                            nb = 1
                        elif n == 0x40:
                            nb = 2
                        else:
                            nb = 3      # custom noise, but we assume already set on c3
                        if (d & NOISE_PERIODIC) == 0:
                            nb += 4     # make white noise
                        o += bytes([0x50, nb + 0xe0])
                    o += bytes([0x50, (mapVolume(v) + 0xf0) & 0xff])
        # end frame
        o.append(0x62)

    # finish the file
    o.append(0x66)
    with fp:
        fp.write(o)

    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
