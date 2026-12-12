# Lessons - try these when a song isn't working

The baseline rules (SKILL.md section 3) come first. These are exceptions learned on real songs:
each is a symptom the user heard and what fixed it. Try one, rebuild, let the user listen. Details
and reasons are in `techniques.md` and `sources.md`.

## Pitch and tuning
- **A part sounds out of tune / sour against the others** -> check the sample's tuning with
  `tunecheck.py` (note data) and `sampletune.py` / `-tunereport` (measured). Use a non-octave
  factor only when both agree (seen: a fourth, a minor third, a tritone). A pitch-class profile
  of the sample (strongest notes at the written C) confirms it, and names the chord in a chord
  sample. Measured tunings alone have put a lead a semitone sharp.
- **A held note sounds sour most of the time ("it's always the C#3")** -> a bass sample recorded
  on another note: the written bass sits a fixed interval off the chord roots (a minor third
  over them), and the sample's profile and sampletune both name that note (A, not C). Tune it
  to sound the roots; check with the interval classes between the final tone lines.
- **Two samples of one line clash** -> they can be recorded at an exact interval apart (a bass
  pair a minor third apart, both measured to 2 cents) - tune the second to the first.
- **A part rendered through voice2psg (a recorded guitar phrase) clashes with the tone parts** ->
  voice2psg outputs the module's true pitch; tone parts converted "as written" may sit in another
  frame. Put the tone parts at true pitch too. (One case; the song was later dropped as too rough.)

## Octaves and register
- **"It changes octave here"** -> per-note folding broke the contour; shift the whole line or
  fold by tracker pattern (`foldoctave.py -spans`).
- **A one-off note sounds "overly high and out of place"** -> a chord stab played as its third
  landed an octave over the line it sits in. Pick the octave next to the surrounding notes,
  not the sample's own register. Same for any shift: a low sequence that suddenly jumps high
  only sometimes works - check the neighbours.
- **A lead "jumps all over the place" / parts of the main line raised** -> only the phrases
  over the C6 ceiling were folded, so the line flips octaves bar to bar. Octave moves must cover
  the whole sequence: bar in octave 3, next in 4, then back to 3 usually breaks it. Weigh every
  option first - shift the whole line, fold by pattern, or lift the ceiling (`fmin`) when the song
  can take it (a bright chip lead at A5-F6 did).
- **A bass far under the floor that no octave move fits** (one octave up still folds a quarter of
  its notes, two lands in the lead) -> transpose the WHOLE song by the few semitones that put the
  octave-up bass's lowest note on A2 (a chip tune went up a major third, lead to G6 with `fmin`).
  Every interval and contour stays intact. Weighed against: folding note by note, clamping (wrong
  notes), `bass2noise` (buzzes through the whole song).
- **A bass bouncing octaves dips under A2** -> fold by pattern, not note.
- **One bass sample shared by a set of arrangements reaches C#1-G1** -> per song, transpose the
  whole song by the semitones that put the one-octave-up bass on A2 (a tone to a tritone), or move
  a narrow bass two octaves - weigh it against where the leads end up (raise `fmin` a little if a
  lead then reaches D6). Folding it by position left every song with uneven moves.
- **Every fold of a very low part breaks something** (folding a bass's low notes flattens its octave
  bounce; folding by pattern splits a sequence that alternates channels) -> check whether the
  part fits WHOLE one more octave up (organ, synth and bass two octaves up in one rock/organ medley
  fit C#3-A#5 with nothing folded), even if the bass then sits near the lead in places.
- **A line is shrill** (centred above A5) -> down an octave, unless that lands on another part;
  then keep it high and soft.
- **A moved bass lands on the melody and mutes it** -> don't move the bass as a whole; fold its
  outliers, or let the free allocation keep both.
- **A deep drone under the floor** -> raising it 2-3 octaves makes it ring over everything;
  leave it out if the user doesn't hear it as a part.

## Unisons and doublings
- **A held note swells and vanishes** -> two channels 1-2 counts apart: merge the doubling
  (`cleardupes -tol 2 -minrun 3`), never nudge a count. Two parts that must both play the same
  notes -> a small synth detune (`scalepitch` 0.996-1.004) on one.
- **A note falls into another part's held note and is heard as a drop, not a note** -> two
  things: the strike needs a deep dip (-18dB) and must start at its peak level (a -12dB dip into
  the measured attack ramp was inaudible); and when the texture goes from two notes to one (a riff
  note landing on the bass's pitch), the ear hears a voice vanish - keep it two notes: a power-
  chord sample also plays its FIFTH as a last-ranked part (convert.py `ptranspose`), so the riff
  stays a chord. It improved the whole riff, not just the collisions.
- **Repeated same-pitch strikes (a chugging bass) run into one held note** -> `mod2psg -restrike`
  + `smoothvolume -notes -restrike`.
- **An echo steals the lead's held note** -> cleardupes plain (first channel keeps the note),
  not `-newest`.
- **A sequenced bass loses its strikes under a held pad** -> cleardupes bass first, without
  `-keep`.
- **The echo flickers in and out** -> it is filler; drop it where it can't hold.
- **A riff guitar doubles the bass note for note** (power chord and chugs on the bass's notes) ->
  put the guitar an octave over the bass instead of letting the two merge into one line.

## Arrangement and allocation
- **Notes drop while a channel sits empty** -> free allocation (any part, any channel); check
  coverage of every source channel per section.
- **A cross-fade between two channels doesn't come across** -> keep both fading notes on their
  own channels; don't let a new part take one while a channel is free.
- **An alternating melody (notes ring into each other on two channels)** -> `newestwins.py`
  before cleardupes.
- **A quiet counter-line flickers inside the lead** -> give it its own part; it never leads.
- **A big multichannel arrangement (IT, 10-16 channels) sounds "all over the place"** -> decide
  roles by MODULE CHANNEL, not by sample: samples move between melody, chords and pads from one
  channel to the next. Find the melody channel, the chord channels (top voice leads - convert.py
  `ptop`) and the bass channel, and pin melody and bass to their own SN channels (`ppin`). A melody
  can also move channel section by section - check which channel carries it per position.
- **"Notes briefly interrupted by other notes"** -> list the output rows where a tone goes p -> q -> p
  within 4 rows while no source part does: each one is the arranger's doing. Seen causes: a fading
  chord's voices crossing the quiet threshold a row apart and swapping the channel; a bend passing
  through another part's exact pitch merging it for a moment and handing its channel to the next
  voice (convert.py's allocator now keeps both held - new builds only); a counter-line moved an
  octave down so its trill's lower note merged into the bass's held note; an octave copy of the
  lead filling a staccato bass's gaps. Fix the cause, then re-run the check.
- **The melody rests and a backing part carries the tune alone** -> the top-ranked sounding
  part gets the melody's level.

## Chip tunes and converted NSFs
- **A NES-style MOD sounds mixed up (a backing part drops in and out, notes re-trigger)** -> map
  it straight: each module channel on its own SN channel (pulses, triangle, noise), no allocation,
  no fills, no doubling clean-up - the slight shimmer of two channels on one note was intended.
  Check the high fold honours the song's ceiling (a phrase folded below it was heard as a part
  dropping in).
- **A NES cover spans five octaves** (triangle bass at E1, pulses past C6; mapped straight, the
  bass clamped to the floor = wrong notes, pulses folded note by note) -> transpose the whole song
  so the triangle, one octave up, lands on A2, and let the pulses reach A6 (`fmin` 64) - measure
  the out-of-range share per shift and pick the smallest (four covers: 0.1-8% left to fold). Keep
  one part per NES channel pinned to its SN tone (convert.py `ppin`, `pdetune` 1.0 so pulse
  unisons don't merge): unpinned, pulse 2 hopped onto the triangle's tone in its rests (1-2 row
  holes), and tuned noise moved triangle notes off tone 2.
- **Echoes louder than the notes they echo** (NSF -> MOD) -> one effect per MOD cell: the note
  cut took the echo's volume slot, so it played at the sample's full volume. Give it half its
  strike's volume (convert.py `echovol` finds them all - fixing one sample's missed another's).
- **A high note holds at the end / stray B7 pings** -> period-28 notes with no instrument are the
  NES muting a channel (an inaudible frequency): patch them to a volume cut (`cells`).
- **Two drum sounds come out as one** -> the noise sample plays at two pitches: pitched noise
  (`drums {ins: 'tuned'}` + tune) so each lands on its own fixed rate.

## Roles
- **"The lead is too soft"** -> first check WHICH part is the lead, per instrument and module
  channel: list each channel's notes where the user hears it. A figure repeating the same few notes
  is background; a melody starting where the user says is the lead - often the quietest channel in
  the module. One sample can be lead on one channel and pads (or bass) on another: give each role
  its own part (convert.py part spec {'ins': [...], 'ch': [...]}). Level tweaks and decay
  compression before the roles are right changed nothing (TF3 Seiren).
- **A part's notes jump channels while ringing** (bells over three module channels) -> rank that
  part by newest strike, not volume, and cap its channels (`newest`, `pmax`): the oldest ringing
  note is the one replaced (Agony's round robin, inside the allocator).
- **A line keeps getting cut by a drum on its module channel** (the bass drum shares the bass's
  channel - a deep thump on the Amiga, a hole on the SN) -> bridge the gaps (`pbridge`).

## Levels
- **A note fades and drops out, "muddy then gone", where the music doesn't fade** -> check the
  sample: one-cycle waveforms swapped every row without a new note (a pulse-width sweep, duty
  93% -> 50%) measure quieter as the pulse narrows. Take their level from the module's channel
  volume (`mod2psg -chanvol ins,list`). (Chased as merges, octaves and detunes first - the
  volume was the cause.)
- **A riff alone fades to near silence** (decaying / echoing samples) -> compress that part
  toward its level (once in 250+ songs - not a rule).
- **"Static" on sampled notes** -> `smoothvolume -notes -window 9`.
- **Backing fights the lead** -> lower it; perceived level, not raw (`balance.py`).

## Samples and voices
- **The same song as IT and S3M** -> an IT instrument that maps one sample per octave measures
  inconsistently (samples an octave apart came out scattered); build from the S3M, whose plain
  samples measured an octave apart each.
- **A "drum" plays note sequences** (falling volume steps, melodic runs) -> it may be an echo
  voice or a pitched synth drum: synth drums are often fills or backup and matter. A pitch-
  shifting synth tom -> tuned white noise ~3 octaves over its note (convert.py drums
  {ins: 'tuned'}); the frequency rides on the third tone channel (hardware) - move held notes
  off it first. A chord-sample echo -> a tone (its third).
- **A "hit" is really a voice** (a chord of hits on all channels at once, a "cry") -> voice2psg.
  Numbers can't always tell; the user's ear decides.
- **A drumbeat sliced into a sequence of samples** (one per beat, same note) -> drum loop
  (`drums2noise`), even when the slices are smooth and pitched.
- **A whole record sampled in slices, nothing else playing** -> voice2psg on all three channels
  plus noise (`splicevoice -tones 3`).
- **The samples are clips of a whole record (beat, music and vocals mixed) under a few tone parts**
  -> neither works: as drum loops nearly all of it is missing, through voice2psg on 2-3 channels
  it is unintelligible. Expect to drop the song (one case; build once so the user can hear).
- **Two voice clips overlap and garble** -> newest audible wins (`splicevoice -newest`); a
  badly converted clip in a busy spot -> drop it there (`-drop`).
- **An echo of a voice (silent trigger raised later)** -> the silent copy doesn't count until it
  is audible.
- **Voice clips are random chirps** -> they were rendered on one tone channel (+ noise) to save
  space: unintelligible. Clips always get at least two tone channels plus noise - comprehension is
  the point, and the one music channel left under a (louder) clip slips by. Cut elsewhere instead.
- **A voice much louder than the rest** -> lower that song's voice (an option for that song).
- **A voice fights a loud riff** -> duck the riff under it in that section (one song).
