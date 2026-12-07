# Stutter (working name)

A buffer stutter in Pure Data: it records the input all the time, and while a
MIDI note is held it repeats the last slice (1/4 to 1/32 note at a set BPM),
then drops back to the live signal on release. Inspired by the effect Jonny
Greenwood gets in Max/MSP. See NOTES.md for the research and decisions.

## Use it
1. Install plugdata (`brew install --cask plugdata`, asks for your password).
2. In plugdata (standalone or as a plugin in your DAW) open `patches/stutter.pd`.
   Keep `stutter_core.pd` in the same folder.
3. Send it MIDI notes (a held note repeats) or click the Hold toggle.
   BPM and the slice length are the number box and the row of four boxes.
   Turn on Random length and pick which lengths it may use: while a note is held it keeps jumping between them. Max repeats sets how long it stays on one. Auto makes stutters happen on their own at random times (no note needed). The two number boxes show the length it chose.
   The slider is how much live signal stays under the repeat (0 = muted).

   Follow DAW tempo (plugin only): turn it on and the slice length uses the host's BPM (plugdata's `[playhead]`). The "BPM in use" box shows what the effect is using. If the host reports no tempo (standalone, or 0) it uses the manual BPM box. Keep `stutter_tempo.pd` next to the others.


Extra modes (bottom of the patch, all off by default):
- Reverse: the repeat plays backwards.
- Pitch: -24..+24 semitones (whammy-style), or click the octave row (-24 -12 0 +12 +24).
  The repeat keeps its length (the rhythm stays on the grid); a higher pitch reads a longer stretch of the past.
- Random pitch: each random re-pick also picks a pitch from the octave steps you leave ticked. The "Pitch now" box shows it.
- Volume trigger: a hold starts when the input gets louder than the threshold (dBFS) and ends when it stays below for 150 ms or after the max hold time.

Not yet compared against the pedal.

## How it works
`stutter_core.pd` is a delay line that feeds itself. While holding, the line's
input switches from the live signal to its own output read back one slice
length ago, so the last slice loops exactly. A short fade (4 ms) at each end
of the slice stops clicks at the loop point. `stutter_tempo.pd` picks the BPM (host or manual) and is the only sender of `stut-bpm`. Everything is controlled by
`[receive]` names (listed at the top of `tools/build_patches.py`).

## Build and test
The .pd files are written by `python3 tools/build_patches.py` (cables are made
by name, not by counting boxes). The tests render the patch offline through
Pd's batch mode (`brew install --cask pd`) and check the output sample by
sample: `python3 tests/test_core.py`.
