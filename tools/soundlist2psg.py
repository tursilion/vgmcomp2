#!/usr/bin/env python3
"""soundlist2psg - reads in a binary file containing TI SoundList data only.

Currently, we set all channels (even noise) to countdown values compatible with
the SN clock. All volume is set to 8 bit values. This lets us take in a wider
range of input data, and gives us more flexibility on the output. Likewise,
noise is stored as its frequency count, for more flexibility.

Data is stored in nCurrentTone[] with even numbers being tones and odd numbers
being volumes, and the fourth tone is assumed to be the noise channel.

Tones: scaled to SN countdown rates, even on noise, 0 to 0xfff (4095)
Volume: 8-bit linear (NOT logarithmic) with 0 silent and 0xff loudest
Note that either value can be -1, which means never set (these won't land in the stream)
"""

import os
import sys

from vgmlib import out, atoi

MAXTICKS = 432000
# in general even channels are tone (or noise) and odd are volume. They are mapped
# to PSG frequency counts and 8-bit volume (0=mute, 0xff=max). Each chip uses up 8 channels
MAXCHANNELS = 8

NOISE_MASK = 0x00FFF
NOISE_TRIGGER = 0x10000
NOISE_PERIODIC = 0x20000
NOISE_MAPCHAN3 = 0x40000

# lookup table to map PSG volume to linear 8-bit. AY is assumed close enough.
volumeTable = [254, 202, 160, 128, 100, 80, 64, 50, 40, 32, 24, 20, 16, 12, 10, 0]


class Importer:
    def __init__(self):
        self.verbose = True
        self.nRate = 60
        self.stream = [[] for _ in range(MAXCHANNELS)]     # every frame the data is output
        self.nCurrentTone = [-1] * MAXCHANNELS
        self.nTicks = 0
        self.spin = 0

    def myprintf(self, s):
        """printf replacement I can use for verbosity ;)"""
        if self.verbose:
            out(s)
        else:
            out("\r%c" % "|/-\\"[self.spin])
            self.spin = (self.spin + 1) % 4

    def outputData(self):
        """output one current row of audio data - return False if a fatal error occurs"""
        rowsOut = 1
        # This causes padding to adapt 50hz to 60hz playback - every 5 frames,
        # gives us 10 extra frames to get 60
        if self.nRate == 50 and self.nTicks % 5 == 0:
            rowsOut += 1
        for _ in range(rowsOut):
            nWork = list(self.nCurrentTone)
            for base in range(0, MAXCHANNELS, 8):
                # don't process if it's never been set
                if nWork[base + 6] == -1:
                    continue
                # if the noise channel needs to use channel 3 for frequency...
                if nWork[base + 6] & NOISE_MAPCHAN3:
                    # remember the flag - we do final tuning at the end if needed
                    nWork[base + 6] = (nWork[base + 6] & ~NOISE_MASK) | (nWork[base + 4] & NOISE_MASK) | NOISE_MAPCHAN3
            for idx in range(MAXCHANNELS):
                if nWork[idx] == -1:        # no entry yet
                    k = idx % 8
                    if k in (0, 2, 4):
                        nWork[idx] = 1      # very high pitched
                    elif k == 6:
                        # can't do much for noise, but we can mute it
                        nWork[idx] = 16     # just a legit pitch
                        nWork[idx + 1] = 0  # mute
                    else:
                        nWork[idx] = 0      # mute
                if (idx & 1) == 0 and nWork[idx] == 0:
                    # this is a flat line on a sega console, but on the TI version
                    # it's a low pitched tone. Convert it to high frequency mute
                    nWork[idx] = 1
                self.stream[idx].append(nWork[idx])
            self.nTicks += 1
            if self.nTicks > MAXTICKS:
                out("\rtoo many ticks (%d), can not process. Need a shorter song.\n" % MAXTICKS)
                return False
            # now that it's output, clear any noise triggers
            for idx in range(MAXCHANNELS):
                if self.nCurrentTone[idx] != -1:
                    self.nCurrentTone[idx] &= ~NOISE_TRIGGER
        return True


def main(argv):
    out("Import TI PlayList - v20210911 (Python)\n")
    argc = len(argv)
    if argc < 2:
        out("playlist2psg [-50] [-q] [-d] [-o <n>] [-add <n>] <filename>\n")
        out(" -50 - input data is 50hz instead of 60hz\n")
        out(" -q - quieter verbose data\n")
        out(" -o <n> - output only channel <n> (1-5)\n")
        out(" -add <n> - add 'n' to the output channel number (use for multiple chips, otherwise starts at zero)\n")
        out(" <filename> - VGM file to read.\n")
        return -1

    imp = Importer()
    output = 0          # which channel to output (0=all)
    addout = 0          # fixed value to add to the output count
    arg = 1
    while arg < argc - 1 and argv[arg][:1] == '-':
        a = argv[arg]
        if a == '-q':
            imp.verbose = False
        elif a == '-50':
            imp.nRate = 50
        elif a == '-add':
            if arg + 1 >= argc:
                out("Not enough arguments for -add parameter.\n")
                return -1
            arg += 1
            addout = atoi(argv[arg])
            out("Output channel index offset is now %d\n" % addout)
        elif a == '-o':
            if arg + 1 >= argc:
                out("Not enough arguments for -o parameter.\n")
                return -1
            arg += 1
            output = atoi(argv[arg])
            if output > 8 or output < 1:
                out("output channel must be 1-3 (tone), or 4 (noise) (5-8 for second chip)\n")
                return -1
            out("Output ONLY channel %d: " % output)
            names = {1: "Tone 1\n", 2: "Tone 2\n", 3: "Tone 3\n", 4: "Noise\n"}
            out(names.get(output, ""))
        else:
            out("\rUnknown command '%s'\n" % a)
            return -1
        arg += 1

    name = argv[arg]
    try:
        with open(name, 'rb') as fp:
            data = fp.read(1024 * 1024)
    except OSError:
        out("\rfailed to open file '%s'\n" % name)
        return -1
    imp.myprintf("\rReading %s - " % name)
    imp.myprintf("%d bytes\n" % len(data))

    # split a TI playlist into multiple channels
    #   <num bytes><byte data...><num frames>
    # ends when num frames is 0. Since this is TI specific, we can assume SN chip
    # with 15-bit noise register and standard clocking. Since a binary file can
    # be anything and a sound list can't, we validate as we go.
    buffer = data + bytes(64)       # the C buffer was zero filled past the data
    nOffset = 0
    nEOF = len(data)
    cur = imp.nCurrentTone
    nCmd = 0
    lastCmd = 0
    while nOffset < nEOF:
        # parse data for a tick
        cnt = buffer[nOffset]
        nOffset += 1
        if cnt > 31:
            out("Fatal: unreasonable count value of %d at offset %d\n" % (cnt, nOffset - 1))
            return -1
        if cnt > 11:
            out("Warning: unlikely count value of %d at offset %d\n" % (cnt, nOffset - 1))
        for _ in range(cnt):
            # unfortunately, the actual bytes /can/ be anything
            c = buffer[nOffset] if nOffset < len(buffer) else 0
            nOffset += 1
            if c & 0x80:
                # it's a command byte - update the byte data
                nCmd = (c & 0x70) >> 4
                c &= 0x0f
                lastCmd = nCmd
                if nCmd in (1, 3, 5, 7):
                    # volumes - single byte (nibble) values
                    cur[nCmd] = volumeTable[c]
                elif nCmd == 6:
                    # noise - masked to indicate a retrigger, put in the actual countdown clock
                    cur[nCmd] = NOISE_TRIGGER
                    if (c & 0x4) == 0:
                        cur[nCmd] |= NOISE_PERIODIC
                    t = c & 0x3
                    if t == 0:
                        cur[nCmd] |= int(111860.9 / 6991 + .5)     # 6991Hz - 16
                    elif t == 1:
                        cur[nCmd] |= int(111860.9 / 3496 + .5)     # 3496Hz - 32
                    elif t == 2:
                        cur[nCmd] |= int(111860.9 / 1748 + .5)     # 1748Hz - 64
                    else:
                        cur[nCmd] |= NOISE_MAPCHAN3                 # map to channel 3
                else:
                    # tone command, least significant nibble
                    if cur[nCmd] == -1:
                        cur[nCmd] = 0
                    cur[nCmd] &= 0xff0
                    cur[nCmd] |= c
            else:
                # non-command byte, use the previous command and update
                nCmd = lastCmd
                if cur[nCmd] == -1:
                    cur[nCmd] = 0
                if nCmd & 0x01:
                    cur[nCmd] = volumeTable[c & 0x0f]
                else:
                    cur[nCmd] &= 0x00f
                    cur[nCmd] |= (c & 0xff) << 4

        delay = buffer[nOffset] if nOffset < len(buffer) else 0
        nOffset += 1
        if delay == 0:
            nOffset = nEOF + 1
            if not imp.outputData():
                return -1
            break
        for _ in range(delay):
            if not imp.outputData():
                return -1

    if buffer[nOffset - 1] != 0:
        out("Warning: did not get end frame\n")

    # delete all old output files, unless -add was specified
    if addout == 0:
        for kind in ("noi", "ton"):
            for idx in range(100):
                try:
                    os.remove("%s_%s%02d.60hz" % (name, kind, idx))
                except OSError:
                    pass

    # data is entirely stored in stream[ch][tick] - the channels are
    # tone/vol/tone/vol/tone/vol/noise/vol. We write tone channels as
    # <name>_tonXX.60hz and the noise channel as <name>_noiXX.60hz
    outChan = addout
    S = imp.stream
    for ch in range(0, MAXCHANNELS, 2):
        # first, determine if there's any data in this stream to output. High
        # frequencies are inaudible so meaningless, muted volumes are likewise
        # unimportant. We cut off at a frequency count of 7, which is roughly
        # 16khz. That said, noise channels are allowed all the way down to zero.
        process = False
        for r in range(imp.nTicks):
            if S[ch][r] > 7 and S[ch + 1][r] > 0:
                process = True
                break
            if (ch & 7) == 6 and S[ch + 1][r] > 0:
                # noise channel with volume, even if frequency is high
                process = True
                break
        if not process:
            imp.myprintf("Skipping channel %d - no data\n" % (ch // 2 + 1))
            continue
        if output and ch // 2 != output - 1:
            imp.myprintf("Skipping channel %d - output not requested\n" % (ch // 2 + 1))
            continue

        # every channel 6 is a noise channel
        strout = "%s%s%02d.60hz" % (name, "_noi" if (ch & 7) == 6 else "_ton", outChan)
        outChan += 1
        try:
            fp = open(strout, 'wb')
        except OSError:
            out("failed to open file '%s'\n" % strout)
            return -1
        imp.myprintf("-Writing channel %d as %s...\n" % (ch // 2 + 1, strout))
        with fp:
            fp.write(''.join("0x%08X,0x%02X\n" % (S[ch][r] & 0xFFFFFFFF, S[ch + 1][r] & 0xFFFFFFFF)
                             for r in range(imp.nTicks)).encode('ascii'))

    imp.myprintf("done playlist2psg.\n")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
