#!/usr/bin/env python3
"""fixsnnoise - remaps noise frequencies to the SN fixed rates (16, 32 or 64)."""

import sys
from vgmlib import out
from vgmlib.single import skip_dash_args, load_single, save_single

RENAME = ".fixsnnoise.old"
NOISE_FLAGS = 0xF0000
NOISE_MASK = 0x00FFF


def checknoise(name):
    # verify it's noise
    if '_noi' not in name:
        out(" - Must be a NOISE channel.\n")
        return -1
    return None


def main(argv):
    out("VGMComp2 SN Noise Fix Tool - v20201006 (Python)\n\n")

    if len(argv) < 2:
        out("fixsnnoise <noise channel input>\n")
        out("Remaps noise frequencies to fixed SN rates.\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    arg, rc = skip_dash_args(argv, 1)
    if rc is not None:
        return rc
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return 1

    r = load_single(argv, arg, RENAME, check=checknoise)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    out("Imported %d rows\n" % row)

    # now walk through it, and remap all the valid frequencies, keeping the noise flags
    mapped = 0
    for idx in range(row):
        if vol[idx] > 0:
            noiseflags = dat[idx] & NOISE_FLAGS
            f = dat[idx] & NOISE_MASK
            # map to the closest shift
            diff16 = abs(16 - f)
            diff32 = abs(32 - f)
            diff64 = abs(64 - f)
            if diff16 <= diff32 and diff16 <= diff64:
                f = 16
                if diff16 != 0:
                    mapped += 1
            elif diff32 <= diff16 and diff32 <= diff64:
                f = 32
                if diff32 != 0:
                    mapped += 1
            else:
                f = 64
                if diff64 != 0:
                    mapped += 1
            dat[idx] = f | noiseflags
    out("%d noises remapped (lossy)\n" % mapped)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
