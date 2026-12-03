"""
Shared code for the prepare4xx tools, which combine individual channel files
into a single chip-ready .psg style file for vgmcomp2.
"""

from .cfmt import out
from .channel import _lines, read_channels


def map_volume(table, nTmp):
    """Map an 8 bit linear volume (0-mute, 255-max) to the closest entry
    of a 16 entry table (ordered loud to mute). Never returns mute (15)
    unless the input was mute."""
    nBest = -1
    nDistance = 0x7fffffff
    for idx in range(16):
        d = abs(table[idx] - nTmp)
        if d < nDistance:
            nBest = idx
            nDistance = d
    if nBest == 15 and nTmp != 0:
        nBest -= 1
    return nBest


def open_prep_inputs(names, freemsg, openmsg):
    """Open each named channel, or treat '-' as a free channel.
    Returns list of line lists (None for free), or None on error."""
    sets = []
    for idx, name in enumerate(names):
        if name == '-':
            out(freemsg(idx))
            sets.append(None)
        else:
            try:
                sets.append(_lines(name))
            except OSError as e:
                out("Failed to open file '%s' for channel %d, code %d\n" % (name, idx, e.errno or 0))
                return None
            out(openmsg(idx, name))
    return sets


def premap_mutes(dat, vol, row, nch):
    """To improve compression, any volume muted rows take the frequency of
    the row above them. Returns the number of rows changed."""
    mutemaps = 0
    for idx in range(1, row):
        for ch in range(nch):
            if vol[ch][idx] == 0:       # NOT converted yet
                if dat[ch][idx - 1] != dat[ch][idx]:
                    mutemaps += 1
                    dat[ch][idx] = dat[ch][idx - 1]
    return mutemaps


def write_psg(path, dat, vol, row, chans=4):
    """Write the combined 4 channel output file. Returns True on success."""
    try:
        f = open(path, 'w')
    except OSError as e:
        out("Failed to open output file '%s', err %d\n" % (path, e.errno or 0))
        return False
    with f:
        parts = []
        for idx in range(row):
            vals = []
            for ch in range(4):
                if ch < chans:
                    vals += [dat[ch][idx] & 0xFFFFFFFF, vol[ch][idx] & 0xFFFFFFFF]
                else:
                    vals += [1, 0]
            parts.append("0x%05X,0x%X,0x%05X,0x%X,0x%05X,0x%X,0x%05X,0x%X\n" % tuple(vals))
        f.write(''.join(parts))
    return True


def read_prep(sets):
    return read_channels(sets)
