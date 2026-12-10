# foldoctave.py - move out-of-range notes by whole octaves until they fit, keeping the pitch class
# usage: python foldoctave.py <max counter> [-min <min counter>] [-clip <cents>] [-spans <a-b,...>] [-phrase <rows> [-leap <semitones>]] <channel file>
#   max counter: SN 0x3ff, AY 0xfff (notes with a larger counter are too LOW - folded up)
#   -min:        smallest counter allowed (notes below are too HIGH - folded down);
#                for SID output use about 29 (0x1d)
#   -phrase:     move whole phrases instead of single notes: a phrase is a run of sounding rows
#                with no rest of <rows> or more. A phrase with notes out of range moves by whole
#                octaves as a unit when all of it then fits (a melody dipping under the floor
#                keeps its shape instead of a few notes jumping an octave); otherwise its notes
#                fold one by one as without -phrase.
#   -leap:       with -phrase: move only the part of a phrase joined to the out-of-range notes by
#                steps smaller than <semitones> (7 suits most lines), not all of it - a lead playing
#                for minutes without a rest is one phrase, and one low note would move all of it.
#                The moved part ends at a leap, which the move makes smaller.
#   -spans:      row ranges (first-end, end exclusive, comma separated) each moved by whole
#                octaves as a unit when that brings all of it into range - e.g. a MOD's pattern
#                positions: a bass bouncing octaves with no rest keeps its shape in every pattern
#                and only the patterns that dip under the floor move. Applied first; what is still
#                out of range is handled by -phrase / note by note.
#   -clip:       <cents> - notes at most this far past a limit clamp to it first (a bass note 4
#                counts under the SN floor is 7 cents flat of it; an octave up landed it on the
#                riff and lead and the parts merged into one tone); a phrase / span moved by octaves
#                fits when it lands this close (and clamps)
# Counters are in the 60hz file units (SN shift counts) for every chip.
# cliptones clamps to the limit instead, which changes the note; this keeps the pitch class.
# Only rows with volume are changed. Original file is renamed with .fold.old extension.
import sys, os, math
args = sys.argv[1:]
minc = 1
phrase = 0
leap = 0
spans = []
if '-min' in args:
    i = args.index('-min'); minc = int(args[i + 1], 0); del args[i:i + 2]
if '-phrase' in args:
    i = args.index('-phrase'); phrase = int(args[i + 1], 0); del args[i:i + 2]
if '-leap' in args:
    i = args.index('-leap'); leap = float(args[i + 1]); del args[i:i + 2]
if '-spans' in args:
    i = args.index('-spans')
    spans = [tuple(int(x) for x in p.split('-')) for p in args[i + 1].split(',') if p]
    del args[i:i + 2]
clip = 0
if '-clip' in args:
    i = args.index('-clip'); clip = float(args[i + 1]); del args[i:i + 2]
maxc, fn = int(args[0], 0), args[1]
rows = [l.strip().split(',') for l in open(fn)]
cnts = [int(f, 0) for f, v in rows]
vols = [int(v, 0) for f, v in rows]
clipped = 0
maxl, minl = maxc * 2 ** (clip / 1200), minc / 2 ** (clip / 1200)   # a moved phrase this close fits
if clip:
    for j, c in enumerate(cnts):
        cnt = c & 0xffff
        if vols[j] and cnt:
            if maxc < cnt <= maxc * 2 ** (clip / 1200):
                cnts[j] = (c & 0xffff0000) | maxc; clipped += 1
            elif minc / 2 ** (clip / 1200) <= cnt < minc:
                cnts[j] = (c & 0xffff0000) | minc; clipped += 1
os.replace(fn, fn + '.fold.old')
up = down = moved = 0
done = [False] * len(rows)
def movespan(r, e):
    """move rows r..e-1 by whole octaves as a unit when that brings all of them into range"""
    notes = [cnts[j] & 0xffff for j in range(r, e) if vols[j] and cnts[j] & 0xffff]
    lo, hi = max(notes), min(notes)        # lowest note = largest counter
    k = 0
    if lo > maxl:
        while lo > maxl and hi >= 2 * minl:
            lo, hi, k = lo / 2, hi / 2, k + 1
        ok = lo <= maxl
    elif hi < minl:
        while hi < minl and lo * 2 <= maxl:
            lo, hi, k = lo * 2, hi * 2, k - 1
        ok = hi >= minl
    else:
        ok = False
    if not (ok and k): return 0
    for j in range(r, e):
        if vols[j] and cnts[j] & 0xffff:
            c = cnts[j] & 0xffff
            c = (c + (1 << k) - 1) >> k if k > 0 else c << -k
            c = min(maxc, max(minc, c))    # within -clip of a limit
            cnts[j] = (cnts[j] & 0xffff0000) | c
            done[j] = True
    return 1
for a, b in spans:
    if any(vols[j] and cnts[j] & 0xffff for j in range(a, min(b, len(rows)))):
        moved += movespan(a, min(b, len(rows)))
if phrase:
    n, r = len(rows), 0
    while r < n:
        if not (vols[r] and cnts[r] & 0xffff):
            r += 1
            continue
        e, gap = r, 0
        while e < n and gap < phrase:
            gap = 0 if (vols[e] and cnts[e] & 0xffff) else gap + 1
            e += 1
        e -= gap
        if leap:
            # notes of the phrase: runs of rows on one pitch (to the nearest semitone)
            nts = []
            for j in range(r, e):
                c = cnts[j] & 0xffff
                if not (vols[j] and c): continue
                s = round(12 * math.log2(c))
                if nts and nts[-1][2] == s and nts[-1][1] == j: nts[-1][1] = j + 1
                else: nts.append([j, j + 1, s])
            out = [c > maxc or c < minc for c in (cnts[a] & 0xffff for a, b, s in nts)]
            k = 0
            while k < len(nts):
                if not out[k] or done[nts[k][0]]:
                    k += 1
                    continue
                a = b = k
                while a > 0 and abs(nts[a - 1][2] - nts[a][2]) < leap: a -= 1
                while b + 1 < len(nts) and abs(nts[b + 1][2] - nts[b][2]) < leap: b += 1
                moved += movespan(nts[a][0], nts[b][1])
                k = b + 1
        else:
            moved += movespan(r, e)
        r = e
with open(fn, 'w', newline='\r\n') as fp:
    for j, (f, v) in enumerate(rows):
        c = cnts[j]
        flags, cnt = c & 0xffff0000, c & 0xffff
        if vols[j] > 0 and cnt and not done[j]:
            if cnt > maxc:
                while cnt > maxc: cnt = (cnt + 1) // 2
                up += 1
            elif cnt < minc:
                while cnt < minc: cnt *= 2
                down += 1
        fp.write('0x%08X,%s\n' % (flags | cnt, v))
print('%d notes folded up, %d folded down into range' % (up, down) +
      (', %d phrases moved as a whole' % moved if phrase or spans else '') +
      (', %d rows clamped to the limit' % clipped if clip else ''))
