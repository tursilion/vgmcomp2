#!/usr/bin/env python3
"""fmdrums2noise - turns a tone channel of FM percussion into an SN noise channel.

Genesis (and other FM) soundtracks often play drums on an FM channel: a low kick hit, higher
snare/tom hits and short pitch sweeps. Imported as a tone channel this is meaningless as
pitch, and fixsnnoise can't help (it maps by raw counter). This tool finds each hit and maps
it by its STARTING pitch: hits starting above the split pitch become the mid noise rate (32,
snare), lower ones the low rate (64, kick). With -fixed every hit uses that one rate
(fixed-pitch hat/cymbal channels -> 16). Each hit is retriggered and given a short decay:
FM release tails would hiss as noise, and noise held at a steady level is harsh on the SN."""

import sys
from vgmlib import (out, atoi, atof, open_inputs, read_channels, write_channel,
                    NOISE_TRIGGER)


def usage():
    out("fmdrums2noise [-split <n>] [-fixed <rate>] [-decay <kick>,<other>] [-floor <n>] <tone in> <noise out>\n")
    out("Converts a tone channel of FM drum hits into a noise channel (written as a new file).\n")
    out("-split <n> - hits starting at a higher pitch than counter n become snares (rate 32),\n")
    out("             lower ones kicks (rate 64). Default 0x200 (~A3).\n")
    out("-fixed <rate> - every hit uses this fixed rate instead (16, 32 or 64) - use 16 for\n")
    out("                fixed-pitch hat/cymbal channels.\n")
    out("-decay <kick>,<other> - per-row volume decay after each hit (default 0.80,0.72).\n")
    out("-floor <n> - volumes below n are muted (default 6).\n")
    out("A new hit is a jump in volume, a jump up in pitch, or sound after silence.\n")
    out("Rows the importer clipped to 0xfff (sub-audible) are treated as silence.\n")


def main(argv):
    out("VGMComp2 FM Drums to Noise Tool - v20261206 (Python)\n\n")

    split = 0x200
    fixed = 0
    dkick, dother = 0.80, 0.72
    floor = 6
    arg = 1
    while arg < len(argv) and argv[arg][:1] == '-':
        a = argv[arg]
        if a in ('-split', '-fixed', '-decay', '-floor') and arg + 1 < len(argv):
            arg += 1
            v = argv[arg]
            if a == '-split':
                split = int(v, 0)
            elif a == '-fixed':
                fixed = atoi(v)
                if fixed not in (16, 32, 64):
                    out("-fixed must be 16, 32 or 64\n")
                    return -1
            elif a == '-decay':
                p = v.split(',')
                dkick = atof(p[0])
                dother = atof(p[1]) if len(p) > 1 else dkick
            else:
                floor = atoi(v)
        else:
            out("Unrecognized option '%s'\n" % a)
            return -1
        arg += 1

    if len(argv) - arg < 2:
        usage()
        return 1

    lines = open_inputs([argv[arg]])
    if lines is None:
        return 1
    dat, vol, row = read_channels(lines)
    dat, vol = dat[0], vol[0]
    out("Imported %d rows\n" % row)

    nd, nv = [], []
    rate, age, peak = 64, 99, 0
    prevc, prevv = 0, 0
    hits = [0, 0, 0]
    for idx in range(row):
        c = dat[idx] & 0xffff
        v = vol[idx] if 0 < c < 0xfff else 0
        hit = v > 0 and (v > prevv + 6 or prevv == 0 or (c < prevc * 0.8))
        if hit:
            age, peak = 0, v
            rate = fixed if fixed else (32 if c < split else 64)
            hits[(16, 32, 64).index(rate)] += 1
        prevc, prevv = c, v
        if v == 0:
            nd.append(rate)
            nv.append(0)
            continue
        decay = dkick if rate == 64 else dother
        level = int(min(v, peak * decay ** age))
        if level < floor:
            level = 0
        nd.append(rate | (NOISE_TRIGGER if age == 0 else 0))
        nv.append(level)
        age += 1

    out("%d hits: %d at rate 16, %d at rate 32, %d at rate 64\n" % (sum(hits), hits[0], hits[1], hits[2]))
    if not write_channel(argv[arg + 1], nd, nv, row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
