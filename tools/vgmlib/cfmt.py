"""
C runtime emulation helpers.

The original tools used atoi/sscanf/printf and single precision floats. To keep
the Python ports producing identical output, these helpers mimic those
functions closely enough for the inputs the tools see.
"""

import math
import re
import struct
import sys

# about 2 hrs at 60hz, but arbitrary - same limit the C tools used
MAXTICKS = 432000

_int_re = re.compile(r'\s*([+-]?\d+)')
_hex_re = re.compile(r'\s*([+-]?)(?:0[xX])?([0-9a-fA-F]+)')
_float_re = re.compile(r'\s*([+-]?(?:\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|inf(?:inity)?|nan))', re.I)


def out(*args, **kw):
    """printf replacement - like print(), but no automatic newline."""
    kw.setdefault('end', '')
    print(*args, **kw)


def to_i32(v):
    """Wrap a Python int to a signed 32-bit value."""
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


def atoi(s):
    """C atoi: leading integer, 0 if none."""
    m = _int_re.match(s)
    if not m:
        return 0
    return to_i32(int(m.group(1)))


def atof(s):
    """C atof: leading float, 0.0 if none."""
    v = scan_float(s, single=False)
    return 0.0 if v is None else v


def scan_int(s):
    """sscanf(s, "%d") - returns int or None."""
    m = _int_re.match(s)
    if not m:
        return None
    return to_i32(int(m.group(1)))


def scan_hex(s):
    """sscanf(s, "%x") - returns int or None."""
    m = _hex_re.match(s)
    if not m:
        return None
    v = int(m.group(2), 16)
    if m.group(1) == '-':
        v = -v
    return to_i32(v)


def scan_float(s, single=True):
    """sscanf(s, "%f") into a float - returns the value (rounded to
    single precision unless single=False) or None if nothing parsed."""
    m = _float_re.match(s)
    if not m:
        return None
    v = float(m.group(1))
    return f32(v) if single else v


def f32(v):
    """Round a double to the nearest single precision float."""
    try:
        return struct.unpack('<f', struct.pack('<f', v))[0]
    except OverflowError:
        return math.copysign(math.inf, v)


def cint(v):
    """C (int) cast of a double - truncates toward zero."""
    if v != v:
        return -0x80000000
    if v >= 2147483648.0 or v < -2147483648.0:
        return -0x80000000    # MSVC's 'integer indefinite' value
    return int(v)


def isdigit0(s):
    """isdigit(s[0])"""
    return len(s) > 0 and s[0] in '0123456789'


def flush():
    sys.stdout.flush()
