#!/usr/bin/env python3
"""prepare4AY - combine three tone channels and one noise channel into an AY PSG
file, ready for compression with vgmcomp2."""

import sys
from vgmlib import out
from vgmlib.prep import map_volume, open_prep_inputs, premap_mutes, write_psg, read_prep

NOISE_MASK = 0x00FFF

# lookup table to map AY volume to linear 8-bit. Matt H generated this table
# from his accurate AY emulation - pure logarithmic.
# (Other curves tried: V_Soft and Lion17's 254,220,185,147,119,96,70,40,36,19,13,8,5,3,2,0
# and the SN table.) map_volume assumes the order of this table for mute suppression
volumeTable = [255, 181, 128, 90, 64, 45, 32, 23, 16, 11, 8, 6, 4, 3, 2, 0]


def main(argv):
    out("VGMComp2 AY Prep Tool - v20201006 (Python)\n\n")

    if len(argv) < 6:
        out("prepare4AY <tone1> <tone2> <tone3> <noise> <output>\n")
        out("  You must specify 4 channels to prepare - three tone and one noise.\n")
        out("  It is up to you to ensure that you are placing the correct data.\n")
        out("  The frequency is not verified - again, up to you to verify they are the same.\n")
        out("  You may leave a channel blank by passing '-' instead of a filename.\n")
        out("  Volumes will be mapped to the AY range, and the noise volume\n")
        out("  will be mapped against whichever tone is closest. (Pre-process using\n")
        out("  other tools to force it one way or another.)\n")
        out("  The output file is ready for compression with vgmcomp2.\n")
        return 1

    kind = lambda i: "noise" if i == 3 else "tone"
    sets = open_prep_inputs(argv[1:5], lambda i: "Channel %d (%s) free\n" % (i, kind(i)),
                            lambda i, n: "Opened %s channel %d: %s\n" % (kind(i), i, n))
    if sets is None:
        return 1
    dat, vol, row = read_prep(sets)
    out("Imported %d rows\n" % row)

    # pass through each imported row. We have four tasks to do:
    # 1) resample the volume to the appropriate logarithmic value
    # 2) Clip any bass notes with a greater shift than 0xfff
    # 3) Clip the noise shift if greater than 0x1f
    # 4) See if there is a muted tone channel we can put noise on
    #    If not, map the noise volume to the closest tone channel
    noisesMapped = 0
    noisesClipped = 0
    tonesMoved = 0
    tonesClipped = 0

    mutemaps = premap_mutes(dat, vol, row, 4)

    # muted by frequency or by volume - volumes are AY values (0=mute) at this point
    def muted(ch, idx):
        return dat[ch][idx] <= 7 or vol[ch][idx] == 0

    for idx in range(row):
        # the volume is easy - note that AY is inverted from the SN PSG, 0 is mute and 15 is max
        for ch in range(4):
            vol[ch][idx] = 15 - map_volume(volumeTable, vol[ch][idx])

        # the clipping is simple enough too
        for ch in range(4):
            if (dat[ch][idx] & NOISE_MASK) > 0xfff:
                dat[ch][idx] = (dat[ch][idx] & ~NOISE_MASK) | 0xfff
                tonesClipped += 1

        # handle the noise frequency clip
        if (dat[3][idx] & NOISE_MASK) > 0x1f:
            dat[3][idx] = (dat[3][idx] & ~NOISE_MASK) | 0x1f
            noisesClipped += 1

        # now we try to map the noise volume. Three phases:
        # 1) Volume matches existing volume - just map it there
        # 2) Channel 3 is free (or can be moved) - apply to channel 3
        # 3) Map to nearest volume
        noiseVol = vol[3][idx] & 0xf
        o = -1  # the mapper byte (0000 CBAN - C,B,A are noise disable, N is the note disable for C, normally 0)

        if noiseVol == 0:
            # we're muted, nothing to be mapped - turn off all noise. We also
            # turn the tone back on, but it's in charge of that
            o = 0x0e        # all noise muted, all tone active (0x38 >> 2)
        else:
            # check for a matching volume
            if vol[0][idx] == noiseVol:
                o = 0x0c    # play on channel A (30 >> 2)
            elif vol[1][idx] == noiseVol:
                o = 0x0a    # play on channel B (28 >> 2)
            elif vol[2][idx] == noiseVol:
                o = 0x06    # play on channel C (18 >> 2)

            if o == -1:
                # it wasn't matching, so can we just copy it over into channel 2?
                if muted(2, idx) or muted(1, idx) or muted(0, idx):
                    if not muted(2, idx):
                        # we need to move channel 2
                        if muted(1, idx):
                            dat[1][idx] = dat[2][idx]
                            vol[1][idx] = vol[2][idx]
                            tonesMoved += 1
                        elif muted(0, idx):
                            dat[0][idx] = dat[2][idx]
                            vol[0][idx] = vol[2][idx]
                            tonesMoved += 1
                        else:
                            out("Internal consistency error at row %d\n" % idx)
                            return 1
                    # channel 2 is ready to use, grab its volume and mute its tone
                    vol[2][idx] = noiseVol
                    o = 0x07        # noise on C, tone C muted (1c>>2)

            if o == -1:
                # we still don't have one, so map to the closest volume (including mute)
                diffC = abs(noiseVol - (vol[2][idx] & 0xf))
                diffB = abs(noiseVol - (vol[1][idx] & 0xf))
                diffA = abs(noiseVol - (vol[0][idx] & 0xf))
                diff0 = abs(noiseVol - 0)
                if diffC <= diffB and diffC <= diffA and diffC <= diff0:
                    o = 0x06        # play on channel C
                elif diffB <= diffC and diffB <= diffA and diffB <= diff0:
                    o = 0x0a        # play on channel B
                elif diffA <= diffC and diffA <= diffB and diffA <= diff0:
                    o = 0x0c        # play on channel A
                else:
                    o = 0x0e        # just mute it
                noisesMapped += 1

        vol[3][idx] = o     # record the translated volume

    out("%d tones moved    (non-lossy)\n" % tonesMoved)
    out("%d mutes mapped   (non-lossy)\n" % mutemaps)
    out("%d tones clipped  (lossy)\n" % tonesClipped)
    out("%d noises clipped (lossy)\n" % noisesClipped)
    out("%d noises mapped  (lossy)\n" % noisesMapped)

    if not write_psg(argv[5], dat, vol, row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
