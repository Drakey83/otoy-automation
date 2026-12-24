"""What the self-healer understands from a site refusal — unit tests, no browser.

WHY THESE EXIST NOW AND NOT BEFORE. These functions were buried in the middle of the engine's
4,800-line file; reaching them meant importing the whole engine, and one of them was never
called by any test at all. Lifting the cluster into oa_selfheal.py made them ordinary functions
you can hand a string to, which is the concrete payoff of that extraction — so this is the first
thing written after it.

WHAT THEY DECIDE. When the site refuses a generation it usually says why, in a sentence meant
for a person. Two pure functions read that sentence:

  _learn_constraint_from_error  which FIELD it is about, and what range that field allows —
                                then remembers it, so the next attempt on this model starts in
                                bounds instead of failing the same way again
  _enum_options_from_error      which VALUES a picker will actually accept, listed inside the
                                complaint about the one we chose

Both fail by returning a WRONG ANSWER rather than by crashing, which is the shape that needs
tests: a mis-parsed label is learned and stored, and then quietly never matches any real control
— the model keeps failing identically every run while the log says a constraint was learned.

THE NEGATIVE CASES ARE MOST OF THE VALUE. An error that is not about a numeric range must learn
NOTHING, because a bad guess is written to disk and consulted on every future run of that model.
"""
import io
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


import oa_selfheal as H                                                 # noqa: E402

# Nothing may reach the real learned-constraints file — it is live state the app reads on every
# run, and a test that writes to it would teach the app something a person never saw.
LEARNED = []
H._save_learned_constraint = lambda model, label, constraint: LEARNED.append(
    (model, label, constraint))


def learn(error_text, model="Some Model [T2V]"):
    LEARNED.clear()
    got = H._learn_constraint_from_error(model, error_text)
    return got, (LEARNED[0] if LEARNED else None)


print("1) A RANGE IN THE REFUSAL IS LEARNED, WITH THE RIGHT FIELD NAME")
for text, want_label, want_min, want_max in (
        ('Validation failed for field "Num Frames": must be between 81 and 129',
         "Num Frames", 81, 129),
        ('Guidance Scale must be between 1 and 20', "Guidance Scale", 1, 20),
        ('"Steps" should be between 4 and 50', "Steps", 4, 50),
):
    got, rec = learn(text)
    chk(f"learned from {text[:44]!r}…", got and rec is not None)
    if rec:
        chk(f"  the field is {want_label!r}", rec[1] == want_label, f"got {rec[1]!r}")
        chk(f"  the range is {want_min}-{want_max}",
            rec[2].get("min") == want_min and rec[2].get("max") == want_max, str(rec[2]))

print("\n2) COMMA-GROUPED NUMBERS ARE READ, which is a bug that cost a run every time")
# Hyper3d Rodin's real phrasing. Every pattern expected plain digits, so "20,000" matched none
# of them, nothing was learned, and the model failed identically on every single run.
got, rec = learn('Validation failed for field "mesh quality": must be between 20,000 and 2,000,000')
chk("a thousands separator does not defeat the parser", got and rec is not None)
if rec:
    chk(f"  and the range is the real one ({rec[2]})",
        rec[2].get("min") == 20000 and rec[2].get("max") == 2000000, str(rec[2]))

print("\n3) THE FIELD NAME IS TRIMMED TO WHAT A CONTROL IS ACTUALLY LABELLED")
# THE LABEL IS MATCHED VERBATIM against the input's own label text, so "your selected mesh
# quality" — Hyper3d Rodin's real wording — would be learned and then never match a control
# labelled "mesh quality". Learned yet useless is worse than not learned: the log says it worked.
for phrasing, want in (
        ("your selected mesh quality must be between 1 and 10", "mesh quality"),
        ("the current frame count must be between 1 and 10", "frame count"),
        ("a chosen sampler must be between 1 and 10", "sampler"),
        ("This Guidance must be between 1 and 10", "Guidance"),
):
    got, rec = learn(phrasing)
    chk(f"{phrasing[:38]!r}… -> {want!r}", bool(rec) and rec[1] == want,
        f"got {rec[1]!r}" if rec else "learned nothing")

print("\n4) AND AN ERROR THAT IS NOT ABOUT A RANGE TEACHES NOTHING")
# A wrong guess here is WRITTEN TO DISK and consulted on every future run of this model, so
# silence is the only safe answer when the sentence is not a numeric rejection.
for text in (
        "Your account has insufficient credits.",
        "We couldn't find the page or feature you requested.",
        "The audio is too short for the requested number of frames.",
        "Internal server error",
        "",
):
    got, rec = learn(text)
    chk(f"nothing learned from {text[:44]!r}", not got and rec is None,
        f"learned {rec}")
chk("nor from a missing model name", not learn("x must be between 1 and 5", model="")[0])


print("\n5) THE OPTIONS A PICKER WILL ACCEPT, READ OUT OF THE COMPLAINT")
# THE REAL MESSAGES, taken from the function's own record of what each one broke. My first
# draft invented plausible-looking errors instead, asserted on them, and produced three
# failures that said nothing about the code — the parser is deliberately anchored to specific
# phrasings, so a message it was never built for returning nothing is correct behaviour, not a
# defect. Each of these is a sentence the site actually sent, and a generation it actually cost.
for text, expect, why in (
        ("Please choose 'jpeg' or 'png' for your output",
         {"jpeg", "png"},
         "quoted options — the apostrophe used to stop the parser dead, and Qwen image failed "
         "every attempt with both valid answers in the message"),
        ('Allowed values are "512x512" or "1024x1024"',
         {"512x512", "1024x1024"},
         "the phrase-based passes found nothing at all here"),
        ("To use transparent backgrounds, please choose WebP or PNG as your output format.",
         {"webp", "png"},
         "the first anchor is the 'use' in 'To use', eight words before the real list — this "
         "came out as PNG alone on GPT Image 1 (Edit), three identical attempts"),
        ("Allowed values are mp4, mov or webm when uploading a clip.",
         {"mp4", "mov", "webm"},
         "a greedy anchor ate the whole sentence and left a fragment with no list in it"),
):
    got = H._enum_options_from_error(text.lower(), text)
    lowered = {str(g).strip().lower() for g in (got or [])}
    chk(f"read {sorted(expect)} from {text[:40]!r}…", expect.issubset(lowered),
        f"got {got} — {why}")

# WHAT MUTATION SHOWED, recorded rather than left as a false sense of coverage. Disabling the
# quoted-value pass entirely changes NOTHING here: the comma/or list pass reads all four of
# these messages on its own. Both exist because of the same incidents — the quoted pass was
# added because the list pass "kept only the first option", and the list pass was then taught
# to accept a leading quote — so today they overlap completely on the real phrasings. That is
# two belts rather than a gap, but this suite cannot tell you which one is doing the work, and
# saying so is better than implying it covers both.

print("\n6) AND IT DOES NOT INVENT OPTIONS WHERE THERE ARE NONE")
for text in ("Your account has insufficient credits.",
             "Internal server error",
             "The model is temporarily unavailable."):
    got = H._enum_options_from_error(text.lower(), text)
    chk(f"nothing read from {text[:40]!r}", not got,
        f"got {got} — picking one of these burns a generation on another invalid value")

print()
print("A RULE STATED IN ORDINARY WORDS IS HEALED IN THE SAME ATTEMPT")
# The number branch needs the message to OFFER values ("such as 5", "choose 5"). The site
# more often states a rule instead — "The guidance scale must be 5 or less" — which the
# learner already parses for the NEXT run. Reading it here too saves the SAME attempt:
# Bria - Fibo (Edit) spent six attempts across two runs being told that sentence while the
# field sat on the page. Driven against a real page with two number fields, so the check
# also proves it edits the field the message names and not its neighbour.
import asyncio as _aio8                                                 # noqa: E402
import oa_selfheal as _H8                                               # noqa: E402

_TWO_FIELDS = """<!doctype html><html><body>
 <div><div class="generation-field-label">Guidance scale (CFG)</div>
   <input type="number" min="1" max="20" value="14"></div>
 <div><div class="generation-field-label">Steps Num</div>
   <input type="number" min="20" max="50" value="30"></div>
</body></html>"""


async def _heal_a_stated_rule():
    from playwright.async_api import async_playwright
    async with async_playwright() as _pw:
        _b = await _pw.chromium.launch(headless=True)
        _pg = await _b.new_page()
        await _pg.goto("about:blank")
        await _pg.set_content(_TWO_FIELDS)
        _msg = "The guidance scale must be 5 or less. Please choose a lower value to proceed."
        _did = await _H8._heal_a_number_the_error_names(_pg, _msg.lower(), _msg)
        _vals = await _pg.evaluate(
            "() => Array.from(document.querySelectorAll('input')).map(i => i.value)")
        await _b.close()
        return _did, _vals


_did8, _vals8 = _aio8.run(_heal_a_stated_rule())
chk("the heal acts on a rule the site merely states", bool(_did8),
    "the message offers no number in the shapes the older branch needs, and the whole cure "
    "is written in it")
chk("  setting the named field inside the stated limit",
    float(_vals8[0]) <= 5,
    f"{_vals8[0]} — the site said 5 or less")
chk("  and leaving the field beside it alone", _vals8[1] == "30",
    f"{_vals8[1]} — a heal that edits the wrong control is worse than no heal")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
