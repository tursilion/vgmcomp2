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
- **Two samples of one line clash** -> they can be recorded at an exact interval apart (a bass
  pair a minor third apart, both measured to 2 cents) - tune the second to the first.
- **A part rendered through voice2psg (a recorded guitar phrase) clashes with the tone parts** ->
  voice2psg outputs the module's true pitch; tone parts converted "as written" may sit in another
  frame. Put the tone parts at true pitch too. (One case; the song was later dropped as too rough.)

## Octaves and register
- **"It changes octave here"** -> per-note folding broke the contour; shift the whole line or
  fold by tracker pattern (`foldoctave.py -spans`).
- **A bass bouncing octaves dips under A2** -> fold by pattern, not note.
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
- **An echo steals the lead's held note** -> cleardupes plain (first channel keeps the note),
  not `-newest`.
- **A sequenced bass loses its strikes under a held pad** -> cleardupes bass first, without
  `-keep`.
- **The echo flickers in and out** -> it is filler; drop it where it can't hold.

## Arrangement and allocation
- **Notes drop while a channel sits empty** -> free allocation (any part, any channel); check
  coverage of every source channel per section.
- **A cross-fade between two channels doesn't come across** -> keep both fading notes on their
  own channels; don't let a new part take one while a channel is free.
- **An alternating melody (notes ring into each other on two channels)** -> `newestwins.py`
  before cleardupes.
- **A quiet counter-line flickers inside the lead** -> give it its own part; it never leads.
- **The melody rests and a backing part carries the tune alone** -> the top-ranked sounding
  part gets the melody's level.

## Levels
- **A riff alone fades to near silence** (decaying / echoing samples) -> compress that part
  toward its level (once in 250+ songs - not a rule).
- **"Static" on sampled notes** -> `smoothvolume -notes -window 9`.
- **Backing fights the lead** -> lower it; perceived level, not raw (`balance.py`).

## Samples and voices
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
- **Two voice clips overlap and garble** -> newest audible wins (`splicevoice -newest`); a
  badly converted clip in a busy spot -> drop it there (`-drop`).
- **An echo of a voice (silent trigger raised later)** -> the silent copy doesn't count until it
  is audible.
- **A voice much louder than the rest** -> lower that song's voice (an option for that song).
- **A voice fights a loud riff** -> duck the riff under it in that section (one song).
