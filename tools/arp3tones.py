#!/usr/bin/env python3
"""arp3tones - arpeggio three tone channels into one.
(could arpeggio noise channels too, but that's less useful)"""

import sys
from vgmlib import out, open_inputs, read_channels, rename_all, write_channel, muted

RENAME = ".arp3.old"


def main(argv):
    out("VGMComp2 Arpeggio3 Tool - v20201005 (Python)\n\n")

    if len(argv) < 4:
        out("arptones <chan1> <chan2> <chan3>\n")
        out("Performs an arpeggio where appropriate of three channels.\n")
        out("chan3 and chan2 are merged into chan1, alternating when conflicting.\n")
        out("Original files are renamed to " + RENAME + "\n")
        return 1

    names = argv[1:4]
    lines = open_inputs(names)
    if lines is None:
        return 1
    dat, vol, row = read_channels(lines)
    if not rename_all(names, RENAME):
        return 1
    out("Imported %d rows\n" % row)

    # merge the second and third channel into the first one. Just a
    # straight alternate of the tones: Chan1, Chan2, Chan3, if active.
    movedNotes = 0
    arpedNotes = 0

    def m(ch, idx):
        return muted(dat[ch][idx], vol[ch][idx])

    def copy(ch, idx):
        vol[0][idx] = vol[ch][idx]
        dat[0][idx] = dat[ch][idx]

    for idx in range(row):
        cnt = (not m(0, idx)) + (not m(1, idx)) + (not m(2, idx))
        # if it's more than 1, then this is an arp, not a move
        phase = idx % 3
        if phase == 0:
            # preferred is 0 if there is a conflict
            if m(0, idx):
                # prefer 1 over 2
                if not m(1, idx):
                    copy(1, idx)
                    if cnt == 1:
                        movedNotes += 1
                elif not m(2, idx):
                    copy(2, idx)
                    if cnt == 1:
                        movedNotes += 1
        elif phase == 1:
            # preferred is 1 if there is a conflict
            if m(1, idx):
                # prefer 2 over 0
                if not m(2, idx):
                    copy(2, idx)
                    if cnt == 1:
                        movedNotes += 1
            else:
                copy(1, idx)
                if cnt == 1:
                    movedNotes += 1
        else:
            # preferred is 2 if there is a conflict
            if m(2, idx):
                # prefer 0 over 1
                if m(0, idx) and not m(1, idx):
                    copy(1, idx)
                    if cnt == 1:
                        movedNotes += 1
            else:
                copy(2, idx)
                if cnt == 1:
                    movedNotes += 1
        if cnt > 1:
            arpedNotes += 1

    out("%d tones moved   (non-lossy)\n" % movedNotes)
    out("%d tones arped   (lossy)\n" % arpedNotes)

    if not write_channel(names[0], dat[0], vol[0], row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
