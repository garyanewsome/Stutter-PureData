"""Renders stutter_core.pd offline (Pd's batch mode, no sound card) over a
known noise signal and checks the output against what a slice repeat should be.

    python3 tests/test_core.py

Needs Pd installed (brew install --cask pd); skipped if it isn't."""

import array
import math
import os
import random
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys

sys.path.insert(0, str(ROOT / "tools"))
from pd import Patch  # noqa: E402

PD = os.environ.get("PD", "/Applications/Pd-0.57-0.app/Contents/Resources/bin/pd")
RATE = 48000


def write_wav(path, samples):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(array.array("h", (int(max(-1, min(1, s)) * 32767) for s in samples)).tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        raw = array.array("h", w.readframes(w.getnframes()))
    return [s / 32767 for s in raw]


def noise(seconds, seed=1):
    rng = random.Random(seed)
    return [rng.uniform(-0.5, 0.5) for _ in range(int(seconds * RATE))]


def render(source, events, seconds, patch="stutter_core", setup=""):
    """Runs `source` through the patch. `events` is [(ms, "receiver value"), ...]."""
    work = Path(tempfile.mkdtemp())
    write_wav(work / "in.wav", source)
    h = Patch("render", (600, 400))
    h.obj("fx", 20, 20, patch)
    h.obj("rd", 20, 60, "readsf~ 1")
    h.obj("wr", 20, 100, "writesf~ 1")
    h.obj("lb", 200, 20, "loadbang")
    h.obj("rdiv", 200, 300, "r stut-div-out")
    h.obj("pdiv", 200, 330, "print DIV")
    h.connect("rdiv", 0, "pdiv")
    h.obj("rpit", 200, 360, "r stut-pitch-out")
    h.obj("ppit", 200, 390, "print PITCH")
    h.connect("rpit", 0, "ppit")
    h.msg("setup", 200, 50, f"; pd dsp 1; stut-bpm 120; stut-div 8; stut-dry 0; stut-reps 4 {setup}")
    h.msg("open_out", 200, 100, f"open -bytes 2 {work}/out.wav")
    h.msg("start_out", 200, 130, "start")
    h.msg("open_in", 200, 160, f"open {work}/in.wav, start")
    h.connect("rd", 0, "fx")
    h.connect("fx", 0, "wr")
    for target in ("setup", "open_out"):
        h.connect("lb", 0, target)
    h.connect("open_out", 0, "wr")
    h.connect("lb", 0, "start_out")
    h.connect("start_out", 0, "wr")
    h.connect("lb", 0, "open_in")
    h.connect("open_in", 0, "rd")
    # the events, then stop the file (so it is finalised) and quit
    timeline = list(events) + [(seconds * 1000 + 100, None), (seconds * 1000 + 200, "pd quit")]
    for n, (ms, text) in enumerate(timeline):
        h.obj(f"d{n}", 400, 20 + n * 30, f"del {int(ms)}")
        h.connect("lb", 0, f"d{n}")
        if text is None:
            h.msg(f"m{n}", 500, 20 + n * 30, "stop")
            h.connect(f"d{n}", 0, f"m{n}")
            h.connect(f"m{n}", 0, "wr")
        else:
            h.msg(f"m{n}", 500, 20 + n * 30, f"; {text}")
            h.connect(f"d{n}", 0, f"m{n}")
    h.write(work / "render.pd")
    result = subprocess.run(
        [PD, "-nogui", "-noaudio", "-batch", "-r", str(RATE), "-path", str(ROOT / "patches"), "-open", str(work / "render.pd")],
        capture_output=True, timeout=120, text=True,
    )
    render.log = result.stdout + result.stderr
    try:
        out = read_wav(work / "out.wav")
    except Exception as exc:
        raise RuntimeError(f"no output ({exc}); Pd said: {result.stderr[-800:]}")
    shutil.rmtree(work, ignore_errors=True)
    return out


def window(phase, ratio):
    return min(1, phase * ratio) * min(1, (1 - phase) * ratio)


def rms(values):
    return math.sqrt(sum(v * v for v in values) / len(values))


@unittest.skipUnless(os.path.exists(PD), "Pd isn't installed")
class CoreTests(unittest.TestCase):
    def test_passes_the_signal_through_when_not_holding(self):
        x = noise(1.0)
        y = render(x, [], 1.0)
        self.assertGreaterEqual(len(y), len(x) - 128)
        self.assertLess(max(abs(a - b) for a, b in zip(x[:48000], y[:48000])), 0.001)

    def hold_render(self, setup="", length_ms=250, seconds=3.0, source=None):
        x = source or noise(seconds)
        y = render(x, [(1000, "stut-hold 1"), (2000, "stut-hold 0")], seconds, setup=setup)
        return x, y, int(RATE * length_ms / 1000)

    def test_holding_repeats_the_last_slice_at_the_note_length(self):
        x, y, length = self.hold_render()  # 1/8 note at 120 BPM = 250 ms
        # the same slice, over and over: periodic at exactly one slice length
        gap = max(abs(y[n] - y[n + length]) for n in range(int(1.05 * RATE), int(1.5 * RATE)))
        self.assertLess(gap, 0.01)
        # and that slice is the input just before the hold, with a fade at each end of it
        ratio = (length * 1000 / RATE) / 4
        best = None
        for t0 in range(RATE - 200, RATE + 200):
            span = range(int(1.1 * RATE), int(1.6 * RATE), 7)
            error = rms([y[n] - x[t0 - length + (n - t0) % length] * window(((n - t0) % length) / length, ratio) for n in span])
            if best is None or error < best[0]:
                best = (error, t0)
        self.assertLess(best[0], 0.02, f"best start {best[1]}")
        self.assertLess(abs(best[1] - RATE), 130)  # started when asked, to within a block or two

    def test_releasing_returns_the_live_signal(self):
        x, y, _ = self.hold_render()
        self.assertLess(max(abs(x[n] - y[n]) for n in range(int(2.05 * RATE), int(2.9 * RATE))), 0.001)

    def test_slice_length_follows_note_value_and_tempo(self):
        x = noise(3.0)
        for division, bpm, ms in ((16, 120, 125), (4, 120, 500), (8, 90, 333.333)):
            y = render(x, [(1000, "stut-hold 1"), (2000, "stut-hold 0")], 3.0, setup=f"; stut-bpm {bpm}; stut-div {division}")
            length = round(RATE * ms / 1000)
            gap = max(abs(y[n] - y[n + length]) for n in range(int(1.05 * RATE), int(1.95 * RATE) - length))
            self.assertLess(gap, 0.01, f"1/{division} at {bpm} BPM")

    def test_no_clicks_going_in_looping_or_coming_out(self):
        sine = [0.5 * math.sin(2 * math.pi * 220 * n / RATE) for n in range(3 * RATE)]
        x, y, _ = self.hold_render(source=sine)
        steepest_input = max(abs(sine[n] - sine[n - 1]) for n in range(1, len(sine)))
        steepest = max(abs(y[n] - y[n - 1]) for n in range(int(0.9 * RATE), int(2.2 * RATE)))
        self.assertLess(steepest, steepest_input * 1.5, f"{steepest} vs {steepest_input}")

    def test_dry_level_keeps_some_live_signal_under_the_repeat(self):
        x = noise(3.0)
        muted = render(x, [(1000, "stut-hold 1"), (2000, "stut-hold 0")], 3.0, setup="; stut-dry 0")
        kept = render(x, [(1000, "stut-hold 1"), (2000, "stut-hold 0")], 3.0, setup="; stut-dry 1")
        n0, n1 = int(1.2 * RATE), int(1.6 * RATE)
        under = [kept[n] - muted[n] for n in range(n0, n1)]
        live = [x[n] for n in range(n0, n1)]
        self.assertLess(rms([u - l for u, l in zip(under, live)]), 0.002)

    def period_of(self, y, start, candidates):
        """The shortest slice length (in samples) the output repeats at, from `start`.
        (A repeat at 6000 also repeats at 12000, so the shortest that fits wins.)"""
        for length in sorted(candidates):
            if max(abs(y[n] - y[n + length]) for n in range(start, start + 9000, 3)) < 0.01:
                return length
        return None

    def picks(self):
        return [int(float(line.split()[-1])) for line in render.log.splitlines() if line.startswith("DIV:")]

    def test_random_mode_keeps_picking_while_held_from_the_enabled_lengths(self):
        events = [(10, "stut-random 1; stut-reps 2; stut-en0 0; stut-en3 0"), (1000, "stut-hold 1"), (9000, "stut-hold 0")]
        y = render(noise(10), events, 10)  # only 1/8 and 1/16
        picks = self.picks()
        self.assertGreaterEqual(len(picks), 6, picks)  # many picks inside one hold
        self.assertTrue(set(picks[1:]) <= {8, 16}, picks)
        self.assertEqual(set(picks[1:]), {8, 16}, picks)
        # no silence while it jumps around
        quiet = [b for b in range(int(1.2 * 10), 85) if rms(y[b * 4800:(b + 1) * 4800]) < 0.02]
        self.assertEqual(quiet, [])

    def test_fixed_mode_ignores_the_enabled_set(self):
        events = [(10, "stut-random 0; stut-en1 0")]  # 1/8 "disabled", but fixed mode still uses it
        for h in range(3):
            events += [(1000 + h * 1000, "stut-hold 1"), (1700 + h * 1000, "stut-hold 0")]
        y = render(noise(5), events, 5)
        seen = {self.period_of(y, int((1.1 + h) * RATE), [24000, 12000, 6000, 3000]) for h in range(3)}
        self.assertEqual(seen, {12000})

    def test_random_with_nothing_enabled_keeps_the_fixed_length(self):
        events = [(10, "stut-random 1; stut-en0 0; stut-en1 0; stut-en2 0; stut-en3 0"), (1000, "stut-hold 1"), (1700, "stut-hold 0")]
        y = render(noise(3), events, 3)
        self.assertEqual(self.period_of(y, int(1.1 * RATE), [24000, 12000, 6000, 3000]), 12000)


def crossings_per_second(y, lo, hi):
    ups = sum(1 for n in range(lo, hi) if y[n - 1] < 0 <= y[n])
    return ups * RATE / (hi - lo)


@unittest.skipUnless(os.path.exists(PD), "Pd isn't installed")
class ExtraModeTests(unittest.TestCase):
    """Reverse and pitched repeats (both default off; the other tests cover that)."""

    LENGTH = 12000  # 1/8 note at 120 BPM

    def held(self, source, setup):
        return render(source, [(10, setup), (1000, "stut-hold 1"), (2000, "stut-hold 0")], 3.0)

    def best_start(self, y, expected, span):
        """The hold start (sample) at which expected(t0, j) best explains y[t0 + j]."""
        best = None
        for t0 in range(RATE - 200, RATE + 200):
            error = rms([y[t0 + j] - expected(t0, j) for j in span])
            if best is None or error < best[0]:
                best = (error, t0)
        return best

    def test_reverse_plays_the_slice_backwards_and_loops_at_the_slice_length(self):
        x = noise(3.0)
        y = self.held(x, "stut-rev 1")
        L = self.LENGTH
        gap = max(abs(y[n] - y[n + L]) for n in range(int(1.05 * RATE), int(1.5 * RATE)))
        self.assertLess(gap, 0.01)
        ratio = (L * 1000 / RATE) / 4
        # repeat 2 (j past the first slice) so the first repeat's start-up doesn't matter
        error, t0 = self.best_start(
            y, lambda t0, j: x[t0 - (j % L)] * window((j % L) / L, ratio), range(L + 600, 2 * L - 600, 7))
        self.assertLess(error, 0.02, f"best start {t0}")
        self.assertLess(abs(t0 - RATE), 130)

    def test_reverse_has_no_clicks_and_returns_to_live(self):
        sine = [0.5 * math.sin(2 * math.pi * 220 * n / RATE) for n in range(3 * RATE)]
        y = self.held(sine, "stut-rev 1")
        steepest_input = max(abs(sine[n] - sine[n - 1]) for n in range(1, len(sine)))
        steepest = max(abs(y[n] - y[n - 1]) for n in range(int(0.9 * RATE), int(2.2 * RATE)))
        self.assertLess(steepest, steepest_input * 1.5)
        x = noise(3.0)
        y = self.held(x, "stut-rev 1")
        self.assertLess(max(abs(x[n] - y[n]) for n in range(int(2.05 * RATE), int(2.9 * RATE))), 0.001)

    def test_pitch_shifts_the_repeat_frequency_by_the_expected_ratio(self):
        sine = [0.5 * math.sin(2 * math.pi * 440 * n / RATE) for n in range(3 * RATE)]
        for semitones in (-24, -12, -5, 0, 7, 12, 24):
            y = self.held(sine, f"stut-pitch {semitones}")
            got = crossings_per_second(y, int(1.1 * RATE), int(1.9 * RATE))
            want = 440 * 2 ** (semitones / 12)
            self.assertLess(abs(got / want - 1), 0.015, f"{semitones} st: {got:.1f} Hz vs {want:.1f}")

    def test_pitched_repeat_keeps_the_slice_length_and_reads_a_window_of_length_times_rate(self):
        x = noise(3.0)
        y = self.held(x, "stut-pitch 12")  # rate 2: reads the newest 500 ms, plays it in 250
        L = self.LENGTH
        gap = max(abs(y[n] - y[n + L]) for n in range(int(1.05 * RATE), int(1.5 * RATE)))
        self.assertLess(gap, 0.01)
        ratio = (L * 1000 / RATE) / 4
        error, t0 = self.best_start(
            y, lambda t0, j: x[t0 - 2 * L + 2 * (j % L)] * window((j % L) / L, ratio), range(L + 600, 2 * L - 600, 7))
        self.assertLess(error, 0.02, f"best start {t0}")

    def pitch_picks(self):
        return [int(float(line.split()[-1])) for line in render.log.splitlines() if line.startswith("PITCH:")]

    def test_octave_jumps_double_and_halve_the_frequency(self):
        sine = [0.5 * math.sin(2 * math.pi * 330 * n / RATE) for n in range(3 * RATE)]
        base = crossings_per_second(self.held(sine, "stut-pitch 0"), int(1.1 * RATE), int(1.9 * RATE))
        for semitones, factor in ((12, 2), (-12, 0.5), (24, 4), (-24, 0.25)):
            got = crossings_per_second(self.held(sine, f"stut-pitch {semitones}"), int(1.1 * RATE), int(1.9 * RATE))
            self.assertLess(abs(got / (base * factor) - 1), 0.015, f"{semitones}: {got} vs {base}")

    def test_random_pitch_picks_only_enabled_octave_steps(self):
        setup = "stut-random 1; stut-reps 2; stut-rpitch 1; stut-pen0 0; stut-pen2 0; stut-pen4 0"  # -12 and +12 only
        events = [(10, setup), (1000, "stut-hold 1"), (9000, "stut-hold 0")]
        render(noise(10), events, 10)
        picks = self.pitch_picks()
        self.assertGreaterEqual(len(picks), 6, picks)
        held = [p for p in picks if p != 0]  # (the 0 is the manual value announced when random is switched on)
        self.assertTrue(set(held) <= {-12, 12}, picks)
        self.assertEqual(set(held), {-12, 12}, picks)

    def test_random_pitch_plays_the_picked_pitch(self):
        sine = [0.5 * math.sin(2 * math.pi * 440 * n / RATE) for n in range(3 * RATE)]
        y = self.held(sine, "stut-rpitch 1; stut-pen0 0; stut-pen1 0; stut-pen2 0; stut-pen4 0")  # only +12
        got = crossings_per_second(y, int(1.1 * RATE), int(1.9 * RATE))
        self.assertLess(abs(got / 880 - 1), 0.015, got)

    def test_random_pitch_off_keeps_the_manual_pitch_and_turning_it_off_restores_it(self):
        sine = [0.5 * math.sin(2 * math.pi * 440 * n / RATE) for n in range(3 * RATE)]
        y = self.held(sine, "stut-pitch -12; stut-rpitch 1; stut-rpitch 0")
        got = crossings_per_second(y, int(1.1 * RATE), int(1.9 * RATE))
        self.assertLess(abs(got / 220 - 1), 0.015, got)

    def test_reverse_and_pitch_together(self):
        sine = [0.5 * math.sin(2 * math.pi * 440 * n / RATE) for n in range(3 * RATE)]
        y = self.held(sine, "stut-rev 1; stut-pitch 7")
        got = crossings_per_second(y, int(1.1 * RATE), int(1.9 * RATE))
        self.assertLess(abs(got / (440 * 2 ** (7 / 12)) - 1), 0.015, got)


@unittest.skipUnless(os.path.exists(PD), "Pd isn't installed")
class ThresholdTests(unittest.TestCase):
    """Volume-threshold trigger: quiet noise, then a loud burst."""

    def source(self, burst_end, seconds=4.0):
        rng = random.Random(3)
        x = []
        for n in range(int(seconds * RATE)):
            loud = RATE <= n < int(burst_end * RATE)
            x.append(rng.uniform(-0.5, 0.5) if loud else rng.uniform(-0.02, 0.02))
        return x

    def test_a_loud_burst_starts_a_hold_and_it_releases_when_the_level_falls(self):
        x = self.source(1.3)
        y = render(x, [(10, "stut-thron 1; stut-thr -25")], 4.0)
        # while the burst is playing the output is the repeated (quiet) lead-in, not the burst
        self.assertLess(rms(y[int(1.03 * RATE):int(1.12 * RATE)]), 0.04)
        self.assertGreater(rms(x[int(1.03 * RATE):int(1.12 * RATE)]), 0.2)
        # it started promptly: the burst's loud body is gone from the output by 1.03 s
        self.assertLess(max(abs(v) for v in y[int(1.05 * RATE):int(1.25 * RATE)]), 0.1)
        # and after the burst (plus the 150 ms release time) the live signal is back
        self.assertLess(max(abs(x[n] - y[n]) for n in range(int(1.7 * RATE), int(3.9 * RATE))), 0.001)

    def test_max_duration_ends_a_hold_and_it_does_not_retrigger_until_the_level_falls(self):
        x = self.source(3.5)  # loud from 1.0 to 3.5 s
        y = render(x, [(10, "stut-thron 1; stut-thr -25; stut-thrmax 500")], 4.0)
        self.assertLess(rms(y[int(1.03 * RATE):int(1.3 * RATE)]), 0.04)  # holding
        # released after ~0.5 s: live (loud) again, and it stays live while still loud
        self.assertLess(max(abs(x[n] - y[n]) for n in range(int(1.7 * RATE), int(3.4 * RATE))), 0.001)

    def test_off_by_default_and_when_below_the_threshold(self):
        x = self.source(1.3)
        y = render(x, [], 4.0)
        self.assertLess(max(abs(x[n] - y[n]) for n in range(0, len(x), 5)), 0.001)
        y = render(x, [(10, "stut-thron 1; stut-thr -3")], 4.0)  # burst RMS is about -11 dBFS
        self.assertLess(max(abs(x[n] - y[n]) for n in range(0, len(x), 5)), 0.001)

    def test_switching_it_off_during_a_hold_releases_it(self):
        x = self.source(3.5)
        y = render(x, [(10, "stut-thron 1; stut-thr -25"), (1500, "stut-thron 0")], 4.0)
        self.assertLess(max(abs(x[n] - y[n]) for n in range(int(1.7 * RATE), int(3.4 * RATE))), 0.001)


@unittest.skipUnless(os.path.exists(PD), "Pd isn't installed")
class AutoTests(unittest.TestCase):
    def test_auto_mode_stutters_now_and_then_over_a_long_input(self):
        seconds = 15
        x = noise(seconds)
        y = render(x, [(10, "stut-auto 1")], seconds)
        block = RATE // 10
        changed = []
        for b in range(len(x) // block - 1):
            lo = b * block
            diff = max(abs(y[n] - x[n]) for n in range(lo, lo + block, 7))
            changed.append(diff > 0.01)
        episodes = sum(1 for i, c in enumerate(changed) if c and (i == 0 or not changed[i - 1]))
        self.assertGreaterEqual(episodes, 2, changed)
        self.assertLess(sum(changed), len(changed) * 0.7, "it should be live most of the time")
        self.assertTrue(any(not c for c in changed))

    def test_auto_off_stays_live(self):
        x = noise(6)
        y = render(x, [(10, "stut-auto 1"), (20, "stut-auto 0")], 6)
        self.assertLess(max(abs(y[n] - x[n]) for n in range(0, len(x), 11)), 0.01)


@unittest.skipUnless(os.path.exists(PD), "Pd isn't installed")
class HoldOrTests(unittest.TestCase):
    def test_a_held_note_survives_the_automatic_release(self):
        x = noise(4)
        events = [(1000, "stut-hold 1"), (1500, "stut-hold-auto 1"), (2000, "stut-hold-auto 0"), (3000, "stut-hold 0")]
        y = render(x, events, 4)
        # still stuttering at 2.5 s (the note is held), live again after 3.2 s
        self.assertGreater(max(abs(y[n] - x[n]) for n in range(int(2.2 * RATE), int(2.9 * RATE), 5)), 0.05)
        self.assertLess(max(abs(y[n] - x[n]) for n in range(int(3.2 * RATE), int(3.9 * RATE), 5)), 0.01)


@unittest.skipUnless(os.path.exists(PD), "Pd isn't installed")
class WrapperTests(unittest.TestCase):
    def test_the_plugdata_patch_opens_without_errors(self):
        """Opens stutter.pd with no sound card and checks Pd reports no broken boxes."""
        stubs = playhead_stub_dir()
        result = subprocess.run(
            [PD, "-stderr", "-nogui", "-noaudio", "-batch", "-r", str(RATE), "-path", str(ROOT / "patches"),
             "-path", str(stubs), "-send", "pd quit", "-open", str(ROOT / "patches" / "stutter.pd")],
            capture_output=True, timeout=60, text=True,
        )
        log = result.stdout + result.stderr
        for problem in ("couldn't create", "error", "failed", "bad "):
            self.assertNotIn(problem, log.lower(), log)


def playhead_stub_dir():
    """Vanilla Pd has no [playhead] (it is a plugdata object, plugin builds only), so the tests
    put a stand-in on the path: same nine outlets, fed by `; __playhead <name> <value>`."""
    d = Path(tempfile.mkdtemp())
    p = Patch("playhead", (500, 200))
    p.obj("r", 20, 20, "r __playhead")
    p.obj("route", 20, 50, "route playing recording looping edittime framerate bpm lastbar timesig position")
    p.connect("r", 0, "route")
    for i in range(9):
        p.obj(f"o{i}", 20 + i * 40, 90, "outlet")
        p.connect("route", i, f"o{i}")
    p.write(d / "playhead.pd")
    return d


def run_tempo(steps):
    """Runs stutter_tempo.pd with the stand-in [playhead]. `steps` is [(ms, "receiver value"), ...];
    returns the BPM values stut-bpm carried, in order."""
    h = Patch("tempo_harness", (500, 400))
    h.obj("t", 20, 20, "stutter_tempo")
    h.obj("lb", 200, 20, "loadbang")
    h.obj("r", 200, 300, "r stut-bpm")
    h.obj("pr", 200, 330, "print BPM")
    h.connect("r", 0, "pr")
    for n, (ms, text) in enumerate(list(steps) + [(max(m for m, _ in steps) + 100, "pd quit")]):
        h.obj(f"d{n}", 300, 20 + n * 30, f"del {int(ms)}")
        h.msg(f"m{n}", 400, 20 + n * 30, f"; {text}")
        h.connect("lb", 0, f"d{n}")
        h.connect(f"d{n}", 0, f"m{n}")
    work = Path(tempfile.mkdtemp())
    h.write(work / "h.pd")
    result = subprocess.run(
        [PD, "-stderr", "-nogui", "-noaudio", "-batch", "-path", str(ROOT / "patches"),
         "-path", str(playhead_stub_dir()), "-open", str(work / "h.pd")],
        capture_output=True, timeout=60, text=True)
    log = result.stdout + result.stderr
    assert "couldn't create" not in log, log
    return [float(line.split(":")[1]) for line in log.splitlines() if line.startswith("BPM:")]


@unittest.skipUnless(os.path.exists(PD), "Pd isn't installed")
class TempoTests(unittest.TestCase):
    def test_manual_bpm_is_used_while_follow_is_off(self):
        self.assertEqual(run_tempo([(10, "stut-bpm-manual 100"), (20, "__playhead bpm 90")]),
                         [100, 100])  # the host change re-sends the manual value, harmlessly

    def test_follow_on_uses_the_host_tempo_and_tracks_changes(self):
        got = run_tempo([(10, "stut-bpm-manual 100"), (20, "stut-follow 1"), (30, "__playhead bpm 90"),
                         (40, "__playhead bpm 140.5")])
        self.assertEqual(got, [100, 100, 90, 140.5])

    def test_follow_off_returns_to_the_manual_bpm(self):
        got = run_tempo([(10, "stut-bpm-manual 100"), (20, "__playhead bpm 90"), (30, "stut-follow 1"),
                         (40, "stut-follow 0")])
        self.assertEqual(got, [100, 100, 90, 100])

    def test_no_host_tempo_falls_back_to_manual_and_manual_edits_are_ignored_while_following(self):
        got = run_tempo([(10, "stut-bpm-manual 100"), (20, "stut-follow 1"), (30, "__playhead bpm 0"),
                         (40, "stut-bpm-manual 110"), (50, "__playhead bpm 80"), (60, "stut-bpm-manual 120"),
                         (70, "__playhead bpm 0")])
        self.assertEqual(got, [100, 100, 100, 110, 80, 80, 120])


if __name__ == "__main__":
    unittest.main()
