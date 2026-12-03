#!/usr/bin/env python3
"""tremolo - applies a sine wave to the volume, with a configurable ramp in on each new note."""

import math
import sys
from vgmlib import out, atoi, scan_float, f32, cint
from vgmlib.single import load_single, save_single

RENAME = ".tremolo.old"


def main(argv):
    out("VGMComp2 Volume Tremolo Tool - v20260412 (Python)\n\n")

    if len(argv) < 2:
        out("tremolo <ramp in time in frames> <sine amplitude in percent (0-1)> <speed (float)> <channel input>\n")
        out("Applies a tremolo to the existing volume. The strength of the tremolo\n")
        out("ramps in from 0 to 'sine amplitude' percent over 'ramp in time' frames.\n")
        out("The existing volume is the CENTER volume of the sine wave, so you may need to adjust before using.\n")
        out("The ramp resets every time the frequency or volume changes. Use 0 for no ramp.\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    arg = 1
    rampintime = atoi(argv[arg])
    arg += 1
    if arg >= len(argv):
        out("Not enough arguments for amplitude.\n")
        return 1
    amplitude = scan_float(argv[arg])
    if amplitude is None:
        out("Failed to parse amplitude factor.\n")
        return 1
    if amplitude == 0:
        out("Amplitude of 0 is illegal\n")
        return 1
    arg += 1
    if arg >= len(argv):
        out("Not enough arguments for speed.\n")
        return 1
    speed = scan_float(argv[arg])
    if speed is None:
        out("Failed to parse speed factor.\n")
        return 1
    if speed == 0:
        out("Speed of 0 is illegal\n")
        return 1
    arg += 1
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return 1

    r = load_single(argv, arg, RENAME)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    out("Imported %d rows, tremolo strength %f, ramp %d frames, speed %f\n" % (row, amplitude, rampintime, speed))

    oldtone = -1
    oldvol = -1
    framecnt = 0
    clipped = 0
    zeroed = 0
    for idx in range(row):
        # first check if we need to reset the ramp
        if dat[idx] != oldtone or vol[idx] != oldvol:
            oldtone = dat[idx]
            oldvol = vol[idx]
            framecnt = 0

        # calculate the tremolo for this level
        scale = amplitude
        if rampintime > 0:
            scale *= framecnt / float(rampintime)
        # idx*speed is single precision (as in the original), sin() is double
        scale *= math.sin(f32(idx * speed))
        vol[idx] += cint(vol[idx] * scale + 0.5)
        if vol[idx] > 255:
            clipped += 1
            vol[idx] = 255
        if vol[idx] < 0:
            zeroed += 1
            vol[idx] = 0
        if framecnt < rampintime:
            framecnt += 1

    out("%d volumes clipped (lossy)\n" % clipped)
    out("%d volumes zeroed (lossy)\n" % zeroed)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
