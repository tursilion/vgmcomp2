#!/usr/bin/env python3
"""smoothvolume - performs a smoothing function on the volume channel of a file.
Useful for noisy converters like mod2psg."""

import sys
from vgmlib import out, cint
from vgmlib.single import skip_dash_args, load_single, save_single

RENAME = ".smooth.old"
MODE_AVERAGE, MODE_HERMITE, MODE_CUBIC = range(3)


def main(argv):
    out("VGMComp2 Volume Smoothing Tool - v20200919 (Python)\n\n")

    if len(argv) < 2:
        out("smoothvolume [-hermite|-cubic|-notes [-window <n>] [-restrike]] <channel input>\n")
        out("Performs a smoothing function on the volume component.\n")
        out("Original file is renamed to " + RENAME + "\n")
        out("-hermite - Use a Hermite interpolation instead of average\n")
        out("-cubic - use a cubic interpolation instead of average\n")
        out("-notes - average within each note only (a run of sounding rows on one frequency;\n")
        out("         steps under a quarter tone - vibrato, slides - continue the note):\n")
        out("         rests stay silent, nothing leaks across a note change, the attack row is\n")
        out("         kept (a jump to over twice the level is a re-strike). For sampled sources\n")
        out("         (mod2psg) whose volume ripples row to row.\n")
        out("-window <n> - with -notes, rows averaged (odd, default 5)\n")
        out("-restrike - with -notes, a one row dip to under half right before a re-strike of the\n")
        out("         same note (mod2psg -restrike) is kept, not averaged away\n")
        return 1

    opts = {'mode': MODE_AVERAGE, 'notes': False, 'window': 5, 'want': False, 'restrike': False}

    def opt(a):
        if opts['want']:
            opts['want'] = False
            opts['window'] = max(1, int(a)) | 1
            return None
        if a == '-notes':
            opts['notes'] = True
        elif a == '-window':
            opts['want'] = True
        elif a == '-restrike':
            opts['restrike'] = True
        elif a == '-hermite':
            opts['mode'] = MODE_HERMITE
            out("Using Hermite interpolation\n")
        elif a == '-cubic':
            opts['mode'] = MODE_CUBIC
            out("Using Cubic interpolation\n")
        return None

    # -window takes a value: let skip_dash_args see it as an option-like argument
    argv = [a if i == 0 or argv[i - 1] != '-window' else '-' + a for i, a in enumerate(argv)]

    def opt2(a):
        return opt(a[1:] if opts['want'] else a)

    arg, rc = skip_dash_args(argv, 1, opt2)
    if rc is not None:
        return rc
    mode = opts['mode']

    r = load_single(argv, arg, RENAME)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    out("Imported %d rows\n" % row)

    if opts['notes']:
        # within-note moving average: rests and note changes are boundaries, the first row of
        # each note (the attack) keeps its level
        half = opts['window'] // 2

        def samenote(a, b):
            a, b = a & 0xffff, b & 0xffff
            return a == b or (a and b and abs(a - b) <= 0.03 * min(a, b))
        orig = list(vol)
        changed = 0
        idx = 0
        while idx < row:
            if orig[idx] == 0:
                idx += 1
                continue
            end = idx
            # vibrato and slides stay one note: a step under a quarter tone from the previous row
            # (3%) continues it
            # a jump to over twice the level (and 24+ up) is a re-strike of the same note
            # -restrike: a one row drop to under half with a re-strike after it (mod2psg -restrike)
            # is a note boundary too - the dip is kept, not averaged away
            while end + 1 < row and orig[end + 1] and samenote(dat[end], dat[end + 1]) and \
                    not (orig[end + 1] > 2 * orig[end] and orig[end + 1] >= orig[end] + 24) and \
                    not (opts['restrike'] and end + 2 < row and 2 * orig[end + 1] < orig[end] and orig[end + 2] > 2 * orig[end + 1]
                         and orig[end + 2] >= orig[end + 1] + 24 and samenote(dat[end + 1], dat[end + 2])):
                end += 1
            for k in range(idx + 1, end + 1):
                a, b = max(idx + 1, k - half), min(end, k + half)
                v = cint(sum(orig[a:b + 1]) / (b - a + 1) + 0.5)
                v = max(1, min(255, v))
                if v != vol[k]:
                    vol[k] = v
                    changed += 1
            idx = end + 1
        out("%d volumes updated\n" % changed)
        return save_single(name, dat, vol, row)

    # just process the volume through the smoothing function. Note this skips
    # the first 2 and last 2 samples, so make sure it starts and ends at zero.
    # Muting rather than changing length because accidentally changing only
    # one channel is bad
    if vol[0] != 0 or vol[1] != 0:
        out("Warning: Channel does not start at 0 volume, muting start\n")
        vol[0] = 0
        vol[1] = 0
    if vol[row - 1] != 0 or vol[row - 2] != 0:
        out("Warning: Channel does not end at 0 volume, muting end\n")
        vol[row - 1] = 0
        vol[row - 2] = 0

    changed = 0
    clipped = 0
    V = vol
    for idx in range(2, row - 2):
        oldVol = V[idx]
        if mode == MODE_HERMITE:
            # a Hermite interpolation curve, idx == x2
            c0 = float(V[idx - 1])
            c1 = 0.5 * (V[idx] - V[idx - 2])
            c2 = V[idx - 2] - (2.5 * V[idx - 1]) + (2 * V[idx]) - (0.5 * V[idx + 1])
            c3 = (0.5 * (V[idx + 1] - V[idx - 2])) + (1.5 * (V[idx - 1] - V[idx]))
            # take from 0.5 between x1 and x2
            V[idx] = cint((((((c3 * .5) + c2) * .5) + c1) * .5) + c0 + 0.5)
        elif mode == MODE_CUBIC:
            # cubic interpolation idx == x2
            a0 = float(V[idx + 1] - V[idx] - V[idx - 2] + V[idx])
            a1 = V[idx - 2] - V[idx - 1] - a0
            a2 = float(V[idx] - V[idx - 2])
            a3 = float(V[idx - 1])
            t = 0.5
            V[idx] = cint(0.5 + ((a0 * (t * t * t)) + (a1 * (t * t)) + (a2 * t) + a3))
        else:
            # average of three points
            avg = (V[idx - 1] + V[idx] + V[idx + 1]) / 3.0
            V[idx] = cint(avg + 0.5)
        if V[idx] > 255:
            clipped += 1
            V[idx] = 255
        if V[idx] < 0:
            clipped += 1
            V[idx] = 0
        if V[idx] != oldVol:
            changed += 1
    out("%d volumes updated\n" % changed)
    out("%d volumes clipped\n" % clipped)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
