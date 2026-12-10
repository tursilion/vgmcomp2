# tunecheck.py - does a MOD sample really need its measured tuning? (ProTracker 4-channel MODs)
# usage: python tunecheck.py song.mod <bass channel 1-4> [ins=measured_tune ...]
#
# A composer tunes every sample by ear against the note data, so the periods as written are
# usually already in tune with each other - fractional tunings from sampletune / mod2psg
# -tunereport add their own measurement error (one lead came out a semitone sharp). This checks,
# per instrument, how consonant its notes are with the bass channel's note on the same row
# (interval classes 0,3,4,5,7,8,9) as written and transposed by each semitone. Only use a
# non-octave tuning when a transposition clearly beats "as written" AND the measured tune agrees
# (a sample really recorded at another note); otherwise round the measured tune to the nearest
# power of two. Drum instruments show up too - ignore them.
#
# Then, for each instrument, the % of its note rows under the SN floor (A2) and over B5 at tune
# factors 8 .. 0.25 (mod2psg: 2.0 = an octave down) - pick the octave that puts it in range.
import sys, math, collections

def main():
    if len(sys.argv) < 3:
        print(__doc__ or open(__file__).read().split('\nimport')[0]); return 1
    d = open(sys.argv[1], 'rb').read()
    bc = int(sys.argv[2]) - 1
    meas = {int(a.split('=')[0]): float(a.split('=')[1]) for a in sys.argv[3:]}
    order = list(d[952:952 + d[950]])
    held = [(0, 0)] * 4
    ivs = collections.defaultdict(collections.Counter)
    pers = collections.defaultdict(list)
    for p in order:
        for r in range(64):
            for c in range(4):
                b = d[1084 + p * 1024 + r * 16 + c * 4:][:4]
                ins = (b[0] & 0xf0) | (b[2] >> 4); per = ((b[0] & 0xf) << 8) | b[1]
                if per: held[c] = (per, ins or held[c][1])
            bp = held[bc][0]
            for c in range(4):
                per, ins = held[c]
                if not per: continue
                pers[ins].append(per)
                if c != bc and bp:
                    ivs[ins][round(12 * math.log2(bp / per)) % 12] += 1
    good = {0, 3, 4, 5, 7, 8, 9}
    print('consonance with channel %d (as written / best transposition):' % (bc + 1))
    for ins in sorted(ivs):
        st = ivs[ins]; t = sum(st.values())
        if t < 20: continue
        score = {s: 100 * sum(v for k, v in st.items() if (k - s) % 12 in good) // t for s in range(12)}
        best = max(score, key=lambda s: score[s])
        # best = s: the intervals fit when the instrument really sounds s semitones LOWER than written
        snd = -(best if best <= 6 else best - 12)
        verdict = 'as written' if score[0] >= score[best] - 10 else 'SOUNDS %+d SEMITONES? (tune x%.4f)' % (snd, 2 ** (-snd / 12))
        m = meas.get(ins)
        mt = (' measured %.4f = %+.0f cents from the nearest octave' % (m, 1200 * (math.log2(m) - round(math.log2(m))))) if m else ''
        print('  ins %2d: %3d%% as written, best %+3d: %3d%% -> %s%s' % (
            ins, score[0], best if best <= 6 else best - 12, score[best], verdict, mt))
    print('\n%% of note rows under A2 / over B5 by tune factor:')
    for ins in sorted(pers):
        ps = pers[ins]
        cells = []
        for k in (8, 4, 2, 1, 0.5, 0.25):
            f = [261.63 * 428 / p / k for p in ps]
            cells.append('%5s:%3d/%-3d' % (k, 100 * sum(x < 109 for x in f) // len(f), 100 * sum(x > 988 for x in f) // len(f)))
        print('  ins %2d  ' % ins + '  '.join(cells))
    return 0

if __name__ == '__main__':
    sys.exit(main())
