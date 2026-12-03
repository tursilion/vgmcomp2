"""
YM2612 emulation - a Python port of the Gens (GensKMod) YM2612 core as used by
vgm_md2psg, including Tursi's changes for volume extraction:

 - in normal use the sine table is 'flat' (every phase gives the full level
   for the envelope), so a channel's output level is its envelope volume
 - with debug2 ('-dd') the real sine table is used for listenable output
 - getFrequency/getVolume/dacActive report the state to the converter

Interpolation is never enabled by vgm_md2psg, and the timers have no effect
on the output, so those parts are not included.

The Gens YM2612 core is by Stephane Dallongeville (Gens project), and this port
is licensed under the GNU GPL version 2, as is vgm_md2psg - see ym2612.LICENSE.
"""

import math

from .cfmt import out

try:
    import numpy as np
except ImportError:         # the exact per-sample path works without numpy
    np = None

ATTACK, DECAY, SUBSTAIN, RELEASE = range(4)

SIN_HBITS = 12
SIN_LBITS = 26 - SIN_HBITS
ENV_HBITS = 12
ENV_LBITS = 28 - ENV_HBITS
LFO_HBITS = 10
LFO_LBITS = 28 - LFO_HBITS
SIN_LENGHT = 1 << SIN_HBITS
ENV_LENGHT = 1 << ENV_HBITS
LFO_LENGHT = 1 << LFO_HBITS
TL_LENGHT = ENV_LENGHT * 3
SIN_MASK = SIN_LENGHT - 1
ENV_MASK = ENV_LENGHT - 1
LFO_MASK = LFO_LENGHT - 1
ENV_STEP = 96.0 / ENV_LENGHT
ENV_ATTACK = (ENV_LENGHT * 0) << ENV_LBITS
ENV_DECAY = (ENV_LENGHT * 1) << ENV_LBITS
ENV_END = (ENV_LENGHT * 2) << ENV_LBITS
MAX_OUT_BITS = SIN_HBITS + SIN_LBITS + 2
MAX_OUT = (1 << MAX_OUT_BITS) - 1
OUTPUT_BITS = 16
OUT_BITS = OUTPUT_BITS - 2
OUT_SHIFT = MAX_OUT_BITS - OUT_BITS
LIMIT_CH_OUT = int(((1 << OUT_BITS) * 1.5) - 1)
PG_CUT_OFF = int(78.0 / ENV_STEP)
AR_RATE = 399128
DR_RATE = 5514396
LFO_FMS_LBITS = 9
LFO_FMS_BASE = int(0.05946309436 * 0.0338 * float(1 << LFO_FMS_LBITS))

S0, S1, S2, S3 = 0, 2, 1, 3     # Stupid typo of the YM2612

DT_DEF_TAB = [
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2,
    2, 3, 3, 3, 4, 4, 4, 5, 5, 6, 6, 7, 8, 8, 8, 8,
    1, 1, 1, 1, 2, 2, 2, 2, 2, 3, 3, 3, 4, 4, 4, 5,
    5, 6, 6, 7, 8, 8, 9, 10, 11, 12, 13, 14, 16, 16, 16, 16,
    2, 2, 2, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5, 6, 6, 7,
    8, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 20, 22, 22, 22, 22,
]
FKEY_TAB = [0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 3, 3, 3, 3, 3, 3]
LFO_AMS_TAB = [31, 4, 1, 0]
LFO_FMS_TAB = [LFO_FMS_BASE * k for k in (0, 1, 2, 3, 4, 6, 12, 24)]


def i32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


class Slot:
    __slots__ = ('DT', 'MUL', 'TL', 'TLL', 'SLL', 'KSR_S', 'KSR', 'SEG', 'AR', 'DR', 'SR', 'RR',
                 'Fcnt', 'Finc', 'Ecurp', 'Ecnt', 'Einc', 'Ecmp', 'EincA', 'EincD', 'EincS',
                 'EincR', 'AMS', 'AMSon', 'ChgEnM')

    def __init__(self, zero_rates):
        self.DT = None
        self.MUL = 0
        self.TL = 0
        self.TLL = 0
        self.SLL = 0
        self.KSR_S = 0
        self.KSR = 0
        self.SEG = 0
        self.AR = self.DR = self.SR = self.RR = zero_rates
        self.Fcnt = 0
        self.Finc = 0
        self.Ecurp = 0
        self.Ecnt = 0
        self.Einc = 0
        self.Ecmp = 0
        self.EincA = self.EincD = self.EincS = self.EincR = 0
        self.AMS = 0
        self.AMSon = 0
        self.ChgEnM = 0


class Channel:
    def __init__(self, zero_rates):
        self.S0_OUT = [0, 0, 0, 0]
        self.Old_OUTd = 0
        self.OUTd = 0
        self.LEFT = 0
        self.RIGHT = 0
        self.ALGO = 0
        self.FB = 0
        self.FMS = 0
        self.AMS = 0
        self.FNUM = [0, 0, 0, 0]
        self.FOCT = [0, 0, 0, 0]
        self.KC = [0, 0, 0, 0]
        self.SLOT = [Slot(zero_rates) for _ in range(4)]


class YM2612:
    def __init__(self, clock, rate, debug=False, debug2=False):
        self.debug = debug
        self.debug2 = debug2
        self.Clock = clock
        self.Rate = rate
        self.Frequence = (float(clock) / float(rate)) / 144.0
        self.Inter_Step = 0x4000        # no interpolation
        self.statmax = None
        self._tables()
        self.NULL_RATE = [0] * 96
        self.CHANNEL = [Channel(self._rate(self.NULL_RATE, 0)) for _ in range(6)]
        self.REG = [[0] * 0x100, [0] * 0x100]
        self.Mode = 0
        self.Status = 0
        self.LFOcnt = 0
        self.LFOinc = 0
        self.DAC = 0
        self.DACdata = 0
        self.OPNAadr = 0
        self.OPNBadr = 0
        self.reset()

    # ------------------------------------------------------------------
    @staticmethod
    def _rate(table, base):
        """the C code kept a pointer into a rate table - this is a view of it"""
        return table[base:] + [0] * 64

    def _tables(self):
        Freq = self.Frequence
        TL = [0] * (TL_LENGHT * 2 + 16)
        for i in range(TL_LENGHT):
            if i >= PG_CUT_OFF:     # YM2612 cut off sound after 78 dB (14 bits output ?)
                TL[TL_LENGHT + i] = TL[i] = 0
            else:
                x = float(MAX_OUT)
                x /= math.pow(10, (ENV_STEP * i) / 20)     # Decibel -> Voltage
                TL[i] = int(x)
                TL[TL_LENGHT + i] = -TL[i] if self.debug2 else TL[i]
        self.TL_TAB = TL
        # SIN_TAB[x][y] = sin(x) * y - stored as the offset of the row in TL_TAB
        sinb = [0] * SIN_LENGHT
        sinb[0] = sinb[SIN_LENGHT // 2] = PG_CUT_OFF
        for i in range(1, SIN_LENGHT // 4 + 1):
            if self.debug2:
                x = math.sin(2.0 * math.pi * float(i) / float(SIN_LENGHT))
            else:
                x = 1.0     # Tursi: flat output, so the level is the envelope
            x = 20 * math.log10(1 / x)      # convert to dB
            j = int(x / ENV_STEP)
            if j > PG_CUT_OFF:
                j = PG_CUT_OFF
            sinb[i] = sinb[(SIN_LENGHT // 2) - i] = j
            sinb[(SIN_LENGHT // 2) + i] = sinb[SIN_LENGHT - i] = TL_LENGHT + j
        self.SIN_BASE = sinb

        self.LFO_ENV_TAB = [0] * LFO_LENGHT
        self.LFO_FREQ_TAB = [0] * LFO_LENGHT
        for i in range(LFO_LENGHT):
            x = math.sin(2.0 * math.pi * float(i) / float(LFO_LENGHT))
            x += 1.0
            x /= 2.0
            x *= 11.8 / ENV_STEP
            self.LFO_ENV_TAB[i] = int(x)
            x = math.sin(2.0 * math.pi * float(i) / float(LFO_LENGHT))
            x *= float((1 << (LFO_HBITS - 1)) - 1)
            self.LFO_FREQ_TAB[i] = int(x)

        ENV = [0] * (2 * ENV_LENGHT + 8)
        for i in range(ENV_LENGHT):
            x = math.pow(float((ENV_LENGHT - 1) - i) / float(ENV_LENGHT), 8)
            x *= ENV_LENGHT
            ENV[i] = int(x)
            x = math.pow(float(i) / float(ENV_LENGHT), 1)
            x *= ENV_LENGHT
            ENV[ENV_LENGHT + i] = int(x)
        ENV[ENV_END >> ENV_LBITS] = ENV_LENGHT - 1      # for the stopped state
        self.ENV_TAB = ENV
        D2A = [0] * ENV_LENGHT
        j = ENV_LENGHT - 1
        for i in range(ENV_LENGHT):
            while j and ENV[j] < i:
                j -= 1
            D2A[i] = j << ENV_LBITS
        self.DECAY_TO_ATTACK = D2A

        SL = [0] * 16
        for i in range(15):
            x = i * 3.0         # 3 and not 6 (Mickey Mania first music for test)
            x /= ENV_STEP
            SL[i] = (int(x) << ENV_LBITS) + ENV_DECAY
        SL[15] = ((ENV_LENGHT - 1) << ENV_LBITS) + ENV_DECAY
        self.SL_TAB = SL

        FINC = [0] * 2048
        for i in range(2048):
            x = float(i) * Freq
            x *= float(1 << (SIN_LBITS + SIN_HBITS - (21 - 7)))
            x /= 2.0    # because MUL = value * 2
            FINC[i] = int(x) & 0xFFFFFFFF
        self.FINC_TAB = FINC

        AR = [0] * 128
        DR = [0] * 96
        for i in range(60):
            x = Freq
            x *= 1.0 + ((i & 3) * 0.25)             # bits 0-1 : x1.00, x1.25, x1.50, x1.75
            x *= float(1 << (i >> 2))               # bits 2-5 : shift bits (x2^0 - x2^15)
            x *= float(ENV_LENGHT << ENV_LBITS)     # on ajuste pour le tableau ENV_TAB
            AR[i + 4] = int(x / AR_RATE)
            DR[i + 4] = int(x / DR_RATE)
        for i in range(64, 96):
            AR[i] = AR[63]
            DR[i] = DR[63]
        self.AR_TAB = AR
        self.DR_TAB = DR

        self.DT_TAB = [[0] * 32 for _ in range(8)]
        for i in range(4):
            for j in range(32):
                x = float(DT_DEF_TAB[(i << 5) + j]) * Freq * float(1 << (SIN_LBITS + SIN_HBITS - 21))
                self.DT_TAB[i][j] = int(x)
                self.DT_TAB[i + 4][j] = int(-x)

        j = (self.Rate * self.Inter_Step) // 0x4000
        base = float(1 << (LFO_HBITS + LFO_LBITS))
        self.LFO_INC_TAB = [int(v * base / j) for v in (3.98, 5.56, 6.02, 6.37, 6.88, 9.63, 48.1, 72.2)]

    # ------------------------------------------------------------------
    def reset(self):
        self.LFOcnt = 0
        self.DAC = 0
        self.DACdata = 0
        self.Status = 0
        self.OPNAadr = 0
        self.OPNBadr = 0
        for ch in self.CHANNEL:
            ch.Old_OUTd = 0
            ch.OUTd = 0
            ch.LEFT = 0xFFFFFFFF
            ch.RIGHT = 0xFFFFFFFF
            ch.ALGO = 0
            ch.FB = 31
            ch.FMS = 0
            ch.AMS = 0
            for j in range(4):
                ch.S0_OUT[j] = 0
                ch.FNUM[j] = 0
                ch.FOCT[j] = 0
                ch.KC[j] = 0
                sl = ch.SLOT[j]
                sl.Fcnt = 0
                sl.Finc = 0
                sl.Ecnt = ENV_END       # Put it at the end of Decay phase...
                sl.Einc = 0
                sl.Ecmp = 0
                sl.Ecurp = RELEASE
                sl.ChgEnM = 0
        for i in range(0x100):
            self.REG[0][i] = -1
            self.REG[1][i] = -1
        for i in range(0xB6, 0xB3, -1):
            self.write(0, i)
            self.write(2, i)
            self.write(1, 0xC0)
            self.write(3, 0xC0)
        for i in range(0xB2, 0x21, -1):
            self.write(0, i)
            self.write(2, i)
            self.write(1, 0)
            self.write(3, 0)
        self.write(0, 0x2A)
        self.write(1, 0x80)

    # ------------------------------------------------------------------
    def calc_finc_sl(self, sl, finc, kc):
        sl.Finc = i32((finc + sl.DT[kc]) * sl.MUL)
        ksr = kc >> sl.KSR_S        # keycode attenuation
        if sl.KSR != ksr:
            # if the KSR changed, update the envelope rates
            sl.KSR = ksr
            sl.EincA = sl.AR[ksr]
            sl.EincD = sl.DR[ksr]
            sl.EincS = sl.SR[ksr]
            sl.EincR = sl.RR[ksr]
            if sl.Ecurp == ATTACK:
                sl.Einc = sl.EincA
            elif sl.Ecurp == DECAY:
                sl.Einc = sl.EincD
            elif sl.Ecnt < ENV_END:
                if sl.Ecurp == SUBSTAIN:
                    sl.Einc = sl.EincS
                elif sl.Ecurp == RELEASE:
                    sl.Einc = sl.EincR

    def calc_finc_ch(self, ch):
        finc = self.FINC_TAB[ch.FNUM[0]] >> (7 - ch.FOCT[0])
        kc = ch.KC[0]
        for sl in ch.SLOT:
            self.calc_finc_sl(sl, finc, kc)

    def key_on(self, ch, nsl):
        sl = ch.SLOT[nsl]
        if sl.Ecurp == RELEASE:
            sl.Fcnt = 0
            # Fix Ecco 2 splash sound
            sl.Ecnt = (self.DECAY_TO_ATTACK[self.ENV_TAB[sl.Ecnt >> ENV_LBITS]] + ENV_ATTACK) & sl.ChgEnM
            sl.ChgEnM = 0xFFFFFFFF
            sl.Einc = sl.EincA
            sl.Ecmp = ENV_DECAY
            sl.Ecurp = ATTACK

    def key_off(self, ch, nsl):
        sl = ch.SLOT[nsl]
        if sl.Ecurp != RELEASE:
            if sl.Ecnt < ENV_DECAY:     # attack phase ?
                sl.Ecnt = (self.ENV_TAB[sl.Ecnt >> ENV_LBITS] << ENV_LBITS) + ENV_DECAY
            sl.Einc = sl.EincR
            sl.Ecmp = ENV_END
            sl.Ecurp = RELEASE

    def slot_set(self, adr, data):
        nch = adr & 3
        if nch == 3:
            return 1
        nsl = (adr >> 2) & 3
        if adr & 0x100:
            nch += 3
        ch = self.CHANNEL[nch]
        sl = ch.SLOT[nsl]
        r = adr & 0xF0
        if r == 0x30:
            sl.MUL = (data & 0x0F) << 1 if data & 0x0F else 1
            sl.DT = self.DT_TAB[(data >> 4) & 7]
            ch.SLOT[0].Finc = -1
        elif r == 0x40:
            sl.TL = data & 0x7F
            sl.TLL = sl.TL << (ENV_HBITS - 7)
        elif r == 0x50:
            sl.KSR_S = 3 - (data >> 6)
            ch.SLOT[0].Finc = -1
            data &= 0x1F
            sl.AR = self._rate(self.AR_TAB, data << 1) if data else self._rate(self.NULL_RATE, 0)
            sl.EincA = sl.AR[sl.KSR]
            if sl.Ecurp == ATTACK:
                sl.Einc = sl.EincA
        elif r == 0x60:
            sl.AMSon = data & 0x80
            sl.AMS = ch.AMS if sl.AMSon else 31
            data &= 0x1F
            sl.DR = self._rate(self.DR_TAB, data << 1) if data else self._rate(self.NULL_RATE, 0)
            sl.EincD = sl.DR[sl.KSR]
            if sl.Ecurp == DECAY:
                sl.Einc = sl.EincD
        elif r == 0x70:
            data &= 0x1F
            sl.SR = self._rate(self.DR_TAB, data << 1) if data else self._rate(self.NULL_RATE, 0)
            sl.EincS = sl.SR[sl.KSR]
            if sl.Ecurp == SUBSTAIN and sl.Ecnt < ENV_END:
                sl.Einc = sl.EincS
        elif r == 0x80:
            sl.SLL = self.SL_TAB[data >> 4]
            sl.RR = self._rate(self.DR_TAB, ((data & 0xF) << 2) + 2)
            sl.EincR = sl.RR[sl.KSR]
            if sl.Ecurp == RELEASE and sl.Ecnt < ENV_END:
                sl.Einc = sl.EincR
        elif r == 0x90:
            # SSG-EG envelope shapes
            sl.SEG = data & 0x0F if data & 0x08 else 0
        return 0

    def channel_set(self, adr, data):
        num = adr & 3
        if num == 3:
            return 1
        r = adr & 0xFC
        C2 = self.CHANNEL[2]
        if r == 0xA0:
            if adr & 0x100:
                num += 3
            ch = self.CHANNEL[num]
            ch.FNUM[0] = (ch.FNUM[0] & 0x700) + data
            ch.KC[0] = (ch.FOCT[0] << 2) | FKEY_TAB[ch.FNUM[0] >> 7]
            ch.SLOT[0].Finc = -1
        elif r == 0xA4:
            if adr & 0x100:
                num += 3
            ch = self.CHANNEL[num]
            ch.FNUM[0] = (ch.FNUM[0] & 0x0FF) + ((data & 0x07) << 8)
            ch.FOCT[0] = (data & 0x38) >> 3
            ch.KC[0] = (ch.FOCT[0] << 2) | FKEY_TAB[ch.FNUM[0] >> 7]
            ch.SLOT[0].Finc = -1
        elif r == 0xA8:
            if adr < 0x100:
                num += 1
                C2.FNUM[num] = (C2.FNUM[num] & 0x700) + data
                C2.KC[num] = (C2.FOCT[num] << 2) | FKEY_TAB[C2.FNUM[num] >> 7]
                C2.SLOT[0].Finc = -1
        elif r == 0xAC:
            if adr < 0x100:
                num += 1
                C2.FNUM[num] = (C2.FNUM[num] & 0x0FF) + ((data & 0x07) << 8)
                C2.FOCT[num] = (data & 0x38) >> 3
                C2.KC[num] = (C2.FOCT[num] << 2) | FKEY_TAB[C2.FNUM[num] >> 7]
                C2.SLOT[0].Finc = -1
        elif r == 0xB0:
            if adr & 0x100:
                num += 3
            ch = self.CHANNEL[num]
            if ch.ALGO != (data & 7):
                # Fix VectorMan 2 heli sound (level 1)
                ch.ALGO = data & 7
                for sl in ch.SLOT:
                    sl.ChgEnM = 0
            ch.FB = 9 - ((data >> 3) & 7)       # Real thing ?
        elif r == 0xB4:
            if adr & 0x100:
                num += 3
            ch = self.CHANNEL[num]
            ch.LEFT = 0xFFFFFFFF if data & 0x80 else 0
            ch.RIGHT = 0xFFFFFFFF if data & 0x40 else 0
            ch.AMS = LFO_AMS_TAB[(data >> 4) & 3]
            ch.FMS = LFO_FMS_TAB[data & 7]
            for sl in ch.SLOT:
                sl.AMS = ch.AMS if sl.AMSon else 31
        return 0

    def ym_set(self, adr, data):
        if adr == 0x22:
            if data & 8:
                self.LFOinc = self.LFO_INC_TAB[data & 7]
            else:
                self.LFOinc = self.LFOcnt = 0
        elif adr == 0x27:
            # b7 = CSM MODE, b6 = 3 slot mode, b5/b4 = reset b/a, b3/b2 = timer enable b/a, b1/b0 = load b/a
            if (data ^ self.Mode) & 0x40:
                # We changed the channel 2 mode, so recalculate phase step
                self.CHANNEL[2].SLOT[0].Finc = -1
            self.Status &= (~data >> 4) & (data >> 2)
            self.Mode = data
        elif adr == 0x28:
            nch = data & 3
            if nch == 3:
                return 1
            if data & 4:
                nch += 3
            ch = self.CHANNEL[nch]
            for bit, sl in ((0x10, S0), (0x20, S1), (0x40, S2), (0x80, S3)):
                if data & bit:
                    self.key_on(ch, sl)
                else:
                    self.key_off(ch, sl)
        elif adr == 0x2A:
            self.DACdata = (data - 0x80) << 7
        elif adr == 0x2B:
            self.DAC = data & 0x80
        # timers (0x24-0x26) have no effect on the output here
        return 0

    def write(self, adr, data):
        data &= 0xFF
        adr &= 0x3
        if adr == 0:
            self.OPNAadr = data
        elif adr == 1:
            a = self.OPNAadr
            if a == 0x2A:
                self.DACdata = (data - 0x80) << 7
                return 0
            d = a & 0xF0
            if d >= 0x30:
                if self.REG[0][a] == data:
                    return 2
                self.REG[0][a] = data
                if d < 0xA0:
                    self.slot_set(a, data)
                else:
                    self.channel_set(a, data)
            else:
                self.REG[0][a] = data
                self.ym_set(a, data)
        elif adr == 2:
            self.OPNBadr = data
        else:
            a = self.OPNBadr
            d = a & 0xF0
            if d >= 0x30:
                if self.REG[1][a] == data:
                    return 2
                self.REG[1][a] = data
                if d < 0xA0:
                    self.slot_set(a + 0x100, data)
                else:
                    self.channel_set(a + 0x100, data)
            else:
                return 1
        return 0

    # ------------------------------------------------------------------
    def env_next(self, sl):
        """ENV_NEXT_EVENT[Ecurp]"""
        e = sl.Ecurp
        if e == ATTACK:
            sl.Ecnt = ENV_DECAY
            sl.Einc = sl.EincD
            sl.Ecmp = sl.SLL
            sl.Ecurp = DECAY
        elif e == DECAY:
            sl.Ecnt = sl.SLL
            sl.Einc = sl.EincS
            sl.Ecmp = ENV_END
            sl.Ecurp = SUBSTAIN
        elif e == SUBSTAIN:
            if sl.SEG & 8:      # SSG envelope type
                if sl.SEG & 1:
                    sl.Ecnt = ENV_END
                    sl.Einc = 0
                    sl.Ecmp = ENV_END + 1
                else:
                    # re KEY ON
                    sl.Ecnt = 0
                    sl.Einc = sl.EincA
                    sl.Ecmp = ENV_DECAY
                    sl.Ecurp = ATTACK
                sl.SEG ^= (sl.SEG & 2) << 1
            else:
                sl.Ecnt = ENV_END
                sl.Einc = 0
                sl.Ecmp = ENV_END + 1
        elif e == RELEASE:
            sl.Ecnt = ENV_END
            sl.Einc = 0
            sl.Ecmp = ENV_END + 1

    def _load_stats(self):
        if self.statmax is None:
            self.statmin = [0xffff] * 8
            self.statmax = [0] * 8
            try:
                with open("runningstats.txt", "r") as fp:
                    vals = fp.read().split()
                for i in range(8):
                    a, b = vals[i].split(',')
                    self.statmin[i], self.statmax[i] = int(a), int(b)
            except (OSError, ValueError, IndexError):
                pass

    def do_stats(self, algo, outd):
        """tursi's code to track some stats for volume scaling (debug only)"""
        self._load_stats()
        if outd > self.statmax[algo]:
            self.statmax[algo] = outd
        if outd < self.statmin[algo]:
            self.statmin[algo] = outd

    def report_stats(self):
        """doStats(-1) - end of run, report stats"""
        self._load_stats()
        try:
            with open("runningstats.txt", "w") as fp:
                for i in range(8):
                    fp.write("%d,%d\n" % (self.statmin[i], self.statmax[i]))
                    out("ALGO %d: Min = 0x%04X, Max = 0x%04X\n" % (i, self.statmin[i] & 0xFFFFFFFF, self.statmax[i] & 0xFFFFFFFF))
        except OSError:
            pass
        try:
            with open("sintab.txt", "w") as fp:
                out("OUT_SHIFT is %d\n" % OUT_SHIFT)
                en = 0
                while en < 4096:
                    if en == 6:
                        en = 4091
                    line = "%4d: " % en
                    for i in list(range(5)):
                        line += "%d," % (self.TL_TAB[self.SIN_BASE[i] + en] >> OUT_SHIFT)
                    line += " ... "
                    for i in range(4091, 4096):
                        line += "%d," % (self.TL_TAB[self.SIN_BASE[i] + en] >> OUT_SHIFT)
                    fp.write(line + "\n")
                    en += 1
        except OSError:
            pass

    def update_chan(self, ch, length, lfo_env, lfo_freq, buf):
        """Run one channel for 'length' samples (Update_Chan_AlgoN[_LFO])."""
        algo = ch.ALGO
        SL = ch.SLOT
        a, b, c, d = SL[S0], SL[S1], SL[S2], SL[S3]
        E = ENV_END
        if algo <= 3:
            if d.Ecnt == E:
                ch.OUTd = 0
                return
        elif algo == 4:
            if b.Ecnt == E and d.Ecnt == E:
                ch.OUTd = 0
                return
        elif algo <= 6:
            if b.Ecnt == E and c.Ecnt == E and d.Ecnt == E:
                ch.OUTd = 0
                return
        else:
            if a.Ecnt == E and b.Ecnt == E and c.Ecnt == E and d.Ecnt == E:
                ch.OUTd = 0
                return

        ENV = self.ENV_TAB
        TL = self.TL_TAB
        SB = self.SIN_BASE
        FB = ch.FB
        S0_OUT = ch.S0_OUT
        o0, o1 = S0_OUT[0], S0_OUT[1]
        FMS = ch.FMS
        stats = self.debug
        left = ch.LEFT
        right = ch.RIGHT
        slots = (a, b, c, d)
        outd = ch.OUTd
        for i in range(length):
            # GET_CURRENT_PHASE / UPDATE_PHASE
            in0, in1, in2, in3 = a.Fcnt, b.Fcnt, c.Fcnt, d.Fcnt
            if lfo_freq is not None:
                freq_LFO = (FMS * lfo_freq[i]) >> (LFO_HBITS - 1)
                if freq_LFO:
                    for sl in slots:
                        sl.Fcnt = i32(sl.Fcnt + sl.Finc + (i32(sl.Finc * freq_LFO) >> LFO_FMS_LBITS))
                else:
                    for sl in slots:
                        sl.Fcnt = i32(sl.Fcnt + sl.Finc)
                env_LFO = lfo_env[i]
            else:
                a.Fcnt = i32(in0 + a.Finc)
                b.Fcnt = i32(in1 + b.Finc)
                c.Fcnt = i32(in2 + c.Finc)
                d.Fcnt = i32(in3 + d.Finc)
                env_LFO = None
            # GET_CURRENT_ENV
            ens = []
            for sl in slots:
                en = ENV[sl.Ecnt >> ENV_LBITS] + sl.TLL
                if sl.SEG & 4:
                    if en > ENV_MASK:
                        en = 0
                    else:
                        en ^= ENV_MASK
                        if env_LFO is not None:
                            en += env_LFO >> sl.AMS
                elif env_LFO is not None:
                    en += env_LFO >> sl.AMS
                ens.append(en)
            en0, en1, en2, en3 = ens
            # UPDATE_ENV
            for sl in slots:
                sl.Ecnt += sl.Einc
                if sl.Ecnt >= sl.Ecmp:
                    self.env_next(sl)
            # DO_FEEDBACK
            in0 += (o0 + o1) >> FB
            o1 = o0
            o0 = TL[SB[(in0 >> SIN_LBITS) & SIN_MASK] + en0]
            if algo == 0:
                in1 += o1
                in2 += TL[SB[(in1 >> SIN_LBITS) & SIN_MASK] + en1]
                in3 += TL[SB[(in2 >> SIN_LBITS) & SIN_MASK] + en2]
                outd = TL[SB[(in3 >> SIN_LBITS) & SIN_MASK] + en3] >> OUT_SHIFT
            elif algo == 1:
                in2 += o1 + TL[SB[(in1 >> SIN_LBITS) & SIN_MASK] + en1]
                in3 += TL[SB[(in2 >> SIN_LBITS) & SIN_MASK] + en2]
                outd = TL[SB[(in3 >> SIN_LBITS) & SIN_MASK] + en3] >> OUT_SHIFT
            elif algo == 2:
                in2 += TL[SB[(in1 >> SIN_LBITS) & SIN_MASK] + en1]
                in3 += o1 + TL[SB[(in2 >> SIN_LBITS) & SIN_MASK] + en2]
                outd = TL[SB[(in3 >> SIN_LBITS) & SIN_MASK] + en3] >> OUT_SHIFT
            elif algo == 3:
                in1 += o1
                in3 += TL[SB[(in1 >> SIN_LBITS) & SIN_MASK] + en1] + TL[SB[(in2 >> SIN_LBITS) & SIN_MASK] + en2]
                outd = TL[SB[(in3 >> SIN_LBITS) & SIN_MASK] + en3] >> OUT_SHIFT
            elif algo == 4:
                in1 += o1
                in3 += TL[SB[(in2 >> SIN_LBITS) & SIN_MASK] + en2]
                outd = (TL[SB[(in3 >> SIN_LBITS) & SIN_MASK] + en3] + TL[SB[(in1 >> SIN_LBITS) & SIN_MASK] + en1]) >> OUT_SHIFT
            elif algo == 5:
                in1 += o1
                in2 += o1
                in3 += o1
                outd = (TL[SB[(in3 >> SIN_LBITS) & SIN_MASK] + en3] + TL[SB[(in1 >> SIN_LBITS) & SIN_MASK] + en1] +
                        TL[SB[(in2 >> SIN_LBITS) & SIN_MASK] + en2]) >> OUT_SHIFT
            elif algo == 6:
                in1 += o1
                outd = (TL[SB[(in3 >> SIN_LBITS) & SIN_MASK] + en3] + TL[SB[(in1 >> SIN_LBITS) & SIN_MASK] + en1] +
                        TL[SB[(in2 >> SIN_LBITS) & SIN_MASK] + en2]) >> OUT_SHIFT
            else:
                outd = (TL[SB[(in3 >> SIN_LBITS) & SIN_MASK] + en3] + TL[SB[(in1 >> SIN_LBITS) & SIN_MASK] + en1] +
                        TL[SB[(in2 >> SIN_LBITS) & SIN_MASK] + en2] + o1) >> OUT_SHIFT
            if stats:
                self.do_stats(algo, outd)
            if algo >= 4:
                # DO_LIMIT
                if outd > LIMIT_CH_OUT:
                    outd = LIMIT_CH_OUT
                elif outd < -LIMIT_CH_OUT:
                    outd = -LIMIT_CH_OUT
            if buf is not None:
                buf[0][i] += outd if left else 0
                buf[1][i] += outd if right else 0
        S0_OUT[0], S0_OUT[1] = o0, o1
        ch.OUTd = outd

    # ------------------------------------------------------------------
    # Fast path. With the flat sine table (normal use), an operator outputs
    # TL_TAB[env] unless its phase index is exactly 0 or 2048, where it outputs 0.
    # Only the last sample of each update is used (OUTd), so we advance the
    # phase and envelope counters in bulk and only step sample by sample from
    # the first point where the feedback operator's phase could hit a zero.

    def _env_series(self, sl, n):
        """Ecnt before each sample's update, advancing the slot through any events."""
        res = np.empty(n, dtype=np.int64)
        i = 0
        while i < n:
            inc = sl.Einc
            gap = sl.Ecmp - (sl.Ecnt + inc)
            if gap > 0 and inc <= 0:
                # never reaches the compare point
                res[i:] = sl.Ecnt + inc * np.arange(n - i, dtype=np.int64)
                sl.Ecnt += inc * (n - i)
                break
            gap = sl.Ecmp - sl.Ecnt
            k = 1 if gap <= inc else (gap + inc - 1) // inc
            m = min(k, n - i)
            res[i:i + m] = sl.Ecnt + inc * np.arange(m, dtype=np.int64)
            if k <= n - i:
                sl.Ecnt += k * inc
                self.env_next(sl)
                i += k
            else:
                sl.Ecnt += m * inc
                break
        return res

    def _phase_series(self, sl, n, lfo_freq_arr, FMS):
        """Fcnt before each sample's update (as int64, unwrapped), and updates the slot."""
        if lfo_freq_arr is None:
            incs = np.full(n, sl.Finc, dtype=np.int64)
        else:
            freq_LFO = (FMS * lfo_freq_arr) >> (LFO_HBITS - 1)
            prod = sl.Finc * freq_LFO
            prod = ((prod + 0x80000000) & 0xFFFFFFFF) - 0x80000000     # int32 multiply
            incs = np.where(freq_LFO != 0, sl.Finc + (prod >> LFO_FMS_LBITS), sl.Finc)
        cs = np.cumsum(incs)
        series = sl.Fcnt + np.concatenate(([0], cs[:-1]))
        sl.Fcnt = i32(sl.Fcnt + int(cs[-1]))
        return series

    def _en_series(self, sl, ecnt, lfo_env_arr):
        en = self.ENV_np[ecnt >> ENV_LBITS] + sl.TLL
        if sl.SEG & 4:
            if lfo_env_arr is None:
                en = np.where(en > ENV_MASK, 0, en ^ ENV_MASK)
            else:
                en = np.where(en > ENV_MASK, 0, (en ^ ENV_MASK) + (lfo_env_arr >> sl.AMS))
        elif lfo_env_arr is not None:
            en = en + (lfo_env_arr >> sl.AMS)
        return en

    def update_chan_fast(self, ch, length, lfo_env, lfo_freq):
        algo = ch.ALGO
        SL = ch.SLOT
        a, b, c, d = SL[S0], SL[S1], SL[S2], SL[S3]
        E = ENV_END
        if algo <= 3:
            if d.Ecnt == E:
                ch.OUTd = 0
                return
        elif algo == 4:
            if b.Ecnt == E and d.Ecnt == E:
                ch.OUTd = 0
                return
        elif algo <= 6:
            if b.Ecnt == E and c.Ecnt == E and d.Ecnt == E:
                ch.OUTd = 0
                return
        elif a.Ecnt == E and b.Ecnt == E and c.Ecnt == E and d.Ecnt == E:
            ch.OUTd = 0
            return

        n = length
        slots = (a, b, c, d)
        # envelopes (evaluated before each sample's update, as GET_CURRENT_ENV is)
        ecnts = [self._env_series(sl, n) for sl in slots]
        ens = [self._en_series(sl, e, lfo_env) for sl, e in zip(slots, ecnts)]
        phases = [self._phase_series(sl, n, lfo_freq, ch.FMS) for sl in slots]

        TL = self.TL_np
        FB = ch.FB
        en0 = ens[0]
        f0 = phases[0]
        # candidate feedback outputs assuming no zero hits
        cand = TL[en0]
        prev0 = np.empty(n, dtype=np.int64)     # o0 entering sample i
        prev1 = np.empty(n, dtype=np.int64)     # o1 entering sample i
        prev0[0] = ch.S0_OUT[0]
        prev1[0] = ch.S0_OUT[1]
        if n > 1:
            prev0[1:] = cand[:-1]
            prev1[1] = ch.S0_OUT[0]
            if n > 2:
                prev1[2:] = cand[:-2]
        in0 = f0 + ((prev0 + prev1) >> FB)
        idx = (in0 >> SIN_LBITS) & SIN_MASK
        hits = np.nonzero((idx == 0) | (idx == SIN_LENGHT // 2))[0]
        o = cand
        if len(hits):
            # step exactly from the first hit
            o = cand.copy()
            first = int(hits[0])
            SB = self.SIN_BASE
            TLl = self.TL_TAB
            o0 = int(prev0[first])
            o1 = int(prev1[first])
            for i in range(first, n):
                v = int(f0[i]) + ((o0 + o1) >> FB)
                o1 = o0
                o0 = TLl[SB[(v >> SIN_LBITS) & SIN_MASK] + int(en0[i])]
                o[i] = o0
        last = n - 1
        o0 = int(o[last])
        o1 = int(o[last - 1]) if n > 1 else ch.S0_OUT[0]
        ch.S0_OUT[0], ch.S0_OUT[1] = o0, o1
        # the algorithm on the last sample
        SB = self.SIN_BASE
        T = self.TL_TAB
        in1, in2, in3 = int(phases[1][last]), int(phases[2][last]), int(phases[3][last])
        en1, en2, en3 = int(ens[1][last]), int(ens[2][last]), int(ens[3][last])

        def op(v, e):
            return T[SB[(v >> SIN_LBITS) & SIN_MASK] + e]
        if algo == 0:
            in1 += o1
            in2 += op(in1, en1)
            in3 += op(in2, en2)
            outd = op(in3, en3) >> OUT_SHIFT
        elif algo == 1:
            in2 += o1 + op(in1, en1)
            in3 += op(in2, en2)
            outd = op(in3, en3) >> OUT_SHIFT
        elif algo == 2:
            in2 += op(in1, en1)
            in3 += o1 + op(in2, en2)
            outd = op(in3, en3) >> OUT_SHIFT
        elif algo == 3:
            in1 += o1
            in3 += op(in1, en1) + op(in2, en2)
            outd = op(in3, en3) >> OUT_SHIFT
        elif algo == 4:
            in1 += o1
            in3 += op(in2, en2)
            outd = (op(in3, en3) + op(in1, en1)) >> OUT_SHIFT
        elif algo == 5:
            in1 += o1
            in2 += o1
            in3 += o1
            outd = (op(in3, en3) + op(in1, en1) + op(in2, en2)) >> OUT_SHIFT
        elif algo == 6:
            in1 += o1
            outd = (op(in3, en3) + op(in1, en1) + op(in2, en2)) >> OUT_SHIFT
        else:
            outd = (op(in3, en3) + op(in1, en1) + op(in2, en2) + o1) >> OUT_SHIFT
        if algo >= 4:
            if outd > LIMIT_CH_OUT:
                outd = LIMIT_CH_OUT
            elif outd < -LIMIT_CH_OUT:
                outd = -LIMIT_CH_OUT
        ch.OUTd = outd

    def update(self, length, buf=None):
        """YM2612_Update - run every channel for 'length' samples"""
        C = self.CHANNEL
        for n in (0, 1, 3, 4, 5):
            if C[n].SLOT[0].Finc == -1:
                self.calc_finc_ch(C[n])
        c2 = C[2]
        if c2.SLOT[0].Finc == -1:
            if self.Mode & 0x40:
                F = self.FINC_TAB
                self.calc_finc_sl(c2.SLOT[S0], F[c2.FNUM[2]] >> (7 - c2.FOCT[2]), c2.KC[2])
                self.calc_finc_sl(c2.SLOT[S1], F[c2.FNUM[3]] >> (7 - c2.FOCT[3]), c2.KC[3])
                self.calc_finc_sl(c2.SLOT[S2], F[c2.FNUM[1]] >> (7 - c2.FOCT[1]), c2.KC[1])
                self.calc_finc_sl(c2.SLOT[S3], F[c2.FNUM[0]] >> (7 - c2.FOCT[0]), c2.KC[0])
            else:
                self.calc_finc_ch(c2)
        lfo_env = lfo_freq = None
        if self.LFOinc:
            lfo_env = [0] * length
            lfo_freq = [0] * length
            for i in range(length):
                self.LFOcnt = (self.LFOcnt + self.LFOinc) & 0xFFFFFFFF
                j = (self.LFOcnt >> LFO_LBITS) & LFO_MASK
                lfo_env[i] = self.LFO_ENV_TAB[j]
                lfo_freq[i] = self.LFO_FREQ_TAB[j]
        fast = np is not None and buf is None and not self.debug and not self.debug2
        if fast:
            if not hasattr(self, 'TL_np'):
                self.TL_np = np.array(self.TL_TAB, dtype=np.int64)
                self.ENV_np = np.array(self.ENV_TAB, dtype=np.int64)
            le = np.array(lfo_env, dtype=np.int64) if lfo_env is not None else None
            lf = np.array(lfo_freq, dtype=np.int64) if lfo_freq is not None else None
        for n in range(6):
            if n == 5 and self.DAC:
                C[5].OUTd = 0       # no FM output
            elif fast:
                self.update_chan_fast(C[n], length, le, lf)
            else:
                self.update_chan(C[n], length, lfo_env, lfo_freq, buf)

    # Tursi's adds
    def dacActive(self):
        return 1 if self.DAC else 0

    def getFrequency(self, ch):
        return self.CHANNEL[ch].FNUM[0] << self.CHANNEL[ch].FOCT[0]
