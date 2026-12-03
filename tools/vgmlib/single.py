"""
Shared flow for the single-channel tools: skip '-' options (the caller parses
them first), open one file, read it, rename it to the backup and write it back.
"""

from .cfmt import out
from .channel import open_inputs, read_channels, rename_all, write_channel


def skip_dash_args(argv, arg, handler=None):
    """Mimic 'while (argv[arg][0] == '-') { ...; ++arg; if (arg >= argc) out of arguments }'.
    handler(option) may return a non-None exit code to stop.
    Returns (arg, None) or (arg, exitcode)."""
    while arg < len(argv) and argv[arg][:1] == '-':
        if handler is not None:
            rc = handler(argv[arg])
            if rc is not None:
                return arg, rc
        arg += 1
        if arg >= len(argv):
            out("out of arguments\n")
            return arg, 1
    return arg, None


def load_single(argv, arg, rename, maxticks=None, check=None):
    """Open and read the one channel named at argv[arg], rename it.
    check(name) may return an exit code to reject the filename.
    Returns (name, dat, vol, row) or an int exit code."""
    if arg >= len(argv):
        out("Out of filename arguments.\n")
        return 1
    name = argv[arg]
    if check is not None:
        rc = check(name)
        if rc is not None:
            return rc
    lines = open_inputs([name])
    if lines is None:
        return 1
    if maxticks is None:
        dat, vol, row = read_channels(lines)
    else:
        dat, vol, row = read_channels(lines, maxticks)
    if not rename_all([name], rename):
        return 1
    return name, dat[0], vol[0], row


def save_single(name, dat, vol, row):
    if not write_channel(name, dat, vol, row):
        return 1
    out("** DONE **\n")
    return 0
