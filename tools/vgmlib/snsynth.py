"""
Tursi's own from-scratch TMS9919 emulation (port of testPlayer's sound.cpp).

Based on documentation on the SN76489 from SMSPOWER and datasheets for the
SN79489/SN79486/SN79484, and recordings from an actual TI99 console.

This is a virtual sound chip version that supports any number of channels,
be they noise or tone, which lets the player play back any supported song.
The tone generation is vectorized with numpy, one frame at a time.
"""

import numpy as np

NOISE_MASK = 0x00FFF
NOISE_TRIGGER = 0x10000
NOISE_PERIODIC = 0x20000

nClock = 3579545                # NTSC, this is divided by 16 to tick
FADECLKTICK = 0.001 / 9.0       # value to fade every clock/16
nTappedBits = 0x0003            # tapped bits XORd together for the white noise feedback

# logarithmic scale (linear isn't right!) - the SMS Power table, converted to percentages
sms_volume_table = [32767, 26028, 20675, 16422, 13045, 10362, 8231, 6538,
                    5193, 4125, 3277, 2603, 2067, 1642, 1304, 0]
# this magic number makes maximum volume (32767) become about 0.9375
nVolumeTable = [v / 34949.3333 for v in sms_volume_table]


def parity(val):
    val ^= val >> 8
    val ^= val >> 4
    val ^= val >> 2
    val ^= val >> 1
    return val & 1


class Voice:
    def __init__(self, noise):
        self.nCounter = 1
        self.nOutput = 1.0
        self.nNoisePos = 1
        self.LFSR = 0x4000
        self.nRegister = 0
        self.nVolume = 0
        self.nFade = 1.0
        self.isNoise = noise


class SNSynth:
    def __init__(self, rate=22050):
        self.rate = rate
        self.voices = []
        nTimePerClock = 1000.0 / (nClock / 16.0)
        nTimePerSample = 1000.0 / rate
        self.nClocksPerSample = int(nTimePerSample / nTimePerClock + 0.5)
        self.fadePerSample = FADECLKTICK * self.nClocksPerSample
        # a little check to eliminate high frequency tones
        self.hfLimit = int(111860.0 / (rate / 2.0))

    def registerChan(self, noise):
        self.voices.append(Voice(noise))

    def setfreq(self, chan, freq):
        """freq - frequency counter (0-4095), even for noise, which may include flags"""
        v = self.voices[chan]
        if v.isNoise and (freq & NOISE_TRIGGER):
            v.LFSR = 0x4000     # reset shift register on trigger (15 bit)
        v.nRegister = freq & (NOISE_PERIODIC | NOISE_MASK)

    def setvol(self, chan, vol):
        """vol - 0 (loudest) to 15 (silent)"""
        self.voices[chan].nVolume = vol & 0xf

    def _flips(self, v, period, n):
        """Counter flips for n samples: returns (flipcount per sample, total)."""
        cps = self.nClocksPerSample
        k = np.arange(1, n + 1, dtype=np.int64)
        deficit = k * cps - v.nCounter
        nflip = np.where(deficit >= 0, deficit // period + 1, 0)
        total = int(nflip[-1]) if n else 0
        v.nCounter = v.nCounter - n * cps + total * period
        return nflip, total

    def _fade(self, v, changed, n):
        """Fade per sample. changed[k] is True where the output changed at sample k."""
        idx = np.arange(1, n + 1)
        last = np.where(changed, idx, 0)
        last = np.maximum.accumulate(last)
        fade = np.where(last > 0, 1.0 - (idx - last) * self.fadePerSample,
                        v.nFade - idx * self.fadePerSample)
        np.maximum(fade, 0.0, out=fade)
        v.nFade = float(fade[-1]) if n else v.nFade
        return fade

    def render(self, n):
        """Generate n samples of signed 16-bit audio."""
        mix = np.zeros(n, dtype=np.float64)
        if n <= 0 or not self.voices:
            return mix.astype(np.int16)
        for v in self.voices:
            if not v.isNoise:
                period = v.nRegister if v.nRegister else 0x400
                nflip, total = self._flips(v, period, n)
                sign = np.where(nflip & 1, -v.nOutput, v.nOutput)
                changed = np.empty(n, dtype=bool)
                changed[0] = nflip[0] > 0
                changed[1:] = nflip[1:] != nflip[:-1]
                fade = self._fade(v, changed, n)
                if v.nRegister != 0 and v.nRegister <= self.hfLimit:
                    fade[:] = 0.0
                    v.nFade = 0.0
                if total & 1:
                    v.nOutput = -v.nOutput
                mix += sign * (nVolumeTable[v.nVolume] * fade)
            else:
                regCnt = v.nRegister & NOISE_MASK
                period = regCnt if regCnt else 0x400
                nflip, total = self._flips(v, period, n)
                # step through each flip - the shift register only moves
                # when the noise output sign goes from negative to positive
                outs = [v.nOutput]
                chg = [0]
                o = v.nOutput
                pos = v.nNoisePos
                lfsr = v.LFSR
                periodic = v.nRegister & NOISE_PERIODIC
                c = 0
                for _ in range(total):
                    pos = -pos
                    old = o
                    if pos > 0:
                        inb = 0
                        if not periodic:
                            # white noise - actual tapped bits uncertain?
                            if parity(lfsr & nTappedBits):
                                inb = 0x4000
                            if lfsr & 1:
                                o = -1.0 if o > 0.0 else 1.0
                        else:
                            # periodic noise - tap bit 0 (again, BBC Micro)
                            if lfsr & 1:
                                inb = 0x4000
                                o = 1.0
                            else:
                                o = 0.0
                        lfsr = (lfsr >> 1) | inb
                    if old != o:
                        c += 1
                    outs.append(o)
                    chg.append(c)
                v.nOutput = o
                v.nNoisePos = pos
                v.LFSR = lfsr
                outs = np.asarray(outs)
                chg = np.asarray(chg)
                sig = outs[nflip]
                cc = chg[nflip]
                changed = np.empty(n, dtype=bool)
                changed[0] = cc[0] > 0
                changed[1:] = cc[1:] != cc[:-1]
                fade = self._fade(v, changed, n)
                mix += sig * (nVolumeTable[v.nVolume] * fade)
        # using division (single voices are quiet!) - you aren't supposed to do this when mixing. Sorry. :)
        mix /= len(self.voices)
        return (mix * 0x7fff).astype(np.int16)
