"""A description of the shape is not an answer, and a sibling label is still a label.

Two defects that cost whole models every attempt of the run of 25 August, both in the path
that answers "the value you entered isn't valid".

ONE — THE TEMPLATE. Smart Resize failed three times with

    "The image size you entered isn't valid. Please use the format 'WIDTHxHEIGHT', like
     '1920x1080'."

The option extractor read both quoted tokens. The template sorted first, so the box was set
to the literal text WIDTHxHEIGHT and the site said the same thing again. The site had
offered a real value in the same sentence — it always does, because a template alone would
be useless to a person too.

TWO — THE SIBLING LABEL. `_set_enum_field` identifies a control by its own and its
ANCESTORS' text. That is right for a dropdown inside a labelled block and blind to a label
that is a plain sibling of its field, which is a shape the site also uses. The
conditional-requirement heal hit this first ("no control named 'target pose' is on this
form", about a form that had exactly that), and the enum heal has the same hole.
"""
import asyncio
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.async_api import async_playwright                # noqa: E402
import oa_selfheal as S                                          # noqa: E402
from oa_form_prefill import set_the_box_under_the_label          # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


# ── 1. the site's lists are still read correctly ──────────────────────────────────────────
print("\nthe site lists its own valid choices, and they are read")
CASES = [
    ("The sync mode you entered isn't valid. Please choose from: 'cut_off', 'loop', "
     "'bounce', 'silence', or 'remap'.", "cut_off", "Sync Lipsync v2 / v3"),
    ("The model you selected is no longer supported. Please choose \"F5-TTS\" or another "
     "available model.", "F5-TTS", "F5 TTS (Speech)"),
    ("The video resolution you provided is not supported. Please use '720p' for video "
     "resolution.", "720p", "Decart - Lucy Edit (Pro)"),
    ("The aspect ratio you entered is invalid. Please use 'auto' or a W:H format "
     "(e.g., 16:9).", "auto", "Vidu Q2 Pro (Reference)"),
]
for msg, first, who in CASES:
    got = S._enum_options_from_error(msg.lower(), msg)
    chk(f"{who}: reads {first!r}", bool(got) and got[0] == first)

# QUOTED VALUES OUTRANK A LIST DUG OUT OF PROSE, and until 2026-08-26 they did not.
# B0 collects the site's own quoted tokens and says in its comment that they are "far more
# reliable than trying to find the end of a list inside prose" — and the anchor walk below
# it then replaced that answer whenever its own was longer. Live, on Smart Resize:
#
#     "...Please use the format 'WIDTHxHEIGHT', such as '1920x1080'."
#
# B0 read both quoted tokens; the anchor walk read the tail after "use", split it on the
# comma, and produced ['such']. That went into the box three attempts running.
# AND ORDINARY ENGLISH IS NOT A VALUE EITHER. The sentence-based passes hand over whatever
# word follows their anchor when they find no list, and "Please use the format 'WIDTHxHEIGHT'"
# yielded 'the'. That was not merely typed into a box — it was WRITTEN DOWN, and the learned
# store carried {"format": {"accepts": ["the"]}} against Smart Resize into every later run.
# A wrong lesson outlives the attempt that produced it.
print("\nan ordinary English word is never learned as an accepted value")
_HEAL_SRC = io.open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                 "oa_selfheal.py"), encoding="utf-8").read()
# THE TOKENS ARE PARSED, NOT SEARCHED FOR. A substring test found 'the' inside 'either' and
# 'another', so deleting 'the' from the list changed nothing and the check stayed green —
# proved by deleting it and watching this suite pass. A check that cannot fail is worse than
# no check, because it is counted.
# The set's own closing line, not the first "}" in the text — one of the comments inside it
# quotes a JSON fragment, and stopping at that brace parsed only a third of the words.
_i = _HEAL_SRC.find("_NOT_A_VALUE = {")
_lines = _HEAL_SRC[_i:].splitlines()
# COMMENT LINES ARE STRIPPED FIRST. The comment explaining this very filter quotes 'the' as
# its example, so parsing the block wholesale found the word in the prose rather than in the
# set — and deleting it from the set left the check green. Proved by deleting it twice: once
# with a substring test, once with a parse that read the comments.
_body = []
for _ln in _lines[1:]:
    if re.match(r"^\s*\}\s*$", _ln):
        break
    if _ln.strip().startswith("#"):
        continue
    _body.append(_ln)
_WORDS = set(re.findall(r"'([^']+)'", "\n".join(_body)))
for _w in ("the", "such", "like", "either", "please", "format"):
    chk(f"{_w!r} is refused as a value", _w in _WORDS)
# THE SAME LIST GUARDS THE LEARNING, not only the typing — what gets remembered is the
# FILTERED list, so a word rejected here can never reach the store.
#
# Anchored on the exact call, not on the function name: there are two call sites and the
# first belongs to a different branch entirely. A check written against the name alone
# compared the wrong one and passed while proving nothing — caught by reading its own
# output rather than trusting the green.
_filter_at = _HEAL_SRC.find("if str(o).strip().lower() not in _NOT_A_VALUE")
_learn_at = _HEAL_SRC.find("remember_accepted_options(RUN.model_name, subj, opts)")
chk("the enum branch remembers the FILTERED options", _filter_at > 0 and _learn_at > 0)
chk("...and filters them before remembering them", 0 < _filter_at < _learn_at)

print("\nthe site's own quoted values are not replaced by a guess from the prose")
_smart = S._enum_options_from_error(
    "the image dimensions you entered are incorrect. please use the format 'widthxheight', "
    "such as '1920x1080'.",
    "The image dimensions you entered are incorrect. Please use the format 'WIDTHxHEIGHT', "
    "such as '1920x1080'.")
chk("Smart Resize: the quoted tokens win", _smart == ["WIDTHxHEIGHT", "1920x1080"])
chk("...so the connective 'such' never becomes a value", "such" not in _smart)

# AND THE UNQUOTED CASES STILL WORK, which is what the anchor walk is for. Both of these
# are named in that code's own comments as failures it was written to fix, so a gate on it
# must not cost them.
for msg, want, who in (
        ("To use transparent backgrounds, please choose WebP or PNG as your output format.",
         ["WebP", "PNG"], "GPT Image 1 (Edit)"),
        ("Allowed values are mp4, mov or webm when uploading a clip.",
         ["mp4", "mov", "webm"], "a greedy anchor"),
        ("no longer supported. Please choose a different voice, like F5-TTS, to continue.",
         ["F5-TTS"], "a single example")):
    chk(f"{who}: still {want}", S._enum_options_from_error(msg.lower(), msg) == want)


# ── 2. the template is filtered out and the example survives ──────────────────────────────
#
# The filter lives inline in the heal, so it is restated here in the same form. A template is
# uppercase words joined by a separator and carrying no digits.
TEMPLATE = re.compile(r'^[A-Z]{1,12}(?:[:xX×/_-][A-Z]{1,12})+$')

print("\na format template is not a value")
for tok in ("WIDTHxHEIGHT", "W:H", "HH:MM:SS", "WIDTH_HEIGHT"):
    chk(f"{tok!r} is refused as a value", bool(TEMPLATE.match(tok)))

print("\n...and a real uppercase choice still is one")
# THE NEIGHBOURS THAT MUST SURVIVE. Ideogram v3 (Transparent) answers with TURBO / BALANCED
# / QUALITY, and F5 TTS with F5-TTS — a filter that took those would break working models.
for tok in ("TURBO", "BALANCED", "QUALITY", "F5-TTS", "720p", "auto", "cut_off", "16:9"):
    chk(f"{tok!r} is kept", not TEMPLATE.match(tok))

smart = S._enum_options_from_error(
    "the image size you entered isn't valid. please use the format 'widthxheight', "
    "like '1920x1080'.",
    "The image size you entered isn't valid. Please use the format 'WIDTHxHEIGHT', "
    "like '1920x1080'.")
kept = [o for o in smart if not TEMPLATE.match(str(o).strip())]
chk("Smart Resize: the template is dropped and the example kept", kept == ["1920x1080"])


# ── 3. a sibling label is found ───────────────────────────────────────────────────────────
PAGE = """
<div class="generation-field-label">Mode</div>
<input type="text" id="plain" value="">
<div class="generation-field-label">Sync Mode</div>
<input type="text" id="sync" value="">
<div class="generation-field-label">Image Size</div>
<input type="text" id="size" value="">
"""


async def live():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(PAGE)

        print("\nthe box under a sibling label is found and set")
        chk("an exact label match lands",
            await set_the_box_under_the_label(page, "Image Size", "1920x1080"))
        chk("...in the right box",
            await page.eval_on_selector("#size", "e => e.value") == "1920x1080")

        # EXACT BEFORE LOOSE. This form has both "Mode" and "Sync Mode"; a message that said
        # 'mode' must not be handed the more specific one when the plain one exists.
        chk("loose matching prefers the exact label when there is one",
            await set_the_box_under_the_label(page, "mode", "cut_off", loose=True))
        chk("...so 'Mode' got it, not 'Sync Mode'",
            await page.eval_on_selector("#plain", "e => e.value") == "cut_off"
            and await page.eval_on_selector("#sync", "e => e.value") == "")

        await page.set_content("""
            <div class="generation-field-label">Sync Mode</div>
            <input type="text" id="sync" value="">""")
        chk("with no exact label, loose finds the one that contains the word",
            await set_the_box_under_the_label(page, "mode", "cut_off", loose=True))
        chk("...and it landed", await page.eval_on_selector("#sync", "e => e.value")
            == "cut_off")

        chk("a label nothing matches sets nothing",
            not await set_the_box_under_the_label(page, "nonexistent", "x", loose=True))

        await b.close()


asyncio.run(live())

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
