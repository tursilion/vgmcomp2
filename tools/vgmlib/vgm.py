"""
Shared code for the VGM importers (vgm_psg2psg, vgm_ay2psg, vgm_gb2psg,
vgm_nes2psg, vgm_pokey2psg, vgm_md2psg).

Each importer reads a VGM (or gzipped VGM) file, runs the command stream,
and outputs one row per 60hz tick of every channel into <name>_tonXX.60hz and
<name>_noiXX.60hz files.

Data is kept in nCurrentTone[] with even numbers being tones and odd numbers
being volumes, and the fourth tone of each chip (index 6) being the noise.
  Tones: SN countdown rates, even on noise, 0 to 0xfff (4095)
  Volume: 8-bit linear (NOT logarithmic) with 0 silent and 0xff loudest
Either value can be -1, which means never set.
"""

import os
import struct
import zlib

from .cfmt import out, atoi

MAXTICKS = 432000

NOISE_MASK = 0x00FFF
NOISE_TRIGGER = 0x10000
NOISE_PERIODIC = 0x20000
NOISE_MAPCHAN3 = 0x40000

# lookup table to map PSG volume to linear 8-bit. AY is assumed close enough.
volumeTable = [254, 202, 160, 128, 100, 80, 64, 50, 40, 32, 24, 20, 16, 12, 10, 0]


def _u32at(off):
    return lambda b, o: struct.unpack_from('<I', b, o + off)[0]


# Commands every importer skips: opcode -> (warning or None, size). The size is
# either an int or a function of (buffer, offset). Each importer replaces the
# entries for the chip it handles.
SKIP_TABLE = {
    0x4f: (None, 2),        # game gear stereo (ignore)
    0x51: ("Unsupported chip YM2413 skipped", 3),
    0x52: ("Unsupported chip YM2612 skipped", 3),
    0x53: ("Unsupported chip YM2612 skipped", 3),
    0x54: ("Unsupported chip YM2151 skipped", 3),
    0x55: ("Unsupported chip YM2203 skipped", 3),
    0x56: ("Unsupported chip YM2608 skipped", 3),
    0x57: ("Unsupported chip YM2608 skipped", 3),
    0x58: ("Unsupported chip YM2610 skipped", 3),
    0x59: ("Unsupported chip YM2610 skipped", 3),
    0x5A: ("Unsupported chip YM3812 skipped", 3),
    0x5B: ("Unsupported chip YM3526 skipped", 3),
    0x5C: ("Unsupported chip YM8950 skipped", 3),
    0x5D: ("Unsupported chip YMZ280B skipped", 3),
    0x5E: ("Unsupported chip YMF262 skipped", 3),
    0x5F: ("Unsupported chip YMF262 skipped", 3),
    0x67: ("Unsupported data block skipped", lambda b, o: struct.unpack_from('<I', b, o + 3)[0] + 7),
    0x68: ("Unsupported PCM RAM skipped", lambda b, o: (struct.unpack_from('<I', b, o + 8)[0] & 0xffffff) + 12),
    0x90: ("Unsupported DAC Stream skipped", 5),
    0x91: ("Unsupported DAC Stream skipped", 5),
    0x95: ("Unsupported DAC Stream skipped", 5),
    0x92: (None, 6),
    0x93: (None, 11),
    0x94: (None, 2),
    0xa0: ("Unsupported chip AY-3-8910 skipped", 3),
    0xb0: ("Unsupported chip RF5C68 skipped", 3),
    0xb1: ("Unsupported chip RF5C164 skipped", 3),
    0xb2: ("Unsupported chip PWM skipped", 3),
    0xb3: ("Unsupported chip Gameboy DMG skipped", 3),
    0xb4: ("Unsupported chip NES APU skipped", 3),
    0xb5: ("Unsupported chip MultiPCM skipped", 3),
    0xb6: ("Unsupported chip uPD7759 skipped", 3),
    0xb7: ("Unsupported chip OKIM6258 skipped", 3),
    0xb8: ("Unsupported chip OKIM6295 skipped", 3),
    0xb9: ("Unsupported chip Hu6280 skipped", 3),
    0xba: ("Unsupported chip K053260 skipped", 3),
    0xbb: ("Unsupported chip Pokey skipped", 3),
    0xc0: ("Unsupported chip Sega PCM skipped", 4),
    0xc1: ("Unsupported chip RF5C68 skipped", 4),
    0xc2: ("Unsupported chip RF5C164 skipped", 4),
    0xc3: ("Unsupported chip MultiPCM skipped", 4),
    0xc4: ("Unsupported chip QSound skipped", 4),
    0xd0: ("Unsupported chip YMF278B skipped", 4),
    0xd1: ("Unsupported chip YMF271 skipped", 4),
    0xd2: ("Unsupported chip SCC1 skipped", 4),
    0xd3: ("Unsupported chip K054539 skipped", 4),
    0xd4: ("Unsupported chip C140 skipped", 4),
    0xe0: (None, 5),        # pcm seek, ignore
    0xff: (None, 5),        # reserved, skip 4 bytes
}
for _op in range(0x80, 0x90):
    SKIP_TABLE[_op] = (None, 1)     # YM2612 port data - skip quietly
SN_SKIP = ("Unsupported chip SN PSG skipped", 2)

# opcodes that shared one 'warned' flag in the C code (others each had their own)
WARN_GROUP = {0x30: 0x50, 0x53: 0x52, 0x57: 0x56, 0x59: 0x58, 0x5F: 0x5E, 0x91: 0x90, 0x95: 0x90}


class Fatal(Exception):
    """Abort the import with this return code."""
    def __init__(self, code=-1):
        Exception.__init__(self)
        self.code = code


class VgmImporter:
    """Base class. Subclasses set the class attributes and override the hooks."""
    TITLE = "Import VGM"
    NAME = "vgm_x2psg"
    USAGE = []                  # option help lines after -add
    EXTRA_OPTS = {}             # option -> attribute name to set True
    MAXCHANNELS = 16
    CHANS_PER_CHIP = 8          # output channels (tone+volume pairs) per chip
    SKIP_OVERRIDES = {}         # changes to SKIP_TABLE for this chip
    ROWS_ON_6162 = True

    def __init__(self):
        self.verbose = False
        self.debug = False
        self.output = 0
        self.addout = 0
        self.scaleFreqClock = True
        self.ignoreWeird = False
        self.nRate = 60
        self.samplesPerTick = 735
        self.freqClockScale = 1.0
        self.nCurrentTone = [-1] * self.MAXCHANNELS
        self.stream = [[] for _ in range(self.MAXCHANNELS)]
        self.nTicks = 0
        self.spin = 0
        self.warned = set()
        self.nRunningOffset = 0
        self.delaywarn = False
        self.skips = dict(SKIP_TABLE)
        self.skips.update(self.SKIP_OVERRIDES)
        for k, v in self.EXTRA_OPTS.items():
            setattr(self, v, False)

    # --------------------------------------------------------------
    def myprintf(self, s):
        """printf replacement I can use for verbosity ;)"""
        if self.verbose:
            out(s)
        else:
            out("\r%c" % "|/-\\"[self.spin])
            self.spin = (self.spin + 1) % 4

    def warn_once(self, msg, key=None):
        if key is None:
            key = msg
        if key not in self.warned:
            out("\r%s\n" % msg)
            self.warned.add(key)

    def u32(self, off):
        b = self.buffer
        if off + 4 > len(b):
            return struct.unpack('<I', (b[off:] + bytes(4))[:4])[0]
        return struct.unpack_from('<I', b, off)[0]

    # --------------------------------------------------------------
    def tryvgz(self):
        """try to unpack buffer as a gzipped vgm (vgz) - note that the extension
        is not always vgz in practice! Returns the change in length."""
        b = self.buffer
        buffersize = len(b)
        self.myprintf("Signature not detected.. trying gzip (vgz)\n")
        if buffersize < 10:
            out("\rToo short for GZIP header\n")
            return 0
        if b[0] != 0x1f or b[1] != 0x8b:
            out("\rNo GZIP signature.\n")
            return 0
        npos = 2
        if b[npos] != 8:
            out("\rNot deflate method.\n")
            return 0
        npos += 1
        flags = b[npos]
        npos += 1
        npos += 4       # modification time, don't care
        npos += 1       # extra flags, don't care
        npos += 1       # OS, don't care
        if flags & 0x04:
            # optional extra header - two byte length, then data
            xlen = b[npos] + b[npos + 1] * 256
            npos += 2 + xlen
        if flags & 0x08:
            # optional filename, zero-terminated ascii
            while npos < buffersize and b[npos] != 0:
                npos += 1
            npos += 1
        if flags & 0x10:
            # optional comment, zero-terminated ascii
            while npos < buffersize and b[npos] != 0:
                npos += 1
            npos += 1
        if flags & 0x02:
            npos += 2
            out("\rWarning, skipping header CRC\n")
        if flags & 0xe0:
            out("\rUnknown flags, decompression may fail.\n")

        try:
            d = zlib.decompressobj(-15)
            p = d.decompress(bytes(b[npos:]))
        except zlib.error:
            out("\rDecompression failed.\n")
            return 0
        outlen = len(p)
        # check CRC32 and uncompressed size - the last 8 bytes of the file
        crc32 = struct.unpack_from('<I', b, buffersize - 8)[0]
        origsize = struct.unpack_from('<I', b, buffersize - 4)[0]
        if origsize != outlen:
            out("\rWARNING: output size does not match file\n")
        elif crc32 != (zlib.crc32(p) & 0xffffffff):
            out("\rWARNING: GZIP CRC does not match output data\n")
        if outlen > 1024 * 1024:
            out("\rResulting file larger than buffer size (1MB), truncating.\n")
            outlen = 1024 * 1024
        self.myprintf("\rDecompressed to %d bytes\n" % outlen)
        ret = outlen - buffersize
        self.buffer = bytearray(p[:outlen])
        return ret

    # --------------------------------------------------------------
    def emit_row(self, nWork):
        """store a row of channel data (applies the never-set defaults)"""
        for idx in range(self.MAXCHANNELS):
            if nWork[idx] == -1:        # no entry yet
                k = idx % self.CHANS_PER_CHIP
                if k == self.CHANS_PER_CHIP - 2 and k != 6:
                    nWork[idx] = 1      # extra tone channel (NES DMC)
                elif k in (0, 2, 4):
                    nWork[idx] = 1      # tones - very high pitched
                elif k == 6:
                    # noise - can't do much for noise, but we can mute it
                    nWork[idx] = 16     # just a legit pitch
                    nWork[idx + 1] = 0  # mute
                else:
                    nWork[idx] = 0      # volumes - mute
            if (idx & 1) == 0 and nWork[idx] == 0:
                # this is a flat line on a sega console, but on the TI version
                # it's a low pitched tone. Convert it to high frequency mute
                nWork[idx] = 1
            self.stream[idx].append(nWork[idx])
        self.nTicks += 1
        if self.nTicks > MAXTICKS:
            out("\rtoo many ticks (%d), can not process. Need a shorter song.\n" % MAXTICKS)
            raise Fatal(-1)

    def rows_out(self):
        """number of rows out is 1 or 2. This causes padding to adapt 50hz to
        60hz playback - every 5 frames, gives us 10 extra frames to get 60"""
        if self.nRate == 50 and self.nTicks % 5 == 0:
            return 2
        return 1

    def outputData(self):
        """output one current row of audio data - subclasses override"""
        raise NotImplementedError

    # --------------------------------------------------------------
    def wait_samples(self, nTmp):
        """0x61 - 16-bit wait value, divide down from samples to ticks"""
        if nTmp % self.samplesPerTick:
            if self.nRunningOffset == 0 and not self.delaywarn:
                out("\rWarning: Delay time loses precision (total %d, remainder %d samples).\n" %
                    (nTmp, nTmp % self.samplesPerTick))
                self.delaywarn = True
        # this is a crude way to do it - but if the VGM is consistent in its usage, it works
        # (ie: Space Harrier Main BGM uses this for a faster playback rate, converts nicely)
        x = (nTmp + self.nRunningOffset) % self.samplesPerTick
        nTmp = (nTmp + self.nRunningOffset) // self.samplesPerTick
        self.nRunningOffset = x
        for _ in range(nTmp):
            self.outputData()

    def wait_short(self, n):
        """0x70-0x7f - wait 1-16 samples, try the same hack as above"""
        if self.nRunningOffset == 0:
            out("\rWarning: fine timing (%d samples) lost.\n" % n)
        self.nRunningOffset += n
        if self.nRunningOffset > self.samplesPerTick:
            self.nRunningOffset -= self.samplesPerTick
            self.outputData()

    def handle(self, op, nOffset):
        """Handle a chip specific command. Return the new offset, or None if
        this opcode isn't handled by this importer."""
        return None

    def run_commands(self, nOffset, nEOF):
        b = self.buffer
        while nOffset < nEOF:
            op = b[nOffset] if nOffset < len(b) else 0
            r = self.handle(op, nOffset)
            if r is not None:
                nOffset = r
                continue
            if op == 0x61:
                nTmp = b[nOffset + 1] | (b[nOffset + 2] << 8)
                self.wait_samples(nTmp)
                nOffset += 3
            elif op in (0x62, 0x63):
                # wait 735/882 samples - treat both the same, as a 60hz tick
                self.outputData()
                nOffset += 1
            elif op == 0x66:
                # end of data
                nOffset = nEOF + 1
            elif 0x70 <= op <= 0x7f:
                self.wait_short(op - 0x70 + 1)
                nOffset += 1
            elif op in self.skips:
                msg, size = self.skips[op]
                if msg is not None:
                    self.warn_once(msg, WARN_GROUP.get(op, op))
                nOffset += size(b, nOffset) if callable(size) else size
            else:
                out("\rUnsupported command byte 0x%02X at offset 0x%04X\n" % (op, nOffset))
                raise Fatal(-1)
        return nOffset

    # --------------------------------------------------------------
    def common_header(self):
        """verify VGM, get EOF and version. Returns (nEOF, nVersion)."""
        b = self.buffer
        if len(b) < 4 or bytes(b[0:4]) != b'Vgm ':
            self.tryvgz()
            if len(self.buffer) < 4 or bytes(self.buffer[0:4]) != b'Vgm ':
                out("\rFailed to find VGM tag.\n")
                raise Fatal(-1)
        nEOF = (4 + self.u32(4)) & 0xffffffff
        if nEOF > len(self.buffer):
            out("\rWarning: EOF in header past end of file! Truncating.\n")
            nEOF = len(self.buffer)
        nVersion = self.u32(8)
        self.myprintf("Reading version 0x%X\n" % nVersion)
        # the C buffer was a zero filled 1MB, so reads past the end gave zeros
        self.buffer += bytes(64)
        return nEOF, nVersion

    def read_rate(self, nVersion):
        if nVersion > 0x100:
            self.nRate = self.u32(0x24)
            if self.nRate == 0:
                out("Warning: rate set to zero - treating as 60hz\n")
                self.nRate = 60     # spec doesn't define a default...
            if self.nRate != 50 and self.nRate != 60:
                out("\rweird refresh rate %d - only 50hz or 60hz supported\n" % self.nRate)
                if self.ignoreWeird:
                    out("  .. ignoring as requested - treating as 60hz\n")
                    self.nRate = 60
                else:
                    raise Fatal(-1)
        if self.nRate != 60:
            self.samplesPerTick = int(float(self.samplesPerTick) * (60.0 / self.nRate))
        self.myprintf("Refresh rate %d Hz (%d samples per tick)\n" % (self.nRate, self.samplesPerTick))

    def data_offset(self, nVersion):
        nOffset = 0x40
        if nVersion >= 0x150:
            nOffset = self.u32(0x34) + 0x34
            if nOffset == 0x34:
                nOffset = 0x40      # if it was 0
        return nOffset

    def scale_tones(self, chans, label="Adapting tones for unusual clock rate... "):
        """scale every tone by freqClockScale - clip if needed"""
        if not self.scaleFreqClock:
            self.myprintf("Skipping frequency scale...")
            return
        clip = 0
        if self.freqClockScale != 1.0:
            self.myprintf(label)
            for ch in chans:
                s = self.stream[ch]
                for idx in range(self.nTicks):
                    if s[idx] > 1:
                        v = int(s[idx] * self.freqClockScale + 0.5)
                        if v == 0:
                            v = 1
                            clip += 1
                        if v > 0xfff:
                            v = 0xfff
                            clip += 1
                        s[idx] = v
            if clip > 0:
                # (the original forgot to pass the count to printf)
                self.myprintf("%d tones clipped" % clip)
            self.myprintf("\n")

    # --------------------------------------------------------------
    def write_outputs(self, name, linefmt="0x%08X,0x%02X\n", deleting=True):
        """delete old outputs (unless -add) and write every channel with data"""
        if self.addout == 0:
            for kind in ("noi", "ton"):
                for idx in range(100):
                    try:
                        os.remove("%s_%s%02d.60hz" % (name, kind, idx))
                    except OSError:
                        pass
        self.before_write()
        outChan = self.addout
        S = self.stream
        for ch in range(0, self.MAXCHANNELS, 2):
            # first, determine if there's any data in this stream to output. High
            # frequencies are inaudible so meaningless, muted volumes are likewise
            # unimportant. We cut off at a frequency count of 7, which is roughly
            # 16khz. That said, noise channels are allowed all the way down to zero.
            process = False
            isnoise = self.is_noise_channel(ch)
            for r in range(self.nTicks):
                if S[ch][r] > 7 and S[ch + 1][r] > 0:
                    process = True
                    break
                if isnoise and S[ch + 1][r] > 0:
                    process = True
                    break
            if not process:
                self.myprintf("Skipping channel %d - no data\n" % (ch // 2 + 1))
                continue
            if self.output and ch // 2 != self.output - 1:
                self.myprintf("Skipping channel %d - output not requested\n" % (ch // 2 + 1))
                continue
            fnoise = self._fname_noise(ch) if hasattr(self, '_fname_noise') else isnoise
            strout = "%s%s%02d.60hz" % (name, "_noi" if fnoise else "_ton", outChan)
            outChan += 1
            try:
                fp = open(strout, 'wb')
            except OSError:
                out("failed to open file '%s'\n" % strout)
                raise Fatal(-1)
            self.myprintf("-Writing channel %d as %s...\n" % (ch // 2 + 1, strout))
            with fp:
                fp.write(''.join(linefmt % (S[ch][r] & 0xFFFFFFFF, S[ch + 1][r] & 0xFFFFFFFF)
                                 for r in range(self.nTicks)).encode('ascii'))

    def before_write(self):
        pass

    def is_noise_channel(self, ch):
        """every channel 6 is a noise channel"""
        return (ch & 7) == 6

    # --------------------------------------------------------------
    def usage(self):
        for line in self.USAGE:
            out(line + "\n")

    def parse_args(self, argv):
        """Returns the filename index, or an exit code (int, negative/None)."""
        argc = len(argv)
        self.verbose = True
        arg = 1
        while arg < argc - 1 and argv[arg][:1] == '-':
            a = argv[arg]
            r = self.pre_arg(argv, arg)
            if r is not None:
                if r[1] is not None:
                    return None, r[1]
                arg = r[0] + 1
                continue
            if a == '-q':
                self.verbose = False
            elif a == '-d':
                self.debug = True
            elif a == '-add':
                if arg + 1 >= argc:
                    out("Not enough arguments for -add parameter.\n")
                    return None, -1
                arg += 1
                self.addout = atoi(argv[arg])
                out("Output channel index offset is now %d\n" % self.addout)
            elif a == '-o':
                if arg + 1 >= argc:
                    out("Not enough arguments for -o parameter.\n")
                    return None, -1
                arg += 1
                self.output = atoi(argv[arg])
                if not self.check_output():
                    return None, -1
            elif a == '-noscalefreq':
                self.scaleFreqClock = False
            elif a == '-ignoreweird':
                self.ignoreWeird = True
            elif a in self.EXTRA_OPTS:
                setattr(self, self.EXTRA_OPTS[a], True)
            elif not self.extra_arg(a):
                out("\rUnknown command '%s'\n" % a)
                return None, -1
            arg += 1
        return arg, None

    def extra_arg(self, a):
        return False

    def pre_arg(self, argv, arg):
        """Handle an option before the standard ones. Return None if not
        handled, else (last arg index used, exit code or None)."""
        return None

    def check_output(self):
        if self.output > 8 or self.output < 1:
            out("output channel must be 1-3 (tone), or 4 (noise) (5-8 for second chip)\n")
            return False
        out("Output ONLY channel %d: " % self.output)
        out({1: "Tone 1\n", 2: "Tone 2\n", 3: "Tone 3\n", 4: "Noise\n"}.get(self.output, ""))
        return True

    def load(self, name):
        try:
            with open(name, 'rb') as fp:
                self.buffer = bytearray(fp.read(1024 * 1024))
        except OSError:
            out("\rfailed to open file '%s'\n" % name)
            raise Fatal(-1)
        self.myprintf("\rReading %s - " % name)
        self.myprintf("%d bytes\n" % len(self.buffer))
