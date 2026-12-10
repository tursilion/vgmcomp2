#!/usr/bin/env python3
"""cleardupes - clear duplicate notes from two channels."""

import sys
from vgmlib import out, open_inputs, read_channels, rename_all, write_channel, muted, atoi

RENAME = ".dupes.old"


def usage():
    out("cleardupes [-tol <n>] [-minrun <n>] [-keep|-newest] <chan1> <chan2>\n")
    out("Mutes channel 2 any time both channels have the same note.\n")
    out("If chan2 was louder, its volume is transfered to chan1.\n")
    out("-tol <n> - notes up to n counts apart are the same note (default 0 = exact).\n")
    out("           1-2 suits parts from different sources whose tuning differs slightly\n")
    out("           (FM vs PSG) - on the SN a near unison drifts slowly in and out of\n")
    out("           phase and cancels just like an exact one.\n")
    out("-minrun <n> - only clear where the notes match for n or more rows in a row\n")
    out("              (default 1). 3 or more leaves a vibrato note that briefly crosses a\n")
    out("              steady note alone - that is a deliberate sound, not a duplicate.\n")
    out("-keep - the note stays on the channel already playing it: a run of the same note is\n")
    out("        kept on chan2 when chan2 was holding it first (chan1 muted instead), and when\n")
    out("        the keeping channel stops while the other carries on with that note, the rest\n")
    out("        of it moves over too - a held note doesn't hop between channels (compresses\n")
    out("        better). Without it chan1 always wins.\n")
    out("-newest - the opposite of -keep: the channel that struck its note most recently keeps\n")
    out("        the doubled run (the other is muted for it and carries on after) - a short note\n")
    out("        struck on a long note's pitch keeps its attack, so a bass or riff under held\n")
    out("        chord samples (which play their root on the chip) keeps its rhythm.\n")
    out("Original files are renamed to " + RENAME + "\n")


def main(argv):
    out("VGMComp2 Duplicates Tool - v20201005 (Python)\n\n")

    tol = 0         # counts apart that still count as the same note
    minrun = 1      # matching rows in a row needed before they are cleared
    keep = False    # keep a doubled note on the channel already holding it
    newest = False  # give a doubled note to the channel that struck it last
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-tol' and arg + 1 < len(argv):
            arg += 1
            tol = max(0, atoi(argv[arg]))
        elif argv[arg] == '-keep':
            keep = True
        elif argv[arg] == '-newest':
            newest = True
        elif argv[arg] == '-minrun' and arg + 1 < len(argv):
            arg += 1
            minrun = max(1, atoi(argv[arg]))
        else:
            out("Unrecognized option '%s'\n" % argv[arg])
            return -1
        arg += 1

    if len(argv) - arg < 2:
        usage()
        return 1

    names = argv[arg:arg + 2]
    lines = open_inputs(names)
    if lines is None:
        return 1
    dat, vol, row = read_channels(lines)
    if not rename_all(names, RENAME):
        return 1
    out("Imported %d rows\n" % row)

    def same(idx):
        if tol == 0:
            return dat[0][idx] == dat[1][idx]
        # with a tolerance both rows must be sounding notes - a muted row has no pitch
        return (not muted(dat[0][idx], vol[0][idx])) and (not muted(dat[1][idx], vol[1][idx])) and \
            abs(dat[0][idx] - dat[1][idx]) <= tol

    def sounds(c, idx):
        return vol[c][idx] > 0 and not muted(dat[c][idx], vol[c][idx])

    def near(a, b):
        return abs((a & 0xffff) - (b & 0xffff)) <= tol

    def onset(c, idx):
        # the row this channel's current note started: back while it sounds at the same pitch
        # and isn't re-struck (a jump to over 1.5x the level)
        j = idx
        while j and sounds(c, j - 1) and near(dat[c][j - 1], dat[c][j]) and not vol[c][j] > vol[c][j - 1] * 1.5 + 16:
            j -= 1
        return j

    # handle the duplicate check
    chan2mutes = 0
    chan1vols = 0
    moved_to2 = 0       # -keep: doubled rows kept on chan2
    carried = 0         # -keep: rows of a note carried over to the keeping channel
    idx = 0
    while idx < row:
        if not same(idx):
            idx += 1
            continue
        end = idx
        while end < row and same(end):
            end += 1
        if end - idx >= minrun:
            win, lose = 0, 1
            if newest and onset(1, idx) > onset(0, idx):
                win, lose = 1, 0        # chan2 struck its note later
                moved_to2 += end - idx
            elif keep and idx and sounds(1, idx - 1) and near(dat[1][idx - 1], dat[1][idx]) and \
                    not (sounds(0, idx - 1) and near(dat[0][idx - 1], dat[0][idx])):
                win, lose = 1, 0        # chan2 was holding the note first
                moved_to2 += end - idx
            for j in range(idx, end):
                # notes are the same, check volume only
                if vol[lose][j] > vol[win][j]:
                    vol[win][j] = vol[lose][j]
                    chan1vols += win == 0
                vol[lose][j] = 0
                chan2mutes += lose == 1
            if keep:
                # the keeping channel stopped but the other carries on with the note: move the
                # rest of it over, as long as the keeping channel stays silent
                last = dat[win][end - 1]
                j = end
                while j < row and not sounds(win, j) and sounds(lose, j) and near(dat[lose][j], last):
                    dat[win][j], vol[win][j] = dat[lose][j], vol[lose][j]
                    vol[lose][j] = 0
                    last = dat[win][j]
                    carried += 1
                    j += 1
                end = max(end, j)
        idx = end

    out("%d volume updates to channel 1\n" % chan1vols)
    out("%d mutes on channel 2\n" % chan2mutes)
    if keep:
        out("%d doubled rows kept on channel 2 (it held the note first), %d rows carried over\n" % (moved_to2, carried))
    elif newest:
        out("%d doubled rows kept on channel 2 (it struck the note last)\n" % moved_to2)

    for idx in range(2):
        if not write_channel(names[idx], dat[idx], vol[idx], row):
            return 1

    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
