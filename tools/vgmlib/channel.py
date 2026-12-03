"""
Channel file handling.

A channel file is a text file with one row per playback tick:
    0x<frequency/flags>,0x<volume>
Frequency is a chip-independent count (SN style, 0x000-0xFFF), volume is
linear 0 (mute) to 255 (max). Noise channels use the upper bits as flags.
Decimal "freq,vol" lines are accepted on input as well.
"""

import errno
import os
import re

from .cfmt import out, to_i32, MAXTICKS

TONEMASK = 0xfff            # note portion only, careful with noise flags
NOISEFLAGS = 0xF0000
NOISE_TRIGGER = 0x10000     # retrigger the noise on this row
NOISE_PERIODIC = 0x20000    # periodic rather than white noise

# sscanf(buf, "0x%X,0x%X") and sscanf(buf, "%d,%d")
_hexline = re.compile(r'0x\s*([+-]?)(?:0[xX])?([0-9a-fA-F]+),0x\s*([+-]?)(?:0[xX])?([0-9a-fA-F]+)')
_decline = re.compile(r'\s*([+-]?\d+),\s*([+-]?\d+)')


def parse_row(line):
    """Parse one line, returns (freq, vol) or None, the same way the C tools did."""
    m = _hexline.match(line)
    if m:
        a = int(m.group(2), 16)
        b = int(m.group(4), 16)
        if m.group(1) == '-':
            a = -a
        if m.group(3) == '-':
            b = -b
        return to_i32(a), to_i32(b)
    m = _decline.match(line)
    if m:
        return to_i32(int(m.group(1))), to_i32(int(m.group(2)))
    return None


def format_row(freq, vol):
    """fprintf(fout, "0x%08X,0x%02X\\n", freq, vol)"""
    return "0x%08X,0x%02X\n" % (freq & 0xFFFFFFFF, vol & 0xFFFFFFFF)


def muted(freq, vol):
    """True if a tone row is muted, by frequency or by volume. We cut off at
    a frequency count of 7, which is roughly 16khz."""
    return freq <= 7 or vol == 0


def _lines(path):
    with open(path, 'r', newline=None, errors='replace') as f:
        return f.read().splitlines(keepends=True)


def open_inputs(paths, startidx=0):
    """Open each input the way the C tools did, printing 'Opened channel'.
    Returns a list of line lists, or None on failure (error already printed)."""
    data = []
    for idx, p in enumerate(paths):
        try:
            data.append(_lines(p))
        except OSError as e:
            out("Failed to open file '%s' for channel %d, code %d\n" % (p, idx + startidx, e.errno or 0))
            return None
        out("Opened channel %d: %s\n" % (idx + startidx, p))
    return data


def read_channels(linesets, maxticks=MAXTICKS - 4):
    """Read channels in lockstep until one of them ends or fails to parse.
    A None entry in linesets is an unused channel, which reads as (1, 0).
    Returns (dat, vol, rows) where dat[ch] and vol[ch] are lists."""
    n = len(linesets)
    dat = [[] for _ in range(n)]
    vol = [[] for _ in range(n)]
    row = 0
    cont = any(ls is not None for ls in linesets)
    while cont:
        for idx in range(n):
            if linesets[idx] is None:
                dat[idx].append(1)
                vol[idx].append(0)
                continue
            if row >= len(linesets[idx]):
                cont = False
                break
            r = parse_row(linesets[idx][row])
            if r is None:
                out("Failed to parse line %d for channel %d\n" % (row + 1, idx))
                cont = False
                break
            dat[idx].append(r[0])
            vol[idx].append(r[1])
        if cont:
            row += 1
            if row >= maxticks:
                out("Maximum song length reached, truncating.\n")
                break
    for idx in range(n):
        del dat[idx][row:]
        del vol[idx][row:]
    return dat, vol, row


def read_one(lines, chanidx, maxticks=MAXTICKS, rowhook=None):
    """Read a single channel's lines (used by the whole-song loaders).
    rowhook(freq, vol) may return a replacement (freq, vol)."""
    dat = []
    vol = []
    for line in lines:
        r = parse_row(line)
        if r is None:
            out("Failed to parse line %d for channel %d\n" % (len(dat) + 1, chanidx))
            break
        if rowhook is not None:
            r = rowhook(*r)
        dat.append(r[0])
        vol.append(r[1])
        if len(dat) >= maxticks:
            out("Maximum song length reached, truncating.\n")
            break
    return dat, vol


def rename_backup(path, suffix):
    """Rename path to path+suffix. Like the Windows C runtime, this refuses to
    overwrite an existing backup. Returns True on success (prints on failure)."""
    dest = path + suffix
    try:
        if os.path.exists(dest):
            raise FileExistsError(errno.EEXIST, 'File exists')
        os.rename(path, dest)
    except OSError as e:
        out("Error renaming '%s' to '%s', code %d\n" % (path, dest, e.errno or 0))
        return False
    return True


def write_channel(path, dat, vol, rows=None, msg=None):
    """Write a channel file. msg is printed once the file is open (normally
    'Writing: name'). Returns True on success (prints on failure)."""
    if rows is None:
        rows = len(dat)
    if msg is None:
        msg = "Writing: %s\n" % path
    try:
        with open(path, 'w') as f:
            out(msg)
            f.write(''.join(format_row(dat[r], vol[r]) for r in range(rows)))
    except OSError as e:
        out("Failed to open output file '%s', err %d\n" % (path, e.errno or 0))
        return False
    return True


def rename_all(paths, suffix):
    """Rename each input to its backup name. False on failure (printed)."""
    for p in paths:
        if not rename_backup(p, suffix):
            return False
    return True
