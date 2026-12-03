#!/usr/bin/env python3
"""sid2psg - play out a SID file and export PSG data files.
Part of the vgmcomp2 package. Uses csid by Hermit."""

import os
import sys

from vgmlib import out, atoi, scan_int, scan_float, cint
from vgmlib.csid import CSID

MAX_CHANNELS = 18       # up to 3 SID chips, 3 channels each, split tone and noise. 3*3*2
NOISESTART = MAX_CHANNELS // 2


def main(argv):
    out("Import C64 SID files - v20200928 (Python)\n\n")
    argc = len(argv)
    if argc < 2:
        out("sid2psg [-q] [-d] [-o <n>] [-add <n>] [-speedscale <n>] [-subtune <n>] <-len <n>> <filename>\n")
        out(" -q - quieter verbose data\n")
        out(" -d - enable parser debug output\n")
        out(" -o <n> - output only channel <n> (1-max)\n")
        out(" -add <n> - add 'n' to the output channel number (use for multiple chips, otherwise starts at zero)\n")
        out(" -speedscale <float> - scale song rate by float (1.0 = no change, 1.1=10% faster, 0.9=10% slower)\n")
        out(" -subtune <n> - play subtune 'n', from 1-64 (default 1)\n")
        out(" -len <n> - play duration in seconds (MUST be specified!)\n")
        out(" <filename> - SID file to read.\n")
        out("\nsid2psg uses csid by Hermit.\n")
        return -1

    verbose = True
    debug2 = False
    output = 0
    addout = 0
    songSpeedScale = 1.0
    subtune = 1
    duration = 0
    arg = 1
    while arg < argc - 1 and argv[arg][:1] == '-':
        a = argv[arg]
        if a == '-q':
            verbose = False
        elif a == '-d':
            pass            # (parsed, but no extra output)
        elif a == '-dd':
            debug2 = True   # hidden command for even more debug output
        elif a == '-add':
            if arg + 1 >= argc:
                out("Not enough arguments for -add parameter.\n")
                return -1
            arg += 1
            addout = atoi(argv[arg])
            out("Output channel index offset is now %d\n" % addout)
        elif a == '-o':
            if arg + 1 >= argc:
                out("Not enough arguments for -o parameter.\n")
                return -1
            arg += 1
            # we don't know how many channels there will be - check after loading
            output = atoi(argv[arg])
            out("Output ONLY channel %d\n" % output)
        elif a == '-speedscale':
            arg += 1
            if arg + 1 >= argc:
                out("Not enough arguments for 'speedscale' option\n")
                return -1
            v = scan_float(argv[arg], single=False)
            if v is None:
                out("Failed to parse speedscale\n")
                return -1
            songSpeedScale = v
            out("Setting song speed scale to %f\n" % songSpeedScale)
        elif a == '-subtune':
            arg += 1
            if arg + 1 >= argc:
                out("Not enough arguments for 'subtune' option\n")
                return -1
            v = scan_int(argv[arg])
            if v is None:
                out("Failed to parse subtune\n")
                return -1
            subtune = v
            if subtune < 1 or subtune > 64:
                out("Illegal subtune (must be 1-64)\n")
                return -1
        elif a == '-len':
            arg += 1
            if arg + 1 >= argc:
                out("Not enough arguments for 'len' option\n")
                return -1
            v = scan_int(argv[arg])
            if v is None:
                out("Failed to parse len\n")
                return -1
            duration = v
            if duration < 1:
                out("Illegal -len value\n")
                return -1
        else:
            out("\rUnknown command '%s'\n" % a)
            return -1
        arg += 1

    if arg >= argc:
        out("Not enough arguments for filename.\n")
        return 1
    name = argv[arg]

    # prepare the SID file
    sid = CSID(verbose=verbose)
    if sid.load(name, subtune):
        out("SID init failed.\n")
        return 1
    channels = sid.SIDamount * 6
    if output - addout > channels:
        out("Output channel %d does not exist in module.\n" % output)
        return 1
    if duration == 0:
        out("You must specify a -len parameter for how long to play.\n")
        return 1

    # with a sample rate of 44100, a 60hz sample happens exactly every 735 samples, so
    # that is what we'll run the SID at. This way (hopefully) the original rate (which
    # is usually 50hz) comes through, giving us a free resample.
    # We need to adapt the SID shift rates to the SN default:
    #   SID hz = code / (256^3 / CLOCK), SN code = 111860.8/hz
    #   so newcode = (111860.8 * (16777216.0 / CLOCK)) / code
    freqScale = 111860.8 * (16777216.0 / sid.getFreq())
    duration *= 60      # duration in jiffies
    if verbose:
        out("Playing...\n")

    outTone = [[] for _ in range(MAX_CHANNELS)]
    outVol = [[] for _ in range(MAX_CHANNELS)]
    nsamp = int(735 * songSpeedScale)
    wavelen = 0
    audioBuf = bytearray(nsamp * 2) if debug2 else None
    if debug2:
        try:
            with open("sidsound.wav", "wb") as fp:
                fp.write(b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0\x01\0\x01\0\x44\xac\0\0\x44\xac\0\0\x10\0\x10\0data\0\0\0\0")
        except OSError:
            pass
    mem = sid.memory
    rows = 0
    for _ in range(duration):
        sid.play(nsamp, audioBuf)
        if debug2:
            try:
                with open("sidsound.wav", "ab") as fp:
                    fp.write(audioBuf)
                wavelen += len(audioBuf)
            except OSError:
                pass
        # what we want is the tracker information inside the sid player...
        line = []
        for idx in range(sid.SIDamount * 3):
            base = sid.SID_address[idx // 3]
            if base == 0:
                out("Warning - bad SID address on channel index %d.\n" % idx)
                continue
            base += (idx % 3) * 7
            code = mem[base] + mem[base + 1] * 256
            period = cint(freqScale / code + 0.5) if code else -0x80000000
            # current volume including ADSR, scaled by master volume
            vol = sid.envcnt[idx] * (mem[sid.SID_address[idx // 3] + 0x18] & 0x0f) // 16
            if mem[base + 4] & 0x80:
                # it's a noise all right!
                tone_ch, noise_ch = (0, 0), (period, vol)
                flag = 'N'
            else:
                tone_ch, noise_ch = (period, vol), (0, 0)
                flag = ' '
            outTone[idx].append(tone_ch[0])
            outVol[idx].append(tone_ch[1])
            outTone[idx + NOISESTART].append(noise_ch[0])
            outVol[idx + NOISESTART].append(noise_ch[1])
            if debug2:
                line.append("P:%5d V:%5d %s - " % (period, vol, flag))
        if debug2:
            out(''.join(line) + "\n")
        rows += 1

    # delete all old output files, unless -add was specified
    if addout == 0:
        for kind in ("noi", "ton"):
            for idx in range(100):
                try:
                    os.remove("%s_%s%02d.60hz" % (name, kind, idx))
                except OSError:
                    pass

    # now write the data out
    channum = addout
    for idx in range(MAX_CHANNELS):
        if not any(v > 0 for v in outVol[idx]):
            if verbose:
                out("-Skipping channel %d - no data\n" % idx)
            continue
        fn = "%s_%s%02d.60hz" % (name, "ton" if idx < NOISESTART else "noi", channum)
        channum += 1
        if output != 0 and channum - 1 != output:
            continue
        try:
            fp = open(fn, "w")
        except OSError as e:
            out("Failed to open output file %s, code %d\n" % (fn, e.errno or 0))
            return -1
        if verbose:
            out("-Writing channel %d as %s...\n" % (channum - 1, fn))
        with fp:
            fp.write(''.join("0x%08X,0x%02X\n" % (outTone[idx][r] & 0xFFFFFFFF, outVol[idx][r] & 0xFFFFFFFF)
                             for r in range(rows)))
    out("Wrote %d rows...\n" % rows)

    if debug2 and wavelen > 0:
        # patch the output wave file
        try:
            with open("sidsound.wav", "rb+") as fp:
                fp.seek(40)
                fp.write(wavelen.to_bytes(4, 'little'))
                fp.seek(4)
                wavelen += 36   # RIFF size is the file size minus 8
                fp.write(wavelen.to_bytes(4, 'little'))
        except OSError:
            pass
    out("\n** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
