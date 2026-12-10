# splicevoice.py - place voice2psg renderings of MOD voice samples at their trigger points
# usage: python splicevoice.py [-newest] [-tones n] [-drop ins@first-end,...] <mod> <voicedir> <rows> <voice ins list> <peak> <outprefix>
# Reads voicedir/vNN_PER.wav_tonXX.60hz (two tone channels, from voice2psg -channels 2) and
# an optional _noiXX.60hz (from voice2psg_proto.py -noise, or noise-only from drums2noise_proto.py), walks the MOD note/volume events,
# and writes <outprefix>_ton00.60hz / _ton01.60hz (and _noi02.60hz if any phrase had noise;
# with -tones 3 _ton00-02 and _noi03)
# with the voice phrases placed at the correct rows. A new note on the channel cuts the voice (as in the MOD).
# Each phrase is normalized to 'peak' (tones and noise together) then scaled by the MOD
# channel volume (0-64).
# If two voices overlap, the louder one wins (ties go to the newest trigger).
# -newest: a newer trigger cuts any older voice still playing, on every channel, from the row
# it becomes audible - a silent voice doesn't count (an echo triggered at volume 0 and raised
# for its last word cuts in only then) - two phrases
# mixed frame by frame (each needs both tone channels and the noise) are nonsense. Voices
# triggered on the same row (Amiga stereo doubling) still go to the louder.
# -drop ins@first-end,...: leave out that instrument's phrases triggered in those rows (a badly
# converted clip in a busy spot) - they cut nothing.
import sys, os, glob

def walk(path):
    d = open(path, 'rb').read()
    order = list(d[952:952+d[950]])
    vols = [d[20+i*30+25] for i in range(31)]
    speed, tempo, frame, out = 6, 125, 0.0, []
    for p in order:
        for r in range(64):
            brk, cells = False, []
            for c in range(4):
                b = d[1084+p*1024+r*16+c*4:][:4]
                ins = (b[0]&0xf0)|(b[2]>>4); per = ((b[0]&0xf)<<8)|b[1]; e = b[2]&0xf; ep = b[3]
                cells.append((c, ins, per, e, ep))
                if e == 0xf:
                    if 0 < ep < 32: speed = ep
                    elif ep >= 32: tempo = ep
                if e in (0xb, 0xd): brk = True
            for cell in cells: out.append((int(frame),) + cell)
            frame += speed*2.5/tempo*60
            if brk: break
    return out, vols

def load(fn):
    return [tuple(int(x, 0) for x in l.strip().split(',')) for l in open(fn)]

newest = '-newest' in sys.argv
args = [a for a in sys.argv if a != '-newest']
NT = 2          # tone channels per phrase (-tones 3: voice2psg -channels 3, e.g. a whole sampled song)
if '-tones' in args:
    k = args.index('-tones'); NT = int(args[k + 1]); del args[k:k + 2]
drop = []
if '-drop' in args:
    k = args.index('-drop')
    for x in args[k + 1].split(','):
        i, span = x.split('@')
        drop.append((int(i),) + tuple(map(int, span.split('-'))))
    del args[k:k + 2]
mod, vdir, rows, voices, peak, outp = args[1], args[2], int(args[3]), \
    set(map(int, args[4].split(','))), float(args[5]), args[6]
ev, defvol = walk(mod)

cache = {}
def phrase(ins, per):
    k = (ins, per)
    if k not in cache:
        base = os.path.join(vdir, 'v%02d_%d.wav' % k)
        tones = [load(f) for f in sorted(glob.glob(base+'_ton??.60hz'))][:NT]
        nf = sorted(glob.glob(base+'_noi??.60hz'))
        noise = load(nf[0]) if nf else None
        n = len(tones[0]) if tones else len(noise)
        while len(tones) < NT: tones.append([(0, 0)]*n)
        if noise is None: noise = [(0, 0)]*n
        # voice2psg output starts with silence - skip it so retriggers don't leave a gap
        lead = 0
        while lead < n and all(t[lead][1] == 0 for t in tones+[noise]): lead += 1
        ts = [t[lead:] for t in tones] + [noise[lead:]]
        # normalize tones and noise together so the analyzer's tone/noise balance is kept
        m = max(max(v for f, v in t) for t in ts) or 1
        cache[k] = (ts, peak/m)
    return cache[k]

# per MOD channel: list of (start, end, ins, per, [(frame, vol)...]) segments
segs = []
state = [None]*4      # current voice segment per channel
lastins = [0]*4
for f, c, ins, per, e, ep in ev:
    if ins: lastins[c] = ins
    if per:
        if state[c]: state[c]['end'] = f; state[c] = None
        i = lastins[c]
        if i in voices:
            state[c] = {'start': f, 'end': rows, 'ins': i, 'per': per,
                        'vols': [(f, ep if e == 0xc else defvol[i-1])]}
            segs.append(state[c])
    elif state[c]:
        if e == 0xc: state[c]['vols'].append((f, ep))
        elif ins: state[c]['vols'].append((f, defvol[ins-1]))

segs = [s for s in segs if not any(s['ins'] == i and a <= s['start'] < b for i, a, b in drop)]
for s in segs:
    # the row a phrase becomes audible: a trigger at volume 0 brought up later (an echo that
    # only lets its last word through) takes over from there, not from its trigger
    s['aud'] = next((max(f, s['start']) for f, v in s['vols'] if v > 0 and f < s['end']), None)
if newest:
    starts = sorted(set(s['aud'] for s in segs if s['aud'] is not None))
    for s in segs:
        later = [t for t in starts if t > (s['aud'] if s['aud'] is not None else s['start'])]
        if later: s['end'] = min(s['end'], later[0])
out = [[(0, 0)]*rows for _ in range(NT + 1)]
owner = [None]*rows
for s in segs:
    ts, norm = phrase(s['ins'], s['per'])
    vi = 0
    if s['aud'] is None: continue
    for r in range(s['aud'] if newest else s['start'], min(s['end'], rows, s['start']+len(ts[0]))):
        while vi+1 < len(s['vols']) and s['vols'][vi+1][0] <= r: vi += 1
        mv = min(s['vols'][vi][1], 64)/64.0
        k = r - s['start']
        cur = owner[r]
        if cur is not None and cur[0] > mv: continue   # louder voice already here
        owner[r] = (mv, s['start'])
        for ch, src in enumerate(ts):
            fr, v = src[k]
            out[ch][r] = (fr, min(255, int(v*norm*mv + 0.5)) if (fr & 0xffff) else 0)

for ch in range(NT + 1):
    if ch == NT and not any(v for f, v in out[NT]): continue
    with open('%s_%s%02d.60hz' % (outp, 'noi' if ch == NT else 'ton', ch), 'w', newline='\r\n') as fp:
        for fr, v in out[ch]:
            fp.write('0x%08X,0x%02X\n' % (fr, v))
print('%d voice segments placed, %d rows with voice' % (len(segs), sum(1 for o in owner if o)))
