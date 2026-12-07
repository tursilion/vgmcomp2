# Sources

## Contents
- MOD / tracker formats (mod2psg)
- MIDI (midi2psg.py)
- VGM / VGZ (vgm_*2psg)
- C64 SID (sid2psg)
- NES NSF (nsf2vgm.py + vgm_nes2psg)
- Voice samples and drum loops inside MODs

## MOD / tracker formats (mod2psg)

mod2psg plays the module through libmodplug and samples each channel 60 times a second.
Each MOD channel becomes `_tonNN` (pitched instruments) and `_noiNN` (noise instruments,
numbered after the tones), so a 4 channel MOD can give 8 files.

Reconnaissance:
- `modinfo.py song.mod -positions` - samples, which instrument plays on which channel,
  per-order-position instrument table with start rows (60hz), effects used.
- `sampletune.py song.mod` - real pitch of each sample and suggested `-tuneins`.
- Instrument names often say what they are ("bassdrum", "snare", "Sp..." for speech) - but
  verify from the sample data: a "440THICK-BK" turned out to be a kick drum (pitch falling
  150->60Hz over 7 frames); a "kraftsmatter" was a 3-frame tick.
- Classify unpitched samples as noise: low YIN confidence, envelope-only, or a pitch that
  drops fast (kick). Compare frame RMS and zero-crossing rate over the first ~10 frames.
- Old MODs converted with older tools may carry a `DRUMS$xxxxxxxx` sample-name tag (MSB =
  sample 1). It was a human estimate - use it as a hint only.

Import options that matter:
- `-forcenoise <n>` / `-forcetone <n>`: ONE instrument per flag - repeat the flag. (The
  manual says comma lists; the code uses atoi, so `5,6,7` silently means just 5.)
- `-forcefreq <ins> <16|32|64>`: fixed SN noise rate per drum (16 high ... 64 low).
- `-tuneins <ins> <factor>`: counter multiplier (2.0 = octave down, 0.5 = octave up).
- `-volins <ins> <factor>`: per instrument volume; 0 mutes (use for voices/loops rendered
  separately). Changing any -volins changes the auto volume scale - pin it with `-vol`
  (read "Calculated volume scale" from a plain run first).
- Effects (portamento, vibrato, arpeggio, volume slides, speed/tempo changes) are played by
  libmodplug, so they come through automatically.

Common MOD traits:
- Stereo doubling: the same notes on two channels (Amiga stereo width) -> cleardupes.
- Alternating melodies across two channels -> newestwins.py (see techniques).
- Chord samples (one sample = a whole chord): one channel can only play one pitch - use the
  root at the chord's real pitch; check peaks to find it.
- Sustained 4-voice chords in the middle register: one voice must go - keep melody and bass
  first, then the most characteristic voice.

## MIDI (midi2psg.py, in vgmcomp2 `tools/` - older installs: the `midi2psg` folder)

Recent versions of midi2psg (check for `-partpoly` in its usage text): parts are split by
(track, MIDI channel); channel 10 is drums (GM note -> noise rate, retrigger flags); notes
get envelopes by GM family (plucked decays, sustained holds); CC7/CC11/pitch bend applied;
each note keeps its output slot; one global tempo map; program, CC7, CC11 and pitch bend
are per MIDI channel, taken from whichever track sends them (XG/GS files often set every
channel's program from a setup track - versions before 2026-12 read them per track, so those
parts came out as decaying pianos at default volume). Older versions treated tracks as
channels, mis-detected drums, ignored tempo changes on other tracks and gave every note
the same piano-like decay - if the user has an old one, say so.

- `-poly <n>` (default 3) slots per part; `-partpoly <track> <n>` per track. Use 1 for
  melodic lines whose notes overlap (legato) - otherwise phrases spill into a second slot
  file that you'd drop, and notes go missing.
- Chord parts need enough slots: the summary says "N notes stole a slot" when a part holds
  more notes than -poly - give that track `-partpoly <track> <its max polyphony>` or the
  melody on top of the chords loses notes.
- `-partdecay <track> <scale>`: plucked/struck GM families decay (piano 1.2s time constant) -
  a piano or harp MELODY's long notes fade to nothing ("parts of the melody are missing").
  0.3 for that track keeps them; the global decay_scale would also change the drums.
- Loops: sequences often play the song twice or three times. Find the repeat with
  `scripts/findloop.py` on the imported channels (exact for MIDI) and keep one pass
  (loop start + period rows, `truncrows.py`) - otherwise a 100s song runs 300s.
- Duplicate files: fan collections often hold the same sequence twice with other
  instruments (identical notes; on the SN it would sound the same). Compare note sets by beat
  position before converting both.
- The summary lists which part/instrument went to which file - read it before arranging.

Reconnaissance with mido: per (track, channel) part - program, note count, range, maximum
polyphony, how often active per section, and pairwise unison/octave relations (a part that
mostly doubles another at the octave is a cut candidate).

Arranging MIDI: decide by role. Typical keeps: melody (merge parts that never overlap, e.g.
piano + FX taking over the melody), bass/bass figure, and the most characteristic rhythm or
harmony part. Chord parts -> `arp3tones` into one channel (3-note arpeggio), mixed low, or
used to fill rests under another part with `underlaytones`. Sub-bass doublings, sustained
string pads that duplicate stabs, reverse cymbals etc. are cut.

- A note keeps its slot for its life, so in a chord part (strings, organ, piano, a melody
  doubled in thirds) the top note wanders between the slot files. Take one voice across them
  with `pickvoice.py` (top note = the melody line, `-low` = the bass under the chords) rather
  than one slot file. It also works across PARTS: a melody that passes between two
  instruments, always the higher one, is the top note of both.
- Orchestral sequences often hand the melody between instruments by section (piano ->
  oboe -> organ): chain them into the melody channel with `underlaytones -minrest 6` in
  priority order, each filling only the others' real rests.
  Do the same for the backing channels, not just the melody: the part chosen for the middle
  or bass channel often rests for whole sections (intro, breakdown) while other parts carry
  the backing - a listener hears "only one voice playing". After a build, list every rest of
  4s+ per channel and check which unused parts play there.
- A choir or organ playing chords alone (no separate parts): top, `pickvoice -rank 2` and
  `-low` give three voices from the one part.
- GM basses sit at E1-G1, two octaves under the SN floor. Shift the line as many whole
  octaves as it needs (one shift + folding the rest breaks its contour everywhere). Raised two
  octaves it often lands on the chord or riff parts; with no drums in the song, `bass2noise`
  keeps it deep instead (periodic noise is ~12dB quieter - `-volscale` about 2.8).

## VGM / VGZ

`vgm_id file.vgz` lists chips. Then the matching importer: `vgm_psg2psg` (SN), `vgm_ay2psg`,
`vgm_nes2psg`, `vgm_gb2psg`, `vgm_md2psg` (Genesis YM2612 + SN), `vgm_pokey2psg`.
- Genesis: FM channels first (ton00-05), DAC if used, then the PSG tones and noise. Skipped
  (empty) channels don't get a number, so check the importer's "Writing channel N as" lines
  (don't use -q the first time). Channel levels mislead in both directions - FM basses loud,
  PSG and leads quiet - balance by perceived prominence (techniques).
  - DAC drums (0x67 data blocks + 0x80-0x8f writes, e.g. Sonic 1's FM6): import with
    `vgm_md2psg -dacnoise` - each tick's DAC brightness (zero crossings/s of what was really
    played) picks the noise rate (kick ~450/s and toms/timpani ~650-1200/s -> 64, snare
    ~3900/s -> 32) and every hit retriggers (pcm seek, sound after a silent tick, or a level
    jump - VGM optimizers drop seeks when samples follow on in the bank). Without it the DAC
    is level-only at one rate. Versions before 2026-12 read the unsigned DAC data as signed,
    so every DAC hit's volume curve came out inverted (rising instead of decaying).
  - PSG noise imports without retrigger flags: find hits by sound after silence or a jump
    in level when shaping/decaying the noise, and set the retrigger flag on them.
  - Drums may be all FM (no DAC: check for 0x67 data blocks / 0x80-0x8f writes). FM drum
    channels show pitch sweeps (a hit starting near C4-E3 falling an octave+ in ~15 rows),
    many big pitch steps and fast decays; fixed-pitch percussive channels are hats/snares.
    `fixsnnoise` maps by raw counter, which is meaningless for FM tones - use
    `fmdrums2noise`: it maps each hit by its starting pitch (high start = snare 32, low =
    kick 64, `-fixed 16` for fixed-pitch channels), sets the retrigger flag on each hit and
    gives it a short decay (FM release tails would hiss). One FM channel can be a tone part in
    one section and the drums in another - mute its noise outside the drum section.
  - FM noise effects: a channel playing far below audible pitch (the importer clips it to
    0xfff, and warns "clipping bass") is a rumble/whoosh, not a note. Don't mute 0xfff rows
    blindly - a whole intro can vanish. Make them white noise at a custom shift (e.g. 0x1ff,
    tracked off tone 3 when it's free) following the FM volume.
  - PSG noise tracking tone 3 imports as a custom shift (e.g. 15). Snap it to the nearest
    fixed rate (16/32/64) unless the tracking matters: otherwise prepare4SN steals tone 3 for
    the noise frequency and juggles the other tones between channels on every noise row.
  - FM key-off/on retriggers leave 1-2 row dips to silence (real in the data - the importer
    emulates release - but heard as hiccups on the SN) - `despeckle -bridge 2` (techniques,
    flicker). Some drivers cut every note to silence for one frame before its release
    (Sunsoft: carrier TL written near-silent for a frame, then a TL fade) - same fix.
  - FM pitch and the carrier multiplier: a voice is heard at its base frequency times the
    carrier operator's MUL, which the importer ignores by default - Sonic's chord voices (MUL
    x4) imported two octaves low ("way too low"). `vgm_md2psg -carriermul` applies the octave
    part of the loudest carrier's MUL. Use it per channel (import twice, pick per part) and
    check by section: a patch change on the same channel can make it wrong - Green Hill's FM4
    pad was right with it, but its later rising line (a new x4 patch) came out at G6-C7 where
    the base pitch G4-C5 is what sounds right. Non-octave MULs (x3/x5/x6) are not applied.
  - Re-struck notes: a driver that keys the same note off and on within a frame restarts the
    FM attack (heard as a tap - Thunder Force IV's "Tan Tan Ta Ta Ta Tan"), but the attack is
    instant so the per-frame volume barely moves and repeats blur into one long note.
    `vgm_md2psg -retrig` dips the re-struck row to 25% (off->on key transitions only - some
    drivers rewrite key-on every frame). Non-zero, so despeckle -bridge leaves it alone.
  - Large VGMs: vgm_md2psg used to read at most 1MB of (decompressed) VGM and silently cut a
    long song short (a 2:28 ending imported as 98s). Fixed in the Python tools 2026-12; on
    older versions compare the imported length with the pack's listed time.
  - Sunsoft driver layout (Batman): no DAC; one FM channel plays the drums (low kick ~D1/E1,
    E4 "pew" sweeps); the PSG noise adds swept snares (tone-3 tracking at very high rates,
    imports as custom shifts 6-0x1f -> fixsnnoise); bass often doubled at the octave on two
    FM channels; chords spread over three FM channels with the PSG doubling them an octave
    up with vibrato.
  - Echo/delay pairs (same line 7-20 rows later), unison doubles and octave doubles are
    common: find them by lagged note matching before choosing parts. The PSG part is often a
    distinct arpeggio or counter line written for the SN - a good third part.
- NES: squares, triangle, noise, DMC. The DMC is often a sampled bass (Sunsoft) - keep it;
  its level jitters (smooth if it flickers). Triangle may be fills or bass.
- Parts written natively for an SN (Genesis/SMS PSG) need little more than levels.
- Bass below the SN floor via `bass2noise` (periodic noise tracking tone 3): true pitch and a
  thick buzzy bass, but it shares the noise channel with the drums (bass drops out on every
  hit - only worth it when drums are sparse), tone 3 must hold the pitch silently, only the
  notes below A2 move (a line crossing A2 switches timbre each time), and it assumes the TI's
  15-bit noise register (a 16-bit SN is about a semitone off). It fixed a sour spot where an
  octave-raised bass turned a major 7th under the melody into a minor 2nd.
  Periodic noise is a narrow pulse (high for one step in 15): at the same volume it is about
  12dB quieter than a square, and its strong overtones give it a buzzy, tinny edge. Use
  `bass2noise -volscale 2.5-3` so the bass doesn't vanish, and avoid it for a bass that sounds
  through the whole song - on Sonic's Special Stage the constant buzz read as "exceptionally
  high tinny notes", and on Star Light (a pure, ringing tune) it was too buzzy too; a shifted
  tone bass fit better. Pack with `vgmcomp2 -forcechan 2` (tone 3 carries the pitch, silently).

## C64 SID (sid2psg)

`sid2psg -len <seconds> file.sid` - the length is mandatory and unknown: render ~240s, run
`findloop.py` on the tone files, then rerender just past one pass and `truncrows.py` all
channels to intro + one loop. The header says PAL/NTSC; sid2psg runs the player at true
speed, sampled into 60hz rows (so loops don't repeat row-exact - findloop allows for this).
- 3 voices -> ton00-02, plus each voice's noise-waveform frames as noi03-05. Voice 3 often
  plays bass AND drums (switches to noise between notes) - its noise goes to the SN noise
  channel; bass gaps during hits are authentic.
- SID bass goes far below the SN floor; voices often meet on passing notes (detune).

## NES NSF (nsf2vgm.py + vgm_nes2psg)

`nsf2vgm.py` (vgmcomp2 `tools/`, or this skill's `scripts/` for older installs) emulates the 6502 (bankswitching,
NTSC/PAL, DMC sample blocks) and writes an NES VGM: `python nsf2vgm.py -track 1 -len 240
song.nsf out.vgm`, then `vgm_nes2psg out.vgm`. Find the loop as for SID. Expansion audio
(VRC6, FDS, ...) is reported and ignored.

## Voice samples and drum loops inside MODs

mod2psg renders a speech sample as one fixed pitch with an envelope - a monotone buzz. Better:
1. Mute them in mod2psg (`-volins <n> 0`).
2. `extractvoice.py song.mod voice <ins,list>` - a WAV per (instrument, period) used, at the
   rate the MOD plays it (pitch and speed come out right).
3. Voices: `voice2psg.py -channels 2 -mode lpc -noise v05_226.wav` (LPC formant
   tracking: channels follow F1/F2, snapped to the speaker's harmonics; consonants as noise).
   The old C `voice2psg.exe` picks the loudest FFT bins - both channels often land on the
   same peak and swap order every frame; the Python version (formerly `voice2psg_proto.py`)
   is clearly more intelligible.
4. Drum loops / breakbeats (a long sample retriggered every bar, envelope full of dips,
   aperiodic): `drums2noise.py v04_190.wav` - per frame kick/snare/hat classification
   to noise rates 64/32/16 with retrigger flags.
5. `splicevoice.py song.mod voice <rows> <ins,list> <peak> <prefix>` places each phrase at its
   trigger rows, honours MOD volume commands and note cutoffs (stutters work), louder voice
   wins on overlap. Outputs `<prefix>_ton00/01` and `_noi02`.
6. Put the voice tracks on channels where the music is quiet during speech (check with
   chanstats); underlay the music under them; merge voice noise into the noise channel.
Check timing alignment (splice frame vs a mod2psg drum onset) before trusting it.
