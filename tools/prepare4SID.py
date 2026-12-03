#!/usr/bin/env python3
"""prepare4SID - combine three channels (any mix of tone and noise) into a SID
PSG file, ready for compression with vgmcomp2.

TODO (from the original): we might need to differently scale noise rates."""

import sys
from vgmlib import out, cint
from vgmlib.prep import map_volume, open_prep_inputs, premap_mutes, write_psg, read_prep

# lookup table to map SID volume to linear 8-bit. (SID is also linear, 0=mute)
# map_volume assumes the order of this table for mute suppression
volumeTable = [255, 238, 221, 204, 187, 170, 153, 136, 119, 102, 85, 68, 51, 34, 17, 0]


def main(argv):
    out("VGMComp2 SID Prep Tool - v20201006 (Python)\n\n")

    if len(argv) < 5:
        out("prepare4SID <tone1|noise1> <tone2|noise2> <tone3|noise3> <output>\n")
        out("  You must specify 3 channels to prepare - any combination of tone and/or noise.\n")
        out("  It is up to you to ensure that you are placing the correct data.\n")
        out("  You may leave a channel blank by passing '-' instead of a filename.\n")
        out("  The output file is ready for compression with vgmcomp2.\n")
        return 1

    # only /three/ channels on this chip!
    isNoise = [('_noi' in n) for n in argv[1:4]]
    sets = open_prep_inputs(argv[1:4], lambda i: "Channel %d free\n" % i,
                            lambda i, n: "Opened SID channel %d (%s): %s\n" % (i, "noise" if isNoise[i] else "tone ", n))
    if sets is None:
        return 1
    dat, vol, row = read_prep(sets)
    out("Imported %d rows\n" % row)

    premap_mutes(dat, vol, row, 3)

    # The SID supports 16-bit shift rates, so low frequency is not a problem.
    # It does have a problem with higher frequencies, though, maxing out
    # around 3905Hz, which is quite audible. However, the shift rates are
    # probably wrong for everything, so:
    # 1) resample the volume to the appropriate linear value
    # 2) resample the shift rates to the SID shift rates
    # 3) mute any frequencies that end up out of range (have to do this by volume)
    muted = 0
    for idx in range(row):
        for ch in range(3):
            # SID is inverted from the SN PSG - 0 is mute and 15 is max
            vol[ch][idx] = 15 - map_volume(volumeTable, vol[ch][idx])

            # the TI SID blaster is using an exactly 1MHZ clock, so it's not
            # the same as the real C64 at .985248 (PAL) or 1.022727 (NTSC).
            # SN HZ = 111860.8/code
            # CONSTANT = 256^3 / CLOCK
            # SID code = hz * CONSTANT
            # newcode = (111860.8/code) * (16777216 / CLOCK)
            d = dat[ch][idx] & 0xfff     # (keep the noise flags out of the frequency)
            q = 111860.8 / d if d else float('inf')
            dat[ch][idx] = cint(q * (16777216.0 / 1000000) + 0.5)
            # In fairness, the range makes it down to about 29 SN ticks, which
            # is only 7 notes off the end of the E/A table
            if dat[ch][idx] > 0xffff:
                dat[ch][idx] = 0xffff
                if vol[ch][idx] > 0:
                    vol[ch][idx] = 0
                    muted += 1
    out("%d notes muted (lossy)\n" % muted)

    # There's no fourth channel, but the rest is all set.
    if not write_psg(argv[4], dat, vol, row, chans=3):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
