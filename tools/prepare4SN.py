#!/usr/bin/env python3
"""prepare4SN - combine three tone channels and one noise channel into an SN PSG
file, ready for compression with vgmcomp2."""

import sys
from vgmlib import out
from vgmlib.prep import map_volume, open_prep_inputs, premap_mutes, write_psg, read_prep

# codes for noise processing (if not periodic (types 0-3), it's white noise (types 4-7))
# only NOISE_TRIGGER makes it to the output file
NOISE_MASK = 0x00FFF
NOISE_TRIGGER = 0x10000
NOISE_PERIODIC = 0x20000

# lookup table to map PSG volume to linear 8-bit. AY is assumed close enough.
# map_volume assumes the order of this table for mute suppression
volumeTable = [254, 202, 160, 128, 100, 80, 64, 50, 40, 32, 24, 20, 16, 12, 10, 0]


def main(argv):
    out("VGMComp2 PSG Prep Tool - v20240414 (Python)\n\n")

    if len(argv) < 6:
        out("prepare4SN <tone1> <tone2> <tone3> <noise> <output>\n")
        out("  You must specify 4 channels to prepare - three tone and one noise.\n")
        out("  It is up to you to ensure that you are placing the correct data.\n")
        out("  The frequency is not verified - again, up to you to verify they are the same.\n")
        out("  You may leave a channel blank by passing '-' instead of a filename.\n")
        out("  Volumes will be mapped to the PSG range, and the noise channel\n")
        out("  will be mapped against tone3 where possible. (Pre-process using\n")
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

    # pass through each imported row. We have three tasks to do:
    # 1) resample the volume to the appropriate logarithmic value
    # 2) Clip any bass notes with a greater shift than 0x3ff
    # 3) handle the noise channel - setting either a fixed shift rate or adapting with voice 3, if free
    customNoises = 0
    noisesMapped = 0
    tonesMoved = 0
    tonesClipped = 0

    mutemaps = premap_mutes(dat, vol, row, 4)

    # muted by frequency or by volume - volumes are TI values (15=mute) at this point
    def muted(ch, idx):
        return dat[ch][idx] <= 7 or vol[ch][idx] == 0xf

    def move2(dst, idx):
        dat[dst][idx] = dat[2][idx]
        vol[dst][idx] = vol[2][idx]

    for idx in range(row):
        # the volume is easy
        for ch in range(4):
            vol[ch][idx] = map_volume(volumeTable, vol[ch][idx])

        # the clipping is simple enough too - we also clip the noise channel
        for ch in range(4):
            if (dat[ch][idx] & NOISE_MASK) > 0x3ff:
                dat[ch][idx] = (dat[ch][idx] & ~NOISE_MASK) | 0x3ff
                tonesClipped += 1

        # now we try to map the noise. Three phases:
        # 1) Shift rate matches fixed value - just map directly
        # 2) Channel 3 is free (or can be moved) - apply to channel 3
        # 3) Map to nearest fixed shift rate
        # Remember to watch for the periodic flag and keep the trigger flag
        noiseShift = dat[3][idx] & NOISE_MASK
        bPeriodic = (dat[3][idx] & NOISE_PERIODIC) != 0
        bTrigger = (dat[3][idx] & NOISE_TRIGGER) != 0
        o = -1

        if vol[3][idx] == 0xf:
            # we're muted, nothing to be mapped - save last note
            if idx == 0:
                o = 1       # match the tones for default output (this is shift rate 32)
            else:
                o = dat[3][idx - 1] & 0x03  # take just the noise shift, we add trigger and periodic below
        else:
            # check for a fixed shift rate
            if noiseShift == 16:
                o = 0
            elif noiseShift == 32:
                o = 1
            elif noiseShift == 64:
                o = 2

            if o == -1:
                # it wasn't fixed, so can we just copy it over into channel 2?
                if muted(2, idx) or muted(1, idx) or muted(0, idx):
                    if not muted(2, idx):
                        # we need to move channel 2
                        if muted(1, idx):
                            move2(1, idx)
                            tonesMoved += 1
                        elif muted(0, idx):
                            move2(0, idx)
                            tonesMoved += 1
                        else:
                            out("Internal consistency error at row %d\n" % idx)
                            return 1
                    else:
                        customNoises += 1
                    # channel 2 is ready to use, overwrite it
                    dat[2][idx] = dat[3][idx] & NOISE_MASK     # take the custom shift rate
                    vol[2][idx] = 0xf                           # keep it muted though
                    o = 3                                       # custom shift mode

            if o == -1:
                # if one of the channels is the same frequency as what we want, just make sure
                # that it is in channel 2
                if dat[2][idx] == noiseShift or dat[1][idx] == noiseShift or dat[0][idx] == noiseShift:
                    if dat[2][idx] != noiseShift:
                        # we need to move channel 2
                        if dat[1][idx] == noiseShift:
                            move2(1, idx)
                            tonesMoved += 1
                        elif dat[0][idx] == noiseShift:
                            move2(0, idx)
                            tonesMoved += 1
                        else:
                            out("Internal consistency error at row %d\n" % idx)
                            return 1
                    else:
                        customNoises += 1
                    # don't change channel 2, now, just adopt it
                    o = 3

            if o == -1:
                # we still don't have one, so map to the closest shift
                diff16 = abs(16 - noiseShift)
                diff32 = abs(32 - noiseShift)
                diff64 = abs(64 - noiseShift)
                if diff16 <= diff32 and diff16 <= diff64:
                    o = 0
                elif diff32 <= diff16 and diff32 <= diff64:
                    o = 1
                else:
                    o = 2
                noisesMapped += 1

        if not bPeriodic:
            o += 4                  # make it white noise
        if bTrigger:
            o |= NOISE_TRIGGER      # save the trigger flag
        dat[3][idx] = o             # record the translated noise

    out("%d custom noises (non-lossy)\n" % customNoises)
    out("%d tones moved   (non-lossy)\n" % tonesMoved)
    out("%d mutes mapped  (non-lossy)\n" % mutemaps)
    out("%d tones clipped (lossy)\n" % tonesClipped)
    out("%d noises mapped (lossy)\n" % noisesMapped)

    if not write_psg(argv[5], dat, vol, row):
        return 1
    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
