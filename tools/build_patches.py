"""Writes patches/*.pd. Run: python3 tools/build_patches.py

The patches are generated so cables are made by name; the .pd files are
committed because that is what plugdata opens.

stutter_core.pd is the effect: a signal in, a signal out, and every control
arrives by [receive]:
  stut-hold  1 = repeat the last slice, 0 = back to the live signal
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
  stut-pitch semitones -12..12, repeat playback rate 2^(st/12) (default 0)
Sends out, for display: stut-len-out (slice ms) and stut-div-out (1/N).
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from pd import Patch

OUT = pathlib.Path(__file__).resolve().parent.parent / "patches"
FADE_MS = 4  # fade at each end of the repeated slice, so the loop point doesn't click
GATE_MS = 5  # how quickly hold on/off cross-fades
BUFFER_MS = 3000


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
    p.obj("r_hold", 300, 50, "r stut-hold")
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
    # stut-rev 1 = repeats play backwards; stut-pitch = semitones (-12..12). Both are
    # latched at each pick, so changing them never jumps in the middle of a repeat.
    p.obj("r_rev", 1400, 50, "r stut-rev")
    p.obj("rev_fwd", 1400, 80, "expr 1-($f1>0)")
    p.obj("f_fwd", 1400, 110, "f 1")
    p.obj("fwd_sig", 1400, 140, "sig~")
    p.connect("r_rev", 0, "rev_fwd")
    p.connect("rev_fwd", 0, "f_fwd", 1)
    p.connect("f_fwd", 0, "fwd_sig")
    p.obj("r_pitch", 1500, 50, "r stut-pitch")
    p.obj("pitch_ratio", 1500, 80, "expr pow(2,$f1/12)")
    p.obj("f_ratio", 1500, 110, "f 1")
    p.obj("ratio_sig", 1500, 140, "sig~")
    p.connect("r_pitch", 0, "pitch_ratio")
    p.connect("pitch_ratio", 0, "f_ratio", 1)
    p.connect("f_ratio", 0, "ratio_sig")
    p.obj("latch_b", 1450, 20, "b")  # fired by every pick (t_out outlet 0)
    p.connect("t_out", 0, "latch_b")
    p.connect("latch_b", 0, "f_fwd")
    p.connect("latch_b", 0, "f_ratio")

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
    p.obj("auto_hold", 1200, 420, "s stut-hold")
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

    # every length may be picked until told otherwise
    p.msg("defaults", 200, 50, "; stut-en0 1; stut-en1 1; stut-en2 1; stut-en3 1")
    p.connect("lb", 0, "defaults")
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

    p.comment("bpm_l", 90, 40, "BPM")
    p.raw("bpm", "#X obj 90 60 nbx 5 20 40 240 0 1 stut-bpm empty empty 0 -8 0 14 -262144 -1 -1 120 256;")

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

    p.comment("auto_l", 200, 40, "Auto: random stutters on their own")
    p.raw("auto", "#X obj 200 60 tgl 25 0 stut-auto empty empty 17 7 0 10 -262144 -1 -1 0 1;")

    p.comment("dry_l", 300, 200, "Live signal while repeating (0 = muted)")
    p.raw("dry", "#X obj 300 220 hsl 160 18 0 1 0 0 stut-dry empty empty -2 -8 0 10 -262144 -1 -1 0 1;")
    return p


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    core().write(OUT / "stutter_core.pd")
    wrapper().write(OUT / "stutter.pd")
    print("wrote", OUT / "stutter_core.pd", "and", OUT / "stutter.pd")
