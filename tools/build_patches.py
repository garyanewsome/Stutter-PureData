"""Writes patches/*.pd. Run: python3 tools/build_patches.py

The patches are generated so cables are made by name; the .pd files are
committed because that is what plugdata opens.

stutter_core.pd is the effect: a signal in, a signal out, and every control
arrives by [receive]:
  stut-hold  1 = repeat the last slice, 0 = back to the live signal (MIDI / Hold toggle)
  stut-hold-auto  same, from Auto and the volume trigger; the stutter holds while either is 1
  stut-bpm   tempo for the slice length
  stut-div   slice length as a note value: 4 = 1/4 note, 8 = 1/8, 16, 32
  stut-dry   how much live signal stays while holding (0 = none)
  stut-random  1 = random mode: pick a slice length at random from the enabled
             ones, and while held keep re-picking after a random 1..stut-reps
             repeats; 0 = fixed length (stut-div) until released
  stut-auto  1 = stutter on its own at random times (needs no held note)
  stut-reps  most repeats before random mode picks again
  stut-en0 .. stut-en3  1/0: may random mode pick 1/4, 1/8, 1/16, 1/32
  stut-rev   1 = repeats play backwards (default 0)
  stut-thron 1 = volume trigger on: a hold starts when the input level crosses above
             stut-thr (dBFS, RMS) and ends when it stays below for 150 ms or after
             stut-thrmax ms (default off)
  stut-pitch semitones -24..24, repeat playback rate 2^(st/12) (default 0)
  stut-rpitch 1 = every pick also chooses a pitch at random from the enabled octave
             steps (stut-pen0..4 = -24 -12 0 +12 +24, 1 = enabled, default all on);
             0 = the manual stut-pitch (default off)
Sends out also: stut-pitch-out (semitones now in use)
Sends out, for display: stut-len-out (slice ms) and stut-div-out (1/N).

stutter_tempo.pd decides which BPM the core gets (it is the only sender of
stut-bpm). Its inputs:
  stut-bpm-manual  the BPM number box in the wrapper (the fallback)
  stut-follow      1 = use the host tempo from plugdata's [playhead] when the
                   host reports one (> 0); otherwise the manual BPM is used
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from pd import Patch

OUT = pathlib.Path(__file__).resolve().parent.parent / "patches"
FADE_MS = 4  # fade at each end of the repeated slice, so the loop point doesn't click
GATE_MS = 5  # how quickly hold on/off cross-fades
BUFFER_MS = 3000
THR_WIN = 256  # env~ window (samples) for the volume trigger
THR_HOP = 128  # and how often it reports
PITCH_STEPS = (-24, -12, 0, 12, 24)  # the octave steps random pitch can pick
THR_REL_MS = 150  # input must stay below the threshold this long to release


BUF_MS = 9000  # ms of input kept. A fixed-length hold longer than this wears out its slice
_OLD = 0  # samples recorded: ~10.9 s at 48 kHz. A fixed-length hold longer than that wears out its slice


def core() -> Patch:
    p = Patch("stutter_core", (1000, 1000))
    p.comment("c1", 20, 10, "stutter_core: the live input is always being recorded into a table. A trigger picks a length, takes the newest slice of that length, and loops it. In random mode it re-picks after a random few repeats. Controls arrive by receive (tools/build_patches.py)")

    # ---- recording: always on (a delay line holding the last BUF_MS of input) -------
    p.obj("lb", 20, 50, "loadbang")
    p.obj("in", 20, 240, "inlet~")
    p.obj("rec", 20, 280, f"delwrite~ stut_buf {BUF_MS}")
    p.connect("in", 0, "rec")

    # ---- the trigger -----------------------------------------------------------
    # held = (manual: MIDI note or Hold toggle, on stut-hold) OR (automatic: Auto and the
    # volume trigger, on stut-hold-auto). Either one keeps the stutter going.
    p.obj("r_man", 300, 20, "r stut-hold")
    p.obj("r_aut", 400, 20, "r stut-hold-auto")
    p.obj("t_man", 300, 35, "t f f")
    p.obj("t_aut", 400, 35, "t f f")
    p.obj("or_a", 300, 45, "expr ($f1>0)||($f2>0)")
    p.obj("or_b", 400, 45, "expr ($f1>0)||($f2>0)")
    p.obj("r_hold", 340, 50, "change")
    p.connect("r_man", 0, "t_man")
    p.connect("t_man", 1, "or_b", 1)
    p.connect("t_man", 0, "or_a", 0)
    p.connect("r_aut", 0, "t_aut")
    p.connect("t_aut", 1, "or_a", 1)
    p.connect("t_aut", 0, "or_b", 0)
    p.connect("or_a", 0, "r_hold")
    p.connect("or_b", 0, "r_hold")
    p.obj("t_hold", 300, 80, "t f f f")
    p.obj("sel1", 400, 110, "sel 1")
    p.obj("sel0", 340, 110, "sel 0")
    p.msg("stop_msg", 340, 140, "stop")
    p.msg("gate_msg", 300, 140, f"$1 {GATE_MS}")
    p.obj("gate", 300, 170, "line~")
    p.connect("r_hold", 0, "t_hold")
    p.connect("t_hold", 2, "sel1")
    p.connect("t_hold", 1, "sel0")
    p.connect("sel0", 0, "stop_msg")
    p.connect("t_hold", 0, "gate_msg")
    p.connect("gate_msg", 0, "gate")

    # go: pick a length (random mode), pick how many repeats (random mode), then start the slice
    p.obj("t_go", 400, 150, "t b b b")
    p.connect("sel1", 0, "t_go")

    # ---- settings kept until a trigger reads them ----------------------------------
    p.obj("r_bpm", 520, 50, "r stut-bpm")
    p.obj("f_bpm", 520, 80, "f 120")
    p.obj("r_div", 620, 50, "r stut-div")
    p.obj("f_div", 620, 80, "f 8")
    p.obj("r_reps", 720, 50, "r stut-reps")
    p.obj("f_reps", 720, 80, "f 4")
    p.connect("r_bpm", 0, "f_bpm", 1)
    p.connect("r_div", 0, "f_div", 1)
    p.connect("r_reps", 0, "f_reps", 1)

    # ---- random mode: choose an enabled length ------------------------------------
    p.obj("r_random", 860, 50, "r stut-random")
    p.obj("pick_gate", 800, 110, "spigot")
    p.msg("tries", 800, 140, "32")
    p.obj("until", 800, 170, "until")
    p.obj("rand4", 800, 200, "random 4")
    p.obj("t_idx", 800, 230, "t f f")
    p.obj("idx_keep", 900, 260, "f")
    p.obj("en_read", 800, 260, "tabread stut_en")
    p.obj("en_ok", 800, 290, "sel 1")
    p.obj("t_ok", 800, 320, "t b b")
    p.obj("idx_pick", 800, 360, "sel 0 1 2 3")
    for i, value in enumerate((4, 8, 16, 32)):
        p.msg(f"as{value}", 800 + i * 40, 400, str(value))
        p.connect("idx_pick", i, f"as{value}")
        p.connect(f"as{value}", 0, "f_div", 1)
    p.connect("t_go", 2, "pick_gate")
    p.connect("r_random", 0, "pick_gate", 1)
    p.connect("pick_gate", 0, "tries")
    p.connect("tries", 0, "until")
    p.connect("until", 0, "rand4")
    p.connect("rand4", 0, "t_idx")
    p.connect("t_idx", 1, "idx_keep", 1)  # remember the draw first,
    p.connect("t_idx", 0, "en_read")  # then see whether that length is enabled
    p.connect("en_read", 0, "en_ok")
    p.connect("en_ok", 0, "t_ok")
    p.connect("t_ok", 1, "until", 1)  # enabled: stop drawing
    p.connect("t_ok", 0, "idx_keep")
    p.connect("idx_keep", 0, "idx_pick")

    # which lengths are enabled: stut-en0 .. stut-en3 (1 = on)
    p.obj("en_table", 1000, 50, "table stut_en 4")
    p.obj("en_write", 1000, 330, "tabwrite stut_en")
    for i in range(4):
        p.obj(f"r_en{i}", 1000, 80 + i * 60, f"r stut-en{i}")
        p.obj(f"t_en{i}", 1000, 105 + i * 60, "t f b")
        p.msg(f"idx{i}", 1060, 130 + i * 60, str(i))
        p.connect(f"r_en{i}", 0, f"t_en{i}")
        p.connect(f"t_en{i}", 1, f"idx{i}")  # the index goes in first,
        p.connect(f"idx{i}", 0, "en_write", 1)
        p.connect(f"t_en{i}", 0, "en_write", 0)  # then the value is written

    # random mode: how many repeats before the next pick (1 to the maximum)
    p.obj("t_reps", 700, 110, "t b f")
    p.obj("reps_draw", 700, 140, "random 4")
    p.obj("reps_plus", 700, 170, "+ 1")
    p.connect("t_go", 1, "f_reps")
    p.connect("f_reps", 0, "t_reps")
    p.connect("t_reps", 1, "reps_draw", 1)
    p.connect("t_reps", 0, "reps_draw", 0)
    p.connect("reps_draw", 0, "reps_plus")

    # ---- the slice: length from tempo and note value -----------------------------------
    p.obj("t_len", 400, 190, "t b b")
    # a note value 1/N lasts 240000 / (BPM * N) ms
    p.obj("len", 400, 220, "expr 240000/($f1*$f2)")
    p.connect("t_go", 0, "t_len")
    p.connect("t_len", 1, "f_div")
    p.connect("t_len", 0, "f_bpm")
    p.connect("f_bpm", 0, "len", 0)
    p.connect("f_div", 0, "len", 1)
    p.obj("div_out", 620, 110, "s stut-div-out")
    p.connect("f_div", 0, "div_out")

    p.obj("t_out", 400, 260, "t f f f f f f f")
    p.connect("len", 0, "t_out")
    p.obj("len_out", 560, 300, "s stut-len-out")
    p.connect("t_out", 6, "len_out")
    # when the next pick happens (random mode): length x repeats, in ms
    p.obj("interval", 540, 340, "expr $f1*$f2")
    p.obj("again", 540, 370, "spigot")
    p.obj("del", 540, 400, "delay")
    p.obj("hold_flag", 640, 370, "spigot")
    p.connect("t_out", 5, "interval")
    p.connect("reps_plus", 0, "interval", 1)
    p.connect("interval", 0, "again")
    p.connect("r_random", 0, "again", 1)
    p.connect("again", 0, "del")
    p.connect("stop_msg", 0, "del")
    p.connect("del", 0, "hold_flag")
    p.connect("r_hold", 0, "hold_flag", 1)
    p.connect("hold_flag", 0, "t_go")

    # the phase of the repeating slice, restarted on every pick
    p.msg("reset0", 460, 400, "0")
    p.obj("rphase", 400, 440, "phasor~")
    p.obj("freq", 330, 300, "expr 1000/$f1")
    p.connect("t_out", 4, "reset0")
    p.connect("reset0", 0, "rphase", 1)
    p.connect("t_out", 3, "freq")
    p.connect("freq", 0, "rphase", 0)
    # fade in and out at the seam over FADE_MS: needs length / FADE_MS
    p.obj("kratio", 260, 340, f"expr $f1/{FADE_MS}")
    p.obj("k_sig", 260, 380, "sig~")
    p.connect("t_out", 2, "kratio")
    p.connect("kratio", 0, "k_sig")

    # slice length in ms as a signal, and time since the pick (ms) as a ramp
    p.obj("ls_sig", 100, 420, "sig~")
    p.connect("t_out", 1, "ls_sig")
    p.msg("elapsed_msg", 260, 440, "0 0, 1e+07 1e+07")
    p.obj("elapsed", 260, 470, "line~")
    p.connect("t_out", 4, "elapsed_msg")
    p.connect("elapsed_msg", 0, "elapsed")

    # ---- extra modes: reverse and pitch (read when a repeat is picked) --------------------
    # stut-rev 1 = repeats play backwards; stut-pitch = semitones (-24..24). Both are
    # latched at each pick, so changing them never jumps in the middle of a repeat.
    p.obj("r_rev", 1400, 50, "r stut-rev")
    p.obj("rev_fwd", 1400, 80, "expr 1-($f1>0)")
    p.obj("f_fwd", 1400, 110, "f 1")
    p.obj("fwd_sig", 1400, 140, "sig~")
    p.connect("r_rev", 0, "rev_fwd")
    p.connect("rev_fwd", 0, "f_fwd", 1)
    p.connect("f_fwd", 0, "fwd_sig")
    p.obj("pitch_ratio", 1500, 80, "expr pow(2,$f1/12)")
    p.obj("f_ratio", 1500, 110, "f 1")
    p.obj("ratio_sig", 1500, 140, "sig~")
    p.connect("pitch_ratio", 0, "f_ratio", 1)
    p.connect("f_ratio", 0, "ratio_sig")
    p.obj("latch_b", 1450, 20, "b")  # fired by every pick (t_out outlet 0)
    p.connect("t_out", 0, "latch_b")
    p.obj("latch_t", 1450, 35, "t b b")  # first the random pitch pick, then the latch
    p.connect("latch_b", 0, "latch_t")
    p.connect("latch_t", 0, "f_fwd")
    p.connect("latch_t", 0, "f_ratio")
    # pitch in semitones arrives at pitch_in from the manual control or the random pick;
    # it goes to the ratio and to the on-screen readout (stut-pitch-out)
    p.obj("pitch_in", 1500, 60, "t f f")
    p.obj("pitch_out", 1560, 80, "s stut-pitch-out")
    p.connect("pitch_in", 0, "pitch_ratio")
    p.connect("pitch_in", 1, "pitch_out")
    # manual pitch (stut-pitch, semitones -24..24), blocked while random pitch is on
    p.obj("r_pitch", 1500, 30, "r stut-pitch")
    p.obj("f_man", 1500, 40, "f")
    p.obj("man_gate", 1500, 50, "spigot 1")
    p.connect("r_pitch", 0, "f_man", 1)
    p.connect("r_pitch", 0, "man_gate", 0)
    p.connect("man_gate", 0, "pitch_in")
    # random pitch: stut-rpitch 1 = on each pick chooses from the enabled octave steps
    # (stut-pen0..4 = -24 -12 0 +12 +24, 1 = enabled). Off again: the manual value returns.
    p.obj("r_rpitch", 1700, 30, "r stut-rpitch")
    p.obj("rp_t", 1700, 50, "t b f")
    p.obj("rp_inv", 1700, 70, "expr 1-($f1>0)")
    p.connect("r_rpitch", 0, "rp_t")
    p.connect("rp_t", 1, "rp_inv")
    p.connect("rp_inv", 0, "man_gate", 1)
    p.connect("rp_t", 0, "f_man")  # bang-like: re-sends the stored manual pitch (passes only if random is off)
    p.connect("f_man", 0, "man_gate")
    p.obj("rp_gate", 1700, 130, "spigot")
    p.msg("rp_tries", 1700, 150, "32")
    p.obj("rp_until", 1700, 170, "until")
    p.obj("rp_rand", 1700, 190, "random 5")
    p.obj("rp_idx", 1700, 210, "t f f")
    p.obj("rp_keep", 1780, 230, "f")
    p.obj("rp_read", 1700, 230, "tabread stut_pen")
    p.obj("rp_ok", 1700, 250, "sel 1")
    p.obj("rp_okt", 1700, 270, "t b b")
    p.obj("rp_pick", 1700, 290, "sel 0 1 2 3 4")
    p.connect("latch_t", 1, "rp_gate")
    p.connect("r_rpitch", 0, "rp_gate", 1)
    p.connect("rp_gate", 0, "rp_tries")
    p.connect("rp_tries", 0, "rp_until")
    p.connect("rp_until", 0, "rp_rand")
    p.connect("rp_rand", 0, "rp_idx")
    p.connect("rp_idx", 1, "rp_keep", 1)
    p.connect("rp_idx", 0, "rp_read")
    p.connect("rp_read", 0, "rp_ok")
    p.connect("rp_ok", 0, "rp_okt")
    p.connect("rp_okt", 1, "rp_until", 1)
    p.connect("rp_okt", 0, "rp_keep")
    p.connect("rp_keep", 0, "rp_pick")
    for i, st in enumerate(PITCH_STEPS):
        p.msg(f"rp_as{i}", 1700 + i * 40, 320, str(st))
        p.connect("rp_pick", i, f"rp_as{i}")
        p.connect(f"rp_as{i}", 0, "pitch_in")
    p.obj("pen_table", 1900, 30, f"table stut_pen {len(PITCH_STEPS)}")
    p.obj("pen_write", 1900, 330, "tabwrite stut_pen")
    for i in range(len(PITCH_STEPS)):
        p.obj(f"r_pen{i}", 1900, 50 + i * 50, f"r stut-pen{i}")
        p.obj(f"t_pen{i}", 1900, 70 + i * 50, "t f b")
        p.msg(f"pidx{i}", 1960, 90 + i * 50, str(i))
        p.connect(f"r_pen{i}", 0, f"t_pen{i}")
        p.connect(f"t_pen{i}", 1, f"pidx{i}")
        p.connect(f"pidx{i}", 0, "pen_write", 1)
        p.connect(f"t_pen{i}", 0, "pen_write", 0)
    p.msg("pdefaults", 1900, 300, "; stut-pen0 1; stut-pen1 1; stut-pen2 1; stut-pen3 1; stut-pen4 1")
    p.connect("lb", 0, "pdefaults")

    # ---- playback ----------------------------------------------------------------------
    # the sample for slice position phi was heard (elapsed + Ls*(1-phi)) ms ago, which
    # is Ls * (repeats finished so far + 1). Rounding the repeat count keeps the ramp's
    # float error from reaching the delay time.
    # With k = repeats finished, phi = position in the repeat, Ls = repeat length,
    # fwd = 1 forward / 0 reverse, r = playback rate (pitch ratio), the delay is
    #   Ls * (k + phi + r * (fwd*(1-phi) + (1-fwd)*phi))
    # r = 1, fwd = 1 gives Ls*(k+1) as before. Forward: the read point moves at rate r
    # through a source window Ls*r long; reverse: at rate -r through the same window.
    p.obj("where", 400, 520, "expr~ $v2*(floor($v3/max($v2,1)-$v1+0.5)+$v1+$v5*($v4*(1-$v1)+(1-$v4)*$v1))")
    p.obj("read", 400, 560, "delread4~ stut_buf")
    p.connect("rphase", 0, "where", 0)
    p.connect("ls_sig", 0, "where", 1)
    p.connect("elapsed", 0, "where", 2)
    p.connect("fwd_sig", 0, "where", 3)
    p.connect("ratio_sig", 0, "where", 4)
    p.connect("where", 0, "read")
    p.obj("win", 560, 520, "expr~ min(1,$v1*$v2)*min(1,(1-$v1)*$v2)")
    p.connect("rphase", 0, "win", 0)
    p.connect("k_sig", 0, "win", 1)
    p.obj("wet1", 400, 620, "*~")
    p.obj("wet2", 400, 660, "*~")
    p.connect("read", 0, "wet1", 0)
    p.connect("win", 0, "wet1", 1)
    p.connect("wet1", 0, "wet2", 0)
    p.connect("gate", 0, "wet2", 1)

    # live signal left while holding: 1 - g * (1 - dry)
    p.obj("r_dry", 700, 560, "r stut-dry")
    p.msg("dry_msg", 700, 590, "$1 10")
    p.obj("dry_line", 700, 620, "line~")
    p.obj("drygain", 700, 660, "expr~ 1-$v1*(1-$v2)")
    p.obj("dryout", 700, 700, "*~")
    p.connect("r_dry", 0, "dry_msg")
    p.connect("dry_msg", 0, "dry_line")
    p.connect("gate", 0, "drygain", 0)
    p.connect("dry_line", 0, "drygain", 1)
    p.connect("in", 0, "dryout", 0)
    p.connect("drygain", 0, "dryout", 1)

    p.obj("out", 500, 760, "outlet~")
    p.connect("wet2", 0, "out")
    p.connect("dryout", 0, "out")

    # ---- auto mode: no held note needed -----------------------------------------------
    # Waits a random 0.5-4 s, then "holds" for a random 0.4-1.9 s (random mode keeps
    # re-picking lengths meanwhile), releases, and goes round again.
    p.obj("r_auto", 1200, 50, "r stut-auto")
    p.obj("t_auto", 1200, 80, "t f f f")
    p.obj("auto_rand", 1180, 110, "s stut-random")
    p.obj("auto_gate1", 1260, 200, "spigot")
    p.obj("auto_gate2", 1260, 330, "spigot")
    p.obj("auto_sel", 1200, 110, "sel 0 1")
    p.msg("auto_halt", 1200, 140, "stop")
    p.msg("auto_off", 1280, 140, "0")
    p.obj("auto_hold", 1200, 420, "s stut-hold-auto")
    p.obj("gap_rand", 1260, 170, "random 3500")
    p.obj("gap_add", 1260, 200, "+ 500")
    p.obj("gap_del", 1260, 230, "delay")
    p.obj("gap_t", 1260, 260, "t b b")
    p.msg("auto_on", 1320, 290, "1")
    p.obj("dur_rand", 1260, 300, "random 1500")
    p.obj("dur_add", 1260, 330, "+ 400")
    p.obj("dur_del", 1260, 360, "delay")
    p.obj("dur_t", 1260, 390, "t b b")
    p.msg("auto_end", 1340, 390, "0")
    p.connect("r_auto", 0, "t_auto")
    p.connect("t_auto", 2, "auto_rand")  # auto needs random lengths
    p.connect("t_auto", 1, "auto_gate1", 1)
    p.connect("t_auto", 1, "auto_gate2", 1)
    p.connect("t_auto", 0, "auto_sel")
    p.connect("auto_sel", 0, "auto_halt")
    p.connect("auto_sel", 0, "auto_off")
    p.connect("auto_halt", 0, "gap_del")
    p.connect("auto_halt", 0, "dur_del")
    p.connect("auto_off", 0, "auto_hold")
    p.connect("auto_sel", 1, "auto_gate1")  # switched on: start the first wait
    p.connect("auto_gate1", 0, "gap_rand")
    p.connect("gap_rand", 0, "gap_add")
    p.connect("gap_add", 0, "gap_del")
    p.connect("gap_del", 0, "gap_t")
    p.connect("gap_t", 1, "auto_on")
    p.connect("auto_on", 0, "auto_hold")
    p.connect("gap_t", 0, "dur_rand")
    p.connect("dur_rand", 0, "dur_add")
    p.connect("dur_add", 0, "dur_del")
    p.connect("dur_del", 0, "dur_t")
    p.connect("dur_t", 1, "auto_end")
    p.connect("auto_end", 0, "auto_hold")
    p.connect("dur_t", 0, "auto_gate2")
    p.connect("auto_gate2", 0, "gap_rand")

    # ---- volume-threshold trigger (separate block; off by default) ------------------------
    # stut-thron 1 = on. stut-thr = threshold in dBFS (RMS). stut-thrmax = longest hold, ms.
    # The input level is measured by env~ (RMS over THR_WIN samples, every THR_HOP). When it
    # crosses above the threshold it sends stut-hold 1 (and starts the max-hold timer).
    # It sends stut-hold 0 when the level has stayed below the threshold for THR_REL_MS, or
    # when the max-hold timer runs out. It only sends hold 0 for a hold it started (it sends on stut-hold-auto, so a held MIDI note
    # or Hold toggle keeps going after it releases). After a max-hold release it re-arms only once the level has
    # fallen below the threshold again.
    p.obj("th_env", 1600, 280, f"env~ {THR_WIN} {THR_HOP}")
    p.obj("th_db", 1600, 310, "- 100")  # env~ gives dB with 100 = full scale
    p.obj("th_cmp", 1600, 340, "expr $f1>$f2")
    p.obj("th_chg", 1600, 370, "change")
    p.obj("th_sel", 1600, 400, "sel 1")
    p.connect("in", 0, "th_env")
    p.chain("th_env", "th_db", "th_cmp", "th_chg", "th_sel")
    p.obj("r_thr", 1700, 280, "r stut-thr")
    p.connect("r_thr", 0, "th_cmp", 1)
    p.obj("r_thrmax", 1900, 280, "r stut-thrmax")
    p.obj("th_maxdel", 1900, 520, "delay 2000")
    p.connect("r_thrmax", 0, "th_maxdel", 1)
    p.obj("th_reldel", 1800, 520, f"delay {THR_REL_MS}")
    # on: only when enabled and no threshold hold is already running
    p.obj("r_thron", 1700, 400, "r stut-thron")
    p.obj("th_en", 1600, 430, "spigot")
    p.obj("th_idle", 1600, 460, "spigot 1")
    p.msg("th_stoprel", 1750, 460, "stop")
    p.connect("r_thron", 0, "th_en", 1)
    p.connect("th_sel", 0, "th_en")
    p.connect("th_sel", 0, "th_stoprel")  # back above: cancel a pending release
    p.connect("th_stoprel", 0, "th_reldel")
    p.connect("th_en", 0, "th_idle")
    p.obj("th_start", 1600, 490, "t b b b")
    p.connect("th_idle", 0, "th_start")
    p.msg("th_busy", 1640, 520, "0")
    p.msg("th_hold1", 1600, 520, "1")
    p.obj("th_hold_s", 1600, 550, "s stut-hold-auto")
    p.connect("th_start", 0, "th_hold1")
    p.connect("th_hold1", 0, "th_hold_s")
    p.connect("th_start", 1, "th_busy")
    p.connect("th_busy", 0, "th_idle", 1)
    p.connect("th_start", 2, "th_maxdel")
    # below: start the release timer (only while a threshold hold is running)
    p.obj("th_run1", 1800, 430, "spigot")  # open while a threshold hold runs
    p.connect("th_sel", 1, "th_run1")  # the 0 that sel passes on: fall below
    p.obj("th_down", 1800, 460, "b")
    p.connect("th_run1", 0, "th_down")
    p.connect("th_down", 0, "th_reldel")
    # end: release timer, max-hold timer, or the toggle going off
    p.obj("th_run2", 1800, 580, "spigot")
    p.connect("th_reldel", 0, "th_run2")
    p.connect("th_maxdel", 0, "th_run2")
    p.obj("th_sel_off", 1700, 430, "sel 0")
    p.obj("th_off_b", 1700, 460, "b")
    p.connect("r_thron", 0, "th_sel_off")
    p.connect("th_sel_off", 0, "th_off_b")
    p.connect("th_off_b", 0, "th_run2")
    p.obj("th_end", 1800, 610, "t b b b b b")
    p.connect("th_run2", 0, "th_end")
    p.msg("th_end0", 1800, 640, "0")
    p.msg("th_stop1", 1860, 640, "stop")
    p.msg("th_stop2", 1920, 640, "stop")
    p.msg("th_idle1", 1980, 640, "1")
    p.msg("th_idle0", 2040, 640, "0")
    p.connect("th_end", 0, "th_end0")
    p.connect("th_end0", 0, "th_hold_s")
    p.connect("th_end", 1, "th_stop1")
    p.connect("th_stop1", 0, "th_reldel")
    p.connect("th_end", 2, "th_stop2")
    p.connect("th_stop2", 0, "th_maxdel")
    p.connect("th_end", 3, "th_idle1")
    p.connect("th_idle1", 0, "th_idle", 1)
    p.connect("th_end", 4, "th_idle0")
    p.connect("th_idle0", 0, "th_run2", 1)
    p.connect("th_idle0", 0, "th_run1", 1)
    # the run flags: closed at the start, opened when a threshold hold starts
    p.msg("th_open", 1700, 520, "1")
    p.connect("th_start", 1, "th_open")
    p.connect("th_open", 0, "th_run1", 1)
    p.connect("th_open", 0, "th_run2", 1)
    p.msg("defaults_thr", 1700, 700, "; stut-thr -30; stut-thrmax 2000")
    p.connect("lb", 0, "defaults_thr")

    # every length may be picked until told otherwise
    p.msg("defaults", 200, 50, "; stut-en0 1; stut-en1 1; stut-en2 1; stut-en3 1")
    p.connect("lb", 0, "defaults")
    return p


def tempo() -> Patch:
    """Chooses the BPM sent to the core: the host tempo (plugdata [playhead], plugin
    only) when Follow is on and the host reports one, otherwise the manual BPM."""
    p = Patch("stutter_tempo", (700, 420))
    p.comment("c1", 20, 10, "stutter_tempo: sends stut-bpm. Host tempo (playhead outlet 5, bpm) if stut-follow is 1 and it is > 0, else the manual BPM (stut-bpm-manual). Needs plugdata's [playhead] (plugin builds only; generated by tools/build_patches.py)")

    # [playhead]: outlet 0 playing, 1 recording, 2 looping, 3 edittime, 4 framerate,
    # 5 bpm, 6 lastbar, 7 timesig, 8 position (plugdata Resources/Patches/playhead-help.pd)
    p.obj("ph", 20, 60, "playhead")
    p.obj("r_man", 200, 60, "r stut-bpm-manual")
    p.obj("r_follow", 380, 60, "r stut-follow")

    # the three values are kept: manual in [f], host and follow in the cold inlets of the expr
    p.obj("t_man", 200, 100, "t f f")
    p.obj("f_man", 260, 140, "f 120")
    p.obj("t_host", 20, 100, "t b f")
    p.obj("t_fol", 380, 100, "t b f")
    p.obj("pick", 200, 220, "expr if($f3>0 && $f2>0, $f2, $f1)")
    p.obj("safe", 200, 260, "moses 1")  # never send a BPM below 1 (the core divides by it)
    p.obj("out_bpm", 200, 300, "s stut-bpm")

    p.connect("ph", 5, "t_host")
    p.connect("t_host", 1, "pick", 1)
    p.connect("t_host", 0, "f_man")
    p.connect("r_man", 0, "t_man")
    p.connect("t_man", 1, "f_man", 1)
    p.connect("t_man", 0, "pick", 0)
    p.connect("r_follow", 0, "t_fol")
    p.connect("t_fol", 1, "pick", 2)
    p.connect("t_fol", 0, "f_man")
    p.connect("f_man", 0, "pick", 0)
    p.connect("pick", 0, "safe")
    p.connect("safe", 1, "out_bpm")
    return p


def wrapper() -> Patch:
    """What you open in plugdata: audio in and out, a MIDI note as the trigger
    (held note = repeating), and the controls."""
    p = Patch("stutter", (620, 560))
    p.comment("title", 20, 10, "STUTTER (working name): hold a MIDI note to repeat the last slice")

    p.obj("adc", 20, 330, "adc~ 1")
    p.obj("fx", 20, 360, "stutter_core")
    p.obj("dac", 20, 390, "dac~ 1 2")
    p.connect("adc", 0, "fx")
    p.connect("fx", 0, "dac", 0)
    p.connect("fx", 0, "dac", 1)

    # a held MIDI note repeats; note-off releases
    p.obj("notein", 300, 400, "notein")
    p.obj("vel_on", 300, 430, "> 0")
    p.obj("hold_send", 300, 460, "s stut-hold")
    p.connect("notein", 1, "vel_on")
    p.connect("vel_on", 0, "hold_send")
    p.comment("midi_note", 300, 490, "Any MIDI note works as the trigger. Automate the Hold toggle instead if you prefer.")

    # hold toggle (also what automation can click)
    p.comment("hold_l", 20, 40, "Hold")
    p.raw("hold", "#X obj 20 60 tgl 25 0 stut-hold empty empty 17 7 0 10 -262144 -1 -1 0 1;")

    p.comment("bpm_l", 90, 40, "BPM (manual)")
    p.raw("bpm", "#X obj 90 60 nbx 5 20 40 240 0 1 stut-bpm-manual empty empty 0 -8 0 14 -262144 -1 -1 120 256;")

    p.comment("div_l", 20, 110, "Slice: 1/4  1/8  1/16  1/32")
    p.raw("div", "#X obj 20 130 hradio 25 1 1 4 empty empty empty 0 -8 0 10 -262144 -1 -1 1;")
    p.obj("div_val", 20, 165, "expr 4*pow(2,$f1)")
    p.obj("div_send", 20, 190, "s stut-div")
    p.connect("div", 0, "div_val")
    p.connect("div_val", 0, "div_send")

    p.comment("rand_l", 200, 110, "Random length")
    p.raw("rand", "#X obj 200 130 tgl 25 0 stut-random empty empty 17 7 0 10 -262144 -1 -1 0 1;")
    p.comment("pick_l", 20, 230, "Random picks from: 1/4  1/8  1/16  1/32")
    for i in range(4):
        x = 20 + i * 34
        p.raw(f"en{i}", f"#X obj {x} 250 tgl 25 1 stut-en{i} empty empty 17 7 0 10 -262144 -1 -1 1 1;")

    p.comment("reps_l", 200, 170, "Max repeats before random re-picks")
    p.raw("reps", "#X obj 200 190 nbx 3 20 1 8 0 1 stut-reps empty empty 0 -8 0 14 -262144 -1 -1 4 256;")

    p.comment("len_l", 300, 290, "Now playing: length (ms)  and  1/N")
    p.raw("len_show", "#X obj 300 310 nbx 6 20 -1e+37 1e+37 0 0 empty stut-len-out empty 0 -8 0 14 -262144 -1 -1 0 256;")
    p.raw("div_show", "#X obj 400 310 nbx 3 20 -1e+37 1e+37 0 0 empty stut-div-out empty 0 -8 0 14 -262144 -1 -1 0 256;")

    # follow the DAW tempo (plugin only); the number box shows the BPM actually in use
    p.obj("tempo", 20, 450, "stutter_tempo")
    p.comment("follow_l", 440, 40, "Follow DAW tempo")
    p.raw("follow", "#X obj 440 60 tgl 25 0 stut-follow empty empty 17 7 0 10 -262144 -1 -1 0 1;")
    p.comment("bpm_use_l", 440, 100, "BPM in use")
    p.raw("bpm_use", "#X obj 440 120 nbx 5 20 -1e+37 1e+37 0 0 empty stut-bpm empty 0 -8 0 14 -262144 -1 -1 120 256;")
    p.comment("follow_note", 440, 160, "Plugin only. Standalone or no host tempo: the manual BPM is used.")

    p.comment("auto_l", 200, 40, "Auto: random stutters on their own")
    p.raw("auto", "#X obj 200 60 tgl 25 0 stut-auto empty empty 17 7 0 10 -262144 -1 -1 0 1;")

    p.comment("dry_l", 300, 200, "Live signal while repeating (0 = muted)")
    p.raw("dry", "#X obj 300 220 hsl 160 18 0 1 0 0 stut-dry empty empty -2 -8 0 10 -262144 -1 -1 0 1;")
    extra_modes_wrapper(p)  # reverse / pitch / volume trigger controls
    return p


def extra_modes_wrapper(p: Patch) -> None:
    """Controls for reverse, pitch and the volume trigger. A separate block (below the
    original controls) so it merges cleanly with other wrapper edits. All default off."""
    p.size = (620, 800)
    p.comment("x_title", 20, 570, "EXTRA MODES (all off by default)")
    p.comment("rev_l", 20, 595, "Reverse")
    p.raw("rev", "#X obj 20 615 tgl 25 0 stut-rev empty empty 17 7 0 10 -262144 -1 -1 0 1;")
    p.comment("pitch_l", 80, 595, "Pitch (semitones)")
    p.raw("pitch", "#X obj 80 615 nbx 4 20 -24 24 0 1 stut-pitch empty empty 0 -8 0 14 -262144 -1 -1 0 256;")
    p.comment("oct_l", 180, 595, "Octave jump: -24  -12  0  +12  +24")
    p.raw("oct", "#X obj 180 615 hradio 25 1 1 5 empty empty empty 0 -8 0 10 -262144 -1 -1 2;")
    p.obj("oct_val", 180, 645, "expr ($f1-2)*12")
    p.obj("oct_send", 180, 670, "s stut-pitch")
    p.connect("oct", 0, "oct_val")
    p.connect("oct_val", 0, "oct_send")
    p.comment("rpitch_l", 20, 705, "Random pitch (on each re-pick), from: -24 -12 0 +12 +24")
    p.raw("rpitch", "#X obj 20 725 tgl 25 0 stut-rpitch empty empty 17 7 0 10 -262144 -1 -1 0 1;")
    for i in range(5):
        p.raw(f"pen{i}", f"#X obj {80 + i * 34} 725 tgl 25 1 stut-pen{i} empty empty 17 7 0 10 -262144 -1 -1 1 1;")
    p.comment("pshow_l", 270, 705, "Pitch now (st)")
    p.raw("pitch_show", "#X obj 270 725 nbx 4 20 -1e+37 1e+37 0 0 empty stut-pitch-out empty 0 -8 0 14 -262144 -1 -1 0 256;")
    p.comment("thr_l", 340, 595, "Volume trigger: on / threshold (dBFS) / max hold (ms)")
    p.raw("thron", "#X obj 340 615 tgl 25 0 stut-thron empty empty 17 7 0 10 -262144 -1 -1 0 1;")
    p.raw("thr", "#X obj 380 615 nbx 4 20 -60 0 0 1 stut-thr empty empty 0 -8 0 14 -262144 -1 -1 -30 256;")
    p.raw("thrmax", "#X obj 450 615 nbx 5 20 100 10000 0 1 stut-thrmax empty empty 0 -8 0 14 -262144 -1 -1 2000 256;")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    core().write(OUT / "stutter_core.pd")
    tempo().write(OUT / "stutter_tempo.pd")
    wrapper().write(OUT / "stutter.pd")
    print("wrote", OUT / "stutter_core.pd", "and", OUT / "stutter.pd")
