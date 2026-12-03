"""
Song loading shared by testPlayer and psg2vgm.

Both tools accept the same inputs:
  - a file prefix (finds <prefix>_tonXX.60hz / _noiXX.60hz, also 50/30/25hz)
  - a list of channel files
  - a prepared PSG file (4 channels, 8 columns)
  - a compressed SBF file (needs -sn, -ay or -sid to decode)

This follows the testPlayer version of the loaders, which is the newer of the
two (the old psg2vgm SBF unpacker treated back references as absolute, which
no longer matches the compressor).
"""

import math
import sys

from .cfmt import out

MAXTICKS = 432000
MAXCHANNELS = 100
MAXHEATMAP = 45

NOISE_MASK = 0x00FFF
NOISE_TRIGGER = 0x10000
NOISE_PERIODIC = 0x20000

# lookup table to map PSG volume to linear 8-bit. AY is assumed close enough.
# mapVolume assumes the order of this table for mute suppression
volumeTable = [254, 202, 160, 128, 100, 80, 64, 50, 40, 32, 24, 20, 16, 12, 10, 0]

TYPEBACKREF = 0xc0
TYPEBACKREF2 = 0xe0
TYPERLE16 = 0x80
TYPERLE24 = 0xa0
TYPERLE = 0x40
TYPERLE32 = 0x60
TYPEINLINE = 0x00
TYPEINLINE2 = 0x20


class Stream:
    """state for unpacking one stream of an SBF"""
    def __init__(self, mainPtr):
        self.mainPtr = mainPtr      # the main index in the decompression. If 0, we are done.
        self.curPtr = 0             # where are are currently getting data from
        self.curBytes = 0           # current bytes left
        self.framesLeft = 0         # number of frames left on the current RLE (not used for tone channels)
        self.curType = 0xff         # the mask of the type


class _Exit(Exception):
    pass


class SongData:
    def __init__(self, testay=False, testpsg=False, testsid=False, forceNoise=None, heatmap=False):
        self.testay = testay
        self.testpsg = testpsg
        self.testsid = testsid
        self.forceNoise = forceNoise or [False] * MAXCHANNELS
        self.heatmap = heatmap
        self.dat = []           # per channel lists
        self.vol = []
        self.isNoise = []
        self.info = []          # per row debug info (noise byte from SBF)
        self.adr = []           # per row heatmap addresses (lists)
        self.cnt = 0            # total rows
        self.thisHeatMap = 0
        self.totalHeatMap = 0
        self.cntHeatMap = 0
        self.smallestHeatMap = 9999
        self.biggestHeatMap = 0

    @property
    def chan(self):
        return len(self.dat)

    def mapVolume(self, nTmp):
        """input: 8 bit linear volume, output: 15 (silent) to 0 (max)"""
        # SID is linear, so it's easy
        if self.testsid:
            return 15 - int(nTmp / 17)
        nBest = -1
        nDistance = 0x7fffffff
        for idx in range(16):
            d = abs(volumeTable[idx] - nTmp)
            if d < nDistance:
                nBest = idx
                nDistance = d
        # don't return mute unless the input was mute
        if nBest == 15 and nTmp != 0:
            nBest -= 1
        return nBest

    def _set_adr(self, row, slot, val):
        while len(self.adr) <= row:
            self.adr.append([0] * MAXHEATMAP)
        if slot < MAXHEATMAP:
            self.adr[row][slot] = val

    # ------------------------------------------------------------------

    @staticmethod
    def _scan_cols(line, hexmode):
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
            while pos < n and line[pos] in ' \t\r\n\v\f':
                pos += 1
            if pos >= n:
                if i == 0 and not hexmode:
                    return -1, vals
                break
            start = pos
            neg = False
            if line[pos] in '+-':
                neg = line[pos] == '-'
                pos += 1
            digits = '0123456789abcdefABCDEF' if hexmode else '0123456789'
            if hexmode and line[pos:pos + 2] in ('0x', '0X') and pos + 2 < n and line[pos + 2] in digits:
                pos += 2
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

    def loadDataCSV(self, raw, column, noise, scalevol):
        """Load one channel from a text file (raw bytes). column is the first
        input column (from 0), scalevol scales PSG volumes back to 8-bit linear."""
        oldcnt = self.cnt
        maxsize = max(len(raw), 1)
        chan = self.chan
        D = []
        V = []
        self.dat.append(D)
        self.vol.append(V)
        self.isNoise.append(noise)
        text = raw.decode('latin-1')
        lines = text.splitlines(keepends=True)
        pos = 0
        cnt = 0
        for b2 in lines:
            pos += len(b2)
            if self.heatmap:
                # just to put something in there, scale to 0-65535
                self._set_adr(cnt, 0, self.adr[cnt][0] if cnt < len(self.adr) else 0)
                for idx in range(1, MAXHEATMAP):
                    self.adr[cnt][idx] = 0
                self._set_adr(cnt, chan, int((float(pos) / maxsize) * 65535))
            line = b2[:255]
            cols, vals = self._scan_cols(line, True)
            if cols == 0:
                cols, vals = self._scan_cols(line, False)
            if cols < column + 2:
                out("Error parsing line %d\n" % (cnt + 1))
                return False
            d = vals[column]
            if scalevol:
                if self.testsid:
                    # SID volumes are linear
                    v = (vals[column + 1] & 0x0f) * 17
                    # scale frequency back to PSG range for test play
                    # SID hz = code * 0.0596, SN code = 111860.8/hz
                    d = int(111860.8 / (d * 0.0596) + 0.5) if d else 0x7fffffff
                elif self.testay:
                    # ay volume levels are inverted from sn
                    v = volumeTable[15 - (vals[column + 1] & 0x0f)]
                else:
                    v = volumeTable[vals[column + 1] & 0x0f]
            else:
                v = vals[column + 1]

            if noise:
                d &= NOISE_MASK | NOISE_TRIGGER | NOISE_PERIODIC   # limit input
                v &= 0xff
                if scalevol:
                    if not self.testay:
                        # the noise needs to be converted back to a shift rate too
                        mask = d & NOISE_TRIGGER
                        periodic = (d & 0x4) == 0
                        t = d & 3
                        if t == 0:
                            t = 0x10
                        elif t == 1:
                            t = 0x20
                        elif t == 2:
                            t = 0x40
                        elif chan > 0:
                            t = self.dat[chan - 1][cnt] & 0x3ff     # works if you aren't being weird
                        d = mask | (NOISE_PERIODIC if periodic else 0) | t
                    else:
                        # shift rate is fine, but the volume needs to be converted. This
                        # relies on noise being loaded last, and it may alter the channel before it
                        mute = vals[column + 1] & 0x0f
                        v = 0
                        if chan >= 3:
                            if (mute & 0x08) == 0:
                                v = self.vol[chan - 1][cnt]     # channel C
                            if (mute & 0x04) == 0:
                                v = self.vol[chan - 2][cnt]     # channel B
                            if (mute & 0x02) == 0:
                                v = self.vol[chan - 3][cnt]     # channel A
                            if mute & 0x01:
                                self.dat[chan - 1][cnt] = 1     # mute tone
                        else:
                            out("Noise channel in PSG file must be loaded after the three tone channels\n")
                            return False
            else:
                d &= NOISE_MASK     # limit input
                v &= 0xff
            D.append(d)
            V.append(v)
            cnt += 1
            if cnt >= MAXTICKS:
                out("(maximum tick count reached) ")
                break
        out("read %d lines\n" % cnt)
        self.cnt = cnt
        if oldcnt > 0 and oldcnt != cnt:
            out("* Warning: line count changed from %d to %d...\n" % (oldcnt, cnt))
        return True

    # ------------------------------------------------------------------
    # SBF unpacking

    def getBufferByte(self, cnt, buf, adr, maxbytes):
        # either of these tripping likely indicates a bug or a corrupt file...
        if adr < 0 or adr >= maxbytes:
            out("* bad SBF unpack address of %d (max %d)\n" % (adr, maxbytes))
            raise _Exit()
        # calculate the scaled address (0-65535)
        z = int((float(adr) / maxbytes) * 65535 + 0.5)
        self._set_adr(cnt, 0, self.adr[cnt][0] if cnt < len(self.adr) else 0)
        row = self.adr[cnt]
        idx = 0
        while idx < MAXHEATMAP:
            if row[idx] == 0:
                row[idx] = z
                break
            idx += 1
        # if there's no room, we just ignore it. We save the largest slot used
        # this frame - gives us an idea of bytes this frame
        self.thisHeatMap = idx + 1
        return buf[adr]

    def getCompressedByte(self, s, buf, cnt, maxbytes):
        """unpack a stream byte"""
        while True:
            if s.curBytes > 0:
                s.curBytes -= 1
                t = s.curType
                if t in (TYPEINLINE, TYPEINLINE2, TYPEBACKREF, TYPEBACKREF2):
                    # just pull a string of bytes
                    v = self.getBufferByte(cnt, buf, s.curPtr, maxbytes)
                    s.curPtr += 1
                    return v
                elif t in (TYPERLE32, TYPERLE24, TYPERLE16):
                    # pull the last w bytes over and over - mainPtr is already incremented
                    w = {TYPERLE32: 4, TYPERLE24: 3, TYPERLE16: 2}[t]
                    if s.curPtr == s.mainPtr:
                        s.curPtr -= w
                    v = self.getBufferByte(cnt, buf, s.curPtr, maxbytes)
                    s.curPtr += 1
                    return v
                elif t == TYPERLE:
                    # pull the single byte - no increment
                    return self.getBufferByte(cnt, buf, s.curPtr, maxbytes)

            # start a new stream
            x = self.getBufferByte(cnt, buf, s.mainPtr, maxbytes)
            s.mainPtr += 1
            s.curType = x & 0xe0
            t = s.curType
            if t in (TYPEBACKREF, TYPEBACKREF2):
                x1 = self.getBufferByte(cnt, buf, s.mainPtr, maxbytes)
                x2 = self.getBufferByte(cnt, buf, s.mainPtr + 1, maxbytes)
                s.curPtr = x1 * 256 + x2
                # check for end of stream
                if s.curPtr == 0:
                    s.mainPtr = 0
                    return 0
                s.curPtr = (s.curPtr + s.mainPtr) & 0xffff
                s.mainPtr += 2
                s.curBytes = (x & 0x3f) + 4
            elif t in (TYPERLE32, TYPERLE24, TYPERLE16):
                w = {TYPERLE32: 4, TYPERLE24: 3, TYPERLE16: 2}[t]
                s.curPtr = s.mainPtr
                s.mainPtr += w
                s.curBytes = ((x & 0x1f) + 2) * w
            elif t == TYPERLE:
                s.curPtr = s.mainPtr
                s.mainPtr += 1
                s.curBytes = (x & 0x1f) + 3
            else:   # inline
                s.curPtr = s.mainPtr
                s.curBytes = (x & 0x3f) + 1
                s.mainPtr += s.curBytes
            # loop to get the next byte of data

    def tonetable(self, buf, toneoffset, y):
        if self.testsid:
            # full 16-bit, little endian - scale it back to PSG range for test play
            val = buf[toneoffset + y * 2] + buf[toneoffset + y * 2 + 1] * 256
            return int(111860.8 / (val * 0.0596) + 0.5) if val else 0x7fffffff
        elif self.testay:
            return buf[toneoffset + y * 2] + (buf[toneoffset + y * 2 + 1] & 0xf) * 256
        else:
            # must be PSG
            return (buf[toneoffset + y * 2] & 0xf) + buf[toneoffset + y * 2 + 1] * 16

    def importSBF(self, raw, sbfsong):
        """Import a fully featured SBF file. Returns True on success."""
        try:
            return self._importSBF(raw, sbfsong)
        except _Exit:
            sys.exit(0)

    def _importSBF(self, raw, sbfsong):
        buf = raw[:64 * 1024]
        maxbytes = len(buf)
        oldcnt = self.cnt
        cnt = 0
        self.info = []

        self.totalHeatMap = 0
        self.thisHeatMap = 0
        self.cntHeatMap = 0
        self.smallestHeatMap = 9999
        self.biggestHeatMap = 0

        # get the offsets to the tables we need to unpack
        streamoffset = buf[0] * 256 + buf[1]
        toneoffset = buf[2] * 256 + buf[3]

        # Checking for valid song here rather than externally cause it's safer
        if streamoffset + 18 * sbfsong >= toneoffset:
            out("Invalid song %d - SBF contains only %d song(s).\n" % (sbfsong, int((toneoffset - streamoffset) / 18)))
            return False

        # point to the first stream of 9
        streamoffset += 18 * sbfsong
        strDat = [Stream(buf[streamoffset + idx * 2] * 256 + buf[streamoffset + idx * 2 + 1]) for idx in range(9)]

        # register our four channels (or 3 if we know it's SID)
        chan = self.chan
        nch = 3 if self.testsid else 4
        D = [[] for _ in range(nch)]
        V = [[] for _ in range(nch)]
        for idx in range(3):
            self.isNoise.append(self.forceNoise[chan + idx])
        if not self.testsid:
            self.isNoise.append(True)
        self.dat.extend(D)
        self.vol.extend(V)

        curFreq = [1, 1, 1, 1]
        curVol = [0, 0, 0, 0]
        customNoise = False
        mixerByte = 0xE     # all tones on, all noises off by default - have to eval this every frame!
        testsid = self.testsid
        testay = self.testay

        done = False
        while not done:
            # run until we have no more data
            done = True
            # by default, this tick reads NO data
            self._set_adr(cnt, 0, 0)
            row = self.adr[cnt]
            for idx in range(MAXHEATMAP):
                row[idx] = 0
            info = 0

            if strDat[8].mainPtr != 0:
                # check the timestream
                if strDat[8].framesLeft:
                    strDat[8].framesLeft -= 1
                    done = False
                else:
                    x = self.getCompressedByte(strDat[8], buf, cnt, maxbytes)
                    if strDat[8].mainPtr:
                        done = False
                        # song not over, x is valid
                        strDat[8].framesLeft = x & 0xf
                        for v, bit in ((0, 0x80), (1, 0x40), (2, 0x20)):
                            if x & bit:
                                if strDat[v].mainPtr:
                                    y = self.getCompressedByte(strDat[v], buf, cnt, maxbytes)
                                    if strDat[v].mainPtr:
                                        # look up frequency table
                                        curFreq[v] = self.tonetable(buf, toneoffset, y)
                                        # update noise if needed
                                        if v == 2 and customNoise:
                                            if curFreq[3] & NOISE_PERIODIC:
                                                curFreq[3] = curFreq[2] | NOISE_PERIODIC
                                            else:
                                                curFreq[3] = curFreq[2]
                                    else:
                                        curFreq[v] = 1
                        if (x & 0x10) and not testsid:
                            # noise
                            if strDat[3].mainPtr:
                                y = self.getCompressedByte(strDat[3], buf, cnt, maxbytes)
                                if strDat[3].mainPtr:
                                    if testay:
                                        # AY - frequency is frequency
                                        curFreq[3] = y
                                    else:
                                        # PSG - map command to frequency
                                        customNoise = False
                                        t = y & 0x03
                                        if t == 0:
                                            curFreq[3] = 0x10
                                        elif t == 1:
                                            curFreq[3] = 0x20
                                        elif t == 2:
                                            curFreq[3] = 0x40
                                        else:
                                            curFreq[3] = curFreq[2]
                                            customNoise = True
                                        if 0 == (y & 0x04):
                                            curFreq[3] |= NOISE_PERIODIC
                                        curFreq[3] |= NOISE_TRIGGER
                                        info = y

            # now handle the volume streams
            for st in range(4, 8):
                if st == 7 and testsid:
                    continue
                if strDat[st].mainPtr != 0:
                    # check the RLE
                    if strDat[st].framesLeft:
                        strDat[st].framesLeft -= 1
                        done = False
                    else:
                        x = self.getCompressedByte(strDat[st], buf, cnt, maxbytes)
                        if strDat[st].mainPtr:
                            done = False
                            strDat[st].framesLeft = x & 0xf
                            if testsid:
                                # SID is linear, no need for lookup table
                                curVol[st - 4] = ((x >> 4) & 0xf) * 17
                            elif testay:
                                if st == 7:
                                    mixerByte = (x >> 4) & 0xf
                                    curVol[st - 4] = 0
                                else:
                                    # volumes are inverted
                                    curVol[st - 4] = volumeTable[15 - ((x >> 4) & 0xf)]
                            else:
                                curVol[st - 4] = volumeTable[(x >> 4) & 0xf]
                        else:
                            # this is still okay for SID and AY both
                            curVol[st - 4] = 0

            # copy out the data
            for idx in range(nch):
                D[idx].append(curFreq[idx])
                V[idx].append(curVol[idx])
            self.info.append(info)
            if testay:
                # update via the mixer byte - we change the output vol directly
                # because we need to remember the actual volume for at least tone C
                if (mixerByte & 0x08) == 0:
                    V[3][cnt] = V[2][cnt]       # channel C
                if (mixerByte & 0x04) == 0:
                    V[3][cnt] = V[1][cnt]       # channel B
                if (mixerByte & 0x02) == 0:
                    V[3][cnt] = V[0][cnt]       # channel A
                if mixerByte & 0x01:
                    V[2][cnt] = 0               # mute tone C

            # clear the trigger flag
            curFreq[3] &= ~NOISE_TRIGGER

            # update statistics from the heat map
            if self.thisHeatMap != 0:
                if self.thisHeatMap > self.biggestHeatMap:
                    self.biggestHeatMap = self.thisHeatMap
                if self.thisHeatMap < self.smallestHeatMap:
                    self.smallestHeatMap = self.thisHeatMap
                self.totalHeatMap += self.thisHeatMap
                self.thisHeatMap = 0
                self.cntHeatMap += 1

            # next row
            cnt += 1

        out("Read %d lines\n" % cnt)
        self.cnt = cnt
        return oldcnt, cnt

    # ------------------------------------------------------------------

    @staticmethod
    def looks_like_sbf(raw):
        """The distance between the first and second 16-bit values must be
        a multiple of 18, the second must point near the end of the file, and
        the first byte of the tone table must be non-ascii. SBF files are <= 64k."""
        if len(raw) < 4:
            testbuf = raw + b'\0' * (4 - len(raw))
        else:
            testbuf = raw
        end = min(len(raw), 64 * 1024)
        val1 = testbuf[0] * 256 + testbuf[1]
        val2 = testbuf[2] * 256 + testbuf[3]
        if (val2 - val1) % 18 == 0 and val2 < end and val2 >= end - 512:
            return raw[val2] < 0x10
        return False

    def load_args(self, names, sbfsong, toolname="testPlayer"):
        """Load the files listed on the command line, or a prefix.
        Returns True on success (errors printed). names is a list of args.
        psg2vgm treats a missing file as an error, testPlayer tries it as a prefix."""
        namebuf = ''
        arg = 0
        # check for explicit list. The problem is the prefix file usually exists, so
        # we HAVE to try to parse first.
        while arg < len(names):
            namebuf = names[arg][:127]
            try:
                with open(namebuf, 'rb') as fp:
                    raw = fp.read()
            except OSError as e:
                if toolname in ("psg2vgm", "psg2soundlist"):
                    out("Failed to open '%s', code %d\n" % (namebuf, e.errno or 0))
                    return False
                # doesn't exist, trying the looser test
                break

            if self.looks_like_sbf(raw):
                out("SBF import %s...\n" % namebuf)
                if toolname == "psg2soundlist":
                    out("Warning: assuming SBF is an SN file, not AY or SID.\n")
                elif not (self.testay or self.testpsg or self.testsid):
                    if toolname == "psg2vgm":
                        out("SBF files must specify -ay or -sn to be imported!\n")
                    else:
                        out("SBF files must specify -ay or -sn or -sid to be imported!\n")
                    return False
                r = self.importSBF(raw, sbfsong)
                if not r:
                    return False
                if r is not True:
                    oldcnt, cnt = r
                    if toolname == "testPlayer":
                        out("Number of lines with data: %d\n" % self.cntHeatMap)
                        out("Largest data line: %d bytes\n" % self.biggestHeatMap)
                        out("Smallest data line: %d bytes\n" % self.smallestHeatMap)
                        if self.cntHeatMap > 0:
                            out("Average data line: %d\n" % int((self.totalHeatMap + (self.cntHeatMap // 2)) / self.cntHeatMap))
                    if oldcnt > 0 and oldcnt != cnt:
                        out("* Warning: line count changed from %d to %d...\n" % (oldcnt, cnt))
            else:
                # it might be a 60Hz or a might be a PSG, they have different loaders
                # look at the first line - just check for more than one comma ;)
                first = raw.split(b'\n', 1)[0][:1022]
                fcomma = first.find(b',')
                lcomma = first.rfind(b',')
                if fcomma < 0:
                    if self.chan != 0:
                        out("Failed to parse file at first line of file '%s'.\n" % namebuf)
                        return False
                    # break and check for prefix
                    break
                if fcomma == lcomma:
                    # then it's a simple 60hz file with one channel - noise or tone by filename
                    noise = '_noi' in namebuf
                    if self.forceNoise[self.chan]:
                        noise = True
                    out("Reading %s channel %d from %s... " % ("NOISE" if noise else "TONE", self.chan, namebuf))
                    if not self.loadDataCSV(raw, 0, noise, False):
                        return False
                else:
                    # it's a PSG file, we need to load all four channels
                    for idx in range(4):
                        # the fourth channel is just dummy data in a SID, so if we are testing that, skip it
                        if idx == 3 and self.testsid:
                            continue
                        isnoise = idx == 3 or self.forceNoise[min(self.chan, MAXCHANNELS - 1)]
                        out("Reading %s channel %d from %s... " % ("NOISE" if isnoise else "TONE", self.chan, namebuf))
                        if not self.loadDataCSV(raw, idx * 2, isnoise, True):
                            return False
            arg += 1

        self.delay = 1000 // 60
        if self.chan == 0:
            # maybe using a prefix, lots of guessing involved
            out("Working with prefix '%s'... " % namebuf)
            ext = None
            for e, hz in (("60hz", 60), ("50hz", 50), ("30hz", 30), ("25hz", 25)):
                ok = False
                for kind in ("ton", "noi"):
                    try:
                        open("%s_%s00.%s" % (namebuf, kind, e), 'rb').close()
                        ok = True
                        break
                    except OSError:
                        pass
                if ok:
                    ext = e
                    self.delay = 1000 // hz
                    break
            if ext is None:
                out("\nCan't find the song. Channel 00 must exist as ton or noi!\n")
                return False
            out("Found extension %s\n" % ext)

            # dumbest loader ever... first try all the tones
            for kind in ("ton", "noi"):
                for idx in range(99):
                    fn = "%s_%s%02d.%s" % (namebuf, kind, idx, ext)
                    try:
                        with open(fn, 'rb') as fp:
                            raw = fp.read()
                    except OSError:
                        continue
                    out("Reading %s channel %d from %s... " % ("TONE" if kind == "ton" else "NOISE", idx, fn))
                    noise = True if kind == "noi" else self.forceNoise[self.chan]
                    if not self.loadDataCSV(raw, 0, noise, False):
                        return False
        return True
