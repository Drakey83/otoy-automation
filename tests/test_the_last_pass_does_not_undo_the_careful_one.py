"""Whichever pass fills an enum LAST is the one that decides, so both must know the rules.

WHAT THIS IS FOR. Two passes set choice fields. `_ensure_schema_fields` is the careful one: it
narrows the published options by what this server has actually accepted AND by what a partner
field allows, and it had been doing both correctly for weeks. `_enforce_schema_enum_selection`
is a failsafe that runs AFTER it, and it picked from the raw published list — longest token
first, so a shorter valid value can never be shadowed by a longer one during substring matching.

On Hi3D that ordering is exactly wrong. The published list is

    512, 1024, 1536, 1536pro, 1536fast, 1536profast

so longest-first hands back `1536profast`, and the site answers:

    "The resolution you selected, '1536profast', is not supported.
     Please choose from '1536fast' or '1536pro' for image generation."

Both Hi3D models spent all three attempts of the 2026-08-30 run that way, and were written up
as the site refusing values it publishes itself. The narrowing was never wrong; the last pass
simply did not route through it — the third time this project has paid for a reader that works
and a caller that does not reach it.

THE FIX IS ONE FUNCTION BOTH PASSES ASK, not a second copy of the logic, which is why the check
below asserts the call appears twice rather than testing one pass and hoping about the other.
"""
import io
import os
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


import oa_field_pairs as P                                              # noqa: E402
import oa_learning as L                                                 # noqa: E402
import oa_selfheal as S                                                 # noqa: E402

# ── 1. the value a partner field rules out is never offered ───────────────────────────────
print("\nWHAT HI3D PUBLISHES, AND WHAT ITS 'model' FIELD ACTUALLY ALLOWS")
PUBLISHED = ["512", "1024", "1536", "1536pro", "1536fast", "1536profast"]
for name in ("Hi3D", "Hi3D (Multi-view)"):
    values, notes = P.the_values_worth_offering(name, name, "resolution", "Resolution",
                                                list(PUBLISHED))
    chk(f"{name}: narrowed from the published six", len(values) < len(PUBLISHED),
        f"got {values} — the partner rule in the field's own description was not read")
    chk(f"{name}: never offers the value the site quotes back when it refuses",
        "1536profast" not in values, f"got {values}")
    # THE ORDER MATTERS AS MUCH AS THE SET, because the failsafe sorts longest-first and takes
    # the front of that list. A narrowing that still leaves the bad value reachable is not one.
    chk(f"{name}: longest-token-first now lands on a legal value",
        sorted(values, key=len, reverse=True)[0] != "1536profast",
        "this is the exact pick the failsafe makes")
    chk(f"{name}: says why in the log", any("decides what is legal" in n for n in notes),
        "a narrowing nobody can see in the log reads the same as one that never happened")

# AND THE PARTNER IS PINNED TO MATCH — pinning one half is what failed before.
chk("the 'model' field is pinned to the version those resolutions are legal for",
    P.the_values_to_offer("Hi3D", "model") == ["hitem3dv2.1"],
    f"got {P.the_values_to_offer('Hi3D', 'model')}")

print("\nAND BOTH PASSES ASK THE SAME FUNCTION")
_src = io.open(os.path.join(BASE, "oa_form_prefill.py"), encoding="utf-8").read()
chk("the narrowing is reached from two places, not one",
    _src.count("the_values_worth_offering(") >= 2,
    "the failsafe pass runs last and wins; if it does not narrow, nothing upstream matters")
chk("  and the failsafe is one of them",
    "enum failsafe [" in _src,
    "_enforce_schema_enum_selection is the pass that overwrote a correct 1536pro")

# ── 2. a ceiling stated as an instruction ─────────────────────────────────────────────────
print("\nA CEILING THE SITE STATES AS AN INSTRUCTION")
# "Please shorten it to 241 frames or less" carries no example, no "choose", and no
# "<setting> of <value>", so every pattern this reader had missed it and AI Avatar
# (multi-text) resent the same frame count three times.
chk("241 frames is read", S.numbers_the_message_offers(
    "Your video is too long. Please shorten it to 241 frames or less and try again.") == [241])
chk("  and 'no more than 8 images' too", S.numbers_the_message_offers(
    "Please use no more than 8 images in a single request.") == [8])

print("\n...and a length in TIME is still left to the parser that owns it")
# The identical sentence about seconds means trim the FILE, not set a control. Reading it here
# would pre-empt the duration parser and set some numeric field to 6 instead.
_secs = "Your video exceeds the maximum allowed length. Please shorten it to 6 seconds or less."
chk("seconds are not read as a control's value", S.numbers_the_message_offers(_secs) == [],
    f"got {S.numbers_the_message_offers(_secs)}")
chk("  and the duration parser still reads it", S._mk_parse_duration_cap(_secs) == 6.0)

print("\n...and the readings that already worked are unchanged")
for msg, want, why in [
    ("Use a number of frames that is 6 plus a multiple of 12 (e.g., 18, 30, 42).",
     [18, 30, 42], "worked examples must still beat the arithmetic in the same sentence"),
    ("Please choose a video speed of 1.5 or less.", [1.5],
     "a decimal on a 0.1-step control"),
    ("Please choose 81 or 85 frames.", [81, 85], "a plain instruction"),
]:
    chk(f"unchanged: {why}", S.numbers_the_message_offers(msg) == want,
        f"got {S.numbers_the_message_offers(msg)}, wanted {want}")

# ── 3. the site's possessive ──────────────────────────────────────────────────────────────
print("\nA COMPLAINT ABOUT OUR FILE, WORDED WITHOUT THE WORD 'YOU'")
# The vocabulary held 'the video you' and 'your video', so the site's commonest phrasings —
# "The video's resolution is too high", "The image is too large" — were not recognised as
# being about a file at all, and every branch gated on that answered none of them.
for msg, why in [
    ("The video's resolution is too high. Please try a lower resolution, as the maximum "
     "supported resolution is 5K (5120x2880 pixels).", "Clarity Ai - Crystal Upscaler [V2V]"),
    ("The image's dimensions are too large. Please use a smaller one.", "the possessive"),
    ("Your image has an unsupported aspect ratio.", "'your image', which was also missing"),
]:
    chk(f"recognised as being about our file ({why})",
        L._heal_means("about_a_file", msg.lower()))

print("\n...and a complaint about something else is still not about a file")
# THE BARE SUBJECT IS NOT THE POSSESSIVE, and the difference is not pedantry. Widening this to
# "the audio is" made the file-swap cure fire on AI Avatar's "The audio is too short ... or
# reduce the number of frames requested" — speech this run generated from typed text, where
# swapping a file repairs nothing and the real cure (lengthen the text) is skipped. A wrong
# repair is worse than a missing one, because it looks like the failure was handled.
for msg, why in [
    ("Your prompt was flagged by the safety checker.", "a prompt is not a file"),
    ("The reference ID you provided is too long.", "a text box is not a file"),
    ("Please provide at least one prompt or bounding box prompt.", "a missing setting"),
    ("The audio is too short. Please provide audio that is at least 5.32 seconds long, or "
     "reduce the number of frames requested.", "AI Avatar's GENERATED speech, not an upload"),
]:
    chk(f"  not a file complaint ({why})", not L._heal_means("about_a_file", msg.lower()))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
