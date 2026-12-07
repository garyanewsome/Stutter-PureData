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
    h.msg("setup", 200, 50, f"; pd dsp 1; stut-bpm 120; stut-div 8; stut-dry 0 {setup}")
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
        self.assertLess(gap, 0.001)
        # and that slice is the input just before the hold, with a fade at each end of it
        ratio = (length * 1000 / RATE) / 4
        best = None
        for t0 in range(RATE - 200, RATE + 200):
            span = range(int(1.1 * RATE), int(1.6 * RATE), 7)
            error = rms([y[n] - x[t0 - length + (n - t0) % length] * window(((n - t0) % length) / length, ratio) for n in span])
            if best is None or error < best[0]:
                best = (error, t0)
        self.assertLess(best[0], 0.01, f"best start {best[1]}")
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
            self.assertLess(gap, 0.002, f"1/{division} at {bpm} BPM")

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
            if max(abs(y[n] - y[n + length]) for n in range(start, start + 9000, 3)) < 0.002:
                return length
        return None

    def test_random_mode_picks_among_the_enabled_lengths(self):
        lengths = {0: 24000, 1: 12000, 2: 6000, 3: 3000}
        holds = 12
        events = [(10, "stut-random 1; stut-en 0 0; stut-en 3 0")]  # only 1/8 and 1/16
        for h in range(holds):
            events += [(1000 + h * 1000, "stut-hold 1"), (1700 + h * 1000, "stut-hold 0")]
        seconds = 1 + holds + 1
        y = render(noise(seconds), events, seconds)
        seen = [self.period_of(y, int((1.1 + h) * RATE), lengths.values()) for h in range(holds)]
        self.assertTrue(set(seen) <= {12000, 6000}, seen)
        self.assertEqual(set(seen), {12000, 6000}, f"random mode should use both: {seen}")

    def test_fixed_mode_ignores_the_enabled_set(self):
        events = [(10, "stut-random 0; stut-en 1 0")]  # 1/8 "disabled", but fixed mode still uses it
        for h in range(3):
            events += [(1000 + h * 1000, "stut-hold 1"), (1700 + h * 1000, "stut-hold 0")]
        y = render(noise(5), events, 5)
        seen = {self.period_of(y, int((1.1 + h) * RATE), [24000, 12000, 6000, 3000]) for h in range(3)}
        self.assertEqual(seen, {12000})

    def test_random_with_nothing_enabled_keeps_the_fixed_length(self):
        events = [(10, "stut-random 1; stut-en 0 0; stut-en 1 0; stut-en 2 0; stut-en 3 0"), (1000, "stut-hold 1"), (1700, "stut-hold 0")]
        y = render(noise(3), events, 3)
        self.assertEqual(self.period_of(y, int(1.1 * RATE), [24000, 12000, 6000, 3000]), 12000)


@unittest.skipUnless(os.path.exists(PD), "Pd isn't installed")
class WrapperTests(unittest.TestCase):
    def test_the_plugdata_patch_opens_without_errors(self):
        """Opens stutter.pd with no sound card and checks Pd reports no broken boxes."""
        result = subprocess.run(
            [PD, "-stderr", "-nogui", "-noaudio", "-batch", "-r", str(RATE), "-path", str(ROOT / "patches"),
             "-send", "pd quit", "-open", str(ROOT / "patches" / "stutter.pd")],
            capture_output=True, timeout=60, text=True,
        )
        log = result.stdout + result.stderr
        for problem in ("couldn't create", "error", "failed", "bad "):
            self.assertNotIn(problem, log.lower(), log)


if __name__ == "__main__":
    unittest.main()
