"""A slider is driven inside the range the MODEL accepts, not the range the control offers.

WHAT THIS IS THE FIX FOR. The site's own frame slider on AI Avatar offers 41 to 251 and
defaults to 136, while the schema for that same field says "Must be between 81 to 129
(inclusive)". Every value above 129 was going to be refused. Worse, asking for more frames than
the spoken audio covers is what produced "the audio is too short" — a failure that looks like
a bad input file and is not.

So the range is narrowed to what the schema states, and for a model that speaks its own text
it is narrowed further, to the bottom of that range, so the audio comfortably outlasts the
video. That second rule came from the user testing it by hand: plenty of spoken words, a modest
number of frames.

WHY IT NEEDED A TEST. It is a pure function of two numbers and a lookup table, it decides what
gets typed into every slider on every model, and nothing had ever called it. It is also the
kind of code where being slightly wrong is invisible: pick the wrong bound and the run still
completes, the value is simply refused by the site and the model is reported broken.

THE MATCH IS BY BOUNDS, NOT BY NAME, which is the part most likely to rot. A schema entry is
claimed by a slider whose declared minimum and maximum equal the entry's — so a change in
either, or a comparison that stops tolerating floating-point drift, silently stops narrowing
anything and the failure returns looking exactly like a site problem.
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_profiles as P                                                 # noqa: E402

# THE REAL CASE, in the shape the engine holds it: AI Avatar's frame count, whose control
# offers 41-251 and whose schema allows 81-129.
AVATAR = "AI Avatar [I2V]"
P._SCHEMA_RANGES_BY_BOUNDS = {AVATAR: [
    {"declared": (41, 251), "min": 81, "max": 129, "title": "Num Frames"},
    {"declared": (1, 100),  "min": 20, "max": 60,  "title": "Guidance"},
]}
P.RUN.model_name = AVATAR
P.RUN.platform_name = AVATAR
P._model_speaks_its_text = lambda: False


print("1) THE SCHEMA'S RANGE WINS OVER THE CONTROL'S")
lo, hi = P._usable_slider_range(41, 251)
chk(f"a 41-251 control is driven at 81-129 ({lo}-{hi})", (lo, hi) == (81, 129),
    "every value above 129 is refused by the model, and the control happily offers 251")
lo, hi = P._usable_slider_range(1, 100)
chk(f"a second field on the same model narrows too ({lo}-{hi})", (lo, hi) == (20, 60),
    "the table holds one entry per field; matching must not stop at the first")


print("\n2) A SLIDER THE SCHEMA SAYS NOTHING ABOUT IS LEFT ALONE")
# Narrowing a slider we know nothing about would silently stop exercising most of its range,
# which is the opposite of what this tool is for.
chk("an unknown range passes through untouched", P._usable_slider_range(0, 7) == (0, 7),
    str(P._usable_slider_range(0, 7)))
P.RUN.model_name = P.RUN.platform_name = "Some Other Model"
chk("and so does every slider on a model with no schema entry",
    P._usable_slider_range(41, 251) == (41, 251), str(P._usable_slider_range(41, 251)))
P.RUN.model_name = P.RUN.platform_name = AVATAR


print("\n3) A TALKING MODEL KEEPS TO THE BOTTOM OF THE RANGE")
# THE AI AVATAR RULE. More frames than the speech covers is what produced "the audio is too
# short" — a message that reads like a bad input file and is really us asking for too much video.
P._model_speaks_its_text = lambda: True
lo, hi = P._usable_slider_range(41, 251)
chk(f"frames are held near the floor when the model speaks ({lo}-{hi:g})",
    lo == 81 and 81 < hi <= 81 + (129 - 81) / 3.0 + 0.001,
    f"got {lo}-{hi} — the whole 81-129 would let the video outlast the audio")
chk("  but it is a RANGE, not a single value",
    hi > lo, f"{lo}-{hi} — pinning it to the floor stops the control being exercised at all")

# ...and the rule is about FRAMES, not about every slider on a talking model.
lo, hi = P._usable_slider_range(1, 100)
chk(f"a non-frame slider on the same model keeps its full schema range ({lo}-{hi})",
    (lo, hi) == (20, 60),
    "narrowing everything because the model talks would stop exercising unrelated controls")
P._model_speaks_its_text = lambda: False


print("\n4) IT SURVIVES WHAT THE PAGE ACTUALLY HANDS IT")
# Slider bounds are read out of the DOM, so they arrive as strings, and sometimes as nothing.
lo, hi = P._usable_slider_range("41", "251")
chk(f"bounds that arrive as text still match ({lo}-{hi})", (lo, hi) == (81, 129),
    "the DOM gives strings; comparing them to numbers without converting matches nothing")
chk("a missing bound is returned unchanged rather than crashing",
    P._usable_slider_range(None, 251) == (None, 251), str(P._usable_slider_range(None, 251)))
chk("  and so is nonsense", P._usable_slider_range("abc", "def") == ("abc", "def"))

# FLOATING POINT. The declared bounds are compared with a tolerance on purpose — a control
# reporting 41.0000001 must still match the entry that says 41.
lo, hi = P._usable_slider_range(41.0000000001, 251.0)
chk(f"a hair of floating-point drift still matches ({lo}-{hi})", (lo, hi) == (81, 129),
    "an exact == here means the narrowing silently stops the day a browser reports 40.99999")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
