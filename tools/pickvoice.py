#!/usr/bin/env python3
"""pickvoice - pick one voice (the top or bottom note) out of a chord part's channels.

A chord part (MIDI strings, organ, piano) imports as several channels - one per note slot -
and a note keeps its slot for its whole life, so the top note of the chord wanders between
the channels. pickvoice writes a new channel that follows one voice across them: on every
row the highest sounding note (the melody on top of the chords), or with -low the lowest
(the bass line under them). -rank picks an inner voice: 2 = the second note from the top
(from the bottom with -low) - the alto of a chorale. A note counts as sounding while its volume
is at least -minvol, so a released note's fading tail doesn't hold the voice over a new note.
-min/-max limit the notes counted to a counter range: a solo piano's left hand is the notes
below about C4 (-min 428), whatever the right hand is doing.
-sparse / -busy pick by activity instead of pitch: the sounding input with the fewest (most)
note starts in the surrounding -window rows. One instrument often plays a melody on one channel
and a fast riff or arpeggio on another (and a tracker bounces both between channels for stereo):
-sparse follows the melody wherever it is, -busy the riff."""

import sys
from vgmlib import out, open_inputs, read_channels, write_channel, muted, atoi


def usage():
    out("pickvoice [-low] [-rank <n> [-strict]] [-minvoices <n>] [-sparse|-busy [-window <rows>]] [-minvol <n>]\n")
    out("          [-min <counter>] [-max <counter>]\n")
    out("          <out> <in1> <in2> [...]\n")
    out("Writes the highest sounding note of the input channels on every row to a new file\n")
    out("(the inputs are not changed).\n")
    out("-low - the lowest sounding note instead (a bass line under chords).\n")
    out("-rank <n> - the n-th note from the top (from the bottom with -low) - an inner voice;\n")
    out("            rows with fewer notes sounding take the lowest (highest with -low) of them.\n")
    out("-minvol <n> - notes quieter than n (0-255) are not counted (default 16), so a\n")
    out("              decaying tail doesn't win over a new note. Higher values count only\n")
    out("              recently struck notes of a ringing piano (80: about the first second).\n")
    out("-strict - with -rank n, rows with fewer than n notes sounding are silent (a second part\n")
    out("          that rests when only the first plays, so the channel is free for a fill)\n")
    out("-minvoices <n> - rows with fewer than n notes sounding are silent: -low -minvoices 2 is the\n")
    out("          bottom of a chord only where there is a chord (a fill from the part another line\n")
    out("          takes the top of - with one note sounding both picks are the same note)\n")
    out("-sparse - the input with the fewest note starts nearby instead of the highest\n")
    out("          (a melody among fast riffs and arpeggios); ties go to the highest note\n")
    out("-busy - the input with the most note starts nearby (the riff or arpeggio)\n")
    out("-window <rows> - with -sparse/-busy, rows each side counted (default 60)\n")
    out("-min <counter> / -max <counter> - only notes with a counter in this range count\n")
    out("              (a bigger counter is a lower note): -min 428 = below C4, a piano's left hand.\n")


def main(argv):
    out("VGMComp2 Pick Voice Tool - v20261207 (Python)\n\n")

    low = False
    rank = 1
    activity = 0            # -1 sparse, +1 busy
    strict = False
    minvoices = 1
    window = 60
    minvol = 16
    cmin, cmax = 0, 0xffff
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-low':
            low = True
        elif argv[arg] == '-rank' and arg + 1 < len(argv):
            arg += 1
            rank = max(1, atoi(argv[arg]))
        elif argv[arg] in ('-min', '-max') and arg + 1 < len(argv):
            arg += 1
            if argv[arg - 1] == '-min':
                cmin = int(argv[arg], 0)
            else:
                cmax = int(argv[arg], 0)
        elif argv[arg] == '-minvoices' and arg + 1 < len(argv):
            arg += 1
            minvoices = max(1, atoi(argv[arg]))
        elif argv[arg] == '-strict':
            strict = True
        elif argv[arg] in ('-sparse', '-busy'):
            activity = -1 if argv[arg] == '-sparse' else 1
        elif argv[arg] == '-window' and arg + 1 < len(argv):
            arg += 1
            window = max(1, atoi(argv[arg]))
        elif argv[arg] == '-minvol' and arg + 1 < len(argv):
            arg += 1
            minvol = max(1, atoi(argv[arg]))
        else:
            out("Unrecognized option '%s'\n" % argv[arg])
            return -1
        arg += 1

    if len(argv) - arg < 3:
        usage()
        return 1

    outname = argv[arg]
    names = argv[arg + 1:]
    lines = open_inputs(names)
    if lines is None:
        return 1
    dat, vol, row = read_channels(lines)
    out("Imported %d rows from %d channels\n" % (row, len(names)))

    od, ov = [0] * row, [0] * row
    picked = [0] * len(names)
    if activity:
        # note starts per input: sounding after silence, a pitch step over a quarter tone (3%), or
        # a jump to over 1.5x the level (a re-strike); counted in a +-window around each row
        cum = []
        for c in range(len(names)):
            acc, run = [0], 0
            for idx in range(row):
                f, v = dat[c][idx] & 0xffff, vol[c][idx]
                pf, pv = (dat[c][idx - 1] & 0xffff, vol[c][idx - 1]) if idx else (0, 0)
                on = v >= minvol and not muted(dat[c][idx], v) and (
                    pv < minvol or (f and pf and abs(f - pf) > 0.03 * min(f, pf)) or v > pv * 1.5 + 16)
                run += on
                acc.append(run)
            cum.append(acc)
        def starts(c, idx):
            return cum[c][min(row, idx + window + 1)] - cum[c][max(0, idx - window)]
    for idx in range(row):
        # the sounding notes ordered from the top (a higher note has a smaller counter), or from
        # the bottom with -low; the rank-th one, or the last when fewer are sounding
        live = [c for c in range(len(names)) if not muted(dat[c][idx], vol[c][idx]) and vol[c][idx] >= minvol
                and cmin <= (dat[c][idx] & 0xffff) <= cmax]
        live.sort(key=lambda c: dat[c][idx] & 0xffff, reverse=low)
        if activity:
            live.sort(key=lambda c: activity * -starts(c, idx))      # stable: ties keep pitch order
        few = 0 < len(live) < minvoices
        best = live[min(rank, len(live)) - 1] if live and not few and (len(live) >= rank or not strict) else -1
        if best < 0 and not (strict and live) and not few:
            # nothing loud enough: keep the quiet remains of the voice we followed
            for c in range(len(names)):
                if not muted(dat[c][idx], vol[c][idx]) and idx and (dat[c][idx] & 0xffff) == (od[idx - 1] & 0xffff) \
                        and cmin <= (dat[c][idx] & 0xffff) <= cmax:
                    best = c
                    break
        if best >= 0:
            od[idx], ov[idx] = dat[best][idx], vol[best][idx]
            picked[best] += 1
        elif idx:
            od[idx] = od[idx - 1]       # silent row: keep the last pitch, volume 0

    out("%s voice rows taken from each input: %s\n" % ((('sparsest' if activity < 0 else 'busiest') if activity else
                                                          'lowest' if low else 'highest') + ('' if rank == 1 else ' rank %d' % rank),
                                                         ', '.join(map(str, picked))))
    if not write_channel(outname, od, ov, row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
