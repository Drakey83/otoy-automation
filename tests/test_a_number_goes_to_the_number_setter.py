"""A correct diagnosis still fails if it is applied through the wrong kind of control.

Chrono Edit (LoRA : Upscaler) was refused three attempts running:

    "Your upscaled image would be too large. Please use a smaller upscale factor or a
     smaller original image."

The repair worked out exactly the right answer — the field is Upscale Factor, the value is 2 —
and then said:

    self-heal: could not set 'Upscale Factor' to '2' — the setter found no control

There was no missing knowledge and nothing to learn. Upscale Factor is a SLIDER, the verdict
was handed to the enum setter, and the enum setter only knows dropdowns and button groups. The
setter that does handle sliders (and dropdowns, and number boxes) sits in the same file and was
simply never reachable from this branch, so every numeric verdict this repair ever reached was
thrown away at the last step.

Two things are held here: that a number goes to the setter that can write one, and that what
gets remembered afterwards is a CEILING rather than a single permitted value — filing "2" as
the only value the slider accepts would pin it there for every future run, and a run exists to
exercise the model across its range.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_selfheal as SH                                                 # noqa: E402

print("BOTH SETTERS EXIST, WHICH IS WHY ONLY REACHING ONE OF THEM WAS THE WHOLE BUG")
chk("the number setter is there", hasattr(SH, "_put_a_number_on"))
chk("the enum setter is there", hasattr(SH, "_set_enum_field"))

_src = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
_i = _src.index("_as_number = None")
_branch = _src[_i:_i + 2200]

print("\nA FIELD WITH NO LISTED CHOICES WHOSE VALUE IS A NUMBER GOES TO THE NUMBER SETTER")
chk("the value is read as a number first", "float(value.replace" in _branch)
chk("  only when the field has no choices of its own",
    'if not match.get("options")' in _branch,
    "a dropdown reading '2' is still a dropdown and must keep going to the enum setter")
_num = _branch.index("_put_a_number_on(page, match")
_enum = _branch.index("_set_enum_field(page, match")
chk("  the number setter is tried before the enum setter", _num < _enum)
chk("  and the enum setter is still the fallback, not deleted",
    "if not did:" in _branch[_num:_enum + 200],
    "a label that looks numeric can still be a button group")

print("\nAND A NUMBER IS REMEMBERED AS A CEILING, NOT AS THE ONLY ALLOWED VALUE")
_k = _src.index("_save_learned_constraint(model, match[")
_learn = _src[_k - 200:_k + 500]
chk("a numeric verdict saves a max", "{'max': _as_number}" in _learn)
chk("  and a non-numeric one still saves the choice",
    "remember_accepted_options(model" in _learn,
    "the enum half of this repair was working and must not be lost")

print("\nAND THE FAILURE MESSAGE ONLY APPEARS WHEN BOTH SETTERS HAVE REALLY BEEN TRIED")
_msg = _src.index("could not set {match['name']!r}")
_between = _src[_enum + _i:_msg]
chk("no early return sits between the two attempts and the complaint",
    "return False" not in _between,
    "otherwise the message says 'no control' having tried one kind of control")

print("\nAND THE MODEL THAT TAUGHT THIS IS STILL SHAPED THE WAY THE FIX ASSUMES")
# If Upscale Factor ever gains declared choices, the numeric branch stops applying to it and
# this fix quietly stops covering the case it was written for.
from oa_model_knowledge import schema_for                                # noqa: E402
_props = ((schema_for("Chrono Edit (LoRA : Upscaler)") or {}).get("properties") or {})
if not _props:
    print("   SECTION SKIPPED: no schema for that model on this machine yet")
else:
    _fac = next((v for k, v in _props.items() if re.fullmatch(r"upscale_factor", k, re.I)), None)
    chk("its upscale factor is a number", bool(_fac) and _fac.get("type") == "number", repr(_fac))
    chk("  with no enum, so the enum setter could never have written it",
        bool(_fac) and not _fac.get("enum"))
    chk("  and a real range, which is what a ceiling narrows",
        bool(_fac) and _fac.get("maximum") is not None,
        "pinning it to one value instead would stop the run exercising the model")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
