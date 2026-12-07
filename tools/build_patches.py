"""Writes patches/*.pd. Run: python3 tools/build_patches.py

The patches are generated so cables are made by name; the .pd files are
committed because that is what plugdata opens.

stutter_core.pd is the effect: a signal in, a signal out, and every control
arrives by [receive]:
  stut-hold  1 = repeat the last slice, 0 = back to the live signal
  stut-bpm   tempo for the slice length
  stut-div   slice length as a note value: 4 = 1/4 note, 8 = 1/8, 16, 32
  stut-dry   how much live signal stays while holding (0 = none)
  stut-random  1 = each hold picks its slice length at random from the enabled
             ones; 0 = use stut-div (fixed)
  stut-en    "index on/off" (index 0..3 = 1/4, 1/8, 1/16, 1/32): which lengths
             random mode may pick (the stut_en table; all on at the start)
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from pd import Patch

OUT = pathlib.Path(__file__).resolve().parent.parent / "patches"
FADE_MS = 4  # fade at each end of the repeated slice, so the loop point doesn't click
GATE_MS = 5  # how quickly hold on/off cross-fades
BUFFER_MS = 3000


def pick_chain(p: Patch) -> None:
    """Random mode: on hold, choose an enabled slice length and store it as the
    note value (the same place a fixed value lives). Does nothing in fixed mode
    or when no length is enabled."""
    p.obj("r_random", 700, 110, "r stut-random")
    p.obj("pick_gate", 640, 140, "spigot")
    p.obj("count", 640, 170, "expr 0*$f1+stut_en[0]+stut_en[1]+stut_en[2]+stut_en[3]")
    p.obj("any", 640, 200, "sel 0")
    p.obj("t_rand", 700, 230, "t b f")
    p.obj("rand", 700, 260, "random 4")
    p.obj("which", 640, 290,
          "expr if($f1<stut_en[0],0,if($f1<stut_en[0]+stut_en[1],1,if($f1<stut_en[0]+stut_en[1]+stut_en[2],2,3)))")
    p.obj("as_div", 640, 320, "expr 4*pow(2,$f1)")
    p.connect("t_pick", 1, "pick_gate")
    p.connect("r_random", 0, "pick_gate", 1)
    p.connect("pick_gate", 0, "count")
    p.connect("count", 0, "any")
    p.connect("any", 1, "t_rand")  # right outlet: not zero, so something is enabled
    p.connect("t_rand", 1, "rand", 1)  # the count first,
    p.connect("t_rand", 0, "rand", 0)  # then the draw
    p.connect("rand", 0, "which")
    p.connect("which", 0, "as_div")
    p.connect("as_div", 0, "f_div", 1)
    # which lengths are enabled: "stut-en index on/off"
    p.obj("r_en", 900, 50, "r stut-en")
    p.obj("en_unpack", 900, 80, "unpack f f")
    p.obj("en_write", 900, 110, "tabwrite stut_en")
    p.obj("en_table", 900, 140, "table stut_en 4")
    p.connect("r_en", 0, "en_unpack")
    # unpack sends the value before the index, but the table needs the index
    # first: hold the value, then write it once the index is in place
    p.obj("en_value", 960, 95, "f")
    p.obj("en_order", 900, 95, "t b f")
    p.connect("en_unpack", 1, "en_value", 1)
    p.connect("en_unpack", 0, "en_order")
    p.connect("en_order", 1, "en_write", 1)
    p.connect("en_order", 0, "en_value")
    p.connect("en_value", 0, "en_write", 0)


def core() -> Patch:
    p = Patch("stutter_core", (980, 900))

    p.comment("c1", 20, 10, "stutter_core: slice repeat. Controls arrive by receive (see tools/build_patches.py)")

    # ---- control side: latch the slice length when hold goes on -------------
    p.obj("r_hold", 20, 50, "r stut-hold")
    p.obj("t_hold", 20, 80, "t f f")
    p.obj("sel1", 120, 110, "sel 1")
    p.msg("gate_msg", 20, 140, f"$1 {GATE_MS}")
    p.obj("gate", 20, 170, "line~")

    p.obj("r_bpm", 330, 50, "r stut-bpm")
    p.obj("f_bpm", 330, 80, "f 120")
    p.obj("r_div", 460, 50, "r stut-div")
    p.obj("f_div", 460, 80, "f 8")
    p.obj("t_len", 120, 140, "t b b")
    # a note value 1/N lasts 240000 / (BPM * N) ms
    p.obj("len", 120, 210, "expr 240000/($f1*$f2)")
    p.obj("t_out", 120, 250, "t f f f f")
    p.msg("reset0", 330, 290, "0")
    p.obj("freq", 230, 290, "expr 1000/$f1")
    p.obj("kratio", 120, 330, f"expr $f1/{FADE_MS}")
    p.obj("len_sig", 20, 290, "sig~")
    p.obj("k_sig", 120, 370, "sig~")

    p.connect("r_hold", 0, "t_hold")
    p.connect("t_hold", 1, "sel1")  # right outlet fires first: latch the length
    p.obj("t_pick", 120, 125, "t b b")
    p.connect("sel1", 0, "t_pick")
    p.connect("t_pick", 0, "t_len")
    pick_chain(p)
    p.connect("t_len", 1, "f_div")
    p.connect("t_len", 0, "f_bpm")
    p.connect("r_bpm", 0, "f_bpm", 1)
    p.connect("r_div", 0, "f_div", 1)
    p.connect("f_bpm", 0, "len", 0)
    p.connect("f_div", 0, "len", 1)
    p.connect("len", 0, "t_out")
    p.connect("t_out", 3, "reset0")
    p.connect("t_out", 2, "freq")
    p.connect("t_out", 1, "kratio")
    p.connect("t_out", 0, "len_sig")
    p.connect("kratio", 0, "k_sig")
    p.connect("t_hold", 0, "gate_msg")
    p.connect("gate_msg", 0, "gate")

    p.obj("r_dry", 600, 50, "r stut-dry")
    p.msg("dry_msg", 600, 80, "$1 10")
    p.obj("dry_line", 600, 110, "line~")
    p.connect("r_dry", 0, "dry_msg")
    p.connect("dry_msg", 0, "dry_line")

    # ---- audio side -----------------------------------------------------------
    p.obj("in", 560, 380, "inlet~")
    p.obj("phase", 330, 330, "phasor~")
    p.connect("freq", 0, "phase", 0)
    p.connect("reset0", 0, "phase", 1)
    # a fade in and out at the seam: 0 at the loop point, 1 in the middle
    p.obj("win", 330, 380, "expr~ min(1,$v1*$v2)*min(1,(1-$v1)*$v2)")
    p.connect("phase", 0, "win", 0)
    p.connect("k_sig", 0, "win", 1)

    p.obj("invg", 20, 380, "expr~ 1-$v1")
    p.connect("gate", 0, "invg")
    p.obj("live", 20, 460, "*~")  # live input while not holding
    p.connect("in", 0, "live", 0)
    p.connect("invg", 0, "live", 1)

    p.obj("loop_read", 120, 440, "delread4~ stutline")
    p.connect("len_sig", 0, "loop_read")
    p.obj("fb", 120, 520, "*~")  # the loop feeding itself while holding
    p.connect("loop_read", 0, "fb", 0)
    p.connect("gate", 0, "fb", 1)
    p.obj("write", 20, 600, f"delwrite~ stutline {BUFFER_MS}")
    p.connect("live", 0, "write")
    p.connect("fb", 0, "write")

    p.obj("wet1", 330, 520, "*~")
    p.connect("loop_read", 0, "wet1", 0)
    p.connect("win", 0, "wet1", 1)
    p.obj("wet2", 330, 570, "*~")
    p.connect("wet1", 0, "wet2", 0)
    p.connect("gate", 0, "wet2", 1)

    # live signal left while holding: 1 - g * (1 - dry)
    p.obj("drygain", 560, 460, "expr~ 1-$v1*(1-$v2)")
    p.connect("gate", 0, "drygain", 0)
    p.connect("dry_line", 0, "drygain", 1)
    p.obj("dryout", 560, 520, "*~")
    p.connect("in", 0, "dryout", 0)
    p.connect("drygain", 0, "dryout", 1)

    p.obj("out", 330, 680, "outlet~")
    p.connect("wet2", 0, "out")
    p.connect("dryout", 0, "out")

    # defaults, so the core works with nothing sending to it
    p.obj("lb", 760, 50, "loadbang")
    p.msg("defaults", 760, 80, "; stut-bpm 120; stut-div 8; stut-dry 0; stut-random 0; stut-en 0 1; stut-en 1 1; stut-en 2 1; stut-en 3 1")
    p.connect("lb", 0, "defaults")
    return p


def wrapper() -> Patch:
    """What you open in plugdata: audio in and out, a MIDI note as the trigger
    (held note = repeating), and the controls."""
    p = Patch("stutter", (560, 420))
    p.comment("title", 20, 10, "STUTTER (working name): hold a MIDI note to repeat the last slice")

    p.obj("adc", 20, 330, "adc~ 1")
    p.obj("fx", 20, 360, "stutter_core")
    p.obj("dac", 20, 390, "dac~ 1 2")
    p.connect("adc", 0, "fx")
    p.connect("fx", 0, "dac", 0)
    p.connect("fx", 0, "dac", 1)

    # a held MIDI note repeats; note-off releases
    p.obj("notein", 300, 50, "notein")
    p.obj("vel_on", 300, 80, "> 0")
    p.obj("hold_send", 300, 110, "s stut-hold")
    p.connect("notein", 1, "vel_on")
    p.connect("vel_on", 0, "hold_send")
    p.comment("midi_note", 300, 140, "Any MIDI note works as the trigger. Automate the Hold toggle instead if you prefer.")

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
        p.raw(f"en{i}", f"#X obj {x} 250 tgl 25 1 empty empty empty 17 7 0 10 -262144 -1 -1 1 1;")
        p.msg(f"en{i}_msg", x, 285, f"{i} $1")
        p.obj(f"en{i}_send", x, 310, "s stut-en")
        p.connect(f"en{i}", 0, f"en{i}_msg")
        p.connect(f"en{i}_msg", 0, f"en{i}_send")

    p.comment("dry_l", 300, 200, "Live signal while repeating (0 = muted)")
    p.raw("dry", "#X obj 300 220 hsl 160 18 0 1 0 0 stut-dry empty empty -2 -8 0 10 -262144 -1 -1 0 1;")
    return p


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    core().write(OUT / "stutter_core.pd")
    wrapper().write(OUT / "stutter.pd")
    print("wrote", OUT / "stutter_core.pd", "and", OUT / "stutter.pd")
