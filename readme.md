20260723

\*\* TI-99/4A \*\*
This code is intended to be used with the version 1.30 patches to GCC 4.4.0 as described in this thread on AtariAge:
https://forums.atariage.com/topic/164295-gcc-for-the-ti/page/45/#comments
And found at this repository:
https://github.com/mburkley/tms9900-gcc

\*\* ColecoVision \*\*
This code is tested with SDCC dated 20230715

This is a tool suite for converting and editting music for the SN76489 and compatible sound chips. It does NOT include a tracker, but rather seeks to be able to adapt music from other trackers for use.

Currently, imports are available for VGM (SN PSG, AY-8910 PSG, Gameboy DMG, MegaDrive/Genesis YM2612, NES APU, and Pokey), MOD files (many formats), and SID files (with varying degrees of success). The output of the importer is a set of text files containing frequency and volume data, which is designed to be easily manipulated. Almost 40 tools for manipulating the data are provided.

Limited support for playing back the data on the AY-3-8910 and the Commodore SID is also available.

Finally, a compression tool and playback library is provided for the final audio data. A PC reference library is provided, as well as optimized libraries for the TI-99/4A and ColecoVision.

Full source code for all tools is provided. Where not prevented by GPL, all other code is Public Domain and free for your own use, completely unencumbered. See [PublicDomainMostly.txt](https://github.com/tursilion/vgmcomp2/raw/main/dist/PublicDomainMostly.txt).

\*\* Tools (Python) \*\*
As of 20261202 all of the PC tools are written in Python 3 (3.8 or later) and live in the `tools` folder. They run on Windows, Linux and macOS. They keep the same names, command lines and file formats as the old C versions, and most produce byte-identical output. Run any tool without arguments for its usage.

* Windows: `python tools\mod2psg.py ...`, or put the `tools` folder on your PATH and just type `mod2psg ...` (each tool has a small `.cmd` launcher). Inside your own batch files, use `python <path>\tools\<tool>.py` or `call <tool>` - a batch file that runs another batch file without `call` does not come back.
* Linux / macOS: `python3 tools/mod2psg.py ...`
* Most tools need only the standard library. Install the extras with `pip install -r tools/requirements.txt` (numpy for mod2psg, voice2psg, drums2noise, testPlayer and fast vgm_md2psg; mido for midi2psg; sounddevice optionally for testPlayer audio).
* mod2psg uses [libxmp](https://github.com/libxmp/libxmp) (MIT license) to play the modules. The Windows DLL is included (`tools/vgmlib/libxmp`). On Linux or macOS install it with your package manager (for example `apt install libxmp4` or `brew install libxmp`). Its output is close to, but not identical to, the old ModPlug-based version.
* testPlayer can also write the song to a WAV file with `-wav <file>`.
* `tools/test/compare_tools.py` regression tests the Python tools against the old executables (it needs the test songs, which are not in the repository).

Changes from the C versions: a number of long-standing bugs were fixed (see `tools/test/compare_cases.py`, FIXED), psg2vgm writes to the last argument, and backup `.old` files are still never overwritten.

\*\* Legacy C tools \*\*
The original C/C++ sources of the tools are archived, unchanged, in the `legacy` folder and still build with `vgmcomp.sln` (Visual Studio) into `Release`. They are no longer maintained. The player libraries in `Players` are still C and assembly, as they run on the target machines.

You can also view the [Documentation](https://github.com/tursilion/vgmcomp2/raw/main/dist/VGMComp2.pdf)

Here are some example videos:

* NES source: [https://lbry.tv/@tursilion:1/2020-05-31-03-45-19:9](https://lbry.tv/@tursilion:1/2020-05-31-03-45-19:9)
* MOD source: [https://lbry.tv/@tursilion:1/2020-07-21-02-06-47:e](https://lbry.tv/@tursilion:1/2020-07-21-02-06-47:e)
* Genesis Source: [https://lbry.tv/@tursilion:1/VgmComp2---Sega-Genesis-to-SN-Example:f](https://lbry.tv/@tursilion:1/VgmComp2---Sega-Genesis-to-SN-Example:f)

