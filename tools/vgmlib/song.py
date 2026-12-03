"""
Whole-song handling.

A song is a set of channel files named <prefix>_ton00.60hz .. _ton99.60hz and
<prefix>_noi00.60hz .. _noi99.60hz (the 60 is the playback rate in hz). The
whole-song tools take the name of any one channel and find the rest.
"""

import os
import re

from .cfmt import out, MAXTICKS
from .channel import _lines, read_one

_namefmt = re.compile(r'_...\s*([+-]?\d+)\.\s*([+-]?\d+)', re.S)


class SongChannel:
    def __init__(self, isnoise, idx, dat, vol):
        self.isNoise = isnoise      # True for a _noi channel
        self.idx = idx              # file index (00-99)
        self.dat = dat
        self.vol = vol

    def filename(self, prefix, hz):
        return song_filename(prefix, 'noi' if self.isNoise else 'ton', self.idx, hz)


def parse_song_name(name, requireUnderscore=True):
    """Split 'song_ton00.60hz' into ('song_', 60). Prints the C tools' error
    messages and returns None on failure."""
    p = name.rfind('_')
    if p < 0:
        if requireUnderscore:
            out("Please enter the full name of a single channel, not the prefix. We'll find the rest!\n")
        else:
            out("Failed to parse filename, can not find _ton00.60hz (or equivalent)\n")
        return None
    m = _namefmt.match(name, p)
    if not m:
        out("Failed to parse filename, can not find _ton00.60hz (or equivalent)\n")
        return None
    prefix = name[:p + 1]
    if '%' in prefix:
        out("Illegal filename.\n")
        return None
    return prefix, int(m.group(2))


def song_filename(prefix, kind, idx, hz):
    return "%s%s%02d.%dhz" % (prefix, kind, idx, hz)


def load_song(prefix, hz, openmsg=None, rowhook=None, includeNoise=True,
              maxchannels=100, chanhook=None):
    """Load every channel of a song, tones first then noises.

    openmsg(idx, filename) is called (to print) as each file is opened.
    rowhook(freq, vol) may return a replacement row while loading.
    chanhook(channel) is called after each channel is loaded.
    Returns a list of SongChannel, or None on error (already printed).
    """
    chans = []
    row = 0
    for idx in range(200):
        if idx >= 100 and not includeNoise:
            break
        isnoise = idx >= 100
        fn = song_filename(prefix, 'noi' if isnoise else 'ton', idx % 100, hz)
        try:
            lines = _lines(fn)
        except OSError:
            continue        # in fact, most will fail
        if openmsg is not None:
            openmsg(idx % 100, fn)
        oldrow = row
        dat, vol = read_one(lines, idx % 100, MAXTICKS, rowhook)
        row = len(dat)
        ch = SongChannel(isnoise, idx % 100, dat, vol)
        if oldrow != 0 and row != oldrow:
            out("Inconsistent row length (%d vs %d) found. Please correct.\n" % (oldrow, row))
            return None
        if chanhook is not None:
            chanhook(ch)
        chans.append(ch)
        if len(chans) >= maxchannels:
            out("Too many channels!\n")
            return None
    return chans


def rename_song(chans, prefix, hz, suffix):
    """Rename every channel to its backup name. False on failure."""
    from .channel import rename_backup
    for ch in chans:
        if not rename_backup(ch.filename(prefix, hz), suffix):
            return False
    return True


def write_song(chans, prefix, hz, rows, newfrom=None):
    """Write every channel back out. Channels at position >= newfrom are
    reported as NEW. Returns True on success."""
    from .channel import write_channel
    for pos, ch in enumerate(chans):
        fn = ch.filename(prefix, hz)
        if newfrom is not None and pos >= newfrom:
            msg = "Writing NEW: %s\n" % fn
        else:
            msg = "Writing: %s\n" % fn
        if not write_channel(fn, ch.dat, ch.vol, rows, msg):
            return False
    return True


def song_rows(chans):
    return len(chans[0].dat) if chans else 0
