"""When the site states a rule, the app obeys it from then on — the whole point of the thing.

WHY THIS EXISTS. In the 1,135-model run of 2026-08-25 the site stated a precise, obeyable
rule in fifteen separate refusals — a number to stay under, a character cap, a set of words
to choose from — and NOT ONE of them survived the run. Three attempts each, the same value
every time, on models whose answer was written in the refusal we had already read.

The parsers were not the problem; the joining-up was:

  * the numeric parser was handed messages whose FIELD it could not name, because the
    matcher wanted the literal word "field" or double quotes and the site writes
    "The 'Influence' value for your structure is too high";
  * "under" — the plainest word for a maximum — was missing from the numeric vocabulary
    while its sibling parser twenty lines away had known it since it was written;
  * the character-cap parser was only ever pointed at help text, never at a refusal;
  * a learned cap was keyed on the sentence's phrasing ("image reference name") and looked
    up by the form's ("Reference Name"), so it could be written and never read;
  * and the label reader climbed so far that every field inherited its neighbours' labels.

Each of those is asserted below by DRIVING it — a sentence in, a stored rule out, a real
page trimmed — never by reading the source for a phrase.
"""

import asyncio
import atexit
import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + ("" if cond else f"   {extra}"))
    ok = ok and bool(cond)


import oa_model_knowledge as K                                          # noqa: E402
import oa_learning as L                                                 # noqa: E402
import oa_form_prefill as FP                                            # noqa: E402

print("1) WHICH FIELD THE REFUSAL IS ABOUT")
# The site's real sentences, verbatim from the run log.
NAMED = [
    ("The 'Influence' value for your structure is too high. Please reduce it to 1 or less "
     "to continue.", "influence"),
    ("The 'Guidance Scale' value is too high. Please choose a number between 1 and 5.",
     "guidance scale"),
    ("The video's frame rate is outside the allowed range. Please ensure it is between 20 "
     "and 30 frames per second to proceed.", "frame rate"),
    ("The image reference name is too long. Please shorten it to 30 characters or less.",
     "image reference name"),
    ("The reference ID you provided is too long. Please ensure it is 48 characters or less.",
     "reference id"),
    ("The sync mode you entered isn't valid. Please choose from: 'cut_off', 'loop', "
     "'bounce', 'silence', or 'remap'.", "sync mode"),
    ("The aspect ratio you entered is invalid. Please use 'auto' or a W:H format "
     "(e.g., 16:9).", "aspect ratio"),
    ('Server rejected generation: Invalid form configurationValidation failed for field '
     '"Video Size"', "video size"),
]
for _msg, _want in NAMED:
    _got = (K.field_the_message_names(_msg) or "").strip().lower()
    chk(f"  {_want!r} is named by its own refusal", _got == _want,
        f"got {_got!r} — a rule with the wrong field attached is obeyed forever against a "
        f"field that does not exist")

# And the ones that name no field at all must say so rather than inventing one.
DECLINED = [
    "We're experiencing a technical issue and couldn't process your request.",
    "We couldn't detect a face in your image. Please try another image with a clear view.",
    "Your audio is too long. Please keep it under 15 seconds for processing.",
]
for _msg in DECLINED:
    chk(f"  nothing is invented from {_msg[:38]!r}…",
        K.field_the_message_names(_msg) is None,
        "the site's own outage would become a permanent rule about a made-up field")

print()
print("2) THE RULE ITSELF, READ OUT OF THE SENTENCE")
RULES = [
    ("The 'Influence' value for your structure is too high. Please reduce it to 1 or less.",
     {"max": 1.0}),
    ("The 'Guidance Scale' value is too high. Please choose a number between 1 and 5.",
     {"min": 1.0, "max": 5.0}),
    ("The video's frame rate is outside the allowed range. Please ensure it is between 20 "
     "and 30 frames per second.", {"min": 20.0, "max": 30.0}),
    ("The image reference name is too long. Please shorten it to 30 characters or less.",
     {"max_chars": 30}),
    ("The reference ID you provided is too long. Please ensure it is 48 characters or less.",
     {"max_chars": 48}),
]
for _msg, _want in RULES:
    _got = K.the_rule_the_site_stated(_msg)
    chk(f"  {_msg[:44]!r}… → {_want}",
        _got is not None and _got[1] == _want,
        f"got {_got!r}")
chk("  and a site outage states no rule",
    K.the_rule_the_site_stated("We're experiencing a technical issue. Please try again.") is None)

# THE NOUN THAT FOLLOWS THE NUMBER. This shape names its field and its limit in one breath
# and matched none of the patterns, because none of them is about a quantity. The NUMBER was
# being parsed perfectly well the whole time; the field it belonged to was not, so nothing
# could be recorded and nothing clamped. Three models in one run of fifteen, each failing
# all three attempts on a sentence that states the answer plainly.
for _m, _want, _who in (
        ("You can only generate up to 8 frames at a time. Please reduce the number of "
         "frames and try again.", ("frames", {"max": 8.0}), "Rife"),
        ("You can only request up to 4 frames at a time. Please reduce the number of "
         "frames and try again.", ("frames", {"max": 4.0}), "Rife [V2V]"),
        ("You can upload a maximum of 4 images. Please reduce your selection and try "
         "again.", ("images", {"max": 4.0}), "Rife [V2V], the other one")):
    chk(f"a quantity names its own field — {_who}",
        K.the_rule_the_site_stated(_m) == _want,
        f"{K.the_rule_the_site_stated(_m)!r}")

# A UNIT IS NOT A FIELD. Reading the noun after a number finds the UNIT in a duration
# sentence, and 'seconds long' would be written down as a field and clamped forever after.
for _m, _why in (
        ("Please use a video no more than 10 seconds long.", "a duration's unit"),
        ("Please ensure it is 48 characters or less and try again.", "a length's unit")):
    chk(f"a unit is not recorded as a field ({_why})",
        K.the_rule_the_site_stated(_m) is None,
        f"{K.the_rule_the_site_stated(_m)!r} — durations and lengths have their own parsers")

# AND THE NAMED-FIELD SENTENCES STILL WIN, because the quantity pattern is last in the list.
chk("a sentence that names its field outright is unaffected",
    K.the_rule_the_site_stated("The reference ID you entered is too long. Please ensure it "
                               "is 48 characters or less and try again.")
    == ("reference ID", {"max_chars": 48}))

chk("'under N' is a maximum, in the general parser as well as the duration one",
    (K._parse_constraints_from_text("keep the output under 2048 pixels") or {}).get("max") == 2048.0,
    "the sibling parser has known this word since it was written; this one did not, so "
    "Chrono Edit's stated ceiling parsed to nothing")

print()
print("3) IT IS REMEMBERED, AND READ BACK BY THE NEXT RUN")
# Against a THROWAWAY constraints file — this suite must never touch the real one.
_tmp = os.path.join(tempfile.gettempdir(), "otoy_test_learned_constraints.json")
try:
    os.remove(_tmp)
except OSError:
    pass
# The path is computed by a function, so the throwaway is installed by replacing that
# function — the real learned_constraints.json is never opened by this suite.
_real_path_fn, _real_cache = K._learned_constraints_path, K._LEARNED_CONSTRAINTS
K._learned_constraints_path = lambda: _tmp
K._LEARNED_CONSTRAINTS = None
try:
    L.record_failure({}, "Test Model A",
                     "The 'Influence' value for your structure is too high. Please reduce "
                     "it to 1 or less to continue.", 30)
    L.record_failure({}, "Test Model B",
                     "The image reference name is too long. Please shorten it to 30 "
                     "characters or less.", 30)
    _saved = json.load(io.open(_tmp, encoding="utf-8")) if os.path.exists(_tmp) else {}
    chk("a numeric limit reaches disk",
        any("influence" in k.lower() for k in (_saved.get("Test Model A") or {})),
        f"{_saved!r} — a delayed refusal used to have no route to disk at all")
    chk("  and so does a character cap",
        any(v.get("max_chars") == 30
            for v in (_saved.get("Test Model B") or {}).values() if isinstance(v, dict)),
        f"{_saved!r} — this parser was never once pointed at an error message")
    K._MODEL_TEXT_LIMITS = None
    K._MODEL_CONSTRAINTS = None
    chk("  and the cap is what a later run reads",
        30 in (K._text_limits_for_model("Test Model B") or {}).values(),
        "written and unreadable is the same as not written")
finally:
    K._learned_constraints_path, K._LEARNED_CONSTRAINTS = _real_path_fn, _real_cache
    K._MODEL_TEXT_LIMITS = None
    K._MODEL_CONSTRAINTS = None
    try:
        os.remove(_tmp)
    except OSError:
        pass

print()
print("4) THE CAP REACHES THE BOX, AND ONLY THAT BOX")
# The site names the field one way and the form labels it another, and a form has more than
# one box on it. Both of those broke this in testing; both are asserted on a real page.
_PAGE = """<!doctype html><html><body>
 <div><div class="generation-field-label">Reference Name</div>
   <input type="text" value="a very long reference name that the site will certainly refuse"></div>
 <div><div class="generation-field-label">Prompt</div>
   <textarea>a cat sitting on a warm windowsill in the afternoon light of a late summer day</textarea></div>
</body></html>"""


async def _drive_the_cap():
    from playwright.async_api import async_playwright
    async with async_playwright() as _pw:
        _b = await _pw.chromium.launch(headless=True)
        _pg = await _b.new_page()
        await _pg.goto("about:blank")
        await _pg.set_content(_PAGE)
        await FP._apply_text_limits_before_create(_pg, "Pixverse c1 (Reference to Video)")
        _vals = await _pg.evaluate(
            "() => [document.querySelector('input').value,"
            " document.querySelector('textarea').value]")
        await _b.close()
        return _vals


_ref, _prompt = asyncio.run(_drive_the_cap())
chk("a cap the site stated for 'image reference name' trims the box labelled 'Reference Name'",
    len(_ref) <= 30,
    f"{len(_ref)} chars — the site's phrasing and the form's label are never the same words")
chk("  and the prompt beside it is untouched", len(_prompt) > 60,
    f"{len(_prompt)} chars — the label reader used to climb far enough that every field "
    f"inherited its neighbours' labels, so one field's cap trimmed another field's text")

print()
print("5) WHERE THE SITE PUBLISHES THE ANSWER, WE TYPE THE ANSWER")
# Three of the run's refusals were fields whose correct value was sitting in the model's own
# schema while we typed a sentence into them. The enum filler only drives DROPDOWNS, so a
# published enum rendered as a TEXT box was skipped by it and filled with prose by the
# wording heuristics — "The sync mode you entered isn't valid", twice, on a field whose five
# legal values the site publishes.
import oa_text_fields as _T                                             # noqa: E402
from oa_current_model import RUN as _RUN5                               # noqa: E402

_K_real = K._MODEL_SCHEMAS
K._MODEL_SCHEMAS = json.load(io.open(os.path.join(BASE, "model_schemas.json"), encoding="utf-8"))
try:
    _RUN5.model_name = _RUN5.platform_name = "Sync Lipsync v2"
    _mode = _T._schema_published_value("Sync Mode", "sync_mode")
    chk("a published enum on a TEXT box is used, not prose",
        _mode in ("cut_off", "loop", "bounce", "silence", "remap"),
        f"{_mode!r} — the site publishes these five and refused what we invented")

    _RUN5.model_name = _RUN5.platform_name = "SDXL & SD (Inpaint)"
    _hf = _T._schema_published_value("Model Name", "model_name")
    chk("  and a published example is used verbatim",
        _hf == "diffusers/stable-diffusion-xl-1.0-inpainting-0.1",
        f"{_hf!r} — the refusal asked for exactly the identifier the schema already carried")

    _RUN5.model_name = _RUN5.platform_name = "Smart Resize"
    _size = _T._schema_published_value("Target Sizes", "target_sizes")
    chk("  including one taken out of a list example",
        _size == "1024x1024",
        f"{_size!r} — the box takes one value, the example is a list of them")

    _RUN5.model_name = _RUN5.platform_name = "SAM 2 (Seg)"
    _pts = _T._schema_published_value("Prompts", "prompts")
    # THE WHOLE ARRAY, not one member of it — changed 2026-08-26, and the site is what
    # changed it. Bria - Eraser (Keypoints) went on answering "Please ensure they are in a
    # valid JSON format" while being handed a single object where its schema declares an
    # array; SAM 2's `prompts` is declared the same way. A box that wants a list and gets
    # one of its members has been given a different type.
    #
    # The rule is narrower than "arrays get arrays", because Smart Resize above proves the
    # other half: its target_sizes is an array of plain STRINGS and its box wants one of
    # them. A scalar member is itself a valid value; an object member is not.
    chk("  and a structured example is passed through as JSON — all of it",
        isinstance(_pts, str) and _pts.startswith("[{") and '"label"' in _pts
        and len(json.loads(_pts)) > 1,
        f"{_pts!r}")

    _RUN5.model_name = _RUN5.platform_name = "Sync Lipsync v2"
    chk("a PROMPT is not answered from its example",
        _T._schema_published_value("Prompt", "prompt") is None,
        "the schema's prompt example is prose showing what a prompt looks like; copying it "
        "would make every run of that model send the same sentence")
finally:
    K._MODEL_SCHEMAS = _K_real

print()
print("6) AND A LEARNED LIMIT REACHES A SLIDER, NOT ONLY A NUMBER BOX")
# The pre-Create clamp selects input[type=number] and input[type=range]; these forms use
# Radix sliders, which are neither. So a learned limit reached a slider through nothing at
# all, and Bria - Fibo (Edit) was told "The guidance scale must be 5 or less" three times in
# one sitting on 2026-08-26 while that exact limit sat learned on disk. The slider's own
# range narrowing is where it belongs — the value is picked from that range, so a value
# above the limit is never even considered.
import oa_profiles as _P6                                               # noqa: E402
from oa_current_model import RUN as _RUN6                               # noqa: E402

_tmp6 = os.path.join(tempfile.gettempdir(), "otoy_test_slider_limits.json")
try:
    os.remove(_tmp6)
except OSError:
    pass
_path6, _cache6 = K._learned_constraints_path, K._LEARNED_CONSTRAINTS
K._learned_constraints_path = lambda: _tmp6
K._LEARNED_CONSTRAINTS = None
K._MODEL_CONSTRAINTS = None
try:
    _RUN6.model_name = _RUN6.platform_name = "Slider Test Model"
    chk("a slider with nothing learned keeps its full range",
        _P6._usable_slider_range(1, 20, "Guidance scale (CFG)") == (1, 20))
    L.record_failure({}, "Slider Test Model",
                     "The guidance scale must be 5 or less. Please choose a lower value.", 30)
    K._MODEL_CONSTRAINTS = None
    _rng = _P6._usable_slider_range(1, 20, "Guidance scale (CFG)")
    chk("  and after the site says '5 or less', the slider stops at 5",
        _rng[1] == 5.0,
        f"{_rng} — the limit was learned and unusable, which is the same as unlearned")
    chk("  matching the site's words to the form's label",
        _P6._usable_slider_range(1, 20, "Guidance Scale")[1] == 5.0,
        "the site wrote 'guidance scale' and the control says 'Guidance scale (CFG)'")
finally:
    K._learned_constraints_path, K._LEARNED_CONSTRAINTS = _path6, _cache6
    K._MODEL_CONSTRAINTS = None
    try:
        os.remove(_tmp6)
    except OSError:
        pass

print()
print("7) TOO HIGH, WITH NO NUMBER OFFERED, IS STILL AN INSTRUCTION")
# "The scale factor you've chosen is too large for this video's resolution. Please select a
# lower scale factor or use a video with a maximum resolution of 5K" — Clarity Ai - Crystal
# Upscaler [V2V], three attempts, 2026-08-26. It names the field and the direction and no
# ceiling that applies to the field (the 5K is about the VIDEO; reading it as the factor's
# limit would be worse than reading nothing). The direction alone is obeyable.
chk("'you've chosen' names its field like every other phrasing",
    (K.field_the_message_names("The scale factor you've chosen is too large.") or "").lower()
    == "scale factor",
    "the apostrophe leaves no space after 'you', which an earlier version required — so this "
    "message named no field at all")
_dir = K.the_rule_the_site_stated(
    "The scale factor you've chosen is too large for this video's resolution. "
    "Please select a lower scale factor.")
chk("  and the rule learned is the direction", _dir is not None and _dir[1] == {"prefer_low": True},
    f"{_dir!r}")
chk("  while 'too small' is never read as 'go lower'",
    K.the_rule_the_site_stated("The image you uploaded is too small.") is None
    or "prefer_low" not in (K.the_rule_the_site_stated("The image you uploaded is too small.") or ("", {}))[1],
    "the opposite instruction would push the value the wrong way forever")

_tmp7 = os.path.join(tempfile.gettempdir(), "otoy_test_prefer_low.json")
try:
    os.remove(_tmp7)
except OSError:
    pass
_path7, _cache7 = K._learned_constraints_path, K._LEARNED_CONSTRAINTS
K._learned_constraints_path = lambda: _tmp7
K._LEARNED_CONSTRAINTS = None
K._MODEL_CONSTRAINTS = None
try:
    _RUN6.model_name = _RUN6.platform_name = "Prefer Low Model"
    L.record_failure({}, "Prefer Low Model",
                     "The scale factor you've chosen is too large for this video's "
                     "resolution. Please select a lower scale factor.", 30)
    K._MODEL_CONSTRAINTS = None
    _rng7 = _P6._usable_slider_range(1, 16, "Scale Factor")
    chk("  and the control is then driven at the bottom of its range",
        _rng7[1] <= 5,
        f"{_rng7} — a factor of 16 out of 1-16 is what the site had just refused")
finally:
    K._learned_constraints_path, K._LEARNED_CONSTRAINTS = _path7, _cache7
    K._MODEL_CONSTRAINTS = None
    try:
        os.remove(_tmp7)
    except OSError:
        pass

print()
print("5) AND FILED UNDER A HEADING THE FORM ACTUALLY HAS")
# A refusal names a field however its sentence needed to. ESRGAN's slider is headed "Tile" and
# the site says "the tile size you entered"; Deep Filter Net 3's is "Bitrate" against "the audio
# bitrate you entered". Both limits were stored verbatim — and "quality", and "tile value" —
# under headings no control on those forms has, so nothing ever read them back and both models
# spent all three attempts resending the value the site had already explained.
_PROBE = {"properties": {
    "tile": {"title": "Tile", "type": "integer", "description": "Tile size in pixels."},
    "scale": {"title": "Scale", "type": "integer", "description": "Upscale factor."},
    "bitrate": {"title": "Bitrate", "type": "string", "description": "Audio bitrate."},
    "audio_format": {"title": "Audio Format", "type": "string", "description": "Audio format."},
    "num_frames": {"title": "Number of Frames", "type": "integer", "description": "Frame count."},
}}
# _apply_loaded_schemas WRITES what it is handed to model_schemas.json, so driving the readers
# with one invented model cuts the real 1,170-model cache down to one entry — and the suites that
# run after this one then fail for no reason of their own. Three did. Back the file up and put it
# back however this exits, the same guard its sibling suites carry.
_keepsch = K._MODEL_SCHEMAS
_CACHE = os.path.join(BASE, "model_schemas.json")
_BACKUP = _CACHE + ".sayitonce-backup"
if os.path.exists(_CACHE):
    shutil.copy2(_CACHE, _BACKUP)


@atexit.register
def _put_the_schema_cache_back():
    try:
        if os.path.exists(_BACKUP):
            shutil.copy2(_BACKUP, _CACHE)
            os.remove(_BACKUP)
    except OSError:
        pass


K._apply_loaded_schemas({"Probe": _PROBE})
try:
    r = lambda said: K._the_label_this_model_really_uses("Probe", said, [])
    chk("'the tile size you entered' finds the slider headed Tile", r("tile size") == "Tile",
        f"got {r('tile size')!r}")
    chk("  and 'audio bitrate' finds Bitrate, not Audio Format", r("audio bitrate") == "Bitrate",
        f"got {r('audio bitrate')!r}")
    chk("  and 'audio format' still finds Audio Format", r("audio format") == "Audio Format",
        f"got {r('audio format')!r}")
    chk("  and a full heading matches itself", r("number of frames") == "Number of Frames")
    chk("a phrase naming no control is left alone", r("the thing you sent") is None,
        "filing a limit against a slider the site never mentioned is worse than not filing it")
    chk("  and a synthetic key is never resolved",
        'if not str(field_label).startswith("/")' in io.open("oa_model_knowledge.py",
                                                            encoding="utf-8").read(),
        "an input-duration key names no control on purpose")
finally:
    K._MODEL_SCHEMAS = _keepsch

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
