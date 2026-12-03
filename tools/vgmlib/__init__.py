"""
vgmlib - shared code for the VGMComp2 Python tools.

The tools were originally written in C/C++. These helpers reproduce the
behaviour of the C runtime functions the tools relied on (sscanf, atoi,
printf formatting, 32-bit float math, rename that refuses to overwrite)
so that the Python versions produce the same files as the C versions.
"""

from .cfmt import atoi, atof, scan_int, scan_float, scan_hex, f32, cint, isdigit0, out, MAXTICKS
from .channel import (read_channels, write_channel, rename_backup, rename_all, open_inputs,
                      format_row, muted, TONEMASK, NOISEFLAGS, NOISE_TRIGGER,
                      NOISE_PERIODIC)
from .song import (parse_song_name, song_filename, load_song, rename_song, write_song,
                   song_rows, SongChannel)
