#!/usr/bin/env python3
"""retunenoise - merge a tone channel's frequencies into a noise channel when not muted."""

import sys
from vgmlib import out, open_inputs, read_channels, rename_all, write_channel, muted, NOISE_PERIODIC

RENAME = ".retunenoise.old"
NOISE_FLAGS = 0xF0000


def main(argv):
    out("VGMComp2 RetuneNoise Tool - v20240414 (Python)\n\n")

    if len(argv) < 3:
        out("retunenoise <noise_chan> <tone_chan> [P|W]\n")
        out("Merges tone_chan into noise_chan when not muted.\n")
        out("Noise volume is preserved, as are flags.\n")
        out("Optionally, add a 'P' or 'W' to force periodic or\n")
        out("white noise when overwriting. Usually will want P\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    names = argv[1:3]
    lines = open_inputs(names)
    if lines is None:
        return 1

    forcePeriodic = False
    forceWhite = False
    if len(argv) > 3:
        a = argv[3]
        if a[:1] == 'P':
            forcePeriodic = True
            out("Will force periodic noise\n")
        elif a[:1] == 'W':
            forceWhite = True
            out("Will force white noise\n")
        else:
            out("Unknown argument '%s'\n" % a)
            return 1

    dat, vol, row = read_channels(lines)
    # only rename the file we plan to overwrite
    if not rename_all(names[:1], RENAME):
        return 1
    out("Imported %d rows\n" % row)

    # merge the second channel into the first one. Second channel /always/ gets
    # priority. Do not move volume, and do not overwrite noise flags.
    movedNotes = 0
    lostNotes = 0
    typeChanged = 0
    for idx in range(row):
        if not muted(dat[1][idx], vol[1][idx]):
            if (not muted(dat[0][idx], vol[0][idx])) and \
                    (dat[0][idx] & ~NOISE_FLAGS) != (dat[1][idx] & ~NOISE_FLAGS):
                # we will overwrite an existing note
                lostNotes += 1
            movedNotes += 1
            dat[0][idx] = (dat[0][idx] & NOISE_FLAGS) | (dat[1][idx] & ~NOISE_FLAGS)
            if forcePeriodic:
                if (dat[0][idx] & NOISE_PERIODIC) == 0:
                    dat[0][idx] |= NOISE_PERIODIC
                    typeChanged += 1
            elif forceWhite:
                if dat[0][idx] & NOISE_PERIODIC:
                    dat[0][idx] &= ~NOISE_PERIODIC
                    typeChanged += 1

    out("%d tones moved        (non-lossy)\n" % movedNotes)
    out("%d noise tones lost   (lossy)\n" % lostNotes)
    out("%d noise type changed (lossy)\n" % typeChanged)

    if not write_channel(names[0], dat[0], vol[0], row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
