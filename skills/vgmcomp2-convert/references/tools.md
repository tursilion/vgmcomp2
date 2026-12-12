# Toolchain reference and gotchas

All tools are Python scripts in the vgmcomp2 `tools` folder (`python <vgmcomp2>/tools/<tool>.py`);
older installs have the same tools as Windows exes in `Release`. Run any tool without
arguments for its usage. Channel files are `<prefix>_tonNN.60hz` / `_noiNN.60hz`: one row
per 1/60s, `0x<freq>,0x<vol>`; noise flags in the upper bits (0x10000 retrigger, 0x20000
periodic, 0x40000 map to channel 3). All channel files of a song must have the same row count.

## Importers
| Tool | Notes |
|---|---|
| mod2psg [opts] file | -alltone (no noise autodetection: only -forcenoise instruments are noise - use it), -rms (volume as RMS over two rows - steady on low notes and rippled samples; use it), -tunereport (per instrument: channel use, pitch measured in the rendered audio, tuneins_true, notes played - any format), -retrig (noise rows where the drum sample restarts get the retrigger flag - drum rolls and repeated hits restart; use it), -restrike (a tone note struck again at the same pitch gets a one-row -18dB dip before the new strike, which starts at its peak level - otherwise repeated notes run into one held note on the SN; pair with smoothvolume -notes -restrike), -forcenoise/-forcetone (one instrument per flag!), -forcefreq ins rate (decimal), -solowav ins,list file.wav (also writes the audio of only those instruments, all channels, row-aligned: voices/drum loops in any format for voice2psg/drums2noise), -chanvol ins,list (those instruments' level from the module's channel volume, not the audio: one-cycle waveforms swapped mid-note - a pulse width sweep - measured as a fade; also restores BLANK samples - a rip that lost them, all zeros - at their programmed volume: check a sample whose pitch profile is empty), -tuneins ins f, -volins ins f, -vol f (pins auto scale), -speedscale, -d debug. Python version plays via libxmp (MOD/S3M/XM/IT and many more): close to, not identical to, the old exe - an auto scale pinned with the old exe may need rechecking |
| midi2psg.py [opts] file.mid | -poly n, -partpoly track n, -partdecay track scale, -splitvel track vel (loud notes -> own part), -bendrange n; speed/decay scale positional |
| vgm_psg2psg / vgm_ay2psg / vgm_md2psg / vgm_nes2psg / vgm_gb2psg / vgm_pokey2psg | -add n to offset channel numbers when combining chips; vgm_md2psg -dacnoise [lo,hi] maps DAC drums to noise rates by brightness with a retrigger per hit; -carriermul adds the carrier MUL octave to FM pitch (check per section); -retrig marks same-note re-strikes |
| sid2psg -len s [-subtune n] file.sid | length mandatory |
| voice2psg [-channels n] [-mode peaks\|lpc] [-noise] [-noisegain f] [-win n] file.wav | Python version is the improved one (old exe: loudest FFT bins only); for 8-bit MOD speech use -channels 2 -mode peaks -noise -noisegain 1 (see sources.md); -win 1 = 1/60s analysis window (sharper, more stray tones) |
| drums2noise file.wav | drum loop sample -> noise channel |
| nsf2vgm.py | NSF -> VGM for vgm_nes2psg; stops with an error when a track's play routine never returns (not exportable) |
| nesloop [-jitter n] [-cut] ch | loop or end of a frame-locked song (NSF render, console VGM rip): earliest start + shortest period where every row repeats exactly, confirmed for one period (10-30s); -jitter n (default 3) falls back to notes matching within +-n rows (tempo not frame-locked, drifting vibrato); -cut truncates all channels to one pass; prints loop S P / end E / none |

## Editing tools (most rename the input to an .xxx.old backup)
| Tool | What it does | Gotcha |
|---|---|---|
| scalepitch f ch | counter x f (0.5 octave up) | rests (freq 0) become 1 - do mutetones before it |
| scalevolume f ch / -maximize | volume x f | clips at 255 |
| clipmaxvol max ch | caps volume | |
| smoothvolume [-hermite\|-cubic\|-notes [-window n] [-restrike]] ch | 3-row average; -notes: n-row (default 5) average within each note only; -restrike keeps mod2psg -restrike's dips | plain modes give rests volume and smear attacks across note changes - follow with mutetones -SN (which also mutes notes under the SN floor: run it after octave moves). -notes keeps rests silent, attacks and re-strikes intact - use it |
| mutetones -SN\|-AY\|-SID ch | mutes out-of-range and freq-0 rows | |
| cliptones -SN ch | clamps range | changes the note - prefer foldoctave.py |
| despeckle [-bridge n] ch | mutes lone rows, fills single-row gaps; -bridge fills 1-n row gaps between notes (70%/50% dip) | gaps without -bridge only filled if same data both sides |
| cleardupes [-tol n] [-minrun n] [-keep\|-newest] a b | mutes b where equal to a (within n counts, for n+ rows) | renames BOTH inputs to .dupes.old; -tol 2 -minrun 3 for real use; -keep: the note stays on the channel already playing it and its continuation moves over when that channel stops - a drone held by several parts doesn't hop channels (arranged parts); -newest: the channel that struck its note last keeps the doubled run - short notes keep their attacks under held chord samples / pads on the same pitch (straight-mapped module channels) |
| underlaytones [-minrest n] a b | a fills b's silences (b priority), result in b | -minrest 6: only real rests |
| arptones / arp3tones | merge 2/3 channels as arpeggio | result in the first file |
| mergenoise a b | louder wins, result in a | won't overwrite an existing .merge.old |
| fixsnnoise ch | noise to fixed SN rates | lossy |
| forcenoisetype -white\|-periodic ch | | per channel, not per instrument |
| bass2noise [-volscale f] / noise2bass | bass <-> periodic SN noise | -volscale 2.5-3: periodic noise is ~12dB quieter than a square; pack with `vgmcomp2 -forcechan 2` |
| trimsilence [-minvol n] ch / padsilence | whole song | -minvol 16 also trims inaudible tails |
| fmdrums2noise [-split n] [-fixed r] in_ton out_noi | FM drum channel -> noise by hit start pitch | writes a new file; input unchanged |
| pickvoice [-low] [-rank n [-strict]] [-minvoices n] [-sparse\|-busy [-window rows]] [-minvol n] [-min c] [-max c] out in1 in2 [...] | highest (-low: lowest; -rank 2: second from the top - an inner voice; -sparse/-busy: the input with the fewest/most note starts within +-window rows (60)) sounding note of the inputs per row -> new file; -strict: silent when fewer than rank notes sound; -minvoices n: silent when fewer than n notes sound (-low -minvoices 2 = a chord's bottom only where there is a chord - a fill from a part another line takes the top of; with one note both picks are the same note and the doubling pass mutes one) | for MIDI chord parts split over slots: the melody on top / bass under; a note under -minvol (16) doesn't count, so fading tails don't win; -minvol 80 = only recently struck notes of a ringing piano; -min/-max counter range (-min 428 = below C4: a piano's left hand); MODs: -sparse follows a melody that one instrument plays on one channel while a fast riff plays on another (both bouncing between channels), -sparse -rank 2 -strict gives the riff only while both play |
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
