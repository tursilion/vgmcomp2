#!/usr/bin/env python3
"""vgmcomp2 - compress prepared PSG files into an SBF (sound compressed format) file.

9 Channels:
Tone1   Vol1    Tone2   Vol2    Tone3   Vol3    Noise   Vol4    Timing

Tone   - byte index into note table
Vol    - high nibble - frames till next byte, low nibble - volume
Noise  - high nibble - trigger flag (0x80), low nibble - noise type (5 bits for AY)
Timing - high nibble - frames till next byte, low nibble - channels to update (1234)

AY notes:
Noise channel has 5 bits of type, high bit is still trigger (not sure it's needed)
Vol4 is now a mixer command. It only requires 1 extra SLA on the Z80 (2 cycles)
and that's worth avoiding the confusion. So the data is the same - high nibble is
count, low nibble is mixer command, partially:
- This means ####CBA0 - the mixer needs 00CBA000 - so shift left twice then AND #$38

SID notes:
Noise and tone channels are identical, the player needs to know which mode to set.
This also means channels can be waves other than square, as it's outside the scope
of this packing engine. There is a full 16-bits of frequency counter, but the
rates are incompatible with the AY and SN. Channel 3 (normally noise) is expected to
be empty but not currently enforced.

This is a port of the original C++ tool and produces identical output. The C
version searched the whole data set at every step; this version finds the same
candidates through 4-byte indexes, visiting them in the same order, so that the
results (including every tie-break) are the same.
"""

import bisect
import re
import sys

from vgmlib import out, scan_int

NOISE_TRIGGER = 0x10000             # input version of noise trigger bit
NOISE_OUT_TRIGGER = 0x80            # output version of noise trigger bit
INT_MAX = 0x7fffffff

# stream names - don't reorder - TONE1-3 and NOISE must be 0-3
TONE1, TONE2, TONE3, NOISE, VOL1, VOL2, VOL3, VOL4, TIMESTREAM, MAXSTREAMS = range(10)

# these are the bitmasks for encoding
BACKREFBITS = 0xc0      # 11x
BACKREFBITS2 = 0xe0     # 11x
RLE16BITS = 0x80        # 100
RLE24BITS = 0xA0        # 101
RLEBITS = 0x40          # 010
RLE32BITS = 0x60        # 011
INLINEBITS = 0x00       # 00x
INLINEBITS2 = 0x20      # 00x

MAXTICKS = 432000
MAXCHANNELS = 4         # channels 0-2 are tone, and 3 is noise
MAXSONGS = 32           # kind of arbitrary

TYPE_NONE, TYPE_SN, TYPE_AY, TYPE_SID = range(4)

MAXNOTES = 256
MAXSLACK = 5

STREAMTABLE = 0         # offset to the pointer to the stream pointer table
NOTETABLE = 2           # offset to the pointer to the note table
OUTSIZE = 64 * 1024     # format max size is 64k

# these are stored in noiseMask instead
NOISE_MASK = 0x0000F        # noise should be pre-converted to target
NOISE_MASK_AY = 0x0001F     # AY has larger range
NOISE_MASK_SID = 0x0ffff    # SID has full range
# these in toneMask
TONE_MASK = 0x003ff
TONE_MASK_AY = 0x00fff
TONE_MASK_SID = 0x0ffff

MAXRUN = 21
MAXSIZE = 63            # 00111111


class Song:
    def __init__(self):
        self.setType(TYPE_NONE)

    def reset(self):
        self.VGMDAT = [[] for _ in range(MAXCHANNELS)]
        self.VGMVOL = [[] for _ in range(MAXCHANNELS)]
        self.outStream = [[] for _ in range(MAXSTREAMS)]    # values past the end read as INT_MAX
        self.streamCnt = [0] * MAXSTREAMS
        self.lastnote = [-1] * MAXSTREAMS
        self.streamOffset = [0] * MAXSTREAMS
        self.skipStreams = [False] * MAXSTREAMS
        self.forceStreams = [False] * MAXSTREAMS
        self.outCnt = 0
        self.forceStreams[TIMESTREAM] = True
        if self.isSID():
            self.skipStreams[NOISE] = True
            self.skipStreams[VOL4] = True

    def isSN(self):
        return self.chipType == TYPE_SN

    def isAY(self):
        return self.chipType == TYPE_AY

    def isSID(self):
        return self.chipType == TYPE_SID

    def setType(self, t):
        self.chipType = t
        self.reset()

    # outStream access that behaves like the fixed size C array
    def get(self, st, i):
        s = self.outStream[st]
        return s[i] if i < len(s) else INT_MAX

    def put(self, st, i, v):
        s = self.outStream[st]
        if i >= len(s):
            s.extend([INT_MAX] * (i + 1 - len(s)))
        s[i] = v


class OneVal:
    def __init__(self):
        self.cnt = 0
        self.total = 0

    def avg(self, add):
        if self.cnt == 0:
            return 0
        return int(self.total / self.cnt) + add

    def add(self, b):
        self.cnt += b.cnt
        self.total += b.total

    def reset(self):
        self.cnt = 0
        self.total = 0


class RunData:
    NAMES = ('cntRLEs', 'cntRLE16s', 'cntRLE24s', 'cntRLE32s', 'cntBacks', 'cntInlines', 'cntFwds')

    def __init__(self):
        for n in self.NAMES:
            setattr(self, n, OneVal())

    def reset(self):
        for n in self.NAMES:
            getattr(self, n).reset()

    def add(self, b):
        for n in self.NAMES:
            getattr(self, n).add(getattr(b, n))


def byte_index(b):
    """Map every 4 byte sequence in b to the sorted list of its positions."""
    idx = {}
    for i in range(len(b) - 3):
        k = b[i:i + 4]
        lst = idx.get(k)
        if lst is None:
            idx[k] = [i]
        else:
            lst.append(i)
    return idx


def common_len(a, apos, b, bpos, n):
    """Number of leading bytes that match in a[apos:apos+n] and b[bpos:bpos+n]."""
    if a[apos:apos + n] == b[bpos:bpos + n]:
        return n
    lo, hi = 0, n - 1   # answer is in [lo, hi]
    while lo < hi:
        mid = (lo + hi + 1) >> 1
        if a[apos:apos + mid] == b[bpos:bpos + mid]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def rle_size(S, p, cnt, w):
    """Score for bytes saved if we encode an RLE of width w here (cnt is the
    remaining buffer size). Matches RLEsize/RLE16size/RLE24size/RLE32size."""
    if w == 1:
        if cnt < 2:
            return 0
        minc, maxc = 3, 34
    else:
        if cnt < 4:
            return 0
        minc, maxc = 2, 33
    o = 0
    pat = S[p:p + w]
    q = p + w
    rem = cnt - w
    while rem >= w and o <= maxc:
        if S[q:q + w] == pat:
            o += 1
        else:
            break
        q += w
        rem -= w
    # plus the first
    if o:
        o += 1
    if o < minc:
        o = 0
    if o > maxc:
        o = maxc
    o *= w
    o -= w + 1      # cost to encode
    if o < 0:
        o = 0
    return o


class Compressor:
    def __init__(self):
        self.songs = [Song() for _ in range(MAXSONGS)]
        self.testSong = Song()
        self.noteCnt = 0
        self.noteTable = [0] * (MAXNOTES * MAXSLACK)
        self.outputBuffer = bytearray(b'\xff' * OUTSIZE)
        self.outputPos = 0
        self.currentSong = 0
        self.szFileOut = ''
        self.verbose = False
        self.debug = False
        self.debug2 = False
        self.doDeepDive = False
        self.noiseMask = 0
        self.toneMask = 0
        self.minRun = 1
        self.minRunMin = 1
        self.minRunMax = 8
        self.noRLE = False
        self.noRLE16 = False
        self.noRLE24 = False
        self.noRLE32 = False
        self.noFwdSearch = False
        self.noBwdSearch = False
        self.alwaysRLE = False
        self.checkAnyway = False
        self.pack = False
        self.minRunData = [RunData() for _ in range(MAXRUN + 1)]
        self.bestRunBuffer = b''
        self.sbytes = {}        # (song, st) -> stream as bytes
        self.sindex = {}        # (song, st) -> 4 byte index

    # ------------------------------------------------------------------
    # input

    @staticmethod
    def _scan_cols(line, hexmode):
        """sscanf_s(b2, "0x%X,0x%X,..." or "%d,%d,...") - returns (count, values)."""
        vals = []
        pos = 0
        n = len(line)
        for i in range(8):
            if i > 0:
                if pos < n and line[pos] == ',':
                    pos += 1
                else:
                    break
            if hexmode:
                if line[pos:pos + 2] != '0x':
                    break
                pos += 2
            # skip whitespace
            while pos < n and line[pos] in ' \t\r\n\v\f':
                pos += 1
            if pos >= n:
                if i == 0 and not hexmode:
                    return -1, vals     # input failure before first conversion
                break
            start = pos
            neg = False
            if line[pos] in '+-':
                neg = line[pos] == '-'
                pos += 1
            if hexmode:
                if line[pos:pos + 2] in ('0x', '0X') and pos + 2 < n and line[pos + 2] in '0123456789abcdefABCDEF':
                    pos += 2
                digits = '0123456789abcdefABCDEF'
            else:
                digits = '0123456789'
            dstart = pos
            while pos < n and line[pos] in digits:
                pos += 1
            if pos == dstart:
                pos = start
                break
            v = int(line[dstart:pos], 16 if hexmode else 10)
            if neg:
                v = -v
            v &= 0xFFFFFFFF
            if v & 0x80000000:
                v -= 0x100000000
            vals.append(v)
        return len(vals), vals

    def loadDataCSV(self, lines, chan, s, column, noise):
        cnt = 0
        dat = s.VGMDAT[chan]
        vol = s.VGMVOL[chan]
        del dat[:]
        del vol[:]
        for b2 in lines:
            b2 = b2[:255]
            cols, vals = self._scan_cols(b2, True)
            if cols == 0:
                # try decimal
                cols, vals = self._scan_cols(b2, False)
            if cols < column + 2:
                out("Error parsing line %d\n" % (cnt + 1))
                return False
            d = vals[column]
            v = vals[column + 1]
            if noise:
                if d & NOISE_TRIGGER:
                    d &= self.noiseMask | NOISE_OUT_TRIGGER     # limit input
                else:
                    d &= self.noiseMask
            else:
                d &= self.toneMask
            v &= 0xff
            dat.append(d)
            vol.append(v)
            cnt += 1
            if cnt >= MAXTICKS:
                out("(maximum tick count reached) ")
                break
        if s.outCnt > 0 and s.outCnt != cnt:
            out("* Warning: line count changed from %d to %d...\n" % (s.outCnt, cnt))
        s.outCnt = cnt
        return True

    # ------------------------------------------------------------------
    # verification

    def testInitialRLE(self, s):
        """Unpack outStream[][] into a test song's data so that we can make
        sure it packed correctly. The RLE phase happens on all streams, even
        skipped ones, but we don't test those."""
        debug = self.debug
        incnt = [0] * MAXSTREAMS
        tdat = [[] for _ in range(MAXCHANNELS)]
        tvol = [[] for _ in range(MAXCHANNELS)]
        # testCnt for TONE1..NOISE is len(tdat[x]), VOL1..VOL4 is len(tvol[x])
        ret = True

        # load the default data (testCnt still 0)
        first = [1, 1, 1, 1]

        def tget(lst, i, default):
            return lst[i] if i < len(lst) else default

        timecnt = 0
        while True:
            # always true on first row!
            timecnt -= 1
            if timecnt < 0:
                ts = s.get(TIMESTREAM, incnt[TIMESTREAM])
                # check if we ran out of data - RLE data is bytes so full ints are unset data
                if ts == INT_MAX:
                    break
                for idx in range(TONE1, NOISE + 1):
                    # timestream bits should be set for EVERY channel on the first row...
                    if ts > 0xff:
                        out("RLE encode error - out of data on timestream.\n")
                        return False
                    if ts & (0x80 >> idx):
                        v = s.get(idx, incnt[idx])
                        if v > 0xff:
                            out("RLE encode error - out of data on voice %d at output row %d.\n" % (idx, len(tdat[idx])))
                            return False
                        tdat[idx].append(v)
                        incnt[idx] += 1
                    else:
                        if len(tdat[idx]) > 0:
                            tdat[idx].append(tdat[idx][-1])
                        else:
                            if not s.skipStreams[idx]:
                                # if the stream was skipped, the timestream deliberately set no first value
                                out("Warning, first row did not set a frequency value on voice %d\n" % idx)
                            tdat[idx].append(first[idx])
                timecnt = ts & 0x0f
                if debug:
                    out("-- 0x%02X\n" % ts)
                incnt[TIMESTREAM] += 1
            else:
                for idx in range(TONE1, NOISE + 1):
                    tdat[idx].append(tdat[idx][-1])

            # make sure the rows are staying in sync
            c = [len(x) for x in tdat]
            if c[0] != c[1] or c[2] != c[3] or c[0] != c[3]:
                out("VERIFY PHASE 1 - failed unpacking - rows out of sync: %d %d %d %d\n" % tuple(c))
                return False

            if debug:
                lastrow = c[0] - 1
                out("%04d(%02d): " % (lastrow, timecnt))
                for idx in range(TONE1, NOISE + 1):
                    out("0x%05X   " % tdat[idx][lastrow])
                out("===   ")
                for idx in range(TONE1, NOISE + 1):
                    out("0x%05X   " % tget(s.VGMDAT[idx], lastrow, 0))
                out("\n")

        # unpack the volume channels - volume is command plus hold time (0xVT)
        # end the volume rows by the channel counts, like the real thing does
        volcnt = [0, 0, 0, 0]
        while True:
            if (len(tvol[0]) == len(tdat[0]) and len(tvol[1]) == len(tdat[1]) and
                    len(tvol[2]) == len(tdat[2]) and len(tvol[3]) == len(tdat[3])):
                break
            if debug:
                out("%05d - " % len(tvol[0]))
            for idx in range(VOL1, VOL4 + 1):
                vi = idx - VOL1
                if debug:
                    out("%X: " % idx)
                volcnt[vi] -= 1
                if volcnt[vi] < 0:
                    v = s.get(idx, incnt[idx])
                    if v > 0xff:
                        out("RLE encode error - out of data on volume %d at output row %d.\n" % (vi, len(tvol[vi])))
                        return False
                    if debug:
                        out("%X/%2d " % ((v >> 4) & 0xf, v & 0xf))
                    incnt[idx] += 1
                    tvol[vi].append((v >> 4) & 0xf)
                    volcnt[vi] = v & 0x0f
                    if idx == VOL4 and debug:
                        out("(%d%d%d%d) " % tuple(int(len(tvol[k]) == len(tdat[k])) for k in range(4)))
                else:
                    if debug:
                        out(".... ")
                        if idx == VOL4:
                            out("       ")
                    tvol[vi].append(tvol[vi][-1] if tvol[vi] else 0)
            if debug:
                lastrow = len(tvol[0]) - 1
                for vi in range(4):
                    out("0x%02X%c " % (tget(tvol[vi], lastrow, 0), '<' if volcnt[vi] == 0 else ' '))
                out("=== ")
                for vi in range(4):
                    out("0x%02X " % tget(s.VGMVOL[vi], lastrow, 0))
                out("=== ")
                for vi in range(4):
                    out("%02d " % volcnt[vi])
                out("\n")

        # and test it - VERIFY PHASE 1 means this whole RLE test
        testCnt = [len(x) for x in tdat] + [len(x) for x in tvol]
        for idx in range(TIMESTREAM):
            if s.skipStreams[idx]:
                continue
            if testCnt[idx] != s.outCnt:
                out("VERIFY PHASE 1 - Failed on song length - got %d rows on %s %d, song was %d rows\n" %
                    (testCnt[idx], "channel" if idx < VOL1 else "volume", idx, s.outCnt))
                ret = False
        stop = False
        for idx in range(s.outCnt):
            for idx2 in range(MAXCHANNELS):
                if s.skipStreams[idx2]:
                    continue
                if s.VGMDAT[idx2][idx] != tget(tdat[idx2], idx, 0):
                    out("VERIFY PHASE 1 - failed on song data - channel %d, row %d, got 0x%X vs desired 0x%X (aborting check)\n" %
                        (idx2, idx, tget(tdat[idx2], idx, 0), s.VGMDAT[idx2][idx]))
                    ret = False
                    stop = True
                    break
                if s.VGMVOL[idx2][idx] != tget(tvol[idx2], idx, 0):
                    out("VERIFY PHASE 1 - failed on song volume - channel %d, row %d, got 0x%X vs desired 0x%X (aborting check)\n" %
                        (idx2, idx, tget(tvol[idx2], idx, 0), s.VGMVOL[idx2][idx]))
                    ret = False
                    stop = True
                    break
            if stop:
                break

        if ret:
            out("Got %d rows... " % testCnt[0])
        return ret

    def testOutputSBF(self, s, songidx):
        """Unpack outputBuffer into test streams so that we can make sure it packed correctly."""
        ob = self.outputBuffer
        debug = self.debug
        ret = True
        tstreams = [[] for _ in range(MAXSTREAMS)]

        for st in range(MAXSTREAMS):
            if debug:
                out("Testing stream %d\n" % st)
            offset = (songidx * 18) + (st * 2) + ob[STREAMTABLE] * 256 + ob[STREAMTABLE + 1]
            offset = ob[offset] * 256 + ob[offset + 1]
            if s.skipStreams[st]:
                continue
            t = tstreams[st]
            if self.verbose:
                out("SBF Testing song %d, stream %d at offset 0x%04x...\n" % (songidx, st, offset))
            keepgoing = True
            while keepgoing:
                if offset >= self.outputPos:
                    out("* Parse error - offset of 0x%04X exceeds data size of 0x%04x\n" % (offset, self.outputPos))
                    return False
                cmd = ob[offset] & 0xe0
                if cmd in (BACKREFBITS2, BACKREFBITS):     # min count is 4
                    cnt = (ob[offset] & 0x3f) + 4
                    offset += 1
                    off = ob[offset] * 256 + ob[offset + 1]
                    if off == 0:
                        if debug:
                            out(" ENDSTREAM()")
                        keepgoing = False
                    else:
                        off = (off + offset) & 0xffff
                        if debug:
                            out(" BACKREF(%d @ 0x%04X)" % (cnt, off))
                        for _ in range(cnt):
                            t.append(ob[off & 0xffff])
                            off += 1
                    offset += 2
                elif cmd in (RLE16BITS, RLE24BITS, RLE32BITS):    # min count is 2
                    w = {RLE16BITS: 2, RLE24BITS: 3, RLE32BITS: 4}[cmd]
                    cnt = (ob[offset] & 0x1f) + 2
                    offset += 1
                    bs = list(ob[offset:offset + w])
                    offset += w
                    if debug:
                        out(" RLE%d(%d x 0x%s)" % (w * 8, cnt, ''.join('%02X' % b for b in bs)))
                    t.extend(bs * cnt)
                elif cmd == RLEBITS:        # min count is 3
                    cnt = (ob[offset] & 0x1f) + 3
                    offset += 1
                    b1 = ob[offset]
                    offset += 1
                    if debug:
                        out(" RLE(%d x 0x%02X)" % (cnt, b1))
                    t.extend([b1] * cnt)
                else:                       # INLINEBITS, INLINEBITS2 - min count is 1
                    cnt = (ob[offset] & 0x3f) + 1
                    offset += 1
                    if debug:
                        out(" INLINE(%d)" % cnt)
                    t.extend(ob[offset:offset + cnt])
                    offset += cnt
            if debug:
                out("\n")

        # and test it - VERIFY PHASE 2 means this whole SBF test
        for st in range(MAXSTREAMS):
            if s.skipStreams[st]:
                continue
            t = tstreams[st]
            if len(t) != s.streamCnt[st]:
                out("VERIFY PHASE 2 - failed on stream %d length, got 0x%X vs desired 0x%X\n" % (st, len(t), s.streamCnt[st]))
                ret = False
            if ret or self.checkAnyway:
                if not ret:
                    out("... checking anyway (may crash!)...\n")
                for idx in range(len(t)):
                    if t[idx] != s.get(st, idx):
                        out("VERIFY PHASE 2 - failed on stream %d entry %d, got 0x%X vs desired 0x%X (aborting check)\n" %
                            (st, idx, t[idx], s.get(st, idx)))
                        ret = False
                        break
        return ret

    # ------------------------------------------------------------------
    # first pass RLE

    def initialRLE(self, s):
        """Build a new set of output streams for the 3 tones and noise, plus
        the timestream. Basically, we need to RLE all four channels at the same
        time. NOTE: this still processes all streams, even if skipStream."""
        # set the timestream channels in use for the first update
        s.streamCnt[TIMESTREAM] = 0
        v = 0
        if not s.skipStreams[TONE1]:
            v |= 0x80
        if not s.skipStreams[TONE2]:
            v |= 0x40
        if not s.skipStreams[TONE3]:
            v |= 0x20
        if not s.skipStreams[NOISE]:
            v |= 0x10
        s.put(TIMESTREAM, 0, v)

        # tones and noise - first note
        for idx in range(TONE1, NOISE + 1):
            s.streamCnt[idx] = 0
            s.lastnote[idx] = s.VGMDAT[idx][0] if s.outCnt > 0 else 0
            if idx == NOISE:
                s.lastnote[idx] &= ~NOISE_OUT_TRIGGER
            s.put(idx, 0, s.lastnote[idx])
            s.streamCnt[idx] = 1

        # now RLE the tones and noise - all RLE'd together, maximum count is 16,
        # and minimum count is 1, stored -1 in the least significant nibble of
        # the time stream. The most significant nibble indicates which channels change.
        D = s.VGMDAT
        idx = 0
        count = -1      # because we're about to count row 0
        last = s.outCnt - 1
        while idx < s.outCnt:
            if (s.lastnote[0] == D[0][idx] and s.lastnote[1] == D[1][idx] and
                    s.lastnote[2] == D[2][idx] and s.lastnote[3] == D[3][idx] and
                    idx != last and count < 15):
                idx += 1
                count += 1
                continue
            # fill in the RLE
            diff = 0
            for chan in range(TONE1, NOISE + 1):
                testMask = ~NOISE_OUT_TRIGGER if chan == NOISE else 0xff
                if s.lastnote[chan] != (D[chan][idx] & testMask):
                    diff |= 0x80 >> chan
                    s.lastnote[chan] = D[chan][idx] & testMask
                    s.put(chan, s.streamCnt[chan], s.lastnote[chan])
                    s.streamCnt[chan] += 1
            if count > 15:
                out("RLE count encoding error.\n")
                return False
            # if this is the final row and diff was zero, that means we needed one more
            # frame of no changes, and it's indistinguishable from the end of the RLE.
            # The test code and encoding code MUST use the known length to work correctly.
            # That's okay because the final encoded song DOES have an absolute end marker.
            tc = s.streamCnt[TIMESTREAM]
            s.put(TIMESTREAM, tc, s.get(TIMESTREAM, tc) | count)
            tc += 1
            s.put(TIMESTREAM, tc, diff)
            s.streamCnt[TIMESTREAM] = tc
            if idx == last:
                # last frame, so register this timestream byte too
                s.streamCnt[TIMESTREAM] += 1
            idx += 1
            count = 0

        # Individually RLE each volume channel (not included in the streams above)
        for idx in range(VOL1, VOL4 + 1):
            s.streamCnt[idx] = 0
            s.lastnote[idx] = s.VGMVOL[idx - VOL1][0] if s.outCnt > 0 else 0
            s.put(idx, 0, 0)
        for idx in range(s.outCnt):
            for idx2 in range(VOL1, VOL4 + 1):
                sc = s.streamCnt[idx2]
                vv = s.VGMVOL[idx2 - VOL1][idx]
                if s.lastnote[idx2] != vv:
                    # check for special case - we wrapped and counted out at the same time,
                    # so a new entry is not actually needed, just reuse it
                    cur = s.get(idx2, sc)
                    if (cur & 0x0f) > 0:
                        # decrement the count and add the note
                        cur -= 1
                        cur |= (s.lastnote[idx2] << 4) & 0xf0
                        s.put(idx2, sc, cur)
                        sc += 1
                        s.streamCnt[idx2] = sc
                    s.put(idx2, sc, 1)     # include this row
                    s.lastnote[idx2] = vv
                else:
                    # we're still counting
                    cur = s.get(idx2, sc) + 1
                    s.put(idx2, sc, cur)
                    if (cur & 0xf) == 0:
                        # maximum count, so move to the next one
                        cur -= 1
                        cur |= (s.lastnote[idx2] << 4) & 0xf0
                        s.put(idx2, sc, cur)
                        sc += 1
                        s.streamCnt[idx2] = sc
                        s.put(idx2, sc, 0)     # zero means 1, we already counted

        # reduce the final counts by 1, since we didn't get a chance above, also insert the data value.
        # if it was zero (only possible in the maximum size case), it's empty
        for idx2 in range(VOL1, VOL4 + 1):
            sc = s.streamCnt[idx2]
            cur = s.get(idx2, sc)
            if (cur & 0xf) != 0:
                cur -= 1
                cur |= (s.lastnote[idx2] << 4) & 0xf0
                s.put(idx2, sc, cur)
                s.streamCnt[idx2] = sc + 1
        return True

    # ------------------------------------------------------------------
    # SBF compression

    def stream_bytes(self, song, st):
        key = (song, st)
        b = self.sbytes.get(key)
        if b is None:
            s = self.songs[song]
            vals = s.outStream[st][:s.streamCnt[st]]
            if any(v < 0 or v > 255 for v in vals):
                # only possible on a skipped stream, which is never searched
                vals = [v & 0xff for v in vals]
            b = bytes(vals)
            self.sbytes[key] = b
            self.sindex[key] = byte_index(b)
        return b

    def stringSearchFwd(self, S, p, strLen, key, xstart, bestLen, bestScore, selfoff=None):
        """String search a stream for all full and partial string matches
        forward. The source string is S[p:p+strLen]. The search space is the
        stream identified by key, from xstart to its end. bestLen holds the
        longest match found and is increased as needed, bestScore contains
        the expected number of bytes saved accumulative with this string,
        and can include strings shorter than bestLen. selfoff is set when
        the search space is S itself starting at p+selfoff."""
        # maximum length for an inline string is 64 bytes
        if strLen > 64:
            strLen = 64
        if strLen < 4:
            return bestLen, bestScore
        B = self.sbytes[key]
        end = len(B)
        positions = self.sindex[key].get(S[p:p + 4])
        if not positions:
            return bestLen, bestScore
        i = bisect.bisect_left(positions, xstart)
        npos = len(positions)
        while i < npos:
            xa = positions[i]
            i += 1
            # calculate a working length
            tmpLen = strLen
            if selfoff is not None:
                # limit the search length if we are working on a substring
                # so we don't extend into the buffer we are matching
                rel = xa - p
                if rel < strLen:
                    tmpLen = rel
            # handle the end of the buffer
            if xa + tmpLen >= end:
                tmpLen = end - xa
            if tmpLen < 4:
                continue
            cnt = common_len(S, p, B, xa, tmpLen)
            # when the score gets longer, we disregard the previous score as
            # it's part of this one. But if we find a shorter match, that's
            # an ADDITIONAL score. It costs 3 to encode a backref, every time.
            if cnt > 3:
                if cnt > bestLen:
                    bestScore -= bestLen - 3
                    if bestScore < 0:
                        bestScore = 0
                    bestLen = cnt
                bestScore += cnt - 3
        return bestLen, bestScore

    def memorySearchBack(self, Sx, p, strLen, bufLen):
        """Search the output buffer for all full and partial string matches.
        Returns (bestLen, bestPos, bestScore). Sx holds the stream bytes plus
        the (byte truncated) value that follows the stream."""
        bestLen = 0
        bestPos = 0
        bestScore = 0
        # maximum backref len is 67 bytes
        if strLen > 67:
            strLen = 67
        if strLen < 3 or bufLen - 4 <= 0:
            return bestLen, bestPos, bestScore
        buf = self.outputBuffer
        needle = Sx[p:p + 4]
        target = Sx[p:p + strLen + 1]
        tl = len(target)
        limit = bufLen - 1      # a match must start before bufLen-4
        pos = buf.find(needle, 0, limit)
        while pos >= 0:
            # the C version compared until a mismatch, stopping after strLen+1
            # matches or at the end of the buffer
            n = bufLen - pos
            if n > tl:
                n = tl
            idx = common_len(target, 0, buf, pos, n)
            score = idx - 3     # a backref costs 3
            if score > bestScore:
                bestScore = score
                bestLen = idx
                bestPos = pos
                if idx == tl:
                    break       # can't do better than this
            pos = buf.find(needle, pos + 1, limit)
        return bestLen, bestPos, bestScore

    def compressStream(self, song, st, minstep):
        """Actually compress a single stream into the output buffer."""
        s = self.songs[song]
        S = self.stream_bytes(song, st)
        Sx = S + bytes([s.get(st, s.streamCnt[st]) & 0xff])
        key = (song, st)
        cnt = len(S)
        p = 0
        ob = self.outputBuffer
        minRun = self.minRun
        rd = self.minRunData[minRun]
        noRLE, noRLE16, noRLE24, noRLE32 = self.noRLE, self.noRLE16, self.noRLE24, self.noRLE32
        noFwdSearch, noBwdSearch = self.noFwdSearch, self.noBwdSearch
        debug2 = self.debug2

        # the other streams that forward searches look at
        others = []
        for sng in range(song, self.currentSong):
            for stx in range(st + 1 if sng == song else 0, MAXSTREAMS):
                # skip the omitted streams so we don't base compression decisions on them...
                if self.songs[sng].skipStreams[stx]:
                    continue
                self.stream_bytes(sng, stx)
                others.append((sng, stx))

        dbg = 0
        # used for collapsing consecutive inlines
        lastWasFwd = False
        lastFwdPos = 0
        lastFwdSize = 0

        # like the old one, force a fixed minrun at the beginning for backrefs to jump into
        if minRun > 1:
            firstSize = minRun - 1
            if firstSize > cnt:
                firstSize = cnt
            if debug2:
                out("Initial FWD %d bytes\n" % firstSize)
            lastWasFwd = True
            lastFwdPos = self.outputPos
            lastFwdSize = firstSize
            if self.outputPos >= OUTSIZE - firstSize - 1:
                out("Ran out of room in outputBuffer (maximum 64k!) Encode failed.\n")
                return False
            # 1 is the smallest legal length, so map it down
            firstSize -= 1
            if firstSize > MAXSIZE:
                firstSize = MAXSIZE
            op = self.outputPos
            ob[op] = INLINEBITS | (firstSize & 0xff)
            op += 1
            ob[op:op + firstSize + 1] = Sx[p:p + firstSize + 1]
            op += firstSize + 1
            p += firstSize + 1
            cnt -= firstSize + 1
            self.outputPos = op
            rd.cntFwds.cnt += 1
            rd.cntFwds.total += firstSize + 1

        while cnt > 0:
            if self.verbose:
                if dbg % 100 == 0:
                    out("  %5d rows (%2d passes) remain...      %s" %
                        (cnt, self.minRunMax - minRun + (self.minRunMax - self.minRunMin if minstep < 500 else 0), '\b' * 40))
                dbg += 1

            # First, check if this is an RLE run (each function defines its own limits)
            # The various runs are rated in /bytes saved/
            rleRun = 0 if noRLE else rle_size(S, p, cnt, 1)
            rle16Run = 0 if noRLE16 else rle_size(S, p, cnt, 2)
            rle24Run = 0 if noRLE24 else rle_size(S, p, cnt, 3)
            rle32Run = 0 if noRLE32 else rle_size(S, p, cnt, 4)

            # then check for string matches
            thisLen = cnt if cnt < 67 else 67   # maximum possible run for backref
            fakeLen = thisLen                   # we only truncate for fakeFwd, not the search

            # determine if there are any good overlaps inside this string and stop
            # at the first repeated data, if there are. We do this by sliding the
            # string over itself and checking how many sequential matches we find.
            if (not noFwdSearch) or (not noBwdSearch):
                bp = self._overlap(S, p, cnt, thisLen)
                if bp is not None and bp < fakeLen:
                    fakeLen = bp

            # now we have a string at str, length of thisLen
            bestBwdScore = 0
            bestBwdLen = 0
            bestBwdPos = 0

            # Search backward and see if this string or any subset matches, save the best score
            if not noBwdSearch:
                bestBwdLen, bestBwdPos, bestBwdScore = self.memorySearchBack(Sx, p, thisLen, self.outputPos)
                # the search compares one byte past the string (so a match can run into the
                # next data). At the end of the stream that byte is the end marker, not data -
                # a match on it would encode one byte too many and fail verify phase 2. (The C
                # version had the same bug.) Never let a backref run past the stream.
                if bestBwdLen > cnt:
                    bestBwdLen = cnt
                    bestBwdScore = bestBwdLen - 3 if bestBwdLen > 3 else 0

            # now try the forward search - save the best hit in terms of bytes saved.
            bestFwdLen = 0
            bestFwdScore = 0
            if not noFwdSearch:
                # note that we include the region INSIDE the current string, just in case!
                # minstep varies between '1' and '999' (which will keep the whole string)
                off = minstep if thisLen > minstep else thisLen
                bestFwdLen, bestFwdScore = self.stringSearchFwd(S, p, thisLen, key, p + off, bestFwdLen, bestFwdScore, off)
                # now check the remaining streams for forward refs
                for k in others:
                    bestFwdLen, bestFwdScore = self.stringSearchFwd(S, p, thisLen, k, 0, bestFwdLen, bestFwdScore)

            # backref takes priority over forward ref, since a forward ref can
            # use at least part of the same backref
            isBackref = False
            fakeFwd = False
            if bestBwdScore > 0:
                isBackref = True
            elif bestFwdScore < minRun:
                # we have nothing, not even a forward, so check for RLE to end the string
                for idx in range(1, thisLen - 1):
                    if not noRLE and rle_size(S, p + idx, thisLen - idx, 1) > 0:
                        thisLen = idx
                        break
                    if not noRLE16 and rle_size(S, p + idx, thisLen - idx, 2) > 0:
                        thisLen = idx
                        break
                    if not noRLE24 and rle_size(S, p + idx, thisLen - idx, 3) > 0:
                        thisLen = idx
                        break
                    if not noRLE32 and rle_size(S, p + idx, thisLen - idx, 4) > 0:
                        thisLen = idx
                        break
                # don't take more than the RLE determined
                if thisLen < fakeLen:
                    fakeLen = thisLen
                # going to do a fake fwd, but only as far as the determined string
                bestFwdLen = fakeLen
                thisLen = fakeLen
                fakeFwd = True      # tells us to ignore forward for RLE test

            # finally, determine whether we should RLE instead of doing a string
            doRLE = self.alwaysRLE
            if isBackref:
                if rleRun > bestBwdScore or rle16Run > bestBwdScore or rle24Run > bestBwdScore or rle32Run > bestBwdScore:
                    doRLE = True
            else:
                if fakeFwd:
                    doRLE = True
                if rleRun > bestFwdScore or rle16Run > bestFwdScore or rle24Run > bestFwdScore or rle32Run > bestFwdScore:
                    doRLE = True

            if debug2:
                out("%d:[%d] Search: %3d BestBwd: %3d BestFwd: %3d%s RLE: %3d RLE16: %3d RLE24: %3d  RLE32: %3d Decided: " %
                    (st, minRun, thisLen, bestBwdScore, bestFwdScore, "*" if fakeFwd else " ",
                     rleRun, rle16Run, rle24Run, rle32Run))

            if doRLE:
                # if we don't have an RLE (such as possible in the fakeFwd case)
                # then we'll fall out of here into the string handler
                if rle16Run > rleRun:
                    rleRun = 0
                if rle24Run > rleRun:
                    rleRun = 0
                if rle24Run > rle16Run:
                    rle16Run = 0
                if rle32Run > rleRun:
                    rleRun = 0
                if rle32Run > rle24Run:
                    rle24Run = 0
                if rle32Run > rle16Run:
                    rle16Run = 0

                if rleRun > 0:
                    if debug2:
                        out("RLE\n")
                    lastWasFwd = False
                    if self.outputPos >= OUTSIZE - 2:
                        out("Ran out of room in outputBuffer (maximum 64k!) Encode failed.\n")
                        return False
                    # rleRun is bytes saved, so that's number of RLE bytes minus 2. An
                    # encode value of 0 means 3.
                    rleRun -= 1
                    if rleRun > 31:
                        rleRun = 31
                    op = self.outputPos
                    ob[op] = RLEBITS | rleRun
                    ob[op + 1] = S[p]
                    self.outputPos = op + 2
                    p += rleRun + 3
                    cnt -= rleRun + 3
                    rd.cntRLEs.cnt += 1
                    rd.cntRLEs.total += rleRun + 3
                    continue
                for w, run, bits, stat in ((2, rle16Run, RLE16BITS, rd.cntRLE16s),
                                           (3, rle24Run, RLE24BITS, rd.cntRLE24s),
                                           (4, rle32Run, RLE32BITS, rd.cntRLE32s)):
                    if run > 0:
                        if debug2:
                            out("RLE%d\n" % (w * 8))
                        lastWasFwd = False
                        if self.outputPos >= OUTSIZE - (w + 1):
                            out("Ran out of room in outputBuffer (maximum 64k!) Encode failed.\n")
                            return False
                        # run is scored as bytes saved, so that's number of RLE cycles
                        # times w, minus w+1. But we want to encode the number of runs minus 2
                        run = (run + w + 1) // w - 2
                        if run > 0x1f:
                            run = 0x1f
                        op = self.outputPos
                        ob[op] = bits | run
                        ob[op + 1:op + 1 + w] = S[p:p + w]
                        self.outputPos = op + 1 + w
                        p += (run + 2) * w
                        cnt -= (run + 2) * w
                        stat.cnt += 1
                        stat.total += (run + 2) * w
                        break
                else:
                    run = None
                if run is not None:
                    continue

            # handle it as a string
            if isBackref:
                if debug2:
                    out("Back\n")
                lastWasFwd = False
                if self.outputPos >= OUTSIZE - 3:
                    out("Ran out of room in outputBuffer (maximum 64k!) Encode failed.\n")
                    return False
                # 4 is the smallest legal length, so map it down
                bestBwdLen -= 4
                if bestBwdLen > MAXSIZE:
                    bestBwdLen = MAXSIZE
                op = self.outputPos
                ob[op] = BACKREFBITS | bestBwdLen
                op += 1
                # position is relative to THIS point, 16-bit signed result
                bestBwdPos = (bestBwdPos - op) & 0xffff
                ob[op] = bestBwdPos // 256
                ob[op + 1] = bestBwdPos % 256
                self.outputPos = op + 2
                p += bestBwdLen + 4
                cnt -= bestBwdLen + 4
                rd.cntBacks.cnt += 1
                rd.cntBacks.total += bestBwdLen + 4
                continue
            else:
                if debug2:
                    out("FakeFwd" if fakeFwd else "Fwd")
                # don't take more than this - there should be a backref there
                if fakeLen < bestFwdLen:
                    bestFwdLen = fakeLen
                    thisLen = fakeLen

                # if the last was also an inline reference, we might collapse this one
                # into it, if it fits. The maximum size of a forward is 64 bytes.
                if lastWasFwd and lastFwdSize + bestFwdLen <= 64:
                    if debug2:
                        out(" (Merged)\n")
                    if self.outputPos >= OUTSIZE - bestFwdLen:
                        out("Ran out of room in outputBuffer (maximum 64k!) Encode failed.\n")
                        return False
                    # fix up the size output - remember the /actual/ size, not the encoded one
                    lastFwdSize += bestFwdLen
                    ob[lastFwdPos] = (INLINEBITS | (lastFwdSize - 1)) & 0xff
                    # now append the bytes
                    bestFwdLen -= 1
                    op = self.outputPos
                    n = bestFwdLen + 1
                    ob[op:op + n] = Sx[p:p + n]
                    self.outputPos = op + n
                    p += n
                    cnt -= n
                    # stats get screwy here, but it'll probably be close enough
                    if fakeFwd:
                        rd.cntInlines.total += bestFwdLen - 1
                    else:
                        rd.cntFwds.total += bestFwdLen - 1
                else:
                    if debug2:
                        out("\n")
                    # remember this one - store size BEFORE we subtract 1
                    lastWasFwd = True
                    lastFwdPos = self.outputPos
                    lastFwdSize = bestFwdLen
                    if self.outputPos >= OUTSIZE - bestFwdLen - 1:
                        out("Ran out of room in outputBuffer (maximum 64k!) Encode failed.\n")
                        return False
                    # 1 is the smallest legal length, so map it down
                    bestFwdLen -= 1
                    if bestFwdLen > MAXSIZE:
                        bestFwdLen = MAXSIZE
                    op = self.outputPos
                    ob[op] = INLINEBITS | bestFwdLen
                    op += 1
                    n = bestFwdLen + 1
                    ob[op:op + n] = Sx[p:p + n]
                    self.outputPos = op + n
                    p += n
                    cnt -= n
                    if fakeFwd:
                        rd.cntInlines.cnt += 1
                        rd.cntInlines.total += bestFwdLen + 1
                    else:
                        rd.cntFwds.cnt += 1
                        rd.cntFwds.total += bestFwdLen + 1
                continue

        # Set the end flag for the stream - three bytes - a long back reference offset of 0
        if self.outputPos >= OUTSIZE - 3:
            out("Ran out of room in outputBuffer (maximum 64k!!) Encode failed.\n")
            return False
        op = self.outputPos
        ob[op] = BACKREFBITS
        ob[op + 1] = 0
        ob[op + 2] = 0
        self.outputPos = op + 3

        if self.verbose:
            out(' ' * 40 + '\b' * 40)
        return True

    @staticmethod
    def _overlap(S, p, cnt, thisLen):
        """Slide the string over itself looking for repeated data. Returns the
        position to truncate a fake forward at, or None. This reproduces the
        original state machine exactly (including the match state carrying
        over from one offset to the next)."""
        match = 0
        matchpos = 0
        bestmatch = 0
        bestpos = 0
        for off in range(1, thisLen):
            # it's okay to search off the string if there's room
            testlen = cnt if off + thisLen > cnt else thisLen
            if off + testlen > cnt:
                testlen = cnt - off     # off end of string
            if testlen <= 0:
                continue
            a = S[p + off:p + off + testlen]
            b = S[p:p + testlen]
            tst = 0
            while tst < testlen:
                if match and tst >= matchpos:
                    # past estimated truncation point
                    match = 0
                    matchpos = 0
                if a[tst] != b[tst]:
                    match = 0
                    matchpos = 0
                    # skip ahead to the next possible match
                    nxt = tst + 1
                    while nxt < testlen and a[nxt] != b[nxt]:
                        nxt += 1
                    tst = nxt
                    continue
                if match == 0:
                    match = 1
                    matchpos = off + tst
                else:
                    match += 1
                    if match > bestmatch:
                        bestmatch = match
                        bestpos = matchpos
                tst += 1
        # minimum 4 because a backref only saves if it's more than 3 bytes long
        if bestmatch >= 4:
            return bestpos
        return None

    def compress_streams(self, song, streams, label):
        """Compress each listed stream of a song, keeping the best minrun result."""
        for st in streams:
            s = self.songs[song]
            if s.skipStreams[st]:
                if self.verbose:
                    out("SBF skip    song %d, stream %d...\n" % (song, st))
                s.streamOffset[st] = 0      # no stream encoded
                continue
            if self.verbose:
                out(label(song, st, False))
            s.streamOffset[st] = self.outputPos

            bestRun = 0
            bestDive = 0
            bestSize = 65536

            # experimental deep dive code - tries all the likely combinations of switches.
            # This takes a really long time and frankly doesn't help much. So... hidden switch. ;)
            deepdive = 0
            while deepdive < 0x40:
                if self.doDeepDive:
                    self.noRLE = bool(deepdive & 0x01)
                    self.noRLE16 = bool(deepdive & 0x02)
                    self.noRLE24 = bool(deepdive & 0x04)
                    self.noRLE32 = bool(deepdive & 0x08)
                    self.noFwdSearch = bool(deepdive & 0x10)
                    self.noBwdSearch = bool(deepdive & 0x20)
                    if self.noBwdSearch and not self.noFwdSearch:
                        deepdive += 1
                        continue
                    if self.verbose:
                        out("\r%s, dive %d..." % (label(song, st, True), deepdive))
                    if self.debug2:
                        out("DEEP DIVE: %d noRLE:%d noRLE16:%d noRLE24:%d noRLE32:%d noFwd:%d noBwd:%d\n" %
                            (deepdive, self.noRLE, self.noRLE16, self.noRLE24, self.noRLE32, self.noFwdSearch, self.noBwdSearch))
                else:
                    # jump right to last loop, don't touch options
                    deepdive = 0x3f

                # this loop only tests 2 starting steps - 4 and 998 (and that's more of a dummy for 'all')
                for stepLen in (4, 998):
                    for minRun in range(self.minRunMin, self.minRunMax):
                        self.minRun = minRun
                        self.minRunData[minRun].reset()
                        self.outputPos = s.streamOffset[st]
                        if not self.compressStream(song, st, stepLen):
                            return False
                        size = self.outputPos - s.streamOffset[st]
                        if self.debug2:
                            out("[%d] got size %d (Mode %d)" % (minRun, size, 1 if stepLen < 500 else 2))
                        if size < bestSize:
                            if self.debug2:
                                out(" (BEST!)")
                            bestSize = size
                            bestRun = minRun
                            bestDive = deepdive
                            self.bestRunBuffer = bytes(self.outputBuffer[s.streamOffset[st]:self.outputPos])
                        if self.debug2:
                            out("\n")
                deepdive += 1

            # reload the best one...
            if self.verbose:
                out("%4d bytes at minrun %d\n" % (bestSize, bestRun))
                if self.doDeepDive:
                    self.noRLE = bool(bestDive & 0x01)
                    self.noRLE16 = bool(bestDive & 0x02)
                    self.noRLE24 = bool(bestDive & 0x04)
                    self.noRLE32 = bool(bestDive & 0x08)
                    self.noFwdSearch = bool(bestDive & 0x10)
                    self.noBwdSearch = bool(bestDive & 0x20)
                    out("  BEST DIVE: %d noRLE:%d noRLE16:%d noRLE24:%d noRLE32:%d noFwd:%d noBwd:%d\n" %
                        (bestDive, self.noRLE, self.noRLE16, self.noRLE24, self.noRLE32, self.noFwdSearch, self.noBwdSearch))

            so = s.streamOffset[st]
            self.outputBuffer[so:so + bestSize] = self.bestRunBuffer
            self.outputPos = so + bestSize
            self.minRunData[MAXRUN].add(self.minRunData[bestRun])
        return True

    def print_stats(self):
        t = self.minRunData[MAXRUN]
        out("  %d RLE encoded sequences, avg length %d\n" % (t.cntRLEs.cnt, t.cntRLEs.avg(3)))
        out("  %d RLE16 encoded sequences, avg length %d\n" % (t.cntRLE16s.cnt, t.cntRLE16s.avg(2)))
        out("  %d RLE24 encoded sequences, avg length %d\n" % (t.cntRLE24s.cnt, t.cntRLE24s.avg(2)))
        out("  %d RLE32 encoded sequences, avg length %d\n" % (t.cntRLE32s.cnt, t.cntRLE32s.avg(2)))
        out("  %d backref sequences, avg length %d\n" % (t.cntBacks.cnt, t.cntBacks.avg(4)))
        out("  %d inline sequences, avg length %d\n" % (t.cntInlines.cnt, t.cntInlines.avg(1)))
        out("  %d fwdref inlines, avg length %d\n" % (t.cntFwds.cnt, t.cntFwds.avg(1)))

    def write_output(self):
        try:
            with open(self.szFileOut, 'wb') as fp:
                fp.write(self.outputBuffer[:self.outputPos])
        except OSError as e:
            out("Failed to open output file '%s', code %d\n" % (self.szFileOut, e.errno or 0))
            return False
        return True

    # ------------------------------------------------------------------

    def packBinary(self, szIn, szOut):
        """Special mode to use as a general-purpose, single-file compressor."""
        if szIn is None or szOut is None:
            out("Can't find files for pack: In=%s, Out=%s\n" % (szIn, szOut))
            return 1
        try:
            with open(szIn, 'rb') as fp:
                data = fp.read()
        except OSError as e:
            out("Can't open input file, code %d: %s\n" % (e.errno or 0, szIn))
            return 1

        self.currentSong = 1
        s = self.songs[0]
        s.outStream[0] = list(data) + [0xffff]
        s.streamCnt[0] = len(data)
        out(" - read %d bytes...\n" % s.streamCnt[0])

        self.outputBuffer = bytearray(b'\xff' * OUTSIZE)
        self.outputPos = 0
        self.minRunData[MAXRUN].reset()

        if not self.compress_streams(0, [0], lambda song, st, dive: "SBF packing binary" if dive else "SBF packing binary data..."):
            return 1

        # word align the tables so the TI can pull a word at a time
        if self.outputPos & 1:
            self.outputBuffer[self.outputPos] = 0
            self.outputPos += 1

        out("\nBinary compressed to %d bytes\n" % self.outputPos)
        if self.verbose and not self.doDeepDive:
            self.print_stats()
        if not self.write_output():
            return 1
        out("\n** DONE **\n")
        return 0

    def usage(self):
        out("vgmcomp2 [-d] [-dd] [-v] [-minrun s,e] [-forcechan c] [-alwaysrle] [-norle] [-norle16] [-norle24] [-norle32] [-nofwd] [-nobwd] <-ay|-sn> <filenamein1.psg> [<filenamein2.psg>...] <filenameout.sbf>\n")
        out("\nProvides a compressed (sound compressed format) file from\n")
        out("an input file containing either PSG or AY-3-8910 data\n")
        out("Except for the noise handling, the output is the same.\n")
        out("Specify either -ay for the AY-3-8910 data or -sn for PSG data\n")
        out("Then input file(s) and lastly output filename.\n")
        out("\n-d - add extra parser debug output\n")
        out("-dd - add extra compressor debug output (does not include -d)\n")
        out("-v - add extra verbose information\n")
        out("-minrun - specify start and end for minrun search. Default %d,%d. Maximum 0,20\n" % (self.minRunMin, self.minRunMax))
        out("-forcechan - force channel 'c' to be included, even if mute. Useful for SN tunes using voice 2 ONLY for noise frequency, which would otherwise be dropped.\n")
        out("\nThe following tuning options may very rarely be helpful. They apply to the SBF compression and not the initial RLE pack:\n")
        out("-alwaysrle - always use RLE over string if available - the following disables are still honored\n")
        out("-norle - disable single-byte RLE encoding\n")
        out("-norle16 - disable 16-bit RLE encoding\n")
        out("-norle24 - disable 24-bit RLE encoding\n")
        out("-norle32 - disable 32-bit RLE encoding\n")
        out("-nofwd - disable forward searching\n")
        out("-nobwd - disable backward searching (implies nofwd, unlikely to be useful)\n")
        out("\nvgmcomp2 -pack <filenamein1.bin> <filenameout.sbf>\n")
        out("Special mode that packs a binary file - see documentation. Many of the above flags are helpful.\n")

    def main(self, argv):
        out("VGMComp2 Compression Tool - v20210901 (Python)\n\n")
        argc = len(argv)
        songs = self.songs

        # parse arguments
        nextarg = -1
        setAY = setSN = setSID = False
        idx = 1
        while idx < argc:
            a = argv[idx]
            if a[:1] == '-':
                c1 = a[1:2]
                c2 = a[2:3]
                if c1 == 'h':
                    # cover 'help' by not loading the filename arg
                    break
                elif c1 == 'd' and c2 == 'd':
                    # secret: "-dd" for encoding debug. You still need "-d" for the test debug
                    self.debug2 = True
                elif c1 == 'd' and c2 == '':
                    self.debug = True
                elif c1 == 'v':
                    self.verbose = True
                elif a == '-sn':
                    for x in range(MAXSONGS):
                        songs[x].setType(TYPE_SN)
                    self.noiseMask = NOISE_MASK
                    self.toneMask = TONE_MASK
                    setSN = True
                    if setAY or setSID:
                        out("Can't select multiple PSG options.\n")
                        return 1
                elif a == '-ay':
                    for x in range(MAXSONGS):
                        songs[x].setType(TYPE_AY)
                    self.noiseMask = NOISE_MASK_AY
                    self.toneMask = TONE_MASK_AY
                    setAY = True
                    if setSN or setSID:
                        out("Can't select multiple PSG options.\n")
                        return 1
                elif a == '-sid':
                    out("Skip streams 3 and 7 for SID\n")
                    for x in range(MAXSONGS):
                        songs[x].setType(TYPE_SID)
                    self.noiseMask = NOISE_MASK_SID
                    self.toneMask = TONE_MASK_SID
                    setSID = True
                    if setSN or setAY:
                        out("Can't select multiple PSG options.\n")
                        return 1
                elif a == '-minrun':
                    if songs[0].chipType == TYPE_NONE:
                        out("Pass -sn, -ay or -sid as first argument.\n")
                        return 1
                    idx += 1
                    if idx >= argc:
                        out("Not enough arguments for minrun!\n")
                        return 1
                    m = re.match(r'\s*([+-]?\d+),\s*([+-]?\d+)', argv[idx])
                    if not m:
                        out("Parse error on minrun, must be like: -minrun 1,7\n")
                        return 1
                    self.minRunMin, self.minRunMax = int(m.group(1)), int(m.group(2))
                    if self.minRunMin < 1:
                        out("Minimum run must be at least 1\n")
                        return 1
                    self.minRunMax += 1
                    if self.minRunMax < self.minRunMin:
                        out("MinRunMax must be larger than MinRunMin, got %d,%d\n" % (self.minRunMin, self.minRunMax))
                        return 1
                    if self.minRunMax > MAXRUN:
                        out("MinRunMax must be less than %d\n" % MAXRUN)
                        return 1
                elif a == '-forcechan':
                    if songs[0].chipType == TYPE_NONE:
                        out("Pass -sn, -ay or -sid as first argument.\n")
                        return 1
                    idx += 1
                    if idx >= argc:
                        out("Not enough arguments for forcechan!\n")
                        return 1
                    chan = scan_int(argv[idx])
                    if chan is None:
                        out("Parse error on forcechan\n")
                        return 1
                    if chan < 0 or chan > 3:
                        out("Valid channels are 0-3\n")
                        return 1
                    for x in range(MAXSONGS):
                        songs[x].forceStreams[chan] = True
                        songs[x].forceStreams[chan + 4] = True
                elif a == '-alwaysrle':
                    self.alwaysRLE = True
                elif a == '-norle':
                    self.noRLE = True
                elif a == '-norle16':
                    self.noRLE16 = True
                elif a == '-norle24':
                    self.noRLE24 = True
                elif a == '-norle32':
                    self.noRLE32 = True
                elif a == '-nofwd':
                    self.noFwdSearch = True
                elif a == '-nobwd':
                    self.noBwdSearch = True
                    self.noFwdSearch = True     # no point searching forward if a back search will never find it
                elif a == '-deepdive':
                    self.doDeepDive = True      # secret option that tries most switches on each stream - very slow
                elif a == '-checkanyway':
                    self.checkAnyway = True     # secret option that does a stream decode in phase 2 even if length is wrong
                elif a == '-pack':
                    self.pack = True
                else:
                    out("Unknown switch '%s'\n" % a)
            else:
                # no more arguments, into the filenames
                nextarg = idx
                break
            idx += 1

        # get the output file as the last one
        if nextarg < argc - 1:
            self.szFileOut = argv[argc - 1]
            argc -= 1
        else:
            out("Not enough input and output arguments!\n")
            return 1

        s0 = songs[0]
        notype = not s0.isAY() and not s0.isSN() and not s0.isSID()
        if len(self.szFileOut) == 0 or (notype and not self.pack):
            if notype:
                out("* You must specify -ay, -sn or -sid for output type\n")
            self.usage()
            return 1

        if nextarg < 0:
            out("No input files specified, nothing to do.\n")
            return 1

        if self.pack:
            return self.packBinary(argv[nextarg], self.szFileOut)

        # loop through all the songs
        totalC = 0
        for fileIdx in range(nextarg, argc):
            try:
                with open(argv[fileIdx], 'r', errors='replace') as fp:
                    lines = fp.read().splitlines(keepends=True)
            except OSError:
                out("Failed to open input file '%s'\n" % argv[fileIdx])
                return 2
            s = songs[self.currentSong]
            for ch in range(TONE1, NOISE + 1):
                if not self.loadDataCSV(lines, ch, s, ch * 2, ch == NOISE):
                    out("Failed reading channel %d from '%s'\n" % (ch, argv[fileIdx]))
                    return 1
            if self.verbose:
                out("Read %d lines from '%s'\n" % (s.outCnt, argv[fileIdx]))
            totalC += s.outCnt
            self.currentSong += 1
            if self.currentSong >= MAXSONGS:
                out("Too many songs - max is %d!\n" % MAXSONGS)
                return 1
        if totalC == 0:
            out("No input files specified, nothing to do.\n")
            return 1
        if self.verbose:
            out("Total of %d rows from %d songs\n" % (totalC, self.currentSong))

        # build a 256 entry note table in noteTable[], and convert the notes to it.
        # The first note needs to be 001, for consistency. We use that for mutes alot.
        self.noteTable[0] = 1
        self.noteCnt = 1
        oldNoteCnt = 1
        lookup = {1: 0}
        for thisSong in range(self.currentSong):
            s = songs[thisSong]
            for idx in range(s.outCnt):
                for chan in range(TONE1, TONE3 + 1):   # we don't need to scan the noise channel
                    note = s.VGMDAT[chan][idx]
                    masked = note & self.toneMask
                    if masked != note:
                        out("Warning - out of range note clipped (song %d, row %d, channel %d). Songs should be pre-processed for target chip!\n" %
                            (thisSong, idx, chan))
                    note = masked
                    match = lookup.get(note, -1)
                    if match >= MAXNOTES * MAXSLACK:
                        match = -1
                    if match == -1:
                        if self.noteCnt < MAXNOTES * MAXSLACK:
                            self.noteTable[self.noteCnt] = note
                            lookup[note] = self.noteCnt
                        # if we overflow, keep counting but don't store
                        match = self.noteCnt
                        self.noteCnt += 1
                    s.VGMDAT[chan][idx] = match
            if self.currentSong > 1:
                if self.verbose:
                    out("Song %d adds %d notes to note table (total %d)\n" % (thisSong, self.noteCnt - oldNoteCnt, self.noteCnt))
            if self.noteCnt > MAXNOTES * MAXSLACK:
                out("Too many notes in song (%d), try reducing count%s\n" %
                    (self.noteCnt, " or try stacking fewer songs." if self.currentSong > 1 else "."))
                return 1
            oldNoteCnt = self.noteCnt
        if self.verbose:
            out("Songbank contains %d/%d notes.\n\n" % (self.noteCnt, MAXNOTES))
        if self.noteCnt > MAXNOTES:
            out("Too many total notes, must be under 256 (got %d)\n" % self.noteCnt)
            out("Try stacking fewer songs, the overhead for a new SBF is small\n")
            return 1

        # do the RLE pack. It's necessary because it allows us to have RLE in the post-encoded stream
        for idx in range(self.currentSong):
            s = songs[idx]
            # do a quick test to see if there are any streams that we should skip because they are empty
            # we only check volume, since we can't be sure about the frequency channel HAVING a mute
            hasNotes = [False] * 4
            for voc in range(TONE1, NOISE + 1):
                vols = s.VGMVOL[voc]
                if s.isSN():
                    hasNotes[voc] = any(v < 0xf for v in vols)
                else:
                    hasNotes[voc] = any(v > 0 for v in vols)
            if self.verbose:
                out("RLE Packing song %d (%d rows)...\n" % (idx, s.outCnt))
            for voc in range(TONE1, NOISE + 1):
                if (not hasNotes[voc]) and (not s.forceStreams[voc]):
                    s.skipStreams[voc] = True
                    s.skipStreams[voc + 4] = True
                    out("- Skipping streams %d and %d due to no audio\n" % (voc, voc + 4))
                if s.forceStreams[voc]:
                    s.skipStreams[voc] = False
                    s.skipStreams[voc + 4] = False
                    out("- Forcing streams %d and %d due to forcechan\n" % (voc, voc + 4))

            if not self.initialRLE(s):
                return 1
            if self.verbose:
                total = 0
                names = ["Tone 1", "Tone 2", "Tone 3", "Noise ", "Vol  1", "Vol  2", "Vol  3", "Vol  4", "TimeSt"]
                for k in range(MAXSTREAMS):
                    if not s.skipStreams[k]:
                        total += s.streamCnt[k]
                        out("  - %s to %d rows\n" % (names[k], s.streamCnt[k]))
                out("  = %d bytes to %d bytes\n" % (s.outCnt * (2 + 2 + 2 + 1 + 1 + 1 + 1 + 1), total))

        # test the RLE process
        for idx in range(self.currentSong):
            if self.verbose:
                out("RLE Testing song %d...\n" % idx)
            if not self.testInitialRLE(songs[idx]):
                return 1
        if self.verbose:
            out("RLE tests successful.\n\n")

        # prepare the output binary blob
        ob = self.outputBuffer = bytearray(b'\xff' * OUTSIZE)
        ob[STREAMTABLE] = 0
        ob[STREAMTABLE + 1] = 0     # song stream pointer table, filled in later
        ob[NOTETABLE] = 0
        ob[NOTETABLE + 1] = 0       # note table pointer table, filled in later
        self.outputPos = NOTETABLE + 2
        self.minRunData[MAXRUN].reset()

        # Individually compress each of the 9 channels (all treated the same)
        for song in range(self.currentSong):
            if not self.compress_streams(song, range(MAXSTREAMS),
                                         lambda sg, st, dive: ("SBF packing song %d, stream %d" if dive else "SBF packing song %d, stream %d...") % (sg, st)):
                return 1

        # word align the tables so the TI can pull a word at a time
        if self.outputPos & 1:
            ob[self.outputPos] = 0
            self.outputPos += 1

        # write out the tables - the stream table is first
        ob[STREAMTABLE] = self.outputPos // 256
        ob[STREAMTABLE + 1] = self.outputPos % 256
        if self.debug:
            out("Stream table @ 0x%02X%02X:\n" % (ob[STREAMTABLE], ob[STREAMTABLE + 1]))
        for song in range(self.currentSong):
            for st in range(MAXSTREAMS):
                if self.outputPos >= OUTSIZE - 2:
                    out("Ran out of room in outputBuffer (maximum 64k!) Encode failed.\n")
                    return 0
                so = songs[song].streamOffset[st]
                ob[self.outputPos] = so // 256
                ob[self.outputPos + 1] = so % 256
                self.outputPos += 2
                if self.debug:
                    out("  [%d]: 0x%04X -> 0x%02X%02X\n" % (st, so, ob[self.outputPos - 2], ob[self.outputPos - 1]))

        # then the note table
        ob[NOTETABLE] = self.outputPos // 256
        ob[NOTETABLE + 1] = self.outputPos % 256
        if self.debug:
            out("Note table @ 0x%02X%02X:\n" % (ob[NOTETABLE], ob[NOTETABLE + 1]))
        for nt in range(self.noteCnt):
            if self.outputPos >= OUTSIZE - 2:
                out("Ran out of room in outputBuffer (maximum 64k!) Encode failed.\n")
                return 0
            n = self.noteTable[nt]
            # the note table is formatted for the first song's chip type
            if songs[0].isSN():
                # PSG uses a two byte format, where the first byte contains the least significant
                # nibble plus a command nibble, and the second byte the most significant 6 bits
                b1, b2 = n & 0xf, (n >> 4) & 0x3f
            elif songs[0].isAY():
                # AY uses two registers. The even register contains the least significant
                # 8 bits, and the odd register contains the most significant 4 bits
                b1, b2 = n & 0xff, (n >> 8) & 0xf
            elif songs[0].isSID():
                # SID uses two registers, and is stored little endian first, full 16 bits
                b1, b2 = n & 0xff, (n >> 8) & 0xff
            else:
                out("Output failed - neither PSG, AY, nor SID mode set?\n")
                return 0
            ob[self.outputPos] = b1
            ob[self.outputPos + 1] = b2
            self.outputPos += 2
            if self.debug:
                out("  [%3d]: 0x%04X -> 0x%02X%02X\n" % (nt, n, b1, b2))

        # test the SBF process
        for idx in range(self.currentSong):
            if not self.testOutputSBF(songs[idx], idx):
                return 1

        # it all seems to have worked
        out("Successful!\n")

        # emit some stats
        totalRows = sum(songs[idx].outCnt for idx in range(self.currentSong))
        totalTime = int(totalRows / 60.0 * 100 + 0.5) / 100.0
        bps = int(self.outputPos / totalTime * 1000 + 0.5) / 1000.0 if totalTime else float('inf')
        out("\n%d songs (%f seconds) compressed to %d bytes (%f bytes/second @ 60hz)\n" %
            (self.currentSong, totalTime, self.outputPos, bps))
        if self.verbose and not self.doDeepDive:
            self.print_stats()

        if not self.write_output():
            return 1
        out("\n** DONE **\n")
        return 0


def main(argv):
    return Compressor().main(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
