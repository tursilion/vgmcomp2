#!/usr/bin/env python3
"""nesloop - finds where a frame-locked song (an NSF render, or any VGM rip of a driver that runs on
the video frame) repeats or ends, and optionally cuts it to one pass."""

import sys
import math
import collections
from vgmlib import out, parse_song_name, load_song, rename_song, write_song

RENAME = ".nesloop.old"

# SN volume for each attenuation step, to compare volumes the way the ear does
SNV = [254, 202, 160, 128, 100, 80, 64, 50, 40, 32, 24, 20, 16, 12, 10, 0]


def rowkey(f, v):
    return (f & 0xffff if v else 0, v)


def notekey(f, v, noise):
    # the nearest semitone and attenuation step - a vibrato whose steps alternate 2 and 3 frames
    # repeats musically but not frame for frame
    if not v:
        return (0, 0)
    a = min(range(16), key=lambda i: abs(SNV[i] - v))
    c = f & 0xffff
    if noise or not c:
        return (c, a)
    return (round(12 * math.log2(111860.8 / c / 261.63)), a)


def confirm(p, hz):
    # rows the repeat must hold past the first pass: one period (up to 30s), never under 10s - a
    # short period "confirmed" for a couple of seconds at the end of the render is a held note or a
    # vamp, not a loop
    return max(min(p, 30 * hz), 10 * hz)


def first_mismatch_end(rows, p):
    # the loop can only start after the last row that differs from the row one period later
    for r in range(len(rows) - p - 1, -1, -1):
        if rows[r] != rows[r + p]:
            return r + 1
    return 0


def find_exact(chans, n, hz):
    rows = [tuple(rowkey(c.dat[r], c.vol[r]) for c in chans) for r in range(n)]
    snd = [r for r in range(n) if any(v for f, v in rows[r])]
    if not snd:
        return ('silent',)
    if n - 1 - snd[-1] >= 2 * hz:
        return ('end', snd[-1] + 1)
    best = None
    for p in range(hz // 2, n - 30 * hz + 1):
        s = first_mismatch_end(rows, p)
        if s + p + confirm(p, hz) <= n:
            # a period of only silence (a song that stops, then idles) is an end
            if not any(any(v for f, v in rows[r]) for r in range(s, s + p)):
                cand = ('end', s)
            else:
                cand = ('loop', s, p)
            # the earliest start wins: a vamp at the end of a long song also repeats, from late on
            if best is None or s < best[1]:
                best = cand
            if s == 0:
                break
    return best or ('none',)


def events(c, n):
    ev, prev = [], None
    for r in range(n):
        k = notekey(c.dat[r], c.vol[r], c.isNoise)
        if k != prev and c.vol[r]:
            ev.append((r, k[0]))
        prev = k
    return ev


def find_jitter(chans, n, hz, tol):
    # notes of every channel must find the same note within +-tol frames one period later (a tempo
    # that is not a whole number of frames); candidate periods from the gaps between equal notes
    evs = [e for e in (events(c, n) for c in chans) if len(e) > 8]
    if not evs:
        return None
    hist = collections.Counter()
    for e in evs:
        byk = collections.defaultdict(list)
        for t, k in e:
            byk[k].append(t)
        for ts in byk.values():
            for i in range(len(ts)):
                for j in range(i + 1, len(ts)):
                    d = ts[j] - ts[i]
                    if d > n - 30 * hz:
                        break
                    if d >= hz:
                        hist[d // 4] += 1
    cands = sorted({b * 4 + o for b, _ in hist.most_common(40) for o in range(4)})
    best = None
    for p in cands:
        unmatched = []
        tot = 0
        for e in evs:
            at = collections.defaultdict(set)
            for t, k in e:
                at[t].add(k)
            for t, k in e:
                if t + p + tol >= n:
                    break
                tot += 1
                if not any(k in at.get(t + p + d, ()) for d in range(-tol, tol + 1)):
                    unmatched.append(t)
        # a few isolated misses (start-up writes, one note that differs in the first pass) don't
        # move the loop start
        unmatched.sort()
        slack = max(2, int(0.003 * tot))
        s = unmatched[-(slack + 1)] + 1 if len(unmatched) > slack else 0
        if tot and s + p + confirm(p, hz) <= n:
            if best is None or (s, p) < best:
                best = (s, p)
    return ('loop',) + best if best else None


def chan_period(c, n, hz):
    rows = [rowkey(c.dat[r], c.vol[r]) for r in range(n)]
    if not any(v for f, v in rows):
        return None
    for p in range(hz // 2, n - 30 * hz + 1):
        s = first_mismatch_end(rows, p)
        if s + p + confirm(p, hz) <= n:
            return (s, p)
    return None


def main(argv):
    out("VGMComp2 NES Loop Finder - v20261212 (Python)\n\n")

    if len(argv) < 2:
        out("nesloop [-q] [-jitter <n>] [-cut] <song>\n")
        out("Finds where a song repeats (or ends) so one pass can be kept. Made for NSF renders\n")
        out("(nsf2vgm + vgm_nes2psg), it works for any song whose driver runs on the video frame.\n")
        out("Render longer than two passes (240 seconds covers loops up to about 2 minutes).\n")
        out("The loop is the earliest start S and the shortest period P where every channel at\n")
        out("row r equals row r+P to the end of the render, confirmed for at least one period\n")
        out("(up to 30 seconds, never under 10 seconds). A song that falls silent for 2 seconds\n")
        out("to the end of the render ends after its last sounding row.\n")
        out("-q - quiet verbose output\n")
        out("-jitter <n> - if no exact repeat is found, match notes within +-n rows instead\n")
        out("              (default 3, 0 = off). Some drivers run a tempo that is not a whole\n")
        out("              number of frames, or a vibrato whose phase drifts, so notes repeat a\n")
        out("              frame or two early or late.\n")
        out("-cut - truncate every channel at the end of one pass (originals are renamed to\n")
        out("       " + RENAME + ")\n")
        out("song - pass in the entire name of ONE channel, the entire song will be found.\n")
        out("Prints 'loop <start row> <period>', 'end <row>' or 'none'.\n")
        return 1

    verbose = True
    tol = 3
    cut = False
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        if argv[arg] == '-q':
            verbose = False
        elif argv[arg] == '-jitter' and arg + 1 < len(argv):
            arg += 1
            tol = int(argv[arg])
        elif argv[arg] == '-cut':
            cut = True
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
    chans = load_song(prefix, hz, (lambda i, f: out("Opened %s\n" % f)) if verbose else None)
    if chans is None:
        return -1
    if not chans:
        out("No channels found!\n")
        return -1
    n = len(chans[0].dat)

    res = find_exact(chans, n, hz)
    how = 'exact'
    if res[0] == 'none' and tol > 0:
        jl = find_jitter(chans, n, hz, tol)
        if jl:
            res, how = jl, 'notes within +-%d rows' % tol

    if res[0] == 'silent':
        out("Song is silent.\n")
        out("none\n")
        return 2
    if res[0] == 'none':
        out("No loop or end found in %d rows (%.1fs).\n" % (n, n / hz))
        if verbose:
            for c in chans:
                cp = chan_period(c, n, hz)
                out("  %s: %s\n" % (c.filename(prefix, hz),
                    'repeats every %d rows from row %d' % (cp[1], cp[0]) if cp else 'no repeat'))
            out("Channels repeating on their own periods loop as a whole only after a longer time -\n")
            out("render longer, or the song may not loop.\n")
        out("none\n")
        return 2

    if res[0] == 'loop':
        end = res[1] + res[2]
        out("Loop starts at row %d (%.1fs), period %d rows (%.1fs) - %s\n" % (res[1], res[1] / hz, res[2], res[2] / hz, how))
        out("One pass is %d rows (%.1fs)\n" % (end, end / hz))
    else:
        end = res[1]
        out("Song ends at row %d (%.1fs)\n" % (end, end / hz))
    out(' '.join(map(str, res)) + "\n")

    if cut:
        if not rename_song(chans, prefix, hz, RENAME):
            return -1
        if not write_song(chans, prefix, hz, end):
            return -1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
