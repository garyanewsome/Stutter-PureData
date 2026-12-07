# Stutter (working name)

Notes started 2026-11-27. A first working sketch exists as of 2026-12-06 (see README.md).

## Why
Interest in Pure Data comes from Jonny Greenwood's use of Max/MSP, especially the
live stutter effect. Gary owns a King of Gear glitch pedal built to mimic it, so
there is a real reference to compare against by ear.
Model: Mini Glitch. Per search summaries (unverified): its random mode copies the Max
patch, and it has a mute option for the dry signal. The Feral Glitch below is the
same maker's larger pedal.

## Decisions
- Software only. No hardware (Daisy etc.): no budget or time for it.
- Sketch in plugdata first. Likely port to JUCE if it is a keeper.
- Greenwood and the pedal are inspiration. The plugin gets its own name and branding.

## Planned behaviour (our design, not verified Greenwood settings)
1. Record input continuously into a circular buffer.
2. On a trigger (MIDI note or automation), repeat the last slice while held.
3. Slice lengths 1/4, 1/8, 1/16, 1/32 at a set or host tempo.
4. Short fades at loop seams to avoid clicks.
5. Release returns the dry signal.
6. Then: random length per trigger, fixed mode, optional dry mute.
7. Later ideas: reverse and pitched repeats, volume-threshold trigger.

## Tools
- Pure Data: free visual audio language by Miller Puckette, who also created Max.
- plugdata: friendlier Pd, runs standalone or as VST3/AU/CLAP/LV2. App is AGPL.
  Installs from a .pkg that needs an admin password (`brew install --cask plugdata`),
  so not installed by Claude. Vanilla Pd 0.57 is installed (`brew install --cask pd`)
  and is what the offline tests run on.
- hvcc: exports a subset of Pd to C++/VST3/CLAP (no AU or AAX listed). Compiler
  GPLv3, static runtime ISC. Check terms before any closed-source release.
- libpd: BSD library for embedding Pd; no plugin or UI of its own.
- Tempo: plugdata `[playhead]`, plugin version only; outlets verified from plugdata's source (see Status).

## Open questions
- Does hvcc support the buffer objects we need? Only matters for export.
- Reference recording: Gary to capture the Mini Glitch (pedal output, plus dry input
  on a second track if possible).
- How does the owned pedal behave: slice lengths, randomness, fades, dry handling?

## Research (2026-11-27)
Supported by what was read:
- Forum users describe live glitch-looping/stuttering; one hit clicks from loops
  without envelopes: https://cycling74.com/forums/jonny-greenwood
- Short buffered slices replayed at random, volume or chance triggered (second-hand):
  https://sebiik.github.io/community.axoloti.com.backup/t/radiohead-esque-glitch-patch/1931
- Feral Glitch emulates the patch: random and fixed modes, dry toggle (search summary):
  https://www.musicradar.com/news/recreate-jonny-greenwoods-randomised-stutter-effect-with-new-feral-glitch-pedal

Worth watching/reading by hand (content not read):
- https://www.youtube.com/watch?v=qruCD1K8qmo
- https://cycling74.com/articles/learning-how-to-stutter-to-good-effect (video tutorial)
- https://thekingofgear.com/post/25443456600/maxmsp (refused automated fetch)
- https://thekingofgear.com/jonny/computers (refused automated fetch)

Not confirmed: the per-song claims from the original search summary (only a passing
mention for "Go To Sleep"), and use of a MIDI foot controller.

## Cards
Board: `10 Development/Backlog.md` in the vault, prefix `Stutter:`.
A separate `TapeEcho:` idea could later become a second stage after the stutter.

## Status (2026-12-06)
- Sketch built: `patches/stutter_core.pd` (effect) and `patches/stutter.pd` (plugdata
  patch with MIDI trigger and controls). Verified offline with 10 tests: slice content,
  length for each note value and tempo, no clicks at the seams, dry returns on release,
  dry level, random and fixed modes. NOT yet heard by ear or opened in plugdata's GUI.
- Random mode (rebuilt 2026-12-06 after the first plugdata trial: a hold stuck on one length):
  the input is always recorded into a 9 s delay line; every pick replays the newest slice of
  the chosen length. While held, random mode re-picks after a random 1..max-repeats repeats
  (nothing between picks). Falls back to the fixed length if none is enabled.
- Auto toggle: no held note needed. Waits 0.5-4 s, "holds" 0.4-1.9 s with random re-picks,
  releases, repeats. Meant for a long solo with stutters at random times.
- Screen readouts show the length (ms) and 1/N it chose, for checking what you hear.
- A fixed-length hold longer than 9 s wears out its slice (delay line size).
- Decided 2026-12-06: no audio-file input; record the track, add the effect, bounce to a new track. Random picks use Pd's `[random]`, so they can't be repeated.
- Follow DAW tempo (added 2026-12-06): `stutter_tempo.pd` holds `[playhead]` and chooses stut-bpm (host BPM if Follow is on and BPM > 0, else the manual box). Outlets read from plugdata's own source (Resources/Patches/playhead.pd, same in v0.9.3-2 and main): 0 playing, 1 recording, 2 looping, 3 edittime, 4 framerate, 5 bpm, 6 lastbar, 7 timesig, 8 position; BPM is outlet 5 (float). Offline tests use a stand-in [playhead] fed by `; __playhead bpm N`, so the logic is tested but NOT the real object. Unverified (needs a DAW): that plugdata 0.9.3 really outputs bpm on load/when it changes (if only on change, switching Follow on before the host sends one uses manual until it does), what standalone sends (assumed nothing or 0), and the exact outlet-5 number in the installed build.
- Not done: measuring the pedal recordings.
- Design choice to revisit by ear: the slice is the last N ms *before* the trigger, and
  the loop starts at once with a 4 ms fade in. The pedal may differ (needs the recording).
