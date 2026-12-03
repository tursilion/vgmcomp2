#!/usr/bin/env python3
"""arptones - arpeggio two tone channels into one.
(could arpeggio noise channels too, but that's less useful)"""

import sys
from vgmlib import out, open_inputs, read_channels, rename_all, write_channel, muted

RENAME = ".arp.old"


def main(argv):
    out("VGMComp2 Arpeggio Tool - v20201005 (Python)\n\n")

    if len(argv) < 3:
        out("arptones <chan1> <chan2>\n")
        out("Performs an arpeggio where appropriate of two channels.\n")
        out("chan2 is merged into chan1, alternating when conflicting.\n")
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

    # merge the second channel into the first one. Even lines, chan 1,
    # odd lines, chan 2, but only if one isn't muted. So..
    # 1) if channel 2 is mute, do nothing
    # 2) if channel 1 is mute, merge channel 2
    # 3) merge channel 2 only if it's an odd line
    movedNotes = 0
    arpedNotes = 0
    for idx in range(row):
        if not muted(dat[1][idx], vol[1][idx]):
            m0 = muted(dat[0][idx], vol[0][idx])
            if m0 or (idx & 1):
                if m0:
                    movedNotes += 1
                else:
                    arpedNotes += 1
                vol[0][idx] = vol[1][idx]
                dat[0][idx] = dat[1][idx]

    out("%d tones moved   (non-lossy)\n" % movedNotes)
    out("%d tones arped   (lossy)\n" % arpedNotes)

    if not write_channel(names[0], dat[0], vol[0], row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
