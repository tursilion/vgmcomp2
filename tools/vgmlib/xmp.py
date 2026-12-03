"""
Minimal ctypes binding for libxmp (https://github.com/libxmp/libxmp, MIT license).

On Windows the bundled libxmp/libxmp.dll (64-bit) is used. Elsewhere the system
library is used - install it with your package manager, for example
'apt install libxmp4' or 'brew install libxmp'.
"""

import ctypes
import ctypes.util
import os
import sys

XMP_NAME_SIZE = 64
XMP_MAX_CHANNELS = 64
XMP_MAX_KEYS = 121
XMP_MAX_ENV_POINTS = 32
XMP_MAX_MOD_LENGTH = 256

XMP_END = 1
XMP_FORMAT_MONO = 1 << 2

XMP_PLAYER_AMP = 0
XMP_PLAYER_MIX = 1
XMP_PLAYER_INTERP = 2
XMP_INTERP_NEAREST = 0
XMP_INTERP_LINEAR = 1
XMP_INTERP_SPLINE = 2

XMP_SAMPLE_16BIT = 1 << 0
XMP_SAMPLE_LOOP = 1 << 1
XMP_SAMPLE_STEREO = 1 << 7
XMP_SAMPLE_SYNTH = 1 << 15


class xmp_event(ctypes.Structure):
    _fields_ = [('note', ctypes.c_ubyte), ('ins', ctypes.c_ubyte), ('vol', ctypes.c_ubyte),
                ('fxt', ctypes.c_ubyte), ('fxp', ctypes.c_ubyte), ('f2t', ctypes.c_ubyte),
                ('f2p', ctypes.c_ubyte), ('_flag', ctypes.c_ubyte)]


class xmp_channel_info(ctypes.Structure):
    _fields_ = [('period', ctypes.c_uint), ('position', ctypes.c_uint), ('pitchbend', ctypes.c_short),
                ('note', ctypes.c_ubyte), ('instrument', ctypes.c_ubyte), ('sample', ctypes.c_ubyte),
                ('volume', ctypes.c_ubyte), ('pan', ctypes.c_ubyte), ('reserved', ctypes.c_ubyte),
                ('event', xmp_event)]


class xmp_frame_info(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in ('pos', 'pattern', 'row', 'num_rows', 'frame', 'speed', 'bpm',
                                            'time', 'total_time', 'frame_time')] + \
               [('buffer', ctypes.c_void_p), ('buffer_size', ctypes.c_int), ('total_size', ctypes.c_int),
                ('volume', ctypes.c_int), ('loop_count', ctypes.c_int), ('virt_channels', ctypes.c_int),
                ('virt_used', ctypes.c_int), ('sequence', ctypes.c_int),
                ('channel_info', xmp_channel_info * XMP_MAX_CHANNELS)]


class xmp_channel(ctypes.Structure):
    _fields_ = [('pan', ctypes.c_int), ('vol', ctypes.c_int), ('flg', ctypes.c_int)]


class xmp_envelope(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in ('flg', 'npt', 'scl', 'sus', 'sue', 'lps', 'lpe')] + \
               [('data', ctypes.c_short * (XMP_MAX_ENV_POINTS * 2))]


class xmp_keymap(ctypes.Structure):
    _fields_ = [('ins', ctypes.c_ubyte), ('xpo', ctypes.c_byte)]


class xmp_subinstrument(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in ('vol', 'gvl', 'pan', 'xpo', 'fin', 'vwf', 'vde', 'vra', 'vsw',
                                            'rvv', 'sid', 'nna', 'dct', 'dca', 'ifc', 'ifr')]


class xmp_instrument(ctypes.Structure):
    _fields_ = [('name', ctypes.c_char * 32), ('vol', ctypes.c_int), ('nsm', ctypes.c_int), ('rls', ctypes.c_int),
                ('aei', xmp_envelope), ('pei', xmp_envelope), ('fei', xmp_envelope),
                ('map', xmp_keymap * XMP_MAX_KEYS),
                ('sub', ctypes.POINTER(xmp_subinstrument)), ('extra', ctypes.c_void_p)]


class xmp_sample(ctypes.Structure):
    _fields_ = [('name', ctypes.c_char * 32), ('len', ctypes.c_int), ('lps', ctypes.c_int), ('lpe', ctypes.c_int),
                ('flg', ctypes.c_int), ('data', ctypes.POINTER(ctypes.c_ubyte))]


class xmp_module(ctypes.Structure):
    _fields_ = [('name', ctypes.c_char * XMP_NAME_SIZE), ('type', ctypes.c_char * XMP_NAME_SIZE)] + \
               [(n, ctypes.c_int) for n in ('pat', 'trk', 'chn', 'ins', 'smp', 'spd', 'bpm', 'len', 'rst', 'gvl')] + \
               [('xxp', ctypes.c_void_p), ('xxt', ctypes.c_void_p),
                ('xxi', ctypes.POINTER(xmp_instrument)), ('xxs', ctypes.POINTER(xmp_sample)),
                ('xxc', xmp_channel * XMP_MAX_CHANNELS), ('xxo', ctypes.c_ubyte * XMP_MAX_MOD_LENGTH)]


class xmp_module_info(ctypes.Structure):
    _fields_ = [('md5', ctypes.c_ubyte * 16), ('vol_base', ctypes.c_int), ('mod', ctypes.POINTER(xmp_module)),
                ('comment', ctypes.c_char_p), ('num_sequences', ctypes.c_int), ('seq_data', ctypes.c_void_p)]


_lib = None


def load_library():
    """Load libxmp, returning the ctypes library or raising OSError."""
    global _lib
    if _lib is not None:
        return _lib
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'libxmp')
    candidates = []
    if sys.platform.startswith('win'):
        candidates.append(os.path.join(here, 'libxmp.dll'))
    found = ctypes.util.find_library('xmp')
    if found:
        candidates.append(found)
    candidates += ['libxmp.so.4', 'libxmp.dylib', 'libxmp.so']
    err = None
    for c in candidates:
        try:
            lib = ctypes.CDLL(c)
            break
        except OSError as e:
            err = e
    else:
        raise OSError("libxmp not found (%s). On Linux/macOS install it with your package manager, "
                      "for example 'apt install libxmp4' or 'brew install libxmp'." % err)
    lib.xmp_create_context.restype = ctypes.c_void_p
    lib.xmp_free_context.argtypes = [ctypes.c_void_p]
    lib.xmp_load_module.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.xmp_load_module_from_memory.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long]
    lib.xmp_release_module.argtypes = [ctypes.c_void_p]
    lib.xmp_start_player.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    lib.xmp_end_player.argtypes = [ctypes.c_void_p]
    lib.xmp_restart_module.argtypes = [ctypes.c_void_p]
    lib.xmp_play_buffer.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    lib.xmp_get_frame_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(xmp_frame_info)]
    lib.xmp_get_module_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(xmp_module_info)]
    lib.xmp_channel_mute.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    lib.xmp_set_player.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    lib.xmp_set_tempo_factor.argtypes = [ctypes.c_void_p, ctypes.c_double]
    _lib = lib
    return lib


class Player:
    """A loaded module and player context."""
    def __init__(self, data, rate=44100):
        lib = load_library()
        self.lib = lib
        self.ctx = lib.xmp_create_context()
        self._data = ctypes.create_string_buffer(data, len(data))
        r = lib.xmp_load_module_from_memory(self.ctx, self._data, len(data))
        if r != 0:
            lib.xmp_free_context(self.ctx)
            self.ctx = None
            raise ValueError("libxmp failed to load the module (error %d)" % -r)
        self.rate = rate
        self.info = xmp_module_info()
        lib.xmp_get_module_info(self.ctx, ctypes.byref(self.info))
        self.mod = self.info.mod.contents
        self.frame = xmp_frame_info()
        self.started = False

    def start(self):
        if self.started:
            self.lib.xmp_end_player(self.ctx)
        r = self.lib.xmp_start_player(self.ctx, self.rate, XMP_FORMAT_MONO)
        if r != 0:
            raise ValueError("libxmp failed to start the player (error %d)" % -r)
        self.started = True

    def set_player(self, param, value):
        self.lib.xmp_set_player(self.ctx, param, value)

    def mute(self, chn, on):
        self.lib.xmp_channel_mute(self.ctx, chn, 1 if on else 0)

    def play(self, buf):
        """Fill buf (a ctypes buffer) with 16-bit mono audio. Returns True
        until the module ends (it is played once, no looping)."""
        r = self.lib.xmp_play_buffer(self.ctx, buf, len(buf), 1)
        return r == 0

    def frame_info(self):
        self.lib.xmp_get_frame_info(self.ctx, ctypes.byref(self.frame))
        return self.frame

    def close(self):
        if self.ctx:
            if self.started:
                self.lib.xmp_end_player(self.ctx)
            self.lib.xmp_release_module(self.ctx)
            self.lib.xmp_free_context(self.ctx)
            self.ctx = None
