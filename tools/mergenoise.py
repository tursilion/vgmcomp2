#!/usr/bin/env python3
"""mergenoise - merge two noise channels into one by taking the loudest.
(could merge tone channels too, but that's less useful)"""

import sys
from vgmlib import out, open_inputs, read_channels, rename_all, write_channel, NOISE_TRIGGER

RENAME = ".merge.old"


def main(argv):
    out("VGMComp2 Noise Merge Tool - v20210707 (Python)\n\n")

    if len(argv) < 3:
        out("mergenoise <chan1> <chan2>\n")
        out("Merges chan2 into chan 1 by taking the louder of the two channels.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    names = argv[1:3]
    lines = open_inputs(names)
    if lines is None:
        return 1
    dat, vol, row = read_channels(lines)
    if not rename_all(names, RENAME):
        return 1
    out("Imported %d rows\n" % row)

    # for noise, mute can't be determined via frequency, only by volume
    # 1) if channel 2 is mute, do nothing
    # 2) if channel 1 is mute, merge channel 2
    # 3) merge channel 2 only if it's louder than channel 1
    movedNotes = 0
    overriddenNotes = 0
    for idx in range(row):
        if vol[1][idx] > 0:
            if vol[0][idx] == 0 or vol[1][idx] > vol[0][idx]:
                if vol[0][idx] == 0:
                    movedNotes += 1
                else:
                    overriddenNotes += 1
                vol[0][idx] = vol[1][idx]
                dat[0][idx] = dat[1][idx]
        # this is imperfect, but if the noise type changed, then force a retrigger
        if idx == 0 or (dat[0][idx - 1] & 0xfff) != (dat[0][idx] & 0xfff):
            dat[0][idx] |= NOISE_TRIGGER

    out("%d tones moved      (non-lossy)\n" % movedNotes)
    out("%d tones overridden (lossy)\n" % overriddenNotes)

    if not write_channel(names[0], dat[0], vol[0], row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
