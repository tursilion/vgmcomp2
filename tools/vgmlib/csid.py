"""
cSID by Hermit (Mihaly Horvath), (Year 2016..2017) http://hermit.sidrip.com
(based on jsSID but totally reworked in C to be cycle-based & oversampled)
License: WTF - Do what the fuck you want with this code, but please mention
Hermit as its original author.

Reworked by Tursi as part of the VGMComp2 toolset for PSG conversion, where
we are less interested in the SID output waveform than in the general
characteristics (pitch and volume). Ported to Python for the VGMComp2 tools.

For speed, the SID chips are stepped exactly while the 6502 player routine
is running, and while the CPU is idle (most of each frame) the envelope
generators, phase accumulators and noise registers are advanced in bulk with
the same results. The full waveform and filter output (only needed for the
debug WAV dump) is generated sample by sample when 'fullaudio' is set.
"""

import math

from .cfmt import out

C64_PAL_CPUCLK = 985248
SID_CHANNEL_AMOUNT = 3
MAX_DATA_LEN = 65536
PAL_FRAMERATE = 49.4    # important to match, otherwise some ADSR-sensitive tunes suffer.
DEFAULT_SAMPLERATE = 44100

GATE_BITMASK = 0x01
SYNC_BITMASK = 0x02
RING_BITMASK = 0x04
TEST_BITMASK = 0x08
TRI_BITMASK = 0x10
SAW_BITMASK = 0x20
PULSE_BITMASK = 0x40
NOISE_BITMASK = 0x80
HOLDZERO_BITMASK = 0x10
DECAYSUSTAIN_BITMASK = 0x40
ATTACK_BITMASK = 0x80
LOWPASS_BITMASK = 0x10
BANDPASS_BITMASK = 0x20
HIGHPASS_BITMASK = 0x40
OFF3_BITMASK = 0x80

FILTSW = [1, 2, 4, 1, 2, 4, 1, 2, 4]
ADSRperiods = [9, 32, 63, 95, 149, 220, 267, 313, 392, 977, 1954, 3126, 3907, 11720, 19532, 31251]
ADSR_exptable = ([1] + [30] * 6 + [16] * 8 + [8] * 12 + [4] * 28 + [2] * 39 + [1] * 162)
assert len(ADSR_exptable) == 256

flagsw = [0x01, 0x21, 0x04, 0x24, 0x00, 0x40, 0x08, 0x28]
branchflag = [0x80, 0x40, 0x01, 0x02]


def cdiv(a, b):
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def createCombinedWF(bitmul, bitstrength, treshold):
    wf = [0] * 4096
    for i in range(4096):
        v = 0.0
        for j in range(12):
            bitlevel = 0.0
            for k in range(12):
                bitlevel += (bitmul / math.pow(bitstrength, abs(k - j))) * (((i >> k) & 1) - 0.5)
            v += math.pow(2, j) if bitlevel >= treshold else 0
        wf[i] = int(v) * 12     # (accumulated in an unsigned int)
    return wf


class CSID:
    def __init__(self, verbose=False, fullaudio=False):
        self.verbose = verbose
        self.fullaudio = fullaudio
        self.nobulk = bool(__import__("os").environ.get("CSID_NOBULK"))
        self.ADSRstate = [0] * 9
        self.expcnt = [0] * 9
        self.envcnt = [0] * 9
        self.ratecnt = [0] * 9
        self.prevwfout = [0] * 9
        self.phaseaccu = [0] * 9
        self.prevaccu = [0] * 9
        self.noise_LFSR = [0] * 9
        self.sourceMSBrise = [0] * 3
        self.sourceMSB = [0] * 3
        self.prevlowpass = [0] * 3
        self.prevbandpass = [0] * 3
        self.filterctrl_prescaler = [0] * 3
        self.cutoff = [0] * 3
        self.resonance = [0] * 3
        self.wfout = 0
        self.clock_ratio = 22
        self.SIDamount = 1
        self.SID_model = [8580, 8580, 8580]
        self.requested_SID_model = -1
        self.OUTPUT_SCALEDOWN = SID_CHANNEL_AMOUNT * 16 + 26
        self.memory = bytearray(MAX_DATA_LEN + 0x200)
        self.timermode = [0] * 0x20
        self.subtune = 0
        self.SID_address = [0xD400, 0, 0]
        self.samplerate = DEFAULT_SAMPLERATE
        self.framecnt = 0
        self.frame_sampleperiod = int(DEFAULT_SAMPLERATE / PAL_FRAMERATE)
        # CPU
        self.PC = 0
        self.pPC = 0
        self.addr = 0
        self.storadd = 0
        self.A = 0
        self.T = 0
        self.SP = 0xFF
        self.X = 0
        self.Y = 0
        self.IR = 0
        self.ST = 0
        self.cycles = 0
        self.finished = 0
        self.dynCIA = 0
        self.initaddr = 0
        self.playaddr = 0
        self.playaddf = 0
        self.sampleratio = 22
        self.TriSaw_8580 = self.PulseSaw_8580 = self.PulseTriSaw_8580 = None

    def getFreq(self):
        return C64_PAL_CPUCLK

    # ------------------------------------------------------------------
    def load(self, fn, st):
        """mainSID - load and initialize the SID file. Returns 0 on success."""
        self.subtune = st - 1
        if self.subtune < 0 or self.subtune > 63:
            self.subtune = 0
        try:
            with open(fn, 'rb') as fp:
                data = fp.read(MAX_DATA_LEN - 1)
        except OSError:
            out("File not found.\n")
            return 1
        datalen = len(data)
        # the C read loop also stored the EOF marker (0xFF) after the data
        filedata = bytearray(data) + b'\xff' + bytes(MAX_DATA_LEN + 0x100 - datalen)
        verbose = self.verbose
        if verbose:
            out("\n%d bytes read (%s subtune %d)" % (datalen, fn, self.subtune + 1))
        offs = filedata[7]
        if filedata[8] + filedata[9]:
            loadaddr = filedata[8] * 256 + filedata[9]
        else:
            loadaddr = filedata[offs] + filedata[offs + 1] * 256
        if verbose:
            out("\nOffset: $%4.4X, Loadaddress: $%4.4X \nTimermodes:" % (offs, loadaddr))
        for i in range(32):
            self.timermode[31 - i] = 1 if filedata[0x12 + (i >> 3)] & (1 << (7 - i % 8)) else 0
            if verbose:
                out(" %1d" % self.timermode[31 - i])
        mem = self.memory
        for i in range(len(mem)):
            mem[i] = 0
        for i in range(offs + 2, datalen):
            if loadaddr + i - (offs + 2) < MAX_DATA_LEN:
                mem[loadaddr + i - (offs + 2)] = filedata[i]

        def cstr(start):
            b = bytes(filedata[start:start + 32])
            return b.split(b'\0')[0].decode('latin-1')
        if verbose:
            out("\nTitle: %s\n" % cstr(0x16))
            out("Author: %s\n" % cstr(0x36))
            out("Info: %s\n" % cstr(0x56))
        if filedata[0xA] + filedata[0xB]:
            self.initaddr = filedata[0xA] * 256 + filedata[0xB]
        else:
            self.initaddr = loadaddr
        self.playaddr = self.playaddf = filedata[0xC] * 256 + filedata[0xD]
        if verbose:
            out("\nInit:$%4.4X,Play:$%4.4X, " % (self.initaddr, self.playaddr))
        subtune_amount = filedata[0xF]
        preferred = [8580, 8580, 8580]
        preferred[0] = 8580 if (filedata[0x77] & 0x30) >= 0x20 else 6581
        if verbose:
            out("Subtunes:%d , preferred SID-model:%d" % (subtune_amount, preferred[0]))
        preferred[1] = 8580 if (filedata[0x77] & 0xC0) >= 0x80 else 6581
        preferred[2] = 8580 if (filedata[0x76] & 3) >= 3 else 6581
        f7a, f7b = filedata[0x7A], filedata[0x7B]
        self.SID_address[1] = 0xD000 + f7a * 16 if f7a >= 0x42 and (f7a < 0x80 or f7a >= 0xE0) else 0
        self.SID_address[2] = 0xD000 + f7b * 16 if f7b >= 0x42 and (f7b < 0x80 or f7b >= 0xE0) else 0
        self.SIDamount = 1 + (self.SID_address[1] > 0) + (self.SID_address[2] > 0)
        if self.SIDamount >= 2 and verbose:
            out("(SID1), %d(SID2:%4.4X)" % (preferred[1], self.SID_address[1]))
        if self.SIDamount == 3 and verbose:
            out(", %d(SID3:%4.4X)" % (preferred[2], self.SID_address[2]))
        if verbose:
            out("\n")
        # sample specific stuff, we use only for timing
        self.samplerate = DEFAULT_SAMPLERATE
        self.sampleratio = int(round(C64_PAL_CPUCLK // self.samplerate))
        for i in range(self.SIDamount):
            if self.requested_SID_model in (8580, 6581):
                self.SID_model[i] = self.requested_SID_model
            else:
                self.SID_model[i] = preferred[i]
        if self.SIDamount == 2:
            self.OUTPUT_SCALEDOWN = int(self.OUTPUT_SCALEDOWN / 0.6)
        elif self.SIDamount >= 3:
            self.OUTPUT_SCALEDOWN = int(self.OUTPUT_SCALEDOWN / 0.4)
        self.cSID_init(self.samplerate)
        self.init(self.subtune)
        return 0

    def init(self, subt):
        mem = self.memory
        self.subtune = subt
        self.initCPU(self.initaddr)
        self.initSID()
        self.A = self.subtune
        mem[1] = 0x37
        mem[0xDC05] = 0
        for _ in range(100001):
            if self.CPU():
                break
        if self.timermode[self.subtune] or mem[0xDC05]:
            # CIA timing
            if not mem[0xDC05]:
                mem[0xDC04] = 0x24
                mem[0xDC05] = 0x40      # C64 startup-default
            self.frame_sampleperiod = (mem[0xDC04] + mem[0xDC05] * 256) // self.clock_ratio
        else:
            self.frame_sampleperiod = int(self.samplerate / PAL_FRAMERATE)     # Vsync timing
        if self.verbose:
            out("Frame-sampleperiod: %d samples  (%.2fX speed)\n" %
                (self.frame_sampleperiod, (self.samplerate / PAL_FRAMERATE) / self.frame_sampleperiod))
        if self.playaddf == 0:
            if (mem[1] & 3) < 2:
                self.playaddr = mem[0xFFFE] + mem[0xFFFF] * 256
            else:
                self.playaddr = mem[0x314] + mem[0x315] * 256
            if self.verbose:
                out("IRQ-playaddress:%4.4X\n" % self.playaddr)
        else:
            self.playaddr = self.playaddf
            if self.playaddr >= 0xE000 and mem[1] == 0x37:
                mem[1] = 0x35       # player under KERNAL (Crystal Kingdom Dizzy)
        self.initCPU(self.playaddr)
        self.framecnt = 1
        self.finished = 0

    def cSID_init(self, samplerate):
        self.clock_ratio = int(round(C64_PAL_CPUCLK // samplerate))
        self.cutoff_ratio_8580 = -2 * 3.14 * (12500.0 / 2048) / C64_PAL_CPUCLK
        self.cutoff_ratio_6581 = -2 * 3.14 * (20000.0 / 2048) / C64_PAL_CPUCLK
        self.cutoff_bias_6581 = 1 - math.exp(-2 * 3.14 * 220 / C64_PAL_CPUCLK)
        self.TriSaw_8580 = createCombinedWF(0.8, 2.4, 0.64)
        self.PulseSaw_8580 = createCombinedWF(1.4, 1.9, 0.68)
        self.PulseTriSaw_8580 = createCombinedWF(0.8, 2.5, 0.64)
        for i in range(9):
            self.ADSRstate[i] = HOLDZERO_BITMASK
            self.envcnt[i] = 0
            self.ratecnt[i] = 0
            self.phaseaccu[i] = 0
            self.prevaccu[i] = 0
            self.expcnt[i] = 0
            self.noise_LFSR[i] = 0x7FFFF8
            self.prevwfout[i] = 0
        for i in range(3):
            self.sourceMSBrise[i] = 0
            self.sourceMSB[i] = 0
            self.prevlowpass[i] = 0
            self.prevbandpass[i] = 0
        self.initSID()

    def initSID(self):
        mem = self.memory
        for i in range(0xD400, 0xD800):
            mem[i] = 0
        for i in range(0xDE00, 0xE000):
            mem[i] = 0
        for i in range(9):
            self.ADSRstate[i] = HOLDZERO_BITMASK
            self.ratecnt[i] = self.envcnt[i] = self.expcnt[i] = 0

    # ------------------------------------------------------------------
    # CPU emulation (impressively tight in the original ;)

    def initCPU(self, mempos):
        self.PC = mempos
        self.A = 0
        self.X = 0
        self.Y = 0
        self.ST = 0
        self.SP = 0xFF

    def CPU(self):
        """the CPU emulation for SID/PRG playback"""
        m = self.memory
        PC = self.PC
        A = self.A
        T = self.T
        X = self.X
        Y = self.Y
        SP = self.SP
        ST = self.ST
        addr = self.addr
        IR = m[PC & 0xFFFF]
        self.IR = IR
        cycles = 2
        storadd = 0
        ret = 0
        if IR & 1:
            # accu instructions and illegal opcodes
            am = IR & 0x1F
            if am in (1, 3):
                PC += 1
                addr = m[m[PC] + X] + m[m[PC] + X + 1] * 256
                cycles = 6
            elif am in (0x11, 0x13):
                PC += 1
                addr = m[m[PC]] + m[m[PC] + 1] * 256 + Y
                cycles = 6
            elif am in (0x19, 0x1B):
                PC += 1
                addr = m[PC] + m[PC + 1] * 256 + Y
                PC += 1
                cycles = 5
            elif am == 0x1D:
                PC += 1
                addr = m[PC] + m[PC + 1] * 256 + X
                PC += 1
                cycles = 5
            elif am in (0xD, 0xF):
                PC += 1
                addr = m[PC] + m[PC + 1] * 256
                PC += 1
                cycles = 4
            elif am == 0x15:
                PC += 1
                addr = m[PC] + X
                cycles = 4
            elif am in (5, 7):
                PC += 1
                addr = m[PC]
                cycles = 3
            elif am == 0x17:
                PC += 1
                addr = m[PC] + (X if (IR & 0xC0) != 0x80 else Y)
                cycles = 4
            elif am == 0x1F:
                PC += 1
                addr = m[PC] + m[PC + 1] * 256 + (X if (IR & 0xC0) != 0x80 else Y)
                PC += 1
                cycles = 5
            elif am in (9, 0xB):
                PC += 1
                addr = PC
                cycles = 2
            addr &= 0xFFFF
            op = IR & 0xE0
            if op == 0x60:
                if am != 0xB:
                    if (IR & 3) == 3:
                        # RRA (ROR+ADC)
                        T = (m[addr] >> 1) + (ST & 1) * 128
                        ST &= 124
                        ST |= T & 1
                        m[addr] = T & 0xFF
                        cycles += 2
                    # ADC
                    T = A
                    A += m[addr] + (ST & 1)
                    ST &= 60
                    ST |= (A & 128) | (1 if A > 255 else 0)
                    A &= 0xFF
                    ST |= (0 if A else 1) << 1 | ((0 if (T ^ m[addr]) & 0x80 else 1) & ((T ^ A) & 0x80)) >> 1
                else:
                    # ARR (AND+ROR, bit0 not going to C, but C and bit7 get exchanged.)
                    A &= m[addr]
                    T += m[addr] + (ST & 1)
                    T = ((T + 0x8000) & 0xFFFF) - 0x8000
                    ST &= 60
                    ST |= (1 if T > 255 else 0) | ((0 if (A ^ m[addr]) & 0x80 else 1) & ((T ^ A) & 0x80)) >> 1
                    T = A
                    A = (A >> 1) + (ST & 1) * 128
                    ST |= (A & 128) | (1 if T > 127 else 0)
                    ST |= (0 if A else 1) << 1
            elif op == 0xE0:
                # SBC / ISC(ISB)=INC+SBC
                if (IR & 3) == 3 and am != 0xB:
                    m[addr] = (m[addr] + 1) & 0xFF
                    cycles += 2
                T = A
                A -= m[addr] + (0 if ST & 1 else 1)
                ST &= 60
                ST |= (A & 128) | (1 if A >= 0 else 0)
                A &= 0xFF
                ST |= (0 if A else 1) << 1 | (((T ^ m[addr]) & 0x80) & ((T ^ A) & 0x80)) >> 1
            elif op == 0xC0:
                if am != 0xB:
                    # CMP / DCP(DEC+CMP)
                    if (IR & 3) == 3:
                        m[addr] = (m[addr] - 1) & 0xFF
                        cycles += 2
                    T = A - m[addr]
                else:
                    # SBX(AXS)
                    T = (A & X) - m[addr]
                    X = T & 0xFF
                ST &= 124
                ST |= (0 if T & 0xFF else 1) << 1 | (T & 128) | (1 if T >= 0 else 0)
            elif op == 0x00:
                if am != 0xB:
                    # ORA / SLO(ASO)=ASL+ORA
                    if (IR & 3) == 3:
                        ST &= 124
                        ST |= 1 if m[addr] > 127 else 0
                        m[addr] = (m[addr] << 1) & 0xFF
                        cycles += 2
                    A |= m[addr]
                    ST &= 125
                    ST |= (0 if A else 1) << 1 | (A & 128)
                else:
                    # ANC (AND+Carry=bit7)
                    A &= m[addr]
                    ST &= 124
                    ST |= (0 if A else 1) << 1 | (A & 128) | (1 if A > 127 else 0)
            elif op == 0x20:
                if am != 0xB:
                    # AND / RLA (ROL+AND)
                    if (IR & 3) == 3:
                        T = (m[addr] << 1) + (ST & 1)
                        ST &= 124
                        ST |= 1 if T > 255 else 0
                        T &= 0xFF
                        m[addr] = T
                        cycles += 2
                    A &= m[addr]
                    ST &= 125
                    ST |= (0 if A else 1) << 1 | (A & 128)
                else:
                    A &= m[addr]
                    ST &= 124
                    ST |= (0 if A else 1) << 1 | (A & 128) | (1 if A > 127 else 0)
            elif op == 0x40:
                if am != 0xB:
                    # EOR / SRE(LSE)=LSR+EOR
                    if (IR & 3) == 3:
                        ST &= 124
                        ST |= m[addr] & 1
                        m[addr] >>= 1
                        cycles += 2
                    A ^= m[addr]
                    ST &= 125
                    ST |= (0 if A else 1) << 1 | (A & 128)
                else:
                    # ALR(ASR)=(AND+LSR)
                    A &= m[addr]
                    ST &= 124
                    ST |= A & 1
                    A >>= 1
                    A &= 0xFF
                    ST |= (A & 128) | ((0 if A else 1) << 1)
            elif op == 0xA0:
                if am != 0x1B:
                    # LDA / LAX
                    A = m[addr]
                    if (IR & 3) == 3:
                        X = A
                else:
                    # LAS (LAR)
                    A = X = SP = m[addr] & SP
                ST &= 125
                ST |= ((0 if A else 1) << 1) | (A & 128)
            elif op == 0x80:
                if am == 0xB:
                    # XAA (TXA+AND), highly unstable on real 6502!
                    A = X & m[addr]
                    ST &= 125
                    ST |= (A & 128) | ((0 if A else 1) << 1)
                elif am == 0x1B:
                    # TAS(SHS) (SP=A&X, mem=S&H}
                    SP = A & X
                    m[addr] = (SP & ((addr >> 8) + 1)) & 0xFF
                else:
                    # STA / SAX
                    m[addr] = A & (X if (IR & 3) == 3 else 0xFF)
                    storadd = addr
        elif IR & 2:
            # 2:illegal/LDX, 6:A/X/INC/DEC, A:Accu-shift/reg.transfer/NOP, E:shift/X/INC/DEC
            am = IR & 0x1F
            if am == 0x1E:
                PC += 1
                addr = m[PC] + m[PC + 1] * 256 + (X if (IR & 0xC0) != 0x80 else Y)
                PC += 1
                cycles = 5
            elif am == 0xE:
                PC += 1
                addr = m[PC] + m[PC + 1] * 256
                PC += 1
                cycles = 4
            elif am == 0x16:
                PC += 1
                addr = m[PC] + (X if (IR & 0xC0) != 0x80 else Y)
                cycles = 4
            elif am == 6:
                PC += 1
                addr = m[PC]
                cycles = 3
            elif am == 2:
                PC += 1
                addr = PC
                cycles = 2
            addr &= 0xFFFF
            op = IR & 0xE0
            if op in (0x00, 0x20):
                if op == 0x00:
                    ST &= 0xFE
                if (IR & 0xF) == 0xA:
                    # ASL/ROL (Accu)
                    A = (A << 1) + (ST & 1)
                    ST &= 124
                    ST |= (A & 128) | (1 if A > 255 else 0)
                    A &= 0xFF
                    ST |= (0 if A else 1) << 1
                else:
                    T = (m[addr] << 1) + (ST & 1)
                    ST &= 124
                    ST |= (T & 128) | (1 if T > 255 else 0)
                    T &= 0xFF
                    ST |= (0 if T else 1) << 1
                    m[addr] = T
                    cycles += 2
            elif op in (0x40, 0x60):
                if op == 0x40:
                    ST &= 0xFE
                if (IR & 0xF) == 0xA:
                    # LSR/ROR (Accu)
                    T = A
                    A = (A >> 1) + (ST & 1) * 128
                    ST &= 124
                    ST |= (A & 128) | (T & 1)
                    A &= 0xFF
                    ST |= (0 if A else 1) << 1
                else:
                    T = (m[addr] >> 1) + (ST & 1) * 128
                    ST &= 124
                    ST |= (T & 128) | (m[addr] & 1)
                    T &= 0xFF
                    ST |= (0 if T else 1) << 1
                    m[addr] = T
                    cycles += 2
            elif op == 0xC0:
                if IR & 4:
                    # DEC
                    m[addr] = (m[addr] - 1) & 0xFF
                    ST &= 125
                    ST |= (0 if m[addr] else 1) << 1 | (m[addr] & 128)
                    cycles += 2
                else:
                    # DEX
                    X = (X - 1) & 0xFF
                    ST &= 125
                    ST |= (0 if X else 1) << 1 | (X & 128)
            elif op == 0xA0:
                # LDX/TSX/TAX
                if (IR & 0xF) != 0xA:
                    X = m[addr]
                    ST &= 125
                    ST |= (0 if X else 1) << 1 | (X & 128)
                elif IR & 0x10:
                    X = SP & 0xFF
                else:
                    X = A & 0xFF
                    ST &= 125
                    ST |= (0 if X else 1) << 1 | (X & 128)
            elif op == 0x80:
                # STX/TXS/TXA
                if IR & 4:
                    m[addr] = X
                    storadd = addr
                elif IR & 0x10:
                    SP = X
                else:
                    A = X
                    ST &= 125
                    ST |= (0 if A else 1) << 1 | (A & 128)
            elif op == 0xE0:
                # INC/NOP
                if IR & 4:
                    m[addr] = (m[addr] + 1) & 0xFF
                    ST &= 125
                    ST |= (0 if m[addr] else 1) << 1 | (m[addr] & 128)
                    cycles += 2
        elif (IR & 0xC) == 8:
            # register/status
            op = IR & 0xF0
            if op == 0x60:
                SP = (SP + 1) & 0xFF
                A = m[0x100 + SP]
                ST &= 125
                ST |= (0 if A else 1) << 1 | (A & 128)
                cycles = 4
            elif op == 0xC0:
                Y = (Y + 1) & 0xFF
                ST &= 125
                ST |= (0 if Y else 1) << 1 | (Y & 128)
            elif op == 0xE0:
                X = (X + 1) & 0xFF
                ST &= 125
                ST |= (0 if X else 1) << 1 | (X & 128)
            elif op == 0x80:
                Y = (Y - 1) & 0xFF
                ST &= 125
                ST |= (0 if Y else 1) << 1 | (Y & 128)
            elif op == 0x00:
                m[0x100 + SP] = ST
                SP = (SP - 1) & 0xFF
                cycles = 3
            elif op == 0x20:
                SP = (SP + 1) & 0xFF
                ST = m[0x100 + SP]
                cycles = 4
            elif op == 0x40:
                m[0x100 + SP] = A & 0xFF
                SP = (SP - 1) & 0xFF
                cycles = 3
            elif op == 0x90:
                A = Y
                ST &= 125
                ST |= (0 if A else 1) << 1 | (A & 128)
            elif op == 0xA0:
                Y = A & 0xFF
                ST &= 125
                ST |= (0 if Y else 1) << 1 | (Y & 128)
            else:
                # CLC/SEC/CLI/SEI/CLV/CLD/SED
                f = flagsw[IR >> 5]
                if f & 0x20:
                    ST |= f & 0xDF
                else:
                    ST &= 255 - (f & 0xDF)
        else:
            # 0: control/branch/Y/compare  4: Y/compare  C:Y/compare/JMP
            if (IR & 0x1F) == 0x10:
                # BPL/BMI/BVC/BVS/BCC/BCS/BNE/BEQ  relative branch
                PC += 1
                T = m[PC & 0xFFFF]
                if T & 0x80:
                    T -= 0x100
                if IR & 0x20:
                    if ST & branchflag[IR >> 6]:
                        PC += T
                        cycles = 3
                else:
                    if not (ST & branchflag[IR >> 6]):
                        PC += T
                        cycles = 3
            else:
                am = IR & 0x1F
                if am == 0:
                    PC += 1
                    addr = PC
                    cycles = 2
                elif am == 0x1C:
                    PC += 1
                    addr = m[PC] + m[PC + 1] * 256 + X
                    PC += 1
                    cycles = 5
                elif am == 0xC:
                    PC += 1
                    addr = m[PC] + m[PC + 1] * 256
                    PC += 1
                    cycles = 4
                elif am == 0x14:
                    PC += 1
                    addr = m[PC] + X
                    cycles = 4
                elif am == 4:
                    PC += 1
                    addr = m[PC]
                    cycles = 3
                addr &= 0xFFFF
                op = IR & 0xE0
                if op == 0x00:
                    # BRK
                    m[0x100 + SP] = PC % 256
                    SP = (SP - 1) & 0xFF
                    m[0x100 + SP] = (PC // 256) & 0xFF
                    SP = (SP - 1) & 0xFF
                    m[0x100 + SP] = ST
                    SP = (SP - 1) & 0xFF
                    PC = m[0xFFFE] + m[0xFFFF] * 256 - 1
                    cycles = 7
                elif op == 0x20:
                    if IR & 0xF:
                        # BIT
                        ST &= 0x3D
                        ST |= (m[addr] & 0xC0) | (0 if A & m[addr] else 1) << 1
                    else:
                        # JSR
                        m[0x100 + SP] = (PC + 2) % 256
                        SP = (SP - 1) & 0xFF
                        m[0x100 + SP] = ((PC + 2) // 256) & 0xFF
                        SP = (SP - 1) & 0xFF
                        PC = m[addr] + m[addr + 1] * 256 - 1
                        cycles = 6
                elif op == 0x40:
                    if IR & 0xF:
                        # JMP
                        PC = addr - 1
                        cycles = 3
                    else:
                        # RTI
                        if SP >= 0xFF:
                            ret = 0xFE
                        else:
                            SP = (SP + 1) & 0xFF
                            ST = m[0x100 + SP]
                            SP = (SP + 1) & 0xFF
                            T = m[0x100 + SP]
                            SP = (SP + 1) & 0xFF
                            PC = m[0x100 + SP] + T * 256 - 1
                            cycles = 6
                elif op == 0x60:
                    if IR & 0xF:
                        # JMP() (indirect)
                        PC = m[addr] + m[addr + 1] * 256 - 1
                        cycles = 5
                    else:
                        # RTS
                        if SP >= 0xFF:
                            ret = 0xFF
                        else:
                            SP = (SP + 1) & 0xFF
                            T = m[0x100 + SP]
                            SP = (SP + 1) & 0xFF
                            PC = m[0x100 + SP] + T * 256 - 1
                            cycles = 6
                elif op == 0xC0:
                    # CPY
                    T = Y - m[addr]
                    ST &= 124
                    ST |= (0 if T & 0xFF else 1) << 1 | (T & 128) | (1 if T >= 0 else 0)
                elif op == 0xE0:
                    # CPX
                    T = X - m[addr]
                    ST &= 124
                    ST |= (0 if T & 0xFF else 1) << 1 | (T & 128) | (1 if T >= 0 else 0)
                elif op == 0xA0:
                    # LDY
                    Y = m[addr]
                    ST &= 125
                    ST |= (0 if Y else 1) << 1 | (Y & 128)
                elif op == 0x80:
                    # STY
                    m[addr] = Y
                    storadd = addr
        if not ret:
            PC += 1
        self.PC = PC & 0xFFFFFFFF
        self.A = ((A + 0x8000) & 0xFFFF) - 0x8000     # A and T are 16-bit shorts in the original
        self.T = ((T + 0x8000) & 0xFFFF) - 0x8000
        self.X = X & 0xFF
        self.Y = Y & 0xFF
        self.SP = ((SP + 0x8000) & 0xFFFF) - 0x8000
        self.ST = ST & 0xFF
        self.addr = addr
        self.storadd = storadd
        self.cycles = cycles
        return ret

    # ------------------------------------------------------------------
    # SID emulation

    def adsr_step(self, ch, ctrl, AD, SR):
        st = self.ADSRstate[ch]
        prevgate = st & GATE_BITMASK
        if prevgate != (ctrl & GATE_BITMASK):
            if prevgate:
                st &= 0xFF - (GATE_BITMASK | ATTACK_BITMASK | DECAYSUSTAIN_BITMASK)   # falling edge
            else:
                st = GATE_BITMASK | ATTACK_BITMASK | DECAYSUSTAIN_BITMASK          # rising edge, also sets hold_zero_bit=0
        if st & ATTACK_BITMASK:
            period = ADSRperiods[AD >> 4]
        elif st & DECAYSUSTAIN_BITMASK:
            period = ADSRperiods[AD & 0xF]
        else:
            period = ADSRperiods[SR & 0xF]
        r = (self.ratecnt[ch] + 1) & 0x7FFF     # can wrap around (ADSR delay-bug: short 1st frame)
        if r == period:
            r = 0
            self.ADSRstate[ch] = st
            self.adsr_event(ch, SR)
            st = self.ADSRstate[ch]
        self.ratecnt[ch] = r
        self.ADSRstate[ch] = st

    def adsr_event(self, ch, SR):
        """the rate counter matched the period"""
        st = self.ADSRstate[ch]
        if st & ATTACK_BITMASK:
            hit = True
        else:
            self.expcnt[ch] = (self.expcnt[ch] + 1) & 0xFF
            hit = self.expcnt[ch] == ADSR_exptable[self.envcnt[ch]]
        if hit:
            self.expcnt[ch] = 0
            if not (st & HOLDZERO_BITMASK):
                if st & ATTACK_BITMASK:
                    self.envcnt[ch] = (self.envcnt[ch] + 1) & 0xFF
                    if self.envcnt[ch] == 0xFF:
                        st &= 0xFF - ATTACK_BITMASK
                elif not (st & DECAYSUSTAIN_BITMASK) or self.envcnt[ch] != (SR >> 4) + (SR & 0xF0):
                    self.envcnt[ch] = (self.envcnt[ch] - 1) & 0xFF
                    if self.envcnt[ch] == 0:
                        st |= HOLDZERO_BITMASK
        self.ADSRstate[ch] = st

    def adsr_bulk(self, ch, n, AD, SR):
        """Advance the envelope n steps with no gate change (the gate was
        already synced by an earlier exact step)."""
        while n > 0:
            st = self.ADSRstate[ch]
            if st & ATTACK_BITMASK:
                period = ADSRperiods[AD >> 4]
            elif st & DECAYSUSTAIN_BITMASK:
                period = ADSRperiods[AD & 0xF]
            else:
                period = ADSRperiods[SR & 0xF]
            r = self.ratecnt[ch]
            k = ((period - r - 1) & 0x7FFF) + 1     # steps until the counter matches
            if k > n:
                self.ratecnt[ch] = (r + n) & 0x7FFF
                return
            n -= k
            self.ratecnt[ch] = 0
            # stuck states only cycle expcnt - do the rest of the events at once
            stuck = not (st & ATTACK_BITMASK) and (
                (st & HOLDZERO_BITMASK) or
                ((st & DECAYSUSTAIN_BITMASK) and self.envcnt[ch] == (SR >> 4) + (SR & 0xF0)))
            if stuck:
                events = 1 + n // period
                self.ratecnt[ch] = n % period
                tbl = ADSR_exptable[self.envcnt[ch]]
                e = self.expcnt[ch]
                d = (tbl - e) & 0xFF
                if d == 0:
                    d = 256
                if events < d:
                    e = (e + events) & 0xFF
                else:
                    e = (events - d) % tbl
                self.expcnt[ch] = e
                return
            self.adsr_event(ch, SR)

    def wave(self, num, channel, ctrl, vReg):
        """the waveform output for one channel (uses the current state)"""
        wf = ctrl & 0xF0
        test = ctrl & TEST_BITMASK
        pa = self.phaseaccu[channel]
        if wf & NOISE_BITMASK:
            tmp = self.noise_LFSR[channel]
            if wf & 0x70:
                return 0
            return (((tmp & 0x100000) >> 5) + ((tmp & 0x40000) >> 4) + ((tmp & 0x4000) >> 1) + ((tmp & 0x800) << 1) +
                    ((tmp & 0x200) << 2) + ((tmp & 0x20) << 5) + ((tmp & 0x04) << 7) + ((tmp & 0x01) << 8))
        if wf & PULSE_BITMASK:
            pw = (vReg(2) + (vReg(3) & 0xF) * 256) * 16
            tmp = pa >> 8
            if wf == PULSE_BITMASK:
                return 0xFFFF if (test or tmp >= pw) else 0
            wfout = 0xFFFF if (tmp >= pw or test) else 0
            if wf & TRI_BITMASK:
                if wf & SAW_BITMASK:
                    # pulse+saw+triangle (waveform nearly identical to tri+saw)
                    return self.combinedWF(num, self.PulseTriSaw_8580, tmp >> 4, 1) if wfout else 0
                # pulse+triangle
                tmp = pa ^ (self.sourceMSB[num] if ctrl & RING_BITMASK else 0)
                return self.combinedWF(num, self.PulseSaw_8580, (tmp ^ (0xFFFFFF if tmp & 0x800000 else 0)) >> 11, 0) if wfout else 0
            if wf & SAW_BITMASK:
                # pulse+saw
                return self.combinedWF(num, self.PulseSaw_8580, tmp >> 4, 1) if wfout else 0
            return wfout
        if wf & SAW_BITMASK:
            wfout = pa >> 8     # saw
            if wf & TRI_BITMASK:
                wfout = self.combinedWF(num, self.TriSaw_8580, wfout >> 4, 1)  # saw+triangle
            return wfout
        if wf & TRI_BITMASK:
            tmp = pa ^ (self.sourceMSB[num] if ctrl & RING_BITMASK else 0)
            return (tmp ^ (0xFFFFFF if tmp & 0x800000 else 0)) >> 7
        return None

    def combinedWF(self, num, wfarray, index, differ6581):
        if differ6581 and self.SID_model[num] == 6581:
            index &= 0x7FF
        return wfarray[index]

    def sid_step(self, num, baseaddr, full):
        """One SID() call. Returns the audio output when full is set."""
        m = self.memory
        filtin = nonfilt = 0
        wfout = self.wfout
        for channel in range(num * 3, num * 3 + 3):
            vb = baseaddr + (channel - num * 3) * 7
            ctrl = m[vb + 4]
            self.adsr_step(channel, ctrl, m[vb + 5], m[vb + 6])
            # WAVE generation (phase accumulator and waveform-selector)
            test = ctrl & TEST_BITMASK
            wf = ctrl & 0xF0
            accuadd = m[vb] + m[vb + 1] * 256
            if test or ((ctrl & SYNC_BITMASK) and self.sourceMSBrise[num]):
                self.phaseaccu[channel] = 0
            else:
                self.phaseaccu[channel] = (self.phaseaccu[channel] + accuadd) & 0xFFFFFF
            pa = self.phaseaccu[channel]
            MSB = pa & 0x800000
            self.sourceMSBrise[num] = 1 if MSB > (self.prevaccu[channel] & 0x800000) else 0
            if wf & NOISE_BITMASK:
                if (pa & 0x100000) != (self.prevaccu[channel] & 0x100000):
                    tmp = self.noise_LFSR[channel]
                    step = (tmp & 0x400000) ^ ((tmp & 0x20000) << 5)
                    self.noise_LFSR[channel] = ((tmp << 1) + (1 if step else test)) & 0x7FFFFF
            if full or channel == num * 3 + 2:
                w = self.wave(num, channel, ctrl, lambda r, vb=vb: m[vb + r])
                if wf:
                    wfout = w
                    self.prevwfout[channel] = wfout
                else:
                    wfout = self.prevwfout[channel]     # emulate waveform 00 floating wave-DAC
            self.prevaccu[channel] = pa
            self.sourceMSB[num] = MSB
            if full:
                env = self.envcnt[channel]
                if m[baseaddr + 0x17] & FILTSW[channel]:
                    filtin += cdiv((wfout - 0x8000) * env, 256)
                elif FILTSW[channel] != 4 or not (m[baseaddr + 0x18] & OFF3_BITMASK):
                    nonfilt += cdiv((wfout - 0x8000) * env, 256)
        self.wfout = wfout
        # update readable SID1-registers (some SID tunes might use 3rd channel ENV3/OSC3 value as control)
        if m[1] & 3:
            m[baseaddr + 0x1B] = (wfout >> 8) & 0xFF
            m[baseaddr + 0x1C] = self.envcnt[3]
        if not full:
            return 0
        return self.filter(num, baseaddr, filtin, nonfilt)

    def filter(self, num, baseaddr, filtin, nonfilt):
        m = self.memory
        self.filterctrl_prescaler[num] = (self.filterctrl_prescaler[num] - 1) & 0xFF
        if self.filterctrl_prescaler[num] == 0:
            # calculate cutoff and resonance curves only at samplerate
            self.filterctrl_prescaler[num] = self.clock_ratio & 0xFF
            c = 2 + m[baseaddr + 0x16] * 8 + (m[baseaddr + 0x15] & 7)
            if self.SID_model[num] == 8580:
                self.cutoff[num] = int((1 - math.exp(c * self.cutoff_ratio_8580)) * 0x10000)
                self.resonance[num] = int(math.pow(2, ((4 - (m[baseaddr + 0x17] >> 4)) / 8.0)) * 0x100)
            else:
                self.cutoff[num] = int((self.cutoff_bias_6581 + (0 if c < 192 else 1 - math.exp((c - 192) * self.cutoff_ratio_6581))) * 0x10000)
                r17 = m[baseaddr + 0x17]
                self.resonance[num] = int((8.0 / (r17 >> 4) if r17 > 0x5F else 1.41) * 0x100)
        filtout = 0
        ftmp = filtin + cdiv(self.prevbandpass[num] * self.resonance[num], 0x100) + self.prevlowpass[num]
        if m[baseaddr + 0x18] & HIGHPASS_BITMASK:
            filtout -= ftmp
        ftmp = self.prevbandpass[num] - cdiv(ftmp * self.cutoff[num], 0x10000)
        self.prevbandpass[num] = ftmp
        if m[baseaddr + 0x18] & BANDPASS_BITMASK:
            filtout -= ftmp
        ftmp = self.prevlowpass[num] + cdiv(ftmp * self.cutoff[num], 0x10000)
        self.prevlowpass[num] = ftmp
        if m[baseaddr + 0x18] & LOWPASS_BITMASK:
            filtout += ftmp
        output = cdiv((nonfilt + filtout) * (m[baseaddr + 0x18] & 0xF), self.OUTPUT_SCALEDOWN)
        if output >= 32767:
            output = 32767
        elif output <= -32768:
            output = -32768
        return output

    def sid_bulk(self, num, baseaddr, n):
        """n SID() calls with no register writes (the CPU is idle)."""
        m = self.memory
        chans = range(num * 3, num * 3 + 3)
        # sync needs the sample by sample MSB of the previous channel
        for channel in chans:
            ctrl = m[baseaddr + (channel - num * 3) * 7 + 4]
            if (ctrl & SYNC_BITMASK) and not (ctrl & TEST_BITMASK):
                for _ in range(n):
                    self.sid_step(num, baseaddr, False)
                return
        rise = 0
        for channel in chans:
            vb = baseaddr + (channel - num * 3) * 7
            ctrl = m[vb + 4]
            self.adsr_bulk(channel, n, m[vb + 5], m[vb + 6])
            test = ctrl & TEST_BITMASK
            accuadd = m[vb] + m[vb + 1] * 256
            pa0 = self.phaseaccu[channel]
            if test:
                pa = 0
                prev = 0
                toggles = 0
            else:
                end = pa0 + accuadd * n
                pa = end & 0xFFFFFF
                prev = (end - accuadd) & 0xFFFFFF
                toggles = (end >> 20) - (pa0 >> 20)
            if ctrl & NOISE_BITMASK and toggles:
                tmp = self.noise_LFSR[channel]
                for _ in range(toggles):
                    step = (tmp & 0x400000) ^ ((tmp & 0x20000) << 5)
                    tmp = ((tmp << 1) + (1 if step else test)) & 0x7FFFFF
                self.noise_LFSR[channel] = tmp
            self.phaseaccu[channel] = pa
            self.prevaccu[channel] = pa
            rise = 1 if (pa & 0x800000) > (prev & 0x800000) else 0
            self.sourceMSB[num] = pa & 0x800000
        self.sourceMSBrise[num] = rise
        # (prevwfout/OSC3 are refreshed by the exact step that follows)

    def step_all(self, full):
        out = self.sid_step(0, 0xD400, full)
        if self.SIDamount >= 2:
            out += self.sid_step(1, self.SID_address[1], full)
        if self.SIDamount == 3:
            out += self.sid_step(2, self.SID_address[2], full)
        return out

    def bulk_all(self, n):
        if n <= 0:
            return
        self.sid_bulk(0, 0xD400, n)
        if self.SIDamount >= 2:
            self.sid_bulk(1, self.SID_address[1], n)
        if self.SIDamount == 3:
            self.sid_bulk(2, self.SID_address[2], n)

    # ------------------------------------------------------------------
    def cpu_cycle(self):
        """one CPU slot of the play loop (runs an instruction when due)"""
        m = self.memory
        self.cycles -= 1
        if self.cycles <= 0:
            self.pPC = self.PC
            r = self.CPU()
            if r >= 0xFE or ((m[1] & 3) > 1 and self.pPC < 0xE000 and self.PC in (0xEA31, 0xEA81)):
                self.finished = 1   # IRQ player ROM return handling
            addr = self.addr
            if (addr == 0xDC05 or addr == 0xDC04) and (m[1] & 3) and self.timermode[self.subtune]:
                # dynamic CIA-setting (Galway/Rubicon workaround)
                self.frame_sampleperiod = (m[0xDC04] + m[0xDC05] * 256) // self.clock_ratio
                if not self.dynCIA:
                    self.dynCIA = 1
                    if self.verbose:
                        out("( Dynamic CIA settings. New frame-sampleperiod: %d samples  (%.2fX speed) )\n" %
                            (self.frame_sampleperiod, (self.samplerate / PAL_FRAMERATE) / self.frame_sampleperiod))
            sa = self.storadd
            if 0xD420 <= sa < 0xD800 and (m[1] & 3):
                # CJ in the USA workaround (writing above $d420, except SID2/SID3)
                s1, s2 = self.SID_address[1], self.SID_address[2]
                if not (s1 <= sa < s1 + 0x1F) and not (s2 <= sa < s2 + 0x1F):
                    m[sa & 0xD41F] = m[sa]

    def play(self, nsamples, stream=None):
        """Run nsamples output samples (16-bit signed at 44100Hz). If stream is
        a bytearray, the audio is written to it (slow - every sample is emulated)."""
        full = stream is not None
        ratio = self.sampleratio
        i = 0
        while i < nsamples:
            self.framecnt -= 1
            if self.framecnt <= 0:
                self.framecnt = self.frame_sampleperiod
                self.finished = 0
                self.PC = self.playaddr
                self.SP = 0xFF
            if self.finished and not full and not self.nobulk:
                # idle until the next frame - framecnt reaches 0 at sample i+framecnt
                cnt = min(self.framecnt, nsamples - i)
                self.framecnt -= cnt - 1
                self.bulk_all(cnt * ratio - 1)
                self.step_all(False)
                i += cnt
                continue
            average = 0
            for _ in range(ratio):
                if self.finished == 0:
                    self.cpu_cycle()
                average += self.step_all(full)
            if full:
                o = int(average / ratio)
                stream[i * 2] = o & 0xff
                stream[i * 2 + 1] = (o >> 8) & 0xff
            i += 1
