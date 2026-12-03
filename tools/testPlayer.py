#!/usr/bin/env python3
"""testPlayer - reads in the PSG data files and plays them so you can hear what
it currently sounds like.

If you are trying to implement or port a player, do not start with this
program, it is a fairly big jack-of-all-trades and does a lot of things that
don't make sense on real hardware. Look at the sample source in the Players folder.

Channels can be any number of files with the following naming schemes:
  voice channels are <name>_tonXX.60hz
  noise channels are <name>_noiXX.60hz
or a prepared PSG file, or a compressed SBF file.

Audio: the song is rendered with an emulation of the SN76489 (the AY and SID
modes only change how data is validated and imported). Playback uses the
'sounddevice' package if it is installed, otherwise winsound on Windows, or a
command line player (aplay/paplay/afplay/ffplay) elsewhere. -wav writes the
rendered audio to a file instead of playing it.
"""

import math
import os
import subprocess
import sys
import tempfile
import time
import wave

from vgmlib import out, atoi, isdigit0
from vgmlib.psgload import SongData, MAXCHANNELS, NOISE_MASK, NOISE_PERIODIC

AUDIO_RATE = 22050


def buildNoteTable():
    """Note names for every period. We start at A0 in the tempered scale which
    is 27.5 hz, or 4068 counts. That's the lowest this protocol supports (and
    is far lower than the TI can manage.)"""
    names = ["C-", "C#", "D-", "D#", "E-", "F-", "F#", "G-", "G#", "A-", "A#", "B-"]
    table = ["---"] * 4096
    scale = 0       # scale increments at C
    namepos = 9     # A
    currentNote = 27.5
    lastPer = 4095
    while True:
        period = int(111860.8 / currentNote + 0.5)
        if period < 20:
            break       # no longer tuned around here
        split = (lastPer - period) // 2
        for run in range(period - split, period + split):
            if 0 <= run < 4096:
                table[run] = "%s%d" % (names[namepos], scale)
        namepos += 1
        if namepos > 11:
            namepos = 0
            scale += 1
        currentNote = currentNote * math.pow(2, 1.0 / 12.0)
        lastPer = period
    return table


def updateVolume(song):
    """Verifying the volume while it's 8-bit linear is a bit much, so instead
    we reproduce the mapping step that prepare would do, and so lock the volume
    into its final values for better playback."""
    shown = False
    for ch in range(song.chan):
        v = song.vol[ch]
        for row in range(song.cnt):
            newvol = volumeTable[song.mapVolume(v[row])]
            if newvol != v[row]:
                if not shown:
                    shown = True
                    out("Mapping volume to chip's range...\n")
                v[row] = newvol


from vgmlib.psgload import volumeTable   # noqa: E402


def testAYData(song):
    """must be 4 channels or less, must be only 1 noise channel, must be within
    frequency ranges and noise volume must exactly match one of the tone channels"""
    chan, cnt = song.chan, song.cnt
    if chan > 4:
        out("Too many channels for AY8910 (%d channels found)\n" % chan)
        return False
    x = sum(1 for i in range(chan) if not song.isNoise[i])
    if x > 3:
        out("Too many tone channels for AY8910 (%d tone channels found)\n" % x)
        return False
    x = sum(1 for i in range(chan) if song.isNoise[i])
    if x > 1:
        out("Too many noise channels for AY8910 (%d noise channels found)\n" % x)
        return False
    D, V = song.dat, song.vol
    for row in range(cnt):
        for ch in range(chan):
            if song.isNoise[ch]:
                # noise frequency must be 0x00-0x1f and volume must match a tone channel's
                if D[ch][row] < 0 or (D[ch][row] & NOISE_MASK) > 0x1f:
                    out("Noise frequency out of range for AY on row %d - got 0x%02X\n" % (row, D[ch][row]))
                    return False
                match = False
                if V[ch][row] == 0:
                    match = True    # mute is always okay
                else:
                    for c2 in range(chan):
                        if c2 == ch:
                            continue
                        if V[c2][row] == V[ch][row]:
                            match = True
                            break
                        if V[c2][row] == 0:
                            # we can map this, so it's okay
                            match = True
                            break
                if not match:
                    out("Noise volume has no matching channel for AY on row %d. Noise volume 0x%X, Tones" % (row, V[ch][row]))
                    for c2 in range(chan):
                        if c2 != ch:
                            out(" 0x%X" % V[c2][row])
                    out("\n")
                    return False
            else:
                # tone frequency must be 0x000-0xFFF. No volume tests, the full 8-bit range is legal.
                if D[ch][row] < 0 or D[ch][row] > 0xfff:
                    out("Tone frequency out of range for AY (0-0xfff) on row %d - got 0x%03X\n" % (row, D[ch][row]))
                    return False
    updateVolume(song)
    return True


def testSNData(song):
    """must be 4 channels or less, must be only 1 noise channel, must be within
    frequency ranges (the noise frequency check is currently disabled)"""
    chan, cnt = song.chan, song.cnt
    if chan > 4:
        out("Too many channels for SN (%d channels found)\n" % chan)
        return False
    x = sum(1 for i in range(chan) if not song.isNoise[i])
    if x > 3:
        out("Too many tone channels for SN (%d tone channels found)\n" % x)
        return False
    x = sum(1 for i in range(chan) if song.isNoise[i])
    if x > 1:
        out("Too many noise channels for SN (%d noise channels found)\n" % x)
        return False
    D, V = song.dat, song.vol
    for row in range(cnt):
        for ch in range(chan):
            if V[ch][row] > 0:
                if song.isNoise[ch]:
                    continue
                # tone frequency must be 0x000-0x3FF. Volume is unrestricted
                if D[ch][row] < 0 or D[ch][row] > 0x3ff:
                    out("Tone frequency (ch %d) out of range for SN (0-0x3ff) on row %d - got 0x%03X\n" % (ch, row, D[ch][row]))
                    return False
    updateVolume(song)
    return True


def testSIDData(song):
    """must be 3 channels or less (any can be noise or tone), must be within frequency ranges"""
    chan, cnt = song.chan, song.cnt
    if chan > 3:
        out("Too many channels for SID (%d channels found)\n" % chan)
        return False
    for row in range(cnt):
        for ch in range(chan):
            # convert the value back from PSG to SID range and see if it fits
            # SN HZ = 111860.8/code, SID code = hz/0.0596
            val = song.dat[ch][row]
            if val == 0:
                v2 = 0x7fffffff
            else:
                v2 = int(((111860.8 / val) / 0.0596) + 0.5)
            if v2 < 0 or v2 > 0xffff:
                out("Tone frequency out of range for SID (0-0xffff) on row %d - got 0x%03X\n" % (row, song.dat[ch][row]))
                return False
    return True


def render_song(song, delay):
    """Render the whole song with the SN emulation. Returns int16 numpy array
    and the sample position at which each row starts."""
    from vgmlib.snsynth import SNSynth
    import numpy as np
    synth = SNSynth(AUDIO_RATE)
    for ch in range(song.chan):
        synth.registerChan(song.isNoise[ch])
    perrow = AUDIO_RATE * delay / 1000.0
    chunks = []
    starts = []
    pos = 0.0
    total = 0
    for row in range(song.cnt):
        for ch in range(song.chan):
            synth.setfreq(ch, song.dat[ch][row])   # we never clipbass here anymore
            synth.setvol(ch, song.mapVolume(song.vol[ch][row]))
        pos += perrow
        n = int(pos) - total
        starts.append(total)
        chunks.append(synth.render(n))
        total += n
    data = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.int16)
    return data, starts


def write_wav(path, data):
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(AUDIO_RATE)
        w.writeframes(data.astype('<i2').tobytes())


class AudioOut:
    """Starts playback of pre-rendered audio in the background."""
    def __init__(self, data):
        self.data = data
        self.kind = None
        self.proc = None
        self.tmp = None

    def start(self):
        try:
            import sounddevice as sd
            sd.play(self.data, AUDIO_RATE)
            self.kind = 'sounddevice'
            self.sd = sd
            return True
        except Exception:
            pass
        fd, self.tmp = tempfile.mkstemp(suffix='.wav')
        os.close(fd)
        write_wav(self.tmp, self.data)
        if sys.platform.startswith('win'):
            import winsound
            winsound.PlaySound(self.tmp, winsound.SND_FILENAME | winsound.SND_ASYNC)
            self.kind = 'winsound'
            return True
        for cmd in (['afplay'], ['aplay', '-q'], ['paplay'], ['ffplay', '-nodisp', '-autoexit', '-loglevel', 'quiet']):
            try:
                self.proc = subprocess.Popen(cmd + [self.tmp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.kind = cmd[0]
                return True
            except OSError:
                continue
        out("No audio output available - install 'sounddevice' (pip install sounddevice), or use -wav.\n")
        return False

    def stop(self):
        if self.kind == 'sounddevice':
            self.sd.stop()
        elif self.kind == 'winsound':
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        elif self.proc is not None:
            self.proc.terminate()

    def cleanup(self):
        if self.tmp:
            for _ in range(10):
                try:
                    os.remove(self.tmp)
                    break
                except OSError:
                    time.sleep(0.1)


def escape_pressed():
    """True if escape was pressed (Windows console only)."""
    if sys.platform.startswith('win'):
        import msvcrt
        while msvcrt.kbhit():
            if msvcrt.getch() == b'\x1b':
                return True
    return False


def main(argv):
    out("VGMComp Test Player - v20210707 (Python)\n")
    argc = len(argv)
    if argc < 2:
        out("testPlayPSG [-ay|-sn|-sid] [-forcenoise x] [-sbfsong x] [-hidenotes] [-heatmap] [-wav file] [<file prefix> | <file.sbf> | <track1> <track2> ...]\n")
        out(" -ay - force AY PSG restrictions\n")
        out(" -sn - force SN PSG restrictions\n")
        out(" -sid - force SID PSG restrictions\n")
        out(" -forcenoise x - force channel 'x' (0-based) to be noise instead of tone. Repeat as needed (for SID)\n")
        out(" -sbfsong x - play SBF song 'x' instead of song 0\n")
        out(" -hidenotes - do not display notes as the frames are played\n")
        out(" -heatmap - visualize a heatmap instead of notes while playing - only useful with SBF import\n")
        out(" -hz x - force playback at 'x' hz (can not override filename extension on channel files)\n")
        out(" -wav file - write the rendered audio to a WAV file instead of playing it\n")
        out(" <file prefix> - PSG file prefix (usually the name of the original VGM).\n")
        out(" <track1> etc - instead of a prefix, you may explicitly list the files to play\n")
        out("Prefix will search for 60hz, 50hz, 30hz, and 25hz in that order.\n")
        out("Non-prefix can be a list of track files, or a single PSG file.\n")
        return -1

    testay = testpsg = testsid = False
    forceNoise = [False] * MAXCHANNELS
    sbfsong = 0
    overrideDelay = 0
    shownotes = True
    heatmap = False
    wavfile = None

    arg = 1
    while arg < argc - 1 and argv[arg][:1] == '-':
        a = argv[arg]
        if a == '-ay':
            testay = True
            if testsid or testpsg:
                out("Invalid to specify multiple restrictions\n")
                return 1
        elif a == '-sn':
            testpsg = True
            if testay or testsid:
                out("Invalid to specify multiple restrictions\n")
                return 1
        elif a == '-sid':
            testsid = True
            if testay or testpsg:
                out("Invalid to specify multiple restrictions\n")
                return 1
        elif a == '-forcenoise':
            arg += 1
            if arg >= argc - 1:
                out("Insufficient arguments for -forcenoise\n")
                return 1
            if not isdigit0(argv[arg]):
                out("Argument for -forcenoise must be numeric\n")
                return 1
            tmp = atoi(argv[arg])
            if tmp >= MAXCHANNELS:
                out("ForceNoise count too large (max %d)\n" % MAXCHANNELS)
                return 1
            forceNoise[tmp] = True
            out("Forcing channel %d to noise (if loaded)\n" % tmp)
        elif a == '-sbfsong':
            arg += 1
            if arg >= argc - 1:
                out("Insufficient arguments for -sbfsong\n")
                return 1
            if not isdigit0(argv[arg]):
                out("Argument for -sbfsong must be numeric\n")
                return 1
            sbfsong = atoi(argv[arg])
            out("Playing SBF song %d (if SBF is loaded)\n" % sbfsong)
        elif a == '-hz':
            arg += 1
            if arg >= argc - 1:
                out("Insufficient arguments for -hz\n")
                return 1
            if not isdigit0(argv[arg]):
                out("Argument for -hz must be numeric\n")
                return 1
            if atoi(argv[arg]) <= 0:
                out("Argument for -hz must be greater than zero\n")
                return 1
            overrideDelay = 1000 // atoi(argv[arg])
            if overrideDelay <= 0:
                out("Hz value too large to be played.\n")
                return 1
        elif a == '-hidenotes':
            shownotes = False
        elif a == '-heatmap':
            shownotes = False
            heatmap = True
        elif a == '-wav':
            arg += 1
            if arg >= argc - 1:
                out("Insufficient arguments for -wav\n")
                return 1
            wavfile = argv[arg]
        else:
            out("\rUnknown command '%s'\n" % a)
            return -1
        arg += 1

    notetable = buildNoteTable() if shownotes else None

    song = SongData(testay=testay, testpsg=testpsg, testsid=testsid, forceNoise=forceNoise, heatmap=heatmap)
    if not song.load_args(argv[arg:], sbfsong, "testPlayer"):
        return 1
    delay = song.delay

    # do any requested verification
    if testay and not testAYData(song):
        return 1
    if testpsg and not testSNData(song):
        return 1
    if testsid and not testSIDData(song):
        return 1

    if overrideDelay > 0:
        out("Override rate to %dhz\n" % (1000 // overrideDelay))
        delay = overrideDelay

    try:
        data, starts = render_song(song, delay)
    except ImportError:
        out("numpy is required for audio output (pip install numpy)\n")
        return 1

    if wavfile is not None:
        try:
            write_wav(wavfile, data)
        except OSError as e:
            out("Failed to write '%s', code %d\n" % (wavfile, e.errno or 0))
            return 1
        out("Wrote %d rows (%.2f seconds) to %s\n" % (song.cnt, len(data) / float(AUDIO_RATE), wavfile))
        out("** DONE **\n")
        return 0

    audio = AudioOut(data)
    if not audio.start():
        return 1

    # set up the heatmap, if that's what we're doing (ANSI terminal output)
    scrn = None
    if heatmap:
        try:
            size = os.get_terminal_size()
            consoleWidth, consoleHeight = size.columns - 1, size.lines - 2
        except OSError:
            consoleWidth, consoleHeight = 79, 23
        scrnsize = consoleWidth * consoleHeight
        out("Heatmap with screen buffer of %d x %d\n" % (consoleWidth, consoleHeight))
        scrn = [' '] * scrnsize
        if sys.platform.startswith('win'):
            os.system('')       # enables ANSI escapes on Windows 10+
        out("\x1b[2J\x1b[?25l")

    out(".. and playing...\n")

    frames = 0
    fps = 0
    lastTime = int(time.time())
    t0 = time.perf_counter()
    nCnt = 0
    try:
        for row in range(song.cnt):
            if escape_pressed():
                break
            # wait for this row's audio to come up
            target = t0 + starts[row] / float(AUDIO_RATE)
            now = time.perf_counter()
            if target > now:
                time.sleep(target - now)

            line = []
            if shownotes:
                line.append("%04d | " % row)
            if heatmap:
                # fade out old data: Oo. - we update 1/5th per frame
                nCnt = (nCnt + 1) % 5
                start = (scrnsize // 5) * nCnt
                for i in range(start, start + scrnsize // 5):
                    c = scrn[i]
                    scrn[i] = 'o' if c == 'O' else '.' if c == 'o' else ' ' if c == '.' else c
            if shownotes:
                for idx in range(song.chan):
                    d = song.dat[idx][row]
                    v = song.vol[idx][row]
                    if song.isNoise[idx]:
                        line.append("%03X%c%02X | " % (d & NOISE_MASK, '~' if d & NOISE_PERIODIC else ' ', v & 0xff))
                    else:
                        line.append("%s %02X | " % ("---" if v == 0 else notetable[d & 0xfff], v & 0xff))
                info = song.info[row] if row < len(song.info) else 0
                line.append("%02X |" % info if info else "   |")

            # calculate timing
            frames += 1
            tnow = int(time.time())
            if tnow != lastTime:
                fps = frames
                frames = 0
                lastTime = tnow

            if shownotes:
                line.append(" (%d fps)\n" % fps)
                out(''.join(line))
            elif heatmap:
                if row < len(song.adr):
                    for z in song.adr[row]:
                        if z == 0:
                            break
                        scrn[int((z / 65535.0) * (scrnsize - 1))] = 'O'
                if nCnt == 0:
                    msg = "(%d fps)" % fps
                    scrn[:len(msg)] = list(msg)
                out("\x1b[H" + '\n'.join(''.join(scrn[y * consoleWidth:(y + 1) * consoleWidth]) for y in range(consoleHeight)))
            else:
                out("\r(%d fps)  " % fps)
            sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        audio.stop()
        audio.cleanup()
        if heatmap:
            out("\x1b[?25h\x1b[2J\x1b[H")

    out("** DONE **\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
