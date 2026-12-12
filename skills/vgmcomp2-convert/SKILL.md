---
name: vgmcomp2-convert
description: Convert music (ProTracker/S3M/XM/IT MODs, MIDI, VGM/VGZ from Genesis/SMS/NES/Game Boy/AY/Pokey, C64 SID, NES NSF, voice WAVs) into chip-ready data for the TI SN76489 (TI-99/4A, ColecoVision, SMS), AY-3-8910 or C64 SID using Tursi's vgmcomp2 toolchain (mod2psg, midi2psg, vgm_*2psg, sid2psg, prepare4SN/AY/SID, testPlayer). Use this whenever someone wants to port, arrange, reduce, retune or clean up a song for these sound chips, works with .60hz channel files or .psg/.snpsg prepared files, mentions vgmcomp2/vgmcomp or any of its tools, or asks why a converted tune sounds wrong (missing notes, wrong octave, flicker, too quiet, harsh unisons) - even if they only say "make this MOD play on the TI".
---

# vgmcomp2 song conversion

vgmcomp2 converts music into 60Hz frame data for small sound chips. A conversion is never a
single command: sources have more channels than the chip, samples are mistuned, volumes are
misread, and the result has to be arranged. This skill is the workflow and the hard-won
techniques for doing that well. Work like an arranger: measure, decide what matters
musically, apply tools, verify with numbers, then let the user listen and iterate.

## 1. Setup - find the toolchain (paths differ on every machine)

Locate the vgmcomp2 folder before anything else; never assume a path. Current versions
have the tools as Python scripts in `tools/` (`tools/mod2psg.py`, `tools/prepare4SN.py`,
`tools/testPlayer.py`...). Older installs have Windows exes in `Release/` (or the
`dist/VGMComp2.zip` that holds them) - same names and command lines. Ask the user if neither
is found. Also read `dist/VGMComp2.pdf` / `.docx` there if you need tool details beyond
`references/tools.md`.

- Python tools: run `python <vgmcomp2>/tools/<tool>.py ...` on any OS. Extras:
  `pip install -r tools/requirements.txt` (numpy, mido; sounddevice optional). mod2psg needs
  libxmp - bundled on Windows, `apt install libxmp4` / `brew install libxmp` elsewhere.
- Legacy exes: on Windows run them directly. From WSL run them (and any .cmd build script)
  through `cmd.exe /c "cd /d <windows path> && <script>.cmd"` (use `wslpath -w` for paths).
  On Linux/macOS use wine.
- Python 3 is also needed for the helper scripts here; numpy for voice and sample analysis.
  Use the Python that will run the build (on WSL the Windows Python is usually simplest; a
  system-managed Linux Python may need a venv).
- The scripts in this skill's `scripts/` folder are self-contained. Refer to them by the
  skill's actual path, or copy the ones a song needs next to its build script.

## 2. Workflow

1. **Workspace**: one folder per song, copy the source in, and write a `build_<song>.cmd`
   (or `.sh`) that rebuilds everything from the source with a comment on every step saying
   *why*. Rerun the whole script after each change - many tools rename their inputs to
   `.old` backups and refuse to overwrite existing backups, so partial reruns break.
2. **Reconnaissance** (before converting): identify every part and its role.
   - MOD: `scripts/modinfo.py song.mod -positions`, then `scripts/sampletune.py song.mod`.
   - MIDI: list tracks/channels/programs/polyphony (see `references/sources.md`).
   - VGM: `vgm_id`, then import and `scripts/chanstats.py "prefix_*.60hz"`.
   - SID/NSF: render long (240s), find one pass - `tools/nesloop -cut` for NSF (exact frame
     repeat), `scripts/findloop.py` for SID.
3. **Import** with the right options (`references/sources.md`): force drums to noise at
   fixed rates, tune samples to their true pitch, mute voice samples to render separately.
4. **Arrange** to the chip's channel count (`references/chips.md`): keep melody, bass, and
   the most characteristic third part; merge parts that never overlap; cut doublings.
5. **Clean up**: fold out-of-range notes, smooth jittery volumes, fix flicker, resolve
   unisons, balance levels (`references/techniques.md`).
6. **Prepare**: `prepare4SN` / `prepare4AY` / `prepare4SID` -> one prepared file.
7. **Verify** with `scripts/checkpsg.py` (flicker, unisons, section levels) and
   `scripts/notes.py` (melody matches the source). Report numbers, not impressions.
8. **Hand over**: tell the user what was kept/cut and why, anything uncertain, and give a
   copy-paste testPlayer command with their real path, e.g.
   `python <vgmcomp2>\tools\testPlayer.py -sn song.snpsg` (legacy:
   `<vgmcomp2>\Release\testPlayer.exe`; `-ay` for AY; testPlayer has no SID mode; the
   Python version can also write `-wav out.wav`). testPlayer plays tool output only - not .wav files. For a long song, offer a
   trimmed copy of the prepared file starting at the section under review.
9. **Iterate** on the user's listening feedback. You can measure but you cannot hear; their
   ears are the judge. Turn each complaint into a measurement, fix the cause, re-verify.

## 3. Baseline rules

Keep to these; when a song misbehaves, reach for `references/lessons.md` (symptom -> what to
try). Depth and reasons are in `references/techniques.md`. Goal: the best sounding SN version,
not the most mathematically exact one - and expect several tries per song.

- **Judge every song on its own.** Decide which parts lead and which back, the music's
  character (soft vs heavy changes the choices), and what to keep, overlap, merge or drop.
- **SN tone channels are identical - allocate, don't assign roles.** Each part on each source
  channel is a stream; row by row rank the sounding streams (melody first, then bass, then the
  rest; louder first within a part), merge same-note unisons into the higher-ranked one, give
  the top three a free tone channel (a stream keeps its channel while it plays; a held note
  stays against a same-part challenger unless that is clearly louder, and a 1-2 row newcomer
  never pushes it out - otherwise crossing chord notes swap every row). A simple
  source (3 note channels + drums) maps straight across the same way. Fixed roles only for a
  reason - the compressor packs across channels, so they rarely save much.
- **A merged unison is still heard.** The tone channels are identical: one channel playing a
  frequency is enough to hear it (two in unison only change the level slightly, by their random
  phase - unpredictable). Merging a same-note doubling never makes a note go missing. When the
  user hears a note fade or vanish, check its volume first (the level detector misreads some
  samples - see lessons), not merges or octaves.
- **A quiet note is still a note.** Discard only fully muted rows. Volume thresholds belong to
  trimming start/end silence and to losing a conflict when no channel is free. Quiet notes may
  take a free channel; they never lead.
- **Play doublings and echoes when a channel is free** - they are filler, never main; skip
  them only when they would flicker in and out.
- **Keep the programmed levels.** Melody on top; backing as the source mixed it (a module's
  own mix can still put the bass over the lead - then balance). Voices at their programmed
  level (they are often impacts or exclamations; watch the range they play in). No ducking.
- **Tune by whole octaves.** A non-octave tuning only when the note data (`tunecheck.py`) and
  a measured pitch agree. A recorded chord sample plays one note on the chip, chosen by music
  theory - usually its third (the root usually doubles the bass), never just its loudest partial.
- **Octaves change the feel.** Move a line only when it doesn't fit (below the SN floor A2,
  above C6) - by whole line or whole pattern, not note by note. When a move collides with
  another part ask whether the line is needed; if it is and there's room, keep it, and a small
  synth detune (`scalepitch` 0.996-1.004) lets two parts share notes.
- **It must sound musical.** No 1-2 row holes or blips, no note hopping channels mid-note, no
  held note dropping out for a frame and coming back (unless the composition does it) - check
  every build for them; fills only into real rests.
- **voice2psg is for voices** - it doesn't render music well; select notes and drums instead.
- **Drums to noise** at fixed rates (16 / 32 / 64), well under the tones, every hit decaying.
- **Samples are best effort.** Classify each (tone, drum, drum loop, voice); list the uncertain
  ones in the hand-over. Voices and loops render separately (`voice2psg`, `drums2noise`,
  `splicevoice`): the newest audible voice wins, a silent one doesn't count.
- **A change request on one song is an option for that song,** not a new rule. A lesson goes
  into `lessons.md` only after the user approves the result.
- **Size**: trim silence at both ends; cut repeated pattern positions to fit a limit.

## 4. Reference files

- `references/sources.md` - per source type: MOD, MIDI, VGM chips, SID, NSF, voice samples.
- `references/chips.md` - SN, AY and SID targets: ranges, noise, volume, prepare tool quirks.
- `references/lessons.md` - exceptions: symptom -> what to try, when the baseline isn't enough.
- `references/techniques.md` - techniques in depth, with the reasons.
- `references/tools.md` - toolchain command reference and gotchas.

## 5. Scripts (in `scripts/`)

Levels: `balance.py` (perceived-prominence balance; run before rest fills).
Analysis: `modinfo.py`, `sampletune.py`, `tunecheck.py`, `chanstats.py`, `instlevels.py`, `findloop.py`,
`detunetest.py`, `checkpsg.py`, `notes.py`.
Editing (each keeps a `.old` backup): `foldoctave.py`, `newestwins.py`, `scalesection.py`,
`truncrows.py`.
Sources: `nsf2vgm.py` (NSF -> VGM for vgm_nes2psg), `extractvoice.py` + `voice2psg_proto.py`
+ `drums2noise_proto.py` + `splicevoice.py` (MOD voices and drum loops). In current vgmcomp2
versions nsf2vgm, voice2psg and drums2noise are in `tools/` - prefer those; the copies here
are for older installs.
Each script's header comment explains its usage.
