#!/usr/bin/env python3
"""AnalyzeStream - unpack a stream from an SBF file and report what each element is.
Used to help debug what is going on after the fact."""

import sys

from vgmlib import out, atoi


def cdiv(a, b):
    """C integer division (truncates toward zero)."""
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


class Analyzer:
    def __init__(self, buf, bufSize):
        self.buf = buf
        self.bufSize = bufSize
        self.totalSize = 0
        self.streamSize = 0
        self.inlineSize = self.rleSize = self.rle16Size = self.rle24Size = self.rle32Size = 0
        self.shortRefSize = self.longRefSize = 0
        self.inlineData = self.rleData = self.rle16Data = self.rle24Data = self.rle32Data = 0
        self.shortRefData = self.longRefData = 0

    def first10(self, start, size):
        b = self.buf
        s = ''.join("%02X " % b[start + idx] for idx in range(min(10, size)))
        if size > 10:
            s += "..."
        out(s + "\n")

    def processOld(self, st):
        """the old format is very similar to the new one"""
        b = self.buf
        kind = st % 12
        if kind <= 2:
            out("Tone stream...\n")
        elif kind == 3:
            out("Noise stream...\n")
        elif kind <= 7:
            out("Volume stream...\n")
        else:
            out("Timestream...\n")

        # get the tonetable to mark the end of the stream table
        tonetable = b[2] * 256 + b[3]
        if tonetable >= self.bufSize:
            out("Tonetable appears to be invalid\n")
            return False
        # find the stream
        tmp = b[0] * 256 + b[1] + st * 2
        if tmp + 1 >= self.bufSize:
            out("Stream is not found in file\n")
            return False
        pos = b[tmp] * 256 + b[tmp + 1]
        if pos >= tmp:
            out("Stream pointer doesn't appear valid\n")
            return False
        base = pos
        tmp += 2
        if tmp + 1 > tonetable:
            # this is probably the last stream, so use start of the stream table
            end = b[0] * 256 + b[1]
        else:
            end = b[tmp] * 256 + b[tmp + 1]
        self.streamSize = end - base

        # okay, work the stream and just report each entry
        while pos < end:
            out("0x%04X: " % pos)
            ctrl = b[pos]
            pos += 1
            kind = ctrl & 0xc0
            size = ctrl & 0x3f
            if kind == 0x00:    # inline
                out("INLINE - %3d bytes: " % size)
                self.totalSize += size
                self.inlineSize += size + 1
                self.inlineData += size
                self.first10(pos, size)
                pos += size
            elif kind == 0x40:  # RLE
                out("RLE    - %3d bytes: %02X\n" % (size, b[pos]))
                self.totalSize += size
                self.rleSize += 2
                self.rleData += size
                pos += 1
            elif kind == 0x80:  # short back reference
                out("SHORT  - %3d bytes: " % size)
                self.totalSize += size
                self.shortRefSize += 2
                self.shortRefData += size
                self.first10(base + b[pos], size)
                pos += 1
            else:               # long back ref
                out("LONG   - %3d bytes: " % size)
                self.totalSize += size
                self.longRefSize += 3
                self.longRefData += size
                self.first10(b[pos] * 256 + b[pos + 1], size)
                pos += 2
        return True

    def processNew(self, st):
        b = self.buf
        kind = st % 9
        if kind <= 2:
            out("Tone stream...\n")
        elif kind == 3:
            out("Noise stream...\n")
        elif kind <= 7:
            out("Volume stream...\n")
        else:
            out("Timestream...\n")

        # get the tonetable to mark the end of the stream table
        tonetable = b[2] * 256 + b[3]
        if tonetable >= self.bufSize:
            out("Tonetable appears to be invalid\n")
            return False
        # find the stream
        tmp = b[0] * 256 + b[1] + st * 2
        if tmp + 1 > tonetable:
            out("Stream is not found in file\n")
            return False
        pos = b[tmp] * 256 + b[tmp + 1]
        if pos >= tmp:
            out("Stream pointer doesn't appear valid\n")
            return False
        if pos == 0:
            out("Undefined stream (no data present)\n")
            return True

        tmp += 2
        if tmp + 1 >= tonetable:
            # this is probably the last stream, so use start of the stream table
            end = b[0] * 256 + b[1]
        else:
            # allow for null streams, end on the next one ;)
            end = 0
            while end == 0:
                end = b[tmp] * 256 + b[tmp + 1]
                tmp += 2
                if tmp >= tonetable and end == 0:
                    end = tonetable
        self.streamSize = end - pos

        # okay, work the stream and just report each entry
        while pos < end:
            out("0x%04X: " % pos)
            ctrl = b[pos]
            pos += 1
            kind = ctrl & 0xe0
            if kind in (0x00, 0x20):    # inline (0x20 is the expanded range)
                size = (ctrl & 0x3f) + 1
                out("INLINE - %3d bytes: " % size)
                self.totalSize += size
                self.inlineSize += size + 1
                self.inlineData += size
                self.first10(pos, size)
                pos += size
            elif kind == 0x40:          # RLE
                size = (ctrl & 0x1f) + 3
                out("RLE    - %3d bytes: %02X\n" % (size, b[pos]))
                self.totalSize += size
                self.rleSize += 2
                self.rleData += size
                pos += 1
            elif kind == 0x60:          # 32-bit RLE
                size = ((ctrl & 0x1f) + 2) * 4
                out("RLE32  - %3d bytes: %02X %02X %02X %02X\n" % (size, b[pos], b[pos + 1], b[pos + 2], b[pos + 3]))
                self.totalSize += size
                self.rle32Size += 5
                self.rle32Data += size
                pos += 4
            elif kind == 0x80:          # 16-bit RLE
                size = ((ctrl & 0x1f) + 2) * 2
                out("RLE16  - %3d bytes: %02X %02X\n" % (size, b[pos], b[pos + 1]))
                self.totalSize += size
                self.rle16Size += 3
                self.rle16Data += size
                pos += 2
            elif kind == 0xa0:          # 24-bit RLE
                size = ((ctrl & 0x1f) + 2) * 3
                out("RLE24  - %3d bytes: %02X %02X %02X\n" % (size, b[pos], b[pos + 1], b[pos + 2]))
                self.totalSize += size
                self.rle24Size += 4
                self.rle24Data += size
                pos += 3
            else:                       # back ref (0xe0 is the expanded range)
                size = (ctrl & 0x3f) + 4
                out("BACKREF- %3d bytes: " % size)
                self.totalSize += size
                self.longRefSize += 3
                self.longRefData += size
                tmp = b[pos] * 256 + b[pos + 1]
                if tmp == 0:
                    out("--END--\n")
                    return True
                self.first10((tmp + pos) & 0xffff, size)
                pos += 2
        return True


def main(argv):
    out("VGMComp2 Stream Analysis Tool - v20200718 (Python)\n\n")
    if len(argv) < 3:
        out("AnalyzeStream <name.sbf> <stream index (0-based)> [-old]\n")
        out("Pass optional switch \"-old\" to analyze an old v1 stream\n")
        out("Note that if you have multiple songs, you need to manually\n")
        out("specify a higher stream index (9 streams per song for new)\n")
        return 1
    try:
        with open(argv[1], 'rb') as fp:
            data = fp.read(65536)
    except OSError as e:
        out("Can't open file '%s', code %d\n" % (argv[1], e.errno or 0))
        return 1
    bufSize = len(data)
    if bufSize < 4:
        out("File too small to be an SBF file.\n")
        return 1
    buf = data + bytes(65536 + 80 - bufSize)    # the C buffer was a zero filled 64k

    st = atoi(argv[2])
    out("Processing stream %d\n" % st)
    if st < 0:
        out("Illegal stream index.\n")
        return 1

    a = Analyzer(buf, bufSize)
    if len(argv) > 3 and argv[3] == "-old":
        if not a.processOld(st):
            return 1
    else:
        if not a.processNew(st):
            return 1

    t, s = a.totalSize, a.streamSize
    out("\nStream size %d -> %d bytes: Compressed to %d%%\n" % (t, s, cdiv(s * 100, t)))
    for label, size, dat in ((" - inlines  ", a.inlineSize, a.inlineData),
                             (" - RLE      ", a.rleSize, a.rleData),
                             (" - RLE16    ", a.rle16Size, a.rle16Data),
                             (" - RLE24    ", a.rle24Size, a.rle24Data),
                             (" - RLE32    ", a.rle32Size, a.rle32Data),
                             (" - short ref", a.shortRefSize, a.shortRefData),
                             (" - long ref ", a.longRefSize, a.longRefData)):
        if size:
            out("%s: %5d bytes: %2d%% of stream, %2d%% of data\n" % (label, size, cdiv(size * 100, s), cdiv(dat * 100, t)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
