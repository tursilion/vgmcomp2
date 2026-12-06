#!/usr/bin/env python3
"""despeckle - removes any single-tick notes from a channel and paints over any single-tick mutes."""

import sys
from vgmlib import out, muted
from vgmlib.single import skip_dash_args, load_single, save_single

RENAME = ".despeckle.old"


def main(argv):
    out("VGMComp2 Despeckle Tool - v20260723 (Python)\n\n")

    if len(argv) < 2:
        out("despeckle [-bridge <n>] <channel input>\n")
        out("Mutes any single-tick sound in the passed-in channel.\n")
        out("Single tick mutes with the same data on either side are also filled in.\n")
        out("-bridge <n> - also fill gaps of up to n (1-4) muted ticks between two sounding\n")
        out("              ticks, holding the previous note at 70% then 50% volume. FM\n")
        out("              key-offs and drivers that cut a note for a frame drop to zero\n")
        out("              between notes - soft on FM, but harsh clicks on a square wave.\n")
        out("Original file is renamed to " + RENAME + "\n")
        return 1

    # -bridge takes a value: pull it out before the generic option skip
    bridge = [0]
    av = list(argv)
    i = 1
    while i < len(av) and av[i][:1] == '-':
        if av[i] == '-bridge' and i + 1 < len(av):
            bridge[0] = max(0, min(4, int(av[i + 1]) if av[i + 1].isdigit() else 0))
            del av[i + 1]
        i += 1
    argv = av
    arg, rc = skip_dash_args(argv, 1)
    if rc is not None:
        return rc
    if arg >= len(argv):
        out("Not enough arguments for filename.\n")
        return 1

    r = load_single(argv, arg, RENAME)
    if isinstance(r, int):
        return r
    name, dat, vol, row = r
    out("Imported %d rows\n" % row)

    # now walk through it, and if the previous and next volumes are muted, mute this one
    # (this works in place, so earlier changes affect later decisions)
    cleared = 0
    filled = 0
    for idx in range(row):
        prevMute = idx == 0 or muted(dat[idx - 1], vol[idx - 1])
        nextMute = idx == row - 1 or muted(dat[idx + 1], vol[idx + 1])
        thisMute = muted(dat[idx], vol[idx])

        # check for single tick note
        if prevMute and nextMute and not thisMute:
            cleared += 1
            dat[idx] = 1
            vol[idx] = 0

        # check for single tick mute (values on either side must be the same)
        if (not prevMute) and (not nextMute) and thisMute:
            if idx != 0 and idx != row - 1:
                if dat[idx - 1] == dat[idx + 1] and vol[idx - 1] == vol[idx + 1]:
                    filled += 1
                    dat[idx] = dat[idx - 1]
                    vol[idx] = vol[idx - 1]

    out("%d single-tick notes muted (lossy)\n" % cleared)
    out("%d single-tick muted filled (lossy)\n" % filled)

    if bridge[0]:
        # fill short muted gaps between two sounding ticks with the previous note, dipping
        bridged = 0
        idx = 1
        while idx < row:
            if muted(dat[idx], vol[idx]) and not muted(dat[idx - 1], vol[idx - 1]):
                end = idx
                while end < row and muted(dat[end], vol[end]):
                    end += 1
                if end < row and end - idx <= bridge[0]:
                    for j in range(idx, end):
                        scale = 0.7 if j == idx else 0.5
                        dat[j] = dat[idx - 1]
                        vol[j] = max(1, int(vol[idx - 1] * scale))
                    bridged += 1
                idx = end
            else:
                idx += 1
        out("%d short gaps bridged (lossy)\n" % bridged)

    return save_single(name, dat, vol, row)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
