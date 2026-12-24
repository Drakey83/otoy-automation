"""When the site's faint example text IS a valid value, use it instead of typing prose over it.

THREE OF TWENTY-ONE FAILURES IN ONE RUN.

  Pixelcut - Product Photo — six margin boxes, each showing '20%' or '3%' as its own example.
    We typed 'Add a dense Pacific fog rolling in' into them. The form stayed invalid, Create
    never lit up, three attempts in a row, and the model never ran.
  HeyGen Avatar 5 (Digital Twin) — the avatar box showed a real preset name, the colour box a
    hex code. We typed video prompts into both.

WHY IT HAPPENED. When we cannot classify a secondary text box from its label and description,
the last resort is a random cinematic sentence. That is a good fallback for a box that wants
prose and a bad one for a box that wants '20%'. Nothing was reading the most authoritative
thing on the page: the site showing an acceptable value, right there, in the field.

WHY IT IS DELIBERATELY NARROW. Most placeholders are an INVITATION — 'Describe the scene you
want' — and copying those back would be worse than the random sentence. So it fires only where
the text cannot be read as an invitation: a short token containing a digit (20%, 1024, 16:9),
or a hex colour. Anything phrased as an instruction, or long enough to be a sentence, falls
through to the existing behaviour untouched.

A proper-name preset ('Abigail Office Front') is deliberately NOT covered. It needs a
judgement about whether the site accepts that exact name back, and that question goes to the
user rather than being guessed at.

This is pure classification over strings, so it drives the real function directly — no browser
needed, and no source-reading either.
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

from oa_text_fields import _looks_like_an_invitation, _smart_text_value  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) THE REPORTED CASES — the site's example is used verbatim")
REAL = [
    ("Left Margin",        "20%",      "Pixelcut: we typed a fog sentence into this"),
    ("Right Margin",       "3%",       "Pixelcut: five more like it on the same form"),
    ("Background Color",   "#1A1A1A",  "HeyGen: we typed a video prompt into a colour box"),
    ("Width",              "1024",     ""),
    ("Aspect Ratio",       "16:9",     ""),
    ("Duration",           "5s",       ""),
]
for label, ph, why in REAL:
    got = _smart_text_value(label, "", ph, True)
    chk(f"{label} placeholder {ph!r} is used as-is", got == ph,
        f"got {got!r}{' — ' + why if why else ''}")

print("\n2) AN INVITATION IS STILL AN INVITATION — the thing that must not regress")
# Copying these back would be worse than the random sentence they currently get.
INVITES = [
    ("Prompt", "Describe the scene you want"),
    ("Prompt", "e.g. 1024"),
    ("Tags",   "comma, separated, tags"),
    ("Notes",  "Enter your notes here"),
    ("Style",  "Optional style hint"),
    ("Prompt", "What should the video show?"),
]
for label, ph in INVITES:
    chk(f"{ph!r} is recognised as an invitation", _looks_like_an_invitation(ph))
    got = _smart_text_value(label, "", ph, True)
    chk("  ...and is not typed back", got != ph, f"got {got!r}")

print("\n3) THE BOUNDARY — what deliberately does NOT trigger")
# REVERSED, on evidence. This originally asserted that a proper-name preset was NOT used,
# because whether the site accepts that exact name back looked like a judgement for the user.
# It is not a judgement: the site's own schema for HeyGen Avatar 5 ships the avatar field with
# examples ['Abigail Office Front', 'Abigail Office Side', 'Abigail Sofa Front', ...]. The
# placeholder is one of a published list of valid values.
#
# That model failed three times with three DIFFERENT errors, which is the signature of a value
# changing between attempts: a dedicated pass set the preset, and this pass — having nothing
# better — replaced it with a video prompt. Two passes disagreeing about one field.
chk("a proper-name preset IS used — the site publishes it as a valid value",
    _smart_text_value("Avatar", "", "Abigail Office Front", True) == "Abigail Office Front",
    "typing a video prompt over a published preset name is what produced three different "
    "avatar errors in three attempts")
chk("and so is a voice preset", 
    _smart_text_value("Voice", "", "Warm Pro Narrator", True) == "Warm Pro Narrator")
chk("but a single capitalised word is NOT a preset",
    _smart_text_value("Style", "", "Optional", True) != "Optional",
    "too easily an ordinary hint rather than a value")
chk("and neither is a sentence, even a capitalised one",
    _smart_text_value("Prompt", "", "A cinematic shot of a city.", True)
    != "A cinematic shot of a city.",
    "trailing punctuation and length are what separate a name from prose")
chk("a bare word with no digit does not trigger",
    _smart_text_value("Mode", "", "fast", True) != "fast",
    "'fast' could equally be a hint; the digit is what makes a token unambiguous")
chk("a long token does not trigger",
    _smart_text_value("Seed", "", "1234567890123456789", True) != "1234567890123456789",
    "beyond ~12 characters it stops looking like a displayed example")
chk("an empty placeholder is harmless", _looks_like_an_invitation(""))
chk("and so is None", _looks_like_an_invitation(None))

print("\n4) IT RUNS BEFORE EVERYTHING ELSE")
# The point of the rule is that the site's own example outranks anything we can infer from
# wording. A label that also matches a keyword rule must still get the placeholder.
chk("a colour label with a hex example gets the hex, not a colour name",
    _smart_text_value("Background Color", "Pick a background colour", "#1A1A1A", True) == "#1A1A1A",
    "the keyword rules would have produced a colour word here")
chk("a size label with a numeric example gets the number",
    _smart_text_value("Width in pixels", "The width of the output", "1024", True) == "1024")

print("\n5) NOTHING BLOWS UP ON ODD INPUT")
for args in ((None, None, None, False), ("", "", "", True), ("L", "", "   ", False)):
    try:
        _smart_text_value(*args)
        chk(f"{args} handled", True)
    except Exception as e:
        chk(f"{args} handled", False, repr(e))

print()
print("A HEX CODE NEEDS EVIDENCE THAT A HEX CODE IS WANTED")
# The rule above this one returned a hex code for ANY label containing "colour", which is how
# Bria - Fibo Gen v1.5's "Color Scheme" box was sent #3B82F6 and refused three attempts running:
# "The color scheme you entered isn't valid. Please choose from the available options, like
# 'warm', 'cool', or 'monochromatic'." A scheme names a look; only a swatch wants a code. The
# randomizer already reasoned exactly this way and this path did not, so the same field got a
# word or a code depending purely on which of the two happened to fill it.
_SCHEME_WORDS = {'warm', 'cool', 'monochromatic', 'vibrant', 'muted', 'pastel'}
chk("a colour SCHEME gets a word, not a code",
    all(_smart_text_value("Color Scheme", "", "", False) in _SCHEME_WORDS for _ in range(25)),
    "a hex code is what the site refused")
chk("  and the word is not always the same one",
    len({_smart_text_value("Color Scheme", "", "", False) for _ in range(40)}) > 1,
    "a frozen value stops the sweep exercising the field")
chk("a label that says 'hex' still gets a code",
    str(_smart_text_value("Hex Color", "", "", False)).startswith("#"))
chk("a hex example in the tooltip is evidence too",
    str(_smart_text_value("Accent Colour", "pick a hex code like #FFFFFF", "", False))
    .startswith("#"))
chk("and a hex PLACEHOLDER is still copied back verbatim",
    _smart_text_value("Color", "", "#FFFFFF", False) == "#FFFFFF",
    "the placeholder rule above must keep winning")

print()
print("WHAT THE SITE ITSELF TOLD US BEATS ANYTHING WE CAN INFER")
# accepted_options_for was consulted in exactly one place — the pass that narrows a PUBLISHED
# enum. Fibo Gen's colour scheme lives inside a structured_prompt whose sub-fields the schema
# does not document at all, so it has no published list to narrow, and the three values the
# site named in its own refusal were written down where nothing would ever look for them.
# Free text is where a remembered answer matters most: with no enum, the fallback is invention,
# and invention is precisely what the site already refused.
import os as _os                    # noqa: E402
import tempfile as _tempfile        # noqa: E402
import oa_model_knowledge as _K     # noqa: E402
from oa_current_model import RUN as _RUN   # noqa: E402

_tmp = _os.path.join(_tempfile.gettempdir(), "otoy_test_accepted_opts.json")
try:
    _os.remove(_tmp)
except OSError:
    pass
_real_fn, _real_cache = _K._learned_constraints_path, _K._LEARNED_CONSTRAINTS
_K._learned_constraints_path = lambda: _tmp
_K._LEARNED_CONSTRAINTS = None
_K._MODEL_CONSTRAINTS = None
try:
    _RUN.reset_for_run()
    _RUN.model_name = _RUN.platform_name = "Probe Colour Model"
    chk("before the site says anything, the field is still filled sensibly",
        _smart_text_value("Color Scheme", "", "", False) in _SCHEME_WORDS)
    _K.remember_accepted_options("Probe Colour Model", "color scheme",
                                 ["warm", "cool", "monochromatic"])
    _K._MODEL_CONSTRAINTS = None
    _seen = {_smart_text_value("Color Scheme", "", "", False) for _ in range(30)}
    chk("afterwards only the values the site named are used",
        _seen and _seen <= {"warm", "cool", "monochromatic"}, f"got {_seen}")
    chk("  and all of them are still used, not just the first",
        len(_seen) > 1, f"only ever {_seen}")
finally:
    _K._learned_constraints_path, _K._LEARNED_CONSTRAINTS = _real_fn, _real_cache
    _K._MODEL_CONSTRAINTS = None
    try:
        _os.remove(_tmp)
    except OSError:
        pass

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
