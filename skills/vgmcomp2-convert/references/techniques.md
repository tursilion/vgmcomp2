# Techniques

## Contents
- Measuring sample tuning
- Quiet second lines in a top-note pick
- Size limits
- Octaves and the chip floor
- Unisons: combine or detune
- Alternating melodies and monophonic merges
- Reducing parts to the chip's channels
- Flicker and jittery volume
- Levels and balance
- Arpeggios
- Drums and noise
- Lengthless songs and silence
- Verifying and reporting

## Measuring sample tuning

mod2psg maps MOD periods straight to SN counters, assuming each sample sounds ~259Hz (C4) at
period 428. Real samples were recorded at any pitch: measured examples include whole octaves
off (common), a tritone off, a sample tuned to E instead of C (factor 1.571), and bass/pad
samples 2-3 octaves off. Left alone, parts end up in the wrong octaves relative to each other
and some are off-key.

`sampletune.py` measures the fundamental (YIN) and spectral peaks. Watch for:
- Subharmonic lock: YIN can report an octave (or two) below the true fundamental - the script
  flags when the strongest peak is an integer multiple. Trust the peak structure.
- Chord samples: several strong peaks (root, third, fifth). Use the root.
- Exact ratios beat rounded semitones: most samples in a module are off by similar amounts
  (e.g. all 15-25 cents flat), so exact factors keep them in tune with each other and with
  the original as heard.
Confirm afterwards with `notes.py` (the cents column shows consistent offsets across parts).
- First ask whether a non-octave tuning is needed at all: the composer tuned the samples
  against the note data by ear, so as written they are in tune with each other. Use
  `tunecheck.py` - only when the note data fits a transposition clearly better AND the
  measured pitch agrees, tune to another note; otherwise round to whole octaves. (A lead tuned
  to its measured +112 cents was a semitone sharp - 90% consonant as written, 35% as tuned.)
- tunecheck's reference channel can mislead: when it mixes several samples (one of them off
  itself) or the instrument shares that channel, score the instrument against one confirmed
  part at a time, with that part's own correction applied. Two samples of one line (two bass
  samples alternating on a channel) measured +-2 cents each and an exact musical interval
  apart (a minor third + octave) are strong evidence - confirm with the note data against the
  other parts (+3 semitones beat as written against every part) and tune.
- A chord stab written on one note can't be tested on note data: use its measured root when
  the pitch tracker (voice2psg on the extracted sample) shows the same note.
- Two measurements that disagree by 5-15 cents (sampletune vs `mod2psg -tunereport`): check
  the parts against each other in the result (cents off equal temperament per channel, or
  between two channels on the same rows). A tiny looped waveform (a 128-sample loop) has an
  exact pitch, rate / loop length - use it as the reference. In one tune the audio measure put
  the lead 12 cents under sampletune; the lead sat 10-30 cents flat of the bass ("really out of
  tune"); sampletune's values put both within 0-5 cents.

## Quiet second lines in a top-note pick

(Only when picking voices at all - when a module's lines fit the chip they can map straight,
see SKILL.md, and such a line keeps its own channel.) A module often plays a counter-melody with the lead's own sound at low volume (volume commands,
or a sample whose default volume is 20) on another channel. A top-note pick across the lead's
channels grabs its notes whenever they sound, and as they decay around the pick's -minvol (16)
they flicker in and out of the lead ("the high notes drop in and out"). Look at the note peak
volumes per channel: a channel whose notes all peak far under the lead's is that line. Give it
its own part (the third part, with the chords in its rests, picked with a low -minvol so its
decays hold, raised to the part level and above the chords) and use it as a fill in the lead's
rests where it carries the tune. Keep the part holding it from a whole-octave move made for its
other material - it would then play an octave over its own copy in the lead's rests.

## Size limits

When a target has a size limit, cut whole pattern positions (module boundaries keep the
rhythm): first positions repeating an earlier pattern, then near-repeats (85%+ of the cells in
the music channels the same as an earlier pattern - variations of a section). Bridge 1-2 row
holes at the splices (`despeckle -bridge 2` after cutting).

## Octaves and the chip floor

SN can't go below ~109Hz. Choices for a low line:
- Shift the whole line up an octave (tuneins/scalepitch 0.5): keeps the contour, octave
  jumps and bass feel. Best when much of the line is low or it jumps octaves.
- Fold only the outliers (`foldoctave.py`): best when most notes already fit, or when a
  whole-line shift would land the bass on top of another part's register (a bass moved onto
  a riff's C4 gave thousands of unisons and stopped sounding like a bass - keep it low and
  fold). Fold by phrase (`foldoctave.py 0x3ff -min 107 -phrase 8`): a run of notes with no
  8-row rest moves up as a whole when it fits under the ceiling, so a melody dipping under A2
  (G2 F2 G2 A2 in a phrase around A#3) keeps its shape - folded note by note, those few notes
  jumped an octave and sounded out of place. Notes still out of range fold singly.
  Add `-leap 7`: only the notes joined to the out-of-range ones by steps under a fifth move,
  ending at a leap (which the move makes smaller). Without it, a lead that plays for minutes
  with no 8-row rest is one phrase, and one low note moved the whole lead up an octave. Use the
  same options for notes over the ceiling (`foldoctave.py 0xffff -min 107 -phrase 8 -leap 7`):
  a high lead climbing over B5 then comes down a phrase at a time, not a note at a time.
- Fold by pattern (`foldoctave.py 0x3ff -min 107 -spans a-b,c-d,...` with the module's
  order-position rows from `modinfo.py -positions`): each span moves by whole octaves as a
  unit when it all fits. For a bass bouncing octaves with no rest (A2 A3 A2 A3...) phrase
  folding can't help (one phrase = the whole song; with -leap every octave jump splits it, so
  only the low notes move and the bounce flattens to repeated notes). By pattern, the bounce
  keeps its shape and only the patterns that dip under the floor move. Check how many spans
  moved: when nearly all do, just import the line an octave higher.
- Two parts in unison under the floor (a guitar doubling the bass riff): moving both by the
  same octaves keeps them in unison and the dupe pass mutes the bass. Import the upper part an
  octave higher than the bass ends up (`-tuneins` factor halved per octave) so the riff sits an
  octave over the bass.
- `cliptones` clamps to the limit = wrong pitch. Avoid - EXCEPT for a bass with only a few
  short, infrequent notes below the floor: the ear doesn't hear a low bass note's exact pitch,
  so clipping those few beats moving the whole line (rule used: up to 15% of its sounding rows).
  Do not clip a frequent note (a G2 root clipped to A2 on every bar is a wrong harmony).
- Move a bass two octaves only when one is not even close (40%+ of it still under the floor
  after one octave - GM basses sit at E1-G1); one octave plus folding the rest mixes registers.
- Count **contour breaks** before choosing: folding only the notes below A2 (counter 0x3ff)
  turns every step that crosses A2 into a leap of a 7th or more (A2 -> G2 becomes A2 -> G3),
  heard as "the bass changes octave here". A whole-line shift has none. Rule that worked on a
  Genesis soundtrack: shift the whole line when folding gives 5+ breaks and the shift does not
  pile the line onto the other parts (unison rows with them at most ~3x the fold's + 300);
  otherwise fold and accept the few breaks. Never let "fewer unisons" alone overrule a
  shift - that is exactly what produced an audible octave jump. (Unisons from a shift are
  handled by cleardupes; a line buried under thousands of them is the real reason to fold.)
The top end: an SN counter step is ~1731*0.5/counter cents, so above ~C7 (counter < 53) notes
are 15-30 cents off - a bell part at A#6-A#7 sounded plainly out of tune. A line whose median is
above ~A5 is also shrill as a square (a MIDI flute/strings melody at C6 was "too high pitched"):
move it down an octave (and its octave-below doubling with it, or they merge), and fold the
notes from C6 up down an octave (`foldoctave.py 0xffff -min 107`) - the user's rule: octave 6
and above (testPlayer's names) should be avoided where possible, they rarely sound good. A
whistle folded down from octave 6 was still piercing at A#5-B5 - take 4-5dB off notes above A5.
Fold again after any later octave move (a bass moved up two octaves took melody notes that
shared its channel to F#6). A part filling another line's rests
belongs in that line's register: move it by whole octaves to the octave nearest the line.
Do octave folds BEFORE unison removal, so folded notes are checked too.

## Unisons: combine or detune

Which channel keeps a doubled note matters as much as merging it:
- Plain (no flag): the first channel keeps every doubled note at the louder volume - right
  for an echo channel (a quiet copy of the lead a few rows later). With `-newest` each echo
  strike took over the lead's still-held note at the echo's level (the lead dipped).
- `-newest`: short notes struck over a held note on the same pitch (a bass under held chord
  samples) keep their attacks.
- `-keep`: a drone held by several parts stays on one channel.
- A part that only doubles another's roots (a sub note under an octave-bouncing bass) and has
  no free register on the chip (under the floor, an octave up inside the bass, two up inside
  the lead - 1405 collisions) is better left out than chopped by the merge.

Two channels on the same - or NEARLY the same - counter interfere audibly: square waves 1-2
counts apart drift slowly in and out of phase, so a held note swells and vanishes over
seconds (a 1-count difference at D3 is ~2 cents: a ~5 second cancel cycle). Decide per case:
- Real doubling (both play the same notes - stereo doubles, an echo channel landing on the
  melody's note, a part doubling the melody, FM and PSG copies of a line): merge it with
  `cleardupes -tol 2 -minrun 3 a b` - b is muted where the notes match (within 2 counts:
  FM and PSG tunings differ by a count or two) for 3+ rows, and a gets the louder volume per
  row, so b's attacks survive when they are louder. Short identical notes are doublings too -
  merge them at any length; nothing is lost because the note still plays on a. Add `-keep`
  (current versions): the note stays on whichever channel was already playing it, and moves
  over entirely when that channel stops - without it a drone held by several parts hops
  between channels as they come and go (heard, and it compresses worse). Order
  matters: the first file keeps its notes - make that the more important part. Run it between
  every pair of the final parts (0-1, 0-2, 1-2).
  -keep has a catch: a held pad or chug on the bass's roots wins every note the bass strikes
  while it holds, so a sequenced bass loses its strikes (1000+ rows on a Jarre-style sequence
  under a string pad, and on a rhythm guitar chugging the bass's roots). When both have to
  move up into the same SN register (the floor leaves no room for an octave between them),
  run that pair bass first without -keep (`cleardupes ... bass third`): the third part rests
  on the doubled notes, the bass keeps its rhythm.
- Vibrato is not a duplicate: a vibrato note sweeping across a steady note on the same
  pitch is a deliberate (chorus-like) sound - keep both when the channel can be spared.
  That is what `-minrun 3` protects (the crossing only matches for 1-2 rows at a time).
- Never "fix" a held doubling by nudging one channel a count or two - that IS the slow
  cancel. And never detune a whole channel ~1% (0.988/1.012, 20 cents) to dodge unisons:
  every note of the part is then audibly out of tune with the melody (heard immediately).
- Passing coincidences (arpeggio steps, staccato stabs, a bass landing on a chord tone,
  voices meeting on passing notes): cleardupes would punch holes in every arpeggio cycle or
  stab rhythm. Detune instead - `detunetest.py` finds a factor (typically 0.996-1.004, at most
  0.992-1.008, i.e. 7-14 cents) with zero exact and few 1-count unisons; apply with
  `scalepitch`. Fold it into an octave shift when there is one (0.5 x 1.004 = 0.502) - a
  pitch-shifted bass meeting chord tones is the case where a small detune sounds good.
- 1-2 count near misses that come from the samples' own tuning differences also beat in the
  original - leave them.
Check segment lengths to tell the cases apart: many short (<=4 row) segments = coincidence;
regular 8+ row segments = doubling.

## Alternating melodies and monophonic merges

- MOD composers often alternate one melody between two channels so each note rings into the
  next. Symptom: neither channel alone matches the tune; note-change counts are high on both;
  a later section's lead (interval n-grams via notes.py) matches neither. Fix:
  `newestwins.py a b` (most recently struck note wins) BEFORE cleardupes. A fixed-priority
  `underlaytones` drops every other note.
- MIDI legato lines: `midi2psg -partpoly <track> 1`.
- `underlaytones a b` (b has priority) is right for parts that take turns (melody handed
  from piano to an FX instrument, a part that only plays in the intro filling rests).

## Reducing parts to the chip's channels

Choosing the melody: the busiest/loudest line is not always what the ear hears as the main
part. A channel of rapid notes (a fast figure, a sequenced riff) is usually background; the
slower singable line over it is the melody. Pick by role, and let the user's ear overrule.
The melody choice matters doubly because the balance step keys everything to it.

Bring back "pop": after the 3 parts are chosen, compare each dropped part against the kept
ones over time (per 1-2s: note onsets and level). Look for
- a dropped part that gets busy/loud in a section where a kept part goes nearly idle -> swap
  it in for that section only (snap the boundaries to note starts);
- kept parts silent for long stretches (intros before a part enters, gaps between phrases) ->
  underlay a dropped part into those rests (6+ rows). Echo channels (the melody delayed
  7-20 rows) are great here: in the melody's gaps they bring back the original's delay feel;
  clear rows where the echo lands on the melody's own note (compare notes, not counters - FM
  and PSG tunings differ by a count or two) and drop leftover 1-2 row scraps;
- harmony/chord voices filling the melody's rests add depth.

Identify roles first (chanstats.py pairwise unison/octave stats, per-section activity,
note-change counts). Keep melody, bass, then the most characteristic third part. Typical
cuts: octave-doubling sub-basses, echo copies (same line delayed), stereo doubles, sustained
pads that duplicate a rhythmic part's notes, a part that is always covered by another.
Typical merges: parts that never overlap (underlay), chord parts into an arpeggio
(`arp3tones`), intro-only parts filling another channel's rests. Explain each cut to the
user - they may want a different choice.

## Flicker and jittery volume

A single row of silence between sounding rows, or on/off alternation, sounds like jitter -
usually envelope tails crossing the chip's quietest step, or a volume misread.
- `smoothvolume -notes` on every tone line of a sampled source (mod2psg): it measures each
  row's volume from the rendered sample, and the level ripples row to row (badly on sampled
  basses, pads and guitar chords - 44 25 27 42 20 on one held note). The user hears it as
  noisy, sampled-sounding tones. -notes averages 5 rows within each note only: rests stay
  silent, attacks and re-strikes are kept, vibrato counts as one note. The plain 3-row mode
  (older versions) smears across note changes and gives rests volume - it then needs
  `mutetones -SN` (re-mute rows with frequency 0; it also mutes notes under the SN floor, so
  only after octave moves). Then `despeckle` (mutes lone rows, fills single-row gaps with the
  same note on both sides).
- A single silent row between two separate notes is articulation, not flicker - leave it -
  except for FM sources. There, a 1-2 row dip to silence/near-silence between notes is a
  key-off/on retrigger. vgm_md2psg emulates the YM2612 envelopes including release (volume is
  the envelope level at the end of each tick), so the dip is real: a fast release runs out
  before the next key-on. Still, on the SN it is heard as a "hiccup"/"frame drop" (Genesis
  melody and bass lines had dozens): the once-per-frame sampling rounds a few ms of silence
  up to a whole frame, the SN cuts/restarts with no attack or release ramp, and the parts that
  covered the gap in the original (echo channels) are usually cut. Some drivers do it on
  purpose: the Sunsoft Genesis driver ends every note by writing the carrier TL to near
  silence for exactly one frame, then fades it with TL writes - note -> one row of 0 ->
  quiet tail. The importer is right (the register log shows it); a drop to zero is soft on FM
  but a harsh click on the SN square wave. Bridge them with `despeckle -bridge 2` (holds the
  previous note at 70%, then 50% for a second row) on every FM-sourced tone channel BEFORE
  cleardupes (a bridged row can land on another part's note), then a plain `despeckle`
  after the merges for the scraps they leave. PSG-sourced rests are written articulation -
  leave them, even if 1-3 rows.
- Staccato that sounds long in the original: many drivers release instantly (RR=15 - Sonic's
  bass and PSG stabs are 5-6 rows on, 7-30 off, and the emulation is right). The original
  sounds sustained because pads on other channels ring under the gaps - fill those pads into
  the staccato part's real rests (`underlaytones -minrest 6`) rather than lengthening notes.
- Fills into rests: only into real rests. `underlaytones -minrest 6 src part` - a quiet
  note or release tail is not a rest, and filling short gaps drops fragments of the other
  part between notes (heard as blips/dropouts).
- Verify on the prepared file: zero 1-2 row holes and zero lone 1-2 row blips per channel,
  zero steady (both pitches constant) same-note runs of 3+ rows between channels.

## Levels and balance

**Balance by perceived prominence, not raw level.** This is the single biggest quality step
after choosing the parts (on a full Genesis soundtrack the user called the difference "a world
of difference"). Raw or peak-normalized levels leave backing parts at about the melody's level,
and on a 3-voice square-wave chip anything near the lead's level fights it for attention -
the tune stops reading as "melody plus accompaniment". Imported levels mislead in both
directions: FM basses import far louder than the leads, PSG parts far quieter.
- Melody on top; third part about 6dB under it, bass about 3dB under it - in *perceived*
  terms. Correct each part's raw level difference to the melody for how the ear hears it:
  - register: +1.2dB per octave above the melody (clamp +-5). Higher parts stand out; low
    SN squares read thin, so a bass may sit numerically closer to the melody than a harmony.
  - busyness: +1.5dB when a part has clearly more note onsets than the melody (arps, fast
    figures pull attention even when quiet).
  - sustain: +1dB when a part sounds clearly more of the time than the melody (pads mask).
- Only cut backing; never push it up more than ~2dB, even if it measures quiet.
- Then normalize the whole song on the melody's own average (about 185 linear = attenuation
  1-2), not on the peak - one accent shouldn't make the song quiet. Cap peaks at 255.
- Measure each part on its own notes. If rests were filled with material from other parts,
  the fill rows dilute the averages and the levels come out wrong.
- `scripts/balance.py melody third bass` does all of this. Expect cuts of 4-10dB on third
  parts and 3-12dB on basses. If a song turns thin, change the targets (`-targets -5,-2`).

- mod2psg's volume detector tracks peak-to-peak per wave cycle and misreads rippled waveforms
  (bass synths, FM basses, pads) as very quiet and jittery. Recent mod2psg versions remove DC
  offset first; older ones also read off-centre samples as near silent. Measure per
  instrument with `instlevels.py`, boost with `-volins`, pin `-vol`, then smooth.
- Check levels per section (`checkpsg.py`), not just overall - users notice a buried lead in
  one section or a quiet opening riff. Fix one section with `scalesection.py`; fix an
  instrument everywhere with -volins / scalevolume.
- VGM sources mix chips at different levels (Genesis PSG under FM) - rebalance channels.
- Boosted drums can clip into crunchy hits: cap with `clipmaxvol` halfway between the
  original peak and 255 rather than lowering all drums.
- Quiet build-ups (a part fading in) get buried by anything louder on top - check the
  first seconds specifically.

## Arpeggios

A 60Hz arpeggio sounds harsher and louder than a single note at the same volume. Mix arps
well below the parts around them (x0.4 was right once). Never cleardupes against an arp
channel; detune instead.

## Drums and noise

- SN: fixed noise rates 16/32/64. Kick 64, snare/clap 32, hats/cymbals/shakers 16, toms
  64/32. Merge all drum sources with `mergenoise` (louder wins); remember to rename the
  `.merge.old` backup between repeated merges into the same file.
- Drum hits that are a single row or separated by one silent row are authentic.
- FM drum channels (VGM): `fmdrums2noise [-split n] [-fixed rate] in_ton out_noi` - maps each
  hit by its starting pitch (above the split = snare 32, below = kick 64, `-fixed 16` for
  hat channels), retriggers and decays every hit. SID noise frames and PSG noise go through
  `fixsnnoise` (arbitrary rates -> nearest fixed rate). Limit an FM drum channel that also
  plays tones in another section by muting the rows outside its drum section.
- Noise level (tentative - from one soundtrack, needs more listening): SN noise held at a
  loud level is harsh. Keep drums well under what the source levels suggest, make every hit
  decay (the Sunsoft PSG snare holds its level ~10 rows; with hits every ~19 rows that was a
  wall of hiss), and judge in SN terms - map volumes through prepare4SN's table to
  attenuation steps (2dB each) rather than linear sample level. Mean noise amplitude at about
  40% of the mean tone amplitude, hit peaks around 150-170 linear, sat right there.

## Lengthless songs and silence

SID and NSF loop forever and have no length. Render 4 minutes, find the loop - `nesloop -cut`
for NSF and other frame-locked console rips (exact row repeat), `findloop.py` the tone files for
SID and MIDI - then keep intro + one loop (`truncrows.py`) so the song ends exactly at the loop point.
`trimsilence -minvol 16 <one channel>` removes silent rows from start/end of the whole song
(it finds all channels by prefix) - note the row shift if you reference row numbers later.
Do this for EVERY song, not only lengthless ones: VGM rips often end in seconds of dead air
or an inaudible fade tail. `-minvol 16` also trims rows where every channel is below SN
attenuation 13 (inaudible) - without it a "silent" tail at volume 1-15 survives.

## Verifying and reporting

After every build: `checkpsg.py` (no alternating runs, no exact unisons, sensible levels per
section) and `notes.py` (melody matches the source: compare note sequences or interval
patterns against the MIDI/MOD, or one section of the tune against another). Report what you
measured and what you can't know (you can't hear it). Give the testPlayer command. When the
user reports a problem, locate it in rows, inspect the raw files around it, find the cause,
and fix the cause - not just the symptom.

## Don't drop notes you can afford to play

Trackers spread concurrent parts over channels (cross-fading pads on two channels, a drone on a
third, background parts that only some sections have). After the main arrangement, wherever an
output tone rests (6+ rows), let it play a module channel's notes that no line is playing - the
same note in the same octave counts as played, an octave doubling does not (it is a part of its
own). Runs of 3+ rows only, no blips. User: "Try not to drop notes when you can afford to play
them ... mods often use multiple channels for concurrency." Missed this way: a cross-faded intro
reduced to one channel, a song's background music gone from one section on.

The SN's tones are identical - no tone has to belong to a role. Fixed roles (tone 0 = melody,
tone 2 = bass) were what dropped notes: a lead entering over one of two cross-fading pads while
another tone sat empty, a melody muted under a bass moved up onto it. Allocate instead: each part
on each module channel is a stream (tuned, outliers folded, at its part's level); row by row rank
the sounding streams (part priority - melody first - then louder), merge unisons (within ~20
cents, not a fixed count: 2 counts is 7 cents on a low bass, and a module's chorus doubling 13
cents apart flickered between one tone and two) into the higher-ranked one, give the top three a
tone. A stream keeps its tone while it plays; a new one
takes any free tone; a note drops only when three higher-ranked notes are sounding. When a held
note would lose its tone while another ends within 2 rows, cut that ending note's tail instead -
but a note bending or with vibrato is not ending (judge by the pitch staying within ~6%), and a
unison already merged is already sounding (swapping it in once doubled a note and dropped a
vibrato note for a row). A synth offset that lets two parts share notes is an instrument: detune the whole part
for the whole song (convert.py pdetune) and keep it out of unison merging - an offset only on the
colliding rows switches on and off.

### Chord samples with a free channel
A power-chord (root + fifth) or chord sample normally plays one chosen note. When a tone channel
is free for long stretches (measure rows free vs busy and how often it switches), add a second
chord tone as the lowest-ranked part - the fifth when the bass has the root. Smoke: the riff's
root kept merging into the bass (two notes -> one, heard as a drop); with its fifth the riff stayed
a chord and the whole riff sounded "much much better". CarTune stayed single-note - per song.
