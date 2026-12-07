# Toolchain reference and gotchas

All tools are Python scripts in the vgmcomp2 `tools` folder (`python <vgmcomp2>/tools/<tool>.py`);
older installs have the same tools as Windows exes in `Release`. Run any tool without
arguments for its usage. Channel files are `<prefix>_tonNN.60hz` / `_noiNN.60hz`: one row
per 1/60s, `0x<freq>,0x<vol>`; noise flags in the upper bits (0x10000 retrigger, 0x20000
periodic, 0x40000 map to channel 3). All channel files of a song must have the same row count.

## Importers
| Tool | Notes |
|---|---|
| mod2psg [opts] file | -forcenoise/-forcetone (one instrument per flag!), -forcefreq ins rate (decimal), -tuneins ins f, -volins ins f, -vol f (pins auto scale), -speedscale, -d debug. Python version plays via libxmp (MOD/S3M/XM/IT and many more): close to, not identical to, the old exe - an auto scale pinned with the old exe may need rechecking |
| midi2psg.py [opts] file.mid | -poly n, -partpoly track n, -partdecay track scale, -bendrange n; speed/decay scale positional |
| vgm_psg2psg / vgm_ay2psg / vgm_md2psg / vgm_nes2psg / vgm_gb2psg / vgm_pokey2psg | -add n to offset channel numbers when combining chips; vgm_md2psg -dacnoise [lo,hi] maps DAC drums to noise rates by brightness with a retrigger per hit; -carriermul adds the carrier MUL octave to FM pitch (check per section); -retrig marks same-note re-strikes |
| sid2psg -len s [-subtune n] file.sid | length mandatory |
| voice2psg [-channels n] [-mode lpc] [-noise] file.wav | Python version is the improved one (old exe: loudest FFT bins only) |
| drums2noise file.wav | drum loop sample -> noise channel |
| nsf2vgm.py | NSF -> VGM for vgm_nes2psg |

## Editing tools (most rename the input to an .xxx.old backup)
| Tool | What it does | Gotcha |
|---|---|---|
| scalepitch f ch | counter x f (0.5 octave up) | rests (freq 0) become 1 - do mutetones before it |
| scalevolume f ch / -maximize | volume x f | clips at 255 |
| clipmaxvol max ch | caps volume | |
| smoothvolume [-hermite\|-cubic] ch | 3-row average | gives rests volume - follow with mutetones -SN |
| mutetones -SN\|-AY\|-SID ch | mutes out-of-range and freq-0 rows | |
| cliptones -SN ch | clamps range | changes the note - prefer foldoctave.py |
| despeckle [-bridge n] ch | mutes lone rows, fills single-row gaps; -bridge fills 1-n row gaps between notes (70%/50% dip) | gaps without -bridge only filled if same data both sides |
| cleardupes [-tol n] [-minrun n] a b | mutes b where equal to a (within n counts, for n+ rows) | renames BOTH inputs to .dupes.old; -tol 2 -minrun 3 for real use |
| underlaytones [-minrest n] a b | a fills b's silences (b priority), result in b | -minrest 6: only real rests |
| arptones / arp3tones | merge 2/3 channels as arpeggio | result in the first file |
| mergenoise a b | louder wins, result in a | won't overwrite an existing .merge.old |
| fixsnnoise ch | noise to fixed SN rates | lossy |
| forcenoisetype -white\|-periodic ch | | per channel, not per instrument |
| bass2noise [-volscale f] / noise2bass | bass <-> periodic SN noise | -volscale 2.5-3: periodic noise is ~12dB quieter than a square; pack with `vgmcomp2 -forcechan 2` |
| trimsilence [-minvol n] ch / padsilence | whole song | -minvol 16 also trims inaudible tails |
| fmdrums2noise [-split n] [-fixed r] in_ton out_noi | FM drum channel -> noise by hit start pitch | writes a new file; input unchanged |
| pickvoice [-low] [-rank n] [-minvol n] out in1 in2 [...] | highest (-low: lowest; -rank 2: second from the top - an inner voice) sounding note of the inputs per row -> new file | for MIDI chord parts split over slots: the melody on top / bass under; a note under -minvol (16) doesn't count, so fading tails don't win |
| changespeed ch hz | resample whole song | |
| reducetonecnt / reducevolumecnt | fit 256 note limit / compress better | for vgmcomp2 packing; reducetonecnt now really snaps near-musical notes (-nosnap to disable) |

Backup collisions: most editing tools refuse to overwrite an existing backup (error code 17).
When a tool runs twice on one file, rename the previous backup first, e.g. in a .cmd:
`move /y x.60hz.merge.old x.60hz.merge1.old >nul`. Start each build by deleting all
generated `*.60hz*` files so stale backups never block a run.

## Prepare, play, pack
- `prepare4SN t1 t2 t3 noise out` / `prepare4AY ...` / `prepare4SID v1 v2 v3 out` - any input
  may be `-`. Output length = shortest input.
- `testPlayer [-sn|-ay] [-wav out.wav] <prefix | prepared file | files...>` - plays channel
  files by prefix (e.g. `SONG.MOD`) or a prepared file; -sn/-ay enforce chip limits. -wav
  writes a WAV instead of playing (Python version, any OS).
- `psg2vgm` - back to VGM for listening elsewhere.
- `vgmcomp2 -sn|-ay|-sid in.psg ... out.sbf` - compression (the final step, often not
  needed while arranging). `bestPacker` tries song combinations. "VERIFY PHASE 2 - failed on
  stream N length" (one byte too many) was a compressor bug - a backref at the very end of a
  stream could match the end marker; fixed 2026-12 (C and older Python versions have it).
  With the bass on noise (`bass2noise`, or any noise tracking tone 3), tone 3 only carries the
  noise pitch and has no volume of its own - vgmcomp2 drops it as a muted channel and the
  noise loses its pitch in the .sbf. Pass `-forcechan 2` (0-based: the third tone) so it stays.

## Build script template (Windows .cmd)

```bat
@echo off
rem Convert SONG.MOD to SN (song.snpsg). Paths are relative to this folder.
rem R runs a vgmcomp2 tool: %R%\mod2psg.py ... (legacy exes: set R=<path>\Release and drop .py)
set R=python <path to vgmcomp2>\tools
set S=<path to this skill>\scripts
set N=SONG.MOD
del /q %N%_*.60hz* 2>nul
rem why: ...
%R%\mod2psg.py -forcenoise 2 -forcefreq 2 64 -tuneins 4 0.993 %N%
python %S%\foldoctave.py 0x3ff %N%_ton02.60hz
%R%\smoothvolume.py %N%_ton02.60hz
%R%\mutetones.py -SN %N%_ton02.60hz
call :dupes 00 01 1
%R%\prepare4SN.py %N%_ton00.60hz %N%_ton01.60hz %N%_ton02.60hz %N%_noi04.60hz song.snpsg
goto :eof

:dupes
%R%\cleardupes.py %N%_ton%1.60hz %N%_ton%2.60hz
move /y %N%_ton%1.60hz.dupes.old %N%_ton%1.60hz.dupes%3.old >nul
move /y %N%_ton%2.60hz.dupes.old %N%_ton%2.60hz.dupes%3.old >nul
goto :eof
```
Use CRLF line endings for .cmd files. `%%` must be doubled inside .cmd for literal percent.
Don't call the `tools\<tool>.cmd` launchers from a .cmd without `call` - control never returns.
