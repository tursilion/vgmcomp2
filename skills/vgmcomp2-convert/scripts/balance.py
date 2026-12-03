# balance.py - set part levels by how prominent each part SOUNDS, melody on top
# usage: python balance.py [-targets <third dB>,<bass dB>] [-melody 185] <melody.60hz> <third.60hz> [<bass.60hz>]
#   defaults: third part -6dB, bass -3dB under the melody (perceived). Files are rewritten in
#   place; originals are renamed to .bal.old.
#
# Raw levels lie: a backing part at the same raw level as the melody fights it for attention.
# Perceived prominence of a part relative to the melody, in dB:
#   raw level difference (mean linear volume of sounding rows)
#   + 1.2 dB per octave above the melody (clamped +-5) - the ear is more sensitive higher up,
#     and low SN squares read thin, so a bass can sit higher numerically than a harmony
#   + 1.5 dB if it is busy (onsets/sec > 1.3x the melody's and > 4/s) - arps/fast figures pull attention
#   + 1 dB if it sustains clearly more than the melody (duty > melody + 0.2) - pads mask the lead
# Each backing part gets the gain that puts it at its target; boosts are capped at +2dB (never
# push backing up), cuts at -12dB. Then the whole song is scaled so the melody's sounding rows
# average -melody (linear 0-255, default 185 = about SN attenuation 1-2); peaks cap at 255.
# Measure on the part's own notes: if you filled rests of a channel with another part, run this
# BEFORE the fill, or the fill's quiet rows drag the averages down.
# On TF3 (Genesis) this made "a world of difference" compared with raw/peak-normalized levels.
import sys, os, math

def load(fn):
    return [[int(x, 0) for x in l.strip().split(',')] for l in open(fn) if l.strip()]

def snd(r):
    return r[1] >= 12 and 0 < (r[0] & 0xffff) < 0xfff

def stats(t):
    s = [r for r in t if snd(r)]
    if not s:
        return None
    lvl = 20 * math.log10(sum(r[1] for r in s) / len(s))
    notes = sorted(69 + 12 * math.log2(111860.8 / (r[0] & 0xffff) / 440) for r in s)
    ons = sum(1 for i in range(1, len(t)) if snd(t[i]) and
              (not snd(t[i - 1]) or t[i][0] != t[i - 1][0] or t[i][1] > t[i - 1][1] + 6))
    return lvl, notes[len(notes) // 2], ons / (len(s) / 60), len(s) / len(t)

a = sys.argv[1:]
targets, mel = [-6.0, -3.0], 185.0
if '-targets' in a:
    i = a.index('-targets'); targets = [float(x) for x in a[i + 1].split(',')]; del a[i:i + 2]
if '-melody' in a:
    i = a.index('-melody'); mel = float(a[i + 1]); del a[i:i + 2]
if len(a) < 2:
    sys.exit('usage: python balance.py [-targets third,bass] [-melody 185] melody.60hz third.60hz [bass.60hz]')
data = [load(f) for f in a]
st = [stats(t) for t in data]
m = st[0]
for i in range(1, len(data)):
    if not st[i]:
        continue
    lvl, note, rate, duty = st[i]
    heard = lvl - m[0] + max(-5, min(5, 1.2 * (note - m[1]) / 12))
    if rate > 1.3 * m[2] and rate > 4: heard += 1.5
    if duty > m[3] + 0.2: heard += 1
    g = max(-12, min(2, targets[min(i - 1, len(targets) - 1)] - heard))
    for r in data[i]: r[1] = r[1] * 10 ** (g / 20)
    print('%s: heard %+.1f dB vs melody, gain %+.1f dB' % (a[i], heard, g))
own = [r[1] for r in data[0] if snd(r)]
k = mel / (sum(own) / len(own))
for fn, t in zip(a, data):
    os.replace(fn, fn + '.bal.old')
    with open(fn, 'w', newline='\r\n') as fp:
        for f, v in t:
            fp.write('0x%08X,0x%02X\n' % (f, min(255, int(v * k + 0.5))))
print('melody scaled to average %d' % mel)
