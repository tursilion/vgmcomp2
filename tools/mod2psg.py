#!/usr/bin/env python3
"""mod2psg - import a MOD (or other tracker) file and export PSG data files.
Part of the vgmcomp2 package.

This version uses libxmp (bundled for Windows) instead of the patched ModPlug
library the C version was built with. Each channel is rendered on its own and
its volume is measured from the audio actually played (peak to peak, with DC
offset removal), so changes in level inside a sample - swells, decays, accents -
are kept, as are volume envelopes and fades. The pitch comes from the channel's
current period. Output is close to, but not identical to, the C version.
"""

import ctypes
import os
import sys, math

from vgmlib import out, atoi, scan_int, scan_float
from vgmlib.channel import NOISE_TRIGGER

try:
    import numpy as np
except ImportError:
    np = None

MAX_INSTRUMENTS = 256
MAX_CHANNELS = 128      # output slots: tones first, then noises

# period is based on the PAL Amiga clock, we want counts based on 111860.8Hz
PERIOD_DIV = 3546895 / 111860.8 / 4

# libxmp renders a solo channel at a lower level than the ModPlug mixer values
# the C version measured. This calibrates the measurement so the automatic
# volume scale (and so any -vol value pinned in build scripts) stays about the
# same as before. Measured across the test modules (median of the ratios).
LEVEL_CAL = 1.54


def guessSNR(sampnum, data, debug2):
    """Guesstimate the SNR of a sample from 0-100 (percent). data is a float
    array (-1 to 1) of the sample."""
    numFft = 65536
    n = len(data)
    if n > numFft:
        n = numFft
    if n & 1:
        n -= 1      # must be even
    if n == 0:
        return 100  # no sample as default, tone
    samp = np.zeros(numFft, dtype=np.float32)
    samp[:n] = data[:n]
    # if len < 735 samples, then duplicate it, as that's too short
    if n < 735:
        samp[n:735] = np.resize(samp[:n], 735 - n)
        n = 735
    # (the rest of the buffer is zero - duplicating is much worse)
    kout = np.fft.rfft(samp)
    mag2 = (kout.real * kout.real + kout.imag * kout.imag)
    mag2[1:numFft // 2] *= 2    # symmetric counterpart implied, except for DC and Nyquist
    maxpos = int(np.argmax(mag2))
    maximum = float(mag2[maxpos])
    if debug2:
        write_spectrum(sampnum, mag2, maximum, maxpos, numFft)
    # A pure tone should only fill one bucket. An impure tone will add harmonics.
    # Noise will fill a block of consecutive buckets. Tones, even noisy ones like
    # guitars, generate nice curves around their frequencies and show clear harmonics.
    # Noise tends to cluster in an area, and doesn't show much for harmonics.
    # So, filter out the harmonics of the maximum, then count the number of
    # buckets with low but present energy.
    if maxpos >= 10:
        # (the comments intended to clear 300 buckets around each harmonic, but the
        # code has always cleared just the harmonic bucket - kept, as it is tuned that way)
        mag2[maxpos::maxpos] = 0
    count = int(np.count_nonzero((mag2 > maximum * 0.001) & (mag2 < maximum * 0.07)))
    return 100 - (count * 100 // (numFft // 2 + 1))


def write_spectrum(sampnum, mag2, maximum, maxpos, numFft):
    """write a 2048x1024 bitmap of the spectrum (debug)"""
    w, h = 2048, 1024
    img = bytearray(w * h)
    scale = 2048.0 / (numFft // 2 + 1)
    yscale = 1024 / maximum if maximum else 0
    if maxpos > 10:
        harm = maxpos // 2
        while harm < numFft // 2 + 1:
            x = int(harm * scale + .5)
            if x < w:
                for y in range(h):
                    img[y * w + x] = 2
            harm += maxpos // 2
    for idx in range(numFft // 2 + 1):
        x = int(idx * scale + .5)
        if x >= w:
            continue
        top = min(h, int(np.ceil(mag2[idx] * yscale)))
        for y in range(top):
            img[y * w + x] = 1
    hdr = b"BM\x36\x04\x20\0\0\0\0\0\x36\x04\0\0"
    hdr += b"\x28\0\0\0\0\x08\0\0\0\x04\0\0\x01\0\x08\0" + bytes(24)
    pal = b"\0\0\0\0" + b"\xff\xff\xff\0" + b"\0\0\xff\0" + bytes(4 * 253)
    try:
        with open("spectrum%02d.bmp" % sampnum, "wb") as fp:
            fp.write(hdr + pal + bytes(img))
    except OSError:
        pass


def sample_floats(smp):
    """xmp_sample data as a mono float array (-1 to 1)"""
    if not smp.data or smp.len <= 0:
        return np.zeros(0, dtype=np.float32)
    stereo = smp.flg & (1 << 7)
    if smp.flg & 1:
        cnt = smp.len * (2 if stereo else 1)
        raw = np.ctypeslib.as_array(ctypes.cast(smp.data, ctypes.POINTER(ctypes.c_int16)), shape=(cnt,))
        x = raw.astype(np.float32) / 32768.0
    else:
        cnt = smp.len * (2 if stereo else 1)
        raw = np.ctypeslib.as_array(ctypes.cast(smp.data, ctypes.POINTER(ctypes.c_int8)), shape=(cnt,))
        x = raw.astype(np.float32) / 128.0
    if stereo:
        x = x.reshape(-1, 2).mean(axis=1)
    return x


def yin(x, rate=44100, fmin=40, fmax=2500, th=0.12):
    """YIN pitch detector: (frequency, confidence - lower is better) or (None, 1.0)"""
    W = 1024
    tmax = min(int(rate / fmin), len(x) - W - 1)
    tmin = int(rate / fmax)
    if tmax <= tmin + 2:
        return None, 1.0
    a = x[:W]
    dd = np.array([np.dot(a - x[t:t + W], a - x[t:t + W]) for t in range(tmax)])
    cm = np.concatenate([[1], dd[1:] * np.arange(1, tmax) / np.maximum(np.cumsum(dd[1:]), 1e-9)])
    for t in range(tmin, tmax - 1):
        if cm[t] < th:
            while t + 2 < tmax and cm[t + 1] < cm[t]:     # stop one short: the parabola needs t + 1
                t += 1
            p0, q, r = cm[t - 1], cm[t], cm[t + 1]
            den = p0 - 2 * q + r
            return rate / (t + (0.5 * (p0 - r) / den if den else 0)), cm[t]
    t = int(np.argmin(cm[tmin:])) + tmin
    return rate / t, cm[t]


class Detector:
    """Per channel peak to peak volume detector (same method as the C version's
    mixer hook): remove DC offset with a one-pole high pass at the 44.1kHz mix
    rate (time constant ~46ms), then average the size of each peak to peak swing."""
    def __init__(self):
        self.dcacc = 0
        self.lastvol = 0
        self.lastdiff = 0

    def block(self, samples):
        """samples: list of ints, scaled so full scale is +/-0xFFFF.
        Returns (sum of peaks, number of peaks)."""
        acc = self.dcacc
        lastvol = self.lastvol
        lastdiff = self.lastdiff
        total = 0
        cnt = 0
        for n in samples:
            dc = acc >> 11
            acc += n - dc
            n -= dc
            if n < lastvol:
                # still counting down
                lastvol = n
                lastdiff = 0
            elif n - lastvol > lastdiff:
                # now counting up
                lastdiff = n - lastvol
            elif lastvol < 0:
                # peaked, record the difference
                v = n - lastvol
                if v > 0xffff:
                    v = 0xffff
                total += v
                cnt += 1
                lastdiff = 0    # start new diff
                lastvol = 0     # start new cycle when we go negative
        self.dcacc = acc
        self.lastvol = lastvol
        self.lastdiff = lastdiff
        return total, cnt


def usage():
    out("mod2psg [-q] [-d] [-o <n>] [-add <n>] [-speedscale <n>] [-vol <n>] [-volins <ins> <n>]\n")
    out("        [-tunetone <n>] [-tunenoise <n>] [-tuneins <ins> <n>] [-snr <n>] [-usedrums] [-alltone] [-rms] [-chanvol <ins,...>] [-tunereport] [-positions] [-retrig] [-restrike]\n")
    out("        [-forcenoise <str>] [-forcetone <str>] [-forcefreq <ins> <n>] [-solowav <ins,ins...> <wav>] <filename>\n")
    out(" -q - quieter verbose data\n")
    out(" -d - enable parser debug output\n")
    out(" -o <n> - output only channel <n> (1-max)\n")
    out(" -add <n> - add 'n' to the output channel number (use for multiple chips, otherwise starts at zero)\n")
    out(" -speedscale <float> - scale song rate by float (1.0 = no change, 1.1=10% faster, 0.9=10% slower)\n")
    out(" -vol <float> - scale song volume by float (1.0=no change, disables automatic volume scale)\n")
    out(" -volins <instrument> <float> - scale a specific instrument's volume by float (1.0=no change, default 1.0)\n")
    out(" -tunetone <float> - scale tone frequency by float (1.0=no change, 2.0=octave DOWN, 0.5=octave UP, default 2.0)\n")
    out(" -tunenoise <float> - scale noise frequency by float (1.0=no change, 2.0=octave DOWN, 0.5=octave UP, default 0.5)\n")
    out(" -tuneins <instrument> <float> - scale a specific instrument by float (1.0=no change, 2.0=octave DOWN, 0.5=octave UP, default 1.0)\n")
    out(" -snr <int> - SNR ratio from 1-100 - SNR less than this will be treated as noise (use -d to see estimates)\n")
    out(" -usedrums - read the old DRUMS$ tag from the sample name from the old mod2psg - no autodetection\n")
    out(" -alltone - every instrument not given with -forcenoise is a tone - no autodetection\n")
    out(" -retrig - mark each new strike on a noise channel with the retrigger flag (the sample\n")
    out("        restarting), so fast drum rolls and repeated hits restart the noise\n")
    out(" -restrike - a tone note struck again at the same pitch gets a one row dip (-18dB) just\n")
    out("        before the new strike (which starts at its peak level), so repeated notes are heard\n")
    out("        as separate notes instead of one held note (smoothvolume -notes keeps the dip)\n")
    out(" -tunereport - measure each instrument's real pitch in the rendered audio (any module\n")
    out("        format) and print its channel use, the notes it plays and the -tuneins that\n")
    out("        makes it sound at that pitch\n")
    out(" -positions - print the output row each order position starts at, as the player times it\n")
    out("        (speed / tempo commands as libxmp plays them - for cutting or folding by position)\n")
    out(" -chanvol <ins,...> - these instruments' volume is the module's channel volume (scaled to\n")
    out("     the measured level) instead of the audio's: one-cycle waveforms swapped mid-note (a pulse\n")
    out("     width sweep) change the measured level with the duty cycle - heard as a fade; also\n")
    out("     restores blank samples (a rip that lost them) at their programmed volume\n")
    out(" -rms - measure volume as the RMS over two rows instead of averaging peak to peak swings\n")
    out("        (steady levels on low notes and rippled samples, where the swing count per row jumps)\n")
    out(" -forcenoise <instrument> - specify the instrument index to force as noise, repeat as needed\n")
    out(" -forcetone <instrument> - specify the instrument index to force as tone, repeat as needed\n")
    out(" -forcefreq <instrument> <freq> - force an instrument to always use a fixed frequency (may be helpful for noise)\n")
    out(" -solowav <instruments> <wav> - also write the audio of only these instruments (comma separated,\n")
    out("        all channels mixed, 44100Hz mono, one 60hz row = 735 samples) - voice samples and drum\n")
    out("        loops for voice2psg / drums2noise in any module format, already at their trigger points\n")
    out(" <filename> - MOD file to read.\n")
    out("\nmod2psg uses the libxmp library and should be able to read anything it can, including\n")
    out("MOD, S3M, XM, IT, MED, MTM, 669, FAR, OKT, PTM, STM, ULT, AMF, DBM, DMF, DSM, MDL, PSM and more.\n")
    out("Instrument numbers are the sample numbers in the module (1-based).\n")


def main(argv):
    out("Import MOD tracker-style files - v20261207 (Python, libxmp)\n\n")
    argc = len(argv)
    if argc < 2:
        usage()
        return -1
    if np is None:
        out("numpy is required (pip install numpy)\n")
        return 1

    insTune = [1.0] * MAX_INSTRUMENTS
    insVol = [1.0] * MAX_INSTRUMENTS
    fixedFreq = [0] * MAX_INSTRUMENTS
    forceNoise = [False] * MAX_INSTRUMENTS
    forceTone = [False] * MAX_INSTRUMENTS
    verbose = True
    debug = debug2 = False
    useDrums = False
    allTone = False
    rmsVol = False
    tuneReport = False
    posReport = False
    posStarts = []      # -positions: (output row, order position, pattern) where each position starts
    retrig = False
    restrike = False
    snrcutoff = 70
    output = 0
    addout = 0
    bAutoVol = True
    VolScale = 1.0
    FreqScale = 2.0
    NoiseScale = 0.5
    songSpeedScale = 1.0
    soloIns, soloWav = set(), None
    chanVolIns = set()

    def ins_arg(arg, opt, what):
        v = scan_int(argv[arg])
        if v is None:
            out("Failed to parse instrument %s index\n" % what)
            return None
        if v < 0 or v >= MAX_INSTRUMENTS:
            out("Instrument %d is out of range for %s.\n" % (v, opt))
            return None
        return v

    arg = 1
    while arg < argc - 1 and argv[arg][:1] == '-':
        a = argv[arg]
        if a == '-q':
            verbose = False
        elif a == '-d':
            debug = True
        elif a == '-dd':
            debug2 = True   # hidden command for even more debug output
        elif a == '-usedrums':
            useDrums = True
        elif a == '-alltone':
            allTone = True
        elif a == '-rms':
            rmsVol = True
        elif a == '-tunereport':
            tuneReport = True
        elif a == '-positions':
            posReport = True
        elif a == '-retrig':
            retrig = True
        elif a == '-restrike':
            restrike = True
        elif a == '-snr':
            if arg + 1 >= argc:
                out("Not enough arguments for -snr parameter.\n")
                return -1
            arg += 1
            snrcutoff = atoi(argv[arg])
            if snrcutoff < 0 or snrcutoff > 101:
                out("snr cutoff out of range - must be 0-101, got %d\n" % snrcutoff)
                return -1
            out("SNR cutoff is now %d\n" % snrcutoff)
            if snrcutoff == 0:
                out("All samples will be tone\n")
            elif snrcutoff == 101:
                out("All samples will be noise.\n")
        elif a == '-add':
            if arg + 1 >= argc:
                out("Not enough arguments for -add parameter.\n")
                return -1
            arg += 1
            addout = atoi(argv[arg])
            out("Output channel index offset is now %d\n" % addout)
        elif a in ('-forcenoise', '-forcetone'):
            if arg + 1 >= argc:
                out("Not enough arguments for %s parameter.\n" % a)
                return -1
            arg += 1
            x = atoi(argv[arg])
            if x < 0 or x >= MAX_INSTRUMENTS:
                out("Instrument %d is out of range for %s\n" % (x, a[1:]))
                return -1
            (forceNoise if a == '-forcenoise' else forceTone)[x] = True
        elif a == '-chanvol':
            if arg + 1 >= argc:
                out("Not enough arguments for -chanvol parameter.\n")
                return -1
            try:
                chanVolIns = set(int(x) for x in argv[arg + 1].split(','))
            except ValueError:
                out("Failed to parse -chanvol instrument list\n")
                return -1
            arg += 1
        elif a == '-solowav':
            if arg + 2 >= argc:
                out("Not enough arguments for -solowav parameter.\n")
                return -1
            try:
                soloIns = set(int(x) for x in argv[arg + 1].split(','))
            except ValueError:
                out("Failed to parse -solowav instrument list\n")
                return -1
            soloWav = argv[arg + 2]
            arg += 2
        elif a == '-o':
            if arg + 1 >= argc:
                out("Not enough arguments for -o parameter.\n")
                return -1
            arg += 1
            output = atoi(argv[arg])
            out("Output ONLY channel %d\n" % output)
        elif a in ('-vol', '-speedscale', '-tunetone', '-tunenoise'):
            arg += 1
            if arg + 1 >= argc:
                out("Not enough arguments for '%s' option\n" % a[1:])
                return -1
            v = scan_float(argv[arg], single=False)
            if v is None:
                out({'-vol': "Failed to parse vol scale\n", '-speedscale': "Failed to parse speedscale\n",
                     '-tunetone': "Failed to parse tune frequency scale\n",
                     '-tunenoise': "Failed to parse noise frequency scale\n"}[a])
                return -1
            if a == '-vol':
                bAutoVol = False
                VolScale = v
                out("Setting volume scale to %f\n" % v)
            elif a == '-speedscale':
                songSpeedScale = v
                out("Setting song speed scale to %f\n" % v)
            elif a == '-tunetone':
                FreqScale = v
                out("Setting tone scale to %f\n" % v)
            else:
                NoiseScale = v
                out("Setting noise scale to %f\n" % v)
        elif a in ('-tuneins', '-volins', '-forcefreq'):
            arg += 1
            if arg + 2 >= argc:
                out("Not enough arguments for '%s' option\n" % a[1:])
                return -1
            what = {'-tuneins': 'frequency', '-volins': 'volume', '-forcefreq': 'forcefreq'}[a]
            ins = ins_arg(arg, a[1:], what)
            if ins is None:
                return -1
            arg += 1
            if a == '-forcefreq':
                v = scan_int(argv[arg])
                if v is None:
                    out("Failed to parse instrument force frequency\n")
                    return -1
                if v < 1 or v > 0xfff:
                    out("Force frequency of 0x%03X is out of range for all chips\n" % (v & 0xFFFFFFFF))
                    return -1
                fixedFreq[ins] = v
                out("Setting instrument %d force frequency to %d\n" % (ins, v))
            else:
                v = scan_float(argv[arg], single=False)
                if v is None:
                    out("Failed to parse instrument %s scale\n" % what)
                    return -1
                if a == '-tuneins':
                    insTune[ins] = v
                    out("Setting instrument %d scale to %f\n" % (ins, v))
                else:
                    insVol[ins] = v
                    out("Setting instrument %d volume scale to %f\n" % (ins, v))
        else:
            out("\rUnknown command '%s'\n" % a)
            return -1
        arg += 1

    if arg >= argc:
        out("Not enough arguments for filename.\n")
        return 1
    name = argv[arg]
    try:
        with open(name, 'rb') as fp:
            data = fp.read()
    except OSError:
        out("Failed to open '%s'\n" % name)
        return 1

    from vgmlib.xmp import Player, XMP_PLAYER_INTERP, XMP_INTERP_SPLINE, XMP_PLAYER_MIX, XMP_SAMPLE_LOOP
    try:
        player = Player(data, 44100)
    except OSError as e:
        out("%s\n" % e)
        return 1
    except ValueError as e:
        out("%s\n" % e)
        return 1

    mod = player.mod
    channels = mod.chn
    out("Module name: %s\n" % mod.name.decode('latin-1'))
    out("Module type: %s\n" % mod.type.decode('latin-1'))
    out("Channels: %d\n" % channels)

    nsmp = mod.smp
    samples = [mod.xxs[i] for i in range(nsmp)]
    sname = [s.name.decode('latin-1').rstrip('\0') for s in samples]
    # some formats (S3M) keep the names on the instruments, which map one to one
    for i in range(min(nsmp, mod.ins)):
        if not sname[i].strip():
            sname[i] = mod.xxi[i].name.decode('latin-1').rstrip('\0')
    # instrument numbers on the command line are 1-based sample numbers
    isNoise = [False] * MAX_INSTRUMENTS
    isForced = [False] * MAX_INSTRUMENTS

    if useDrums:
        # find and implement a 'drums' tag from the sample names - standard MODs only
        if nsmp != 31:
            out("DRUMS tag supported only on standard 31 sample ProTracker MODs\n")
            return -1
        for nm in sname:
            if nm.startswith("DRUMS$"):
                if len(nm) != 14:
                    out("DRUMS tag found, but data is too short.\n")
                    return -1
                try:
                    x = int(nm[6:14], 16)
                except ValueError:
                    out("DRUMS tag found, but error reading hex value\n")
                    return -1
                for cnt in range(1, 32):
                    isForced[cnt] = True
                    isNoise[cnt] = bool(x & 0x80000000)
                    x = (x << 1) & 0xFFFFFFFF

    for idx in range(MAX_INSTRUMENTS):
        if allTone:
            # no autodetection: only the instruments given with -forcenoise are noise (chord
            # samples, orchestra hits and distorted guitars read as noisy and would vanish
            # into the noise channel)
            forceTone[idx] = not forceNoise[idx]
        if forceNoise[idx]:
            isForced[idx] = True
            isNoise[idx] = True
        if forceTone[idx]:
            isForced[idx] = True
            isNoise[idx] = False

    # FFT each sample to guess whether it's tone or noise
    for idx in range(1, nsmp + 1):
        s = samples[idx - 1]
        if not s.data or s.len <= 0:
            isForced[idx] = True
            continue
        nm = sname[idx - 1][:21]
        if isForced[idx]:
            if debug:
                out("Instrument %2d IsNoise: %d (Forced)           (%s)\n" % (idx, isNoise[idx], nm))
        else:
            if debug:
                out("Analyzing instrument %d (%s)..." % (idx, nm))
            snr = guessSNR(idx, sample_floats(s), debug2)
            if snr < snrcutoff:
                isNoise[idx] = True
            if debug:
                out("\rInstrument %2d IsNoise: %d Estimated SNR: %2d%% (%s)\n" % (idx, isNoise[idx], snr, nm))

    if verbose:
        if player.info.comment:
            out("Message: %s\n" % player.info.comment.decode('latin-1'))
        iname = [mod.xxi[i].name.decode('latin-1').rstrip('\0') for i in range(mod.ins)]
        for label, names in (("Instrument", iname), ("Sample", sname)):
            cnt = len(names)
            half = (cnt + 1) // 2
            for idx in range(1, half + 1):
                if idx + half <= cnt:
                    out("%s %2d: %-32s    %2d: %s\n" % (label, idx, names[idx - 1], idx + half, names[idx + half - 1]))
                else:
                    out("%s %2d: %s\n" % (label, idx, names[idx - 1]))

    if output - addout > channels:
        out("Output channel %d does not exist in module.\n" % output)
        return 1

    # With a sample rate of 44100, a 60hz row happens exactly every 735 samples,
    # so that is what we sample the module at. This way the original rate (which
    # is usually 50hz) comes through, giving us a free resample.
    blocksize = int(735 * songSpeedScale)
    buf = ctypes.create_string_buffer(blocksize * 2)
    interp = XMP_INTERP_SPLINE      # closest to the FIR resampler the C version used

    # In Impulse Tracker linear slide mode, the old ModPlug based version tracked
    # the played note and ignored each sample's C5 speed (a sample at its C5 speed
    # is defined to sound as C-5, so this follows the musical pitch). libxmp folds
    # the C5 speed into the period as a transpose, so take that back out.
    itlinear = data[:4] == b'IMPM' and len(data) > 0x2d and (data[0x2c] & 0x08) != 0
    subcache = {}

    # libxmp reads the S3M C2SPD as 16 bits like Scream Tracker 3 did, but the
    # ModPlug library (and so most authors) used all 32 bits. Correct the pitch.
    smpfix = {}
    if data[0x2c:0x30] == b'SCRM' and len(data) > 0x60:
        ordnum, insnum = int.from_bytes(data[0x20:0x22], 'little'), int.from_bytes(data[0x22:0x24], 'little')
        for i in range(min(insnum, nsmp)):
            o = 0x60 + ordnum + 2 * i
            o = int.from_bytes(data[o:o + 2], 'little') * 16
            if o + 0x24 <= len(data) and data[o] == 1:
                c2 = int.from_bytes(data[o + 0x20:o + 0x24], 'little')
                if c2 > 0xffff and (c2 & 0xffff):
                    smpfix[i] = (c2 & 0xffff) / c2

    def transpose(ins, smpidx):
        """period scale to remove the C5 speed transpose of a sample"""
        key = (ins, smpidx)
        if key not in subcache:
            adj = 1.0
            if 0 <= ins < mod.ins:
                xi = mod.xxi[ins]
                for k in range(xi.nsm):
                    sub = xi.sub[k]
                    if sub.sid == smpidx:
                        adj = 2.0 ** ((sub.xpo + sub.fin / 128.0) / 12.0)
                        break
            subcache[key] = adj
        return subcache[key]

    # render each channel on its own, measuring the volume and tracking the pitch
    if verbose:
        out("Playing out song...\n")
    tr_use, tr_per, tr_meas = {}, {}, {}     # tunereport: uses per channel, periods, measurements
    trg = []        # per channel list: a strike on this row (-retrig)
    avg = []        # per channel list of average peak to peak per row (or None)
    cvol = []       # per channel list of libxmp channel volumes per row
    per = []        # per channel list of (period, sample) per row
    rows = None
    solo = []           # -solowav: per channel, the rows' audio while a solo instrument plays
    for ch in range(channels):
        for c in range(channels):
            player.mute(c, c != ch)
        player.start()
        player.set_player(XMP_PLAYER_INTERP, interp)
        player.set_player(XMP_PLAYER_MIX, 0)
        for c in range(channels):
            player.mute(c, c != ch)
        det = Detector()
        prev = np.zeros(blocksize, dtype='<i2')
        hist = []           # tunereport: the last 3 rows' audio and (period, sample)
        lastpos, lastsmp = 0, 0
        t_list = []         # -retrig: the sample restarted in this row
        a_list = []
        cv_list = []        # -chanvol: libxmp's channel volume per row
        p_list = []
        while True:
            if not player.play(buf):
                break
            f = player.frame_info()
            if f.loop_count > 0:
                break
            if posReport and ch == 0 and (not posStarts or posStarts[-1][1] != f.pos):
                posStarts.append((len(a_list), f.pos, f.pattern))
            ci = f.channel_info[ch]
            cv_list.append(ci.volume)
            pcm = np.frombuffer(buf, dtype='<i2')
            if rmsVol:
                # RMS over this row and the one before (1470 samples - a whole cycle down to
                # 30Hz), DC removed, as the peak to peak size of a sine with that RMS
                win = np.concatenate([prev, pcm]).astype(np.float64) * (2 * LEVEL_CAL)
                prev = pcm.copy()
                if not win.any():
                    a_list.append(None)
                else:
                    a_list.append(float(np.sqrt(np.mean((win - win.mean()) ** 2))) * 2 * math.sqrt(2))
            elif not pcm.any() and det.dcacc == 0 and det.lastvol == 0:
                a_list.append(None)
            else:
                total, cnt = det.block((pcm.astype(np.float64) * (2 * LEVEL_CAL)).astype(np.int64).tolist())
                a_list.append(total / cnt if cnt else None)
            smp = ci.sample + 1 if ci.sample < nsmp else 0
            period = ci.period
            if itlinear and smp and period:
                period *= transpose(ci.instrument, ci.sample)
            if smp and ci.sample in smpfix:
                period *= smpfix[ci.sample]
            p_list.append((period, smp))
            if soloWav:
                if len(solo) <= ch: solo.append([])
                solo[ch].append(pcm.copy() if smp in soloIns else None)
            # a strike: a new sample, or the play position jumped back (not a loop wrapping)
            pos = ci.position
            trig = bool(smp) and ci.volume > 0 and (smp != lastsmp or (pos < lastpos and not (
                samples[smp - 1].flg & XMP_SAMPLE_LOOP and pos >= samples[smp - 1].lps)))
            t_list.append(trig)
            lastpos, lastsmp = (pos, smp) if ci.volume > 0 else (0, 0)
            if tuneReport:
                hist = (hist + [(pcm.copy(), period, smp)])[-3:]
                if smp and period:
                    tr_use.setdefault(smp, {}).setdefault(ch, 0)
                    tr_use[smp][ch] += 1
                    tr_per.setdefault(smp, []).append(period)
                # a note held 3 rows on one sample: measure the middle of it
                if len(hist) == 3 and smp and period and all(h[1] == period and h[2] == smp for h in hist) \
                        and len(tr_meas.get(smp, [])) < 40 and pcm.any():
                    x = np.concatenate([h[0] for h in hist]).astype(np.float64)
                    f, q = yin(x - x.mean())
                    if f and q < 0.2:
                        tr_meas.setdefault(smp, []).append((f, period))
        if rows is None or len(a_list) < rows:
            rows = len(a_list)
        avg.append(a_list)
        cvol.append(cv_list)
        per.append(p_list)
        trg.append(t_list)
        if verbose:
            out("\rChannel %d of %d..." % (ch + 1, channels))
    if verbose:
        out("\n")
    rows = rows or 0
    if chanVolIns:
        # -chanvol: the measured level of these instruments follows their waveform (a narrow pulse
        # reads quieter than a square at the same volume); use the channel volume instead, scaled by
        # the ratio the fullest waveforms measure at (90th percentile of level / channel volume)
        rat = sorted(avg[c][r] / cvol[c][r] for c in range(channels) for r in range(min(rows, len(avg[c])))
                     if per[c][r][1] in chanVolIns and avg[c][r] and cvol[c][r] > 0)
        if not rat:
            # blank samples (a rip that lost them: all zeros, nothing to measure) - the notes are still
            # in the module; scale their channel volume like every other instrument measures
            rat = sorted(avg[c][r] / cvol[c][r] for c in range(channels) for r in range(min(rows, len(avg[c])))
                         if avg[c][r] and cvol[c][r] > 0)
        if rat:
            k = rat[min(len(rat) - 1, len(rat) * 9 // 10)]
            n = 0
            for c in range(channels):
                for r in range(min(rows, len(avg[c]))):
                    if per[c][r][1] in chanVolIns:
                        avg[c][r] = cvol[c][r] * k if cvol[c][r] > 0 else None
                        n += 1
            if verbose:
                out("Channel volume used for instruments %s (%d rows)\n" % (','.join(map(str, sorted(chanVolIns))), n))
    if soloWav:
        import wave
        mix = np.zeros(rows * blocksize, dtype=np.int32)
        for c in solo:
            for r, pcm in enumerate(c[:rows]):
                if pcm is not None:
                    mix[r * blocksize:(r + 1) * blocksize] += pcm
        with wave.open(soloWav, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(np.clip(mix, -32768, 32767).astype('<i2').tobytes())
        if verbose:
            out("Wrote instruments %s solo to %s (%d rows)\n" % (','.join(map(str, sorted(soloIns))), soloWav, rows))

    def volume(a, smp, scale):
        if a is None:
            return 0
        tmpVol = a * scale
        if smp and tmpVol > 0:
            tmpVol *= insVol[smp]
        v = int(tmpVol + 0.5)
        if v > 0xffff:
            v = 0xffff
        return v >> 8

    if tuneReport:
        names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
        def note(f):
            m = int(round(69 + 12 * math.log2(f / 440.0)))
            return '%s%d' % (names[m % 12], m // 12 - 1)
        def counter_freq(raw, smp, tune):
            c = raw / 4096.0 * 4 * FreqScale * tune / PERIOD_DIV
            return 111860.8 / c if c else 0
        out("\nTune report (pitch measured in the rendered audio; tuneins_true makes the output\n")
        out("counter sound at that pitch; channels 1-based: rows played)\n")
        for smp in sorted(tr_use):
            nm = sname[smp - 1][:22] if smp - 1 < len(sname) else ''
            use = ' '.join('ch%d:%d' % (c + 1, n) for c, n in sorted(tr_use[smp].items()))
            m = tr_meas.get(smp, [])
            if len(m) < 2:
                out("%2d %-22s %s  (unpitched or too short to measure%s)\n" % (
                    smp, nm, use, ', NOISE' if isNoise[smp] else ''))
                continue
            # tuneins that makes the output pitch the measured pitch, per note; median
            t = sorted(counter_freq(raw, smp, 1.0) / f for f, raw in m)
            med = t[len(t) // 2]
            spread = max(abs(1200 * math.log2(x / med)) for x in t[len(t) // 4:len(t) * 3 // 4 + 1])
            lo, hi = max(tr_per[smp]), min(tr_per[smp])
            out("%2d %-22s %s  tuneins_true %.4f (%d notes, +-%dc) plays %s-%s%s\n" % (
                smp, nm, use, med, len(m), spread, note(counter_freq(lo, smp, med)),
                note(counter_freq(hi, smp, med)), ', NOISE' if isNoise[smp] else ''))

    if posReport:
        for row, pos, pat in posStarts:
            out("position %d pattern %d starts at row %d\n" % (pos, pat, row))

    if bAutoVol:
        # calculate a volume scale ratio to max out the song
        maxVol = 0
        for ch in range(channels):
            for r in range(rows):
                maxVol = max(maxVol, volume(avg[ch][r], per[ch][r][1], 1.0))
        VolScale = 255.0 / maxVol if maxVol else 1.0
        out("Calculated volume scale of %f\n" % VolScale)

    outTone = {}
    outVol = {}
    dbg_rows = [[] for _ in range(rows)] if debug2 else None
    for ch in range(channels):
        tone_t, tone_v = [0] * rows, [0] * rows
        noise_t, noise_v = [0] * rows, [0] * rows
        for r in range(rows):
            raw, smp = per[ch][r]
            vol = volume(avg[ch][r], smp, VolScale)
            period = 0
            if raw and smp:
                amiga = raw / 4096.0 * 4
                scale = NoiseScale if isNoise[smp] else FreqScale
                period = int(amiga * scale * insTune[smp] / PERIOD_DIV + 0.5)
                if period == 0:
                    if scale < 1.0:
                        out("Warning: period became zero - %s scale too low\n" % ("noise" if isNoise[smp] else "frequency"))
                    period = 1      # don't allow 0
            if smp and fixedFreq[smp]:
                period = fixedFreq[smp]
            if smp:
                if isNoise[smp]:
                    noise_t[r], noise_v[r] = period | (NOISE_TRIGGER if retrig and trg[ch][r] else 0), vol
                else:
                    tone_t[r], tone_v[r] = period, vol
            if debug2:
                dbg_rows[r].append("P:%5d V:%5d %s - " % (period, vol, "?" if not smp else "N" if isNoise[smp] else " "))
        if restrike:
            # the SN has no sample restart: a same-pitch strike right after the last one would
            # just continue it - dip the row before so the new attack is heard
            for r in range(1, rows):
                a, b = tone_t[r - 1], tone_t[r]
                if trg[ch][r] and tone_v[r - 1] and tone_v[r] and a and b and abs(a - b) <= 0.03 * min(a, b):
                    # -18dB (a -12dB dip wasn't heard on a chugging bass), and the strike starts at
                    # its peak: the measured level ramps up over a few rows after the attack
                    tone_v[r - 1] = max(1, tone_v[r - 1] // 8)
                    tone_v[r] = max(tone_v[q] for q in range(r, min(rows, r + 4)) if tone_t[q] and abs(tone_t[q] - b) <= 0.03 * b)
        outTone[ch], outVol[ch] = tone_t, tone_v
        outTone[ch + MAX_CHANNELS], outVol[ch + MAX_CHANNELS] = noise_t, noise_v
    if debug2:
        for line in dbg_rows:
            out(''.join(line) + "\n")
        write_mix_wav(player, channels, blocksize, rows)

    player.close()

    # delete all old output files, unless -add was specified
    if addout == 0:
        for kind in ("noi", "ton"):
            for idx in range(100):
                try:
                    os.remove("%s_%s%02d.60hz" % (name, kind, idx))
                except OSError:
                    pass

    # now write the data out - tones first, then noises
    channum = addout
    for idx in sorted(outVol):
        if not any(v > 0 for v in outVol[idx]):
            continue
        fn = "%s_%s%02d.60hz" % (name, "ton" if idx < MAX_CHANNELS else "noi", channum)
        channum += 1
        if output != 0 and channum - 1 != output:
            continue
        try:
            fp = open(fn, "w")
        except OSError as e:
            out("Failed to open output file %s, code %d\n" % (fn, e.errno or 0))
            return -1
        if verbose:
            # the files are numbered over the non-empty outputs only - say which module channel
            # each one came from
            out("-Writing channel %d as %s (module channel %d %s)...\n" % (
                channum - 1, fn, idx % MAX_CHANNELS + 1, "noise" if idx >= MAX_CHANNELS else "tone"))
        with fp:
            fp.write(''.join("0x%08X,0x%02X\n" % (outTone[idx][r] & 0xFFFFFFFF, outVol[idx][r])
                             for r in range(rows)))
    out("Wrote %d rows...\n" % rows)
    out("\n** DONE **\n")
    return 0


def write_mix_wav(player, channels, blocksize, rows):
    """debug: write the full mix to modsound.wav"""
    import wave
    for c in range(channels):
        player.mute(c, False)
    player.start()
    buf = ctypes.create_string_buffer(blocksize * 2)
    try:
        with wave.open("modsound.wav", "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(44100)
            for _ in range(rows):
                if not player.play(buf):
                    break
                w.writeframes(buf.raw)
    except OSError:
        pass


if __name__ == '__main__':
    sys.exit(main(sys.argv))
