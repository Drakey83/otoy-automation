"""When the site says two of our files must be the same size, we make them the same size.

WHAT THIS IS FOR. `must_match_each_other` has been in the meanings table for weeks under a
comment reading "Both files are ours, so this is entirely within our power to fix" — and
nothing ever consumed it. In the run of 2026-08-26 two models failed all three of their
attempts on exactly that:

    Rife              "The start and end images must be the same size. Please ensure both
                       images have identical width and height dimensions."
    Ideogram v2 (Edit) "Your mask and image must be the same size. Please ensure both have
                       identical height and width, like 1024x768 pixels."

A recognised rejection with no cure is worse than an unrecognised one, because it reads as
handled: the bucket exists, the classifier is green, and the model fails anyway.

THE EQUALITY IS NOT THE ONLY REQUIREMENT. One picture in both slots satisfies the site and
destroys the test — a frame-interpolation model handed identical start and end frames has
nothing to interpolate. Same size, different pictures.
"""
import asyncio
import io
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.async_api import async_playwright                 # noqa: E402
import oa_selfheal as S                                           # noqa: E402
from oa_current_model import RUN                                  # noqa: E402
from oa_learning import files_disagree_about_size                 # noqa: E402
from oa_media_pools import images_at_one_size                     # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


def size_of(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", path],
        capture_output=True, text=True, timeout=30).stdout.strip()
    return out


# ── 1. which messages mean "these two must agree" ─────────────────────────────────────────
print("\nthe rejections that mean two of our files disagree")
REAL = [
    ("The start and end images must be the same size. Please ensure both images have "
     "identical width and height dimensions.", (1024, 1024), "Rife"),
    ("Your mask and image must be the same size. Please ensure both have identical height "
     "and width, like 1024x768 pixels.", (1024, 768), "Ideogram v2 (Edit)"),
    # THE BUCKET'S OWN FOUNDING EXAMPLE, quoted in the comment that created it — and matched
    # by not one phrase in its list, because it STATES the disagreement instead of DEMANDING
    # the agreement. That is the wording a phrase list can never hold, so the shape is asked
    # for too: two different sizes joined by a contrast.
    ("The image is 2816x1536 pixels, but the mask is 1024x1024.", (2816, 1536),
     "Ideogram (Object Removal)"),
]
for msg, want, who in REAL:
    chk(f"{who}: recognised as a disagreement", files_disagree_about_size(msg))
    chk(f"{who}: the size to use is {want[0]}x{want[1]}",
        S.the_size_two_files_should_share(msg) == want)

print("\n...and the size complaints that are NOT a disagreement")
NOT_OURS = [
    ("The image you uploaded is too large. Please resize it to be no more than 1920x1920 "
     "pixels and try again.", "a ceiling on one file"),
    ("Your image is too large. Please use one with a maximum resolution of 1920x1080 "
     "pixels to proceed.", "a ceiling stated as a resolution"),
    ("Please use an image that is 768 pixels wide and 512 pixels tall.",
     "an exact size for one file"),
    # TWO TRAPS, because the shape test could easily be too eager: a contrast word with the
    # SAME size twice is the site quoting itself, and two sizes with no contrast is a menu.
    ("Output will be 1024x1024, but the preview is 1024x1024.", "same size twice"),
    ("Use 512x512 or 768x768 for best results.", "two sizes, no contrast"),
]
for msg, why in NOT_OURS:
    chk(f"left to its own branch ({why})", not files_disagree_about_size(msg))


# ── 2. the pictures that get made ─────────────────────────────────────────────────────────
print("\nthe pictures are one size and several subjects")
RUN.model_name = "Two Files Are Made To Match"
made = images_at_one_size(3, 640, 480)
chk("three pictures were made", len(made) == 3)
if len(made) == 3:
    chk("every one is exactly 640x480", all(size_of(p) == "640x480" for p in made))
    # A frame-interpolation model handed the same picture twice has nothing to interpolate.
    chk("they are three DIFFERENT pictures", len(set(made)) == 3)


# ── 3. the live repair ────────────────────────────────────────────────────────────────────
PAGE = """
<div class="generation-field-label">Start Image File</div>
<input type="file" id="s" accept="image/png,image/jpeg">
<textarea id="su" style="width:300px">https://example.com/left-over.png</textarea>
<div class="generation-field-label">End Image File</div>
<input type="file" id="e" accept="image/png,image/jpeg">
<div class="generation-field-label">Voiceover</div>
<input type="file" id="a" accept="audio/mp3,audio/wav">
"""


async def live():
    global ok
    # THE SUITE DOES NOT WRITE INTO THE REAL LEARNING. The heal records what it learned, as
    # it should, and a test model's name has no business in the store the next real run
    # reads — a lesson attached to a model that does not exist is noise nobody can trace.
    import oa_model_knowledge as _k
    scratch = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "_two_files_scratch.json")
    _real_path, _real_cache = _k._learned_constraints_path, _k._LEARNED_CONSTRAINTS
    _k._learned_constraints_path = lambda: scratch
    _k._LEARNED_CONSTRAINTS = None      # so the scratch file is what gets loaded
    try:
        await _live_body()
        chk("the lesson was written down",
            os.path.exists(scratch)
            and "all_images_same_size" in open(scratch, encoding="utf-8").read())
    finally:
        _k._learned_constraints_path = _real_path
        _k._LEARNED_CONSTRAINTS = _real_cache
        if os.path.exists(scratch):
            os.remove(scratch)


async def _live_body():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(PAGE)
        RUN.model_name = "Two Files Are Made To Match"

        print("\nthe live repair, on a form shaped like Rife's")
        did = await S._heal_two_files_that_must_match(
            page, REAL[0][0])
        chk("the heal reports it repaired something", did is True)

        names = await page.evaluate("""() => ['s','e','a'].map(id => {
            const f = document.getElementById(id).files;
            return f && f.length ? f[0].name : '';
        })""")
        chk("the start slot holds a file", bool(names[0]))
        chk("the end slot holds a file", bool(names[1]))
        chk("the two image slots hold DIFFERENT files", names[0] != names[1])
        # THE AUDIO SLOT IS NOT AN IMAGE SLOT. Sweeping "every file input" would put a PNG
        # in it, which is the wrong-file-for-the-slot failure this project has three
        # separate failsafes against.
        chk("the audio slot was not touched", names[2] == "")
        chk("both images are at the size the message implies",
            all(n.endswith("_1024x1024.png") for n in names[:2] if n))

        # THE URL BOX IS THE QUIET HALF. The site reads a URL in preference to the uploaded
        # file, so a link left in a slot's own box silently un-matches the pair we just
        # made — which is how Ideogram v2 (Edit)'s image and mask came apart.
        left = await page.eval_on_selector("#su", "e => e.value")
        chk("a URL that would override the pair was blanked", left == "")

        await b.close()


asyncio.run(live())


# ── 4. a form with one image slot is not ours to repair ───────────────────────────────────
ONE = """
<div class="generation-field-label">Image</div>
<input type="file" id="s" accept="image/png">
"""


async def only_one():
    global ok
    print("\none image cannot disagree with itself")
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(ONE)
        RUN.model_name = "Two Files Are Made To Match"
        did = await S._heal_two_files_that_must_match(page, REAL[0][0])
        chk("the heal declines rather than inventing a second file", did is False)
        await b.close()


asyncio.run(only_one())

print()
print("AND IN EVERY SHAPE THE SITE SAYS IT")
# The phrases this recognises were read off the run of 2026-08-26. By 30 August the same four
# models were refused in words none of them matched, so a healer written for exactly these models
# never fired for any of them:
#   "the first and last images must have identical dimensions"      Rife
#   "please ensure your image and mask are the same size"           Ideogram v2 (Turbo : Edit)
#   "has inconsistent dimensions ... matching sizes or shapes"      Bria - Eraser (Mask)
import oa_learning as _L                                                # noqa: E402

for _m in ("To process your request, the first and last images must have identical dimensions.",
           "To proceed, please ensure your image and mask are the same size, such as 1024x1024.",
           "The data you provided has inconsistent dimensions. Please ensure all input data has "
           "matching sizes or shapes.",
           "The start and end images must be the same size.",
           # A THIRD WORDING, live 2026-08-31 on a model already fixed twice for this. It never
           # says size, dimension or pixel — it describes the disagreement as a COUNT:
           "There was a mismatch in the data provided. The number of entries in one part of "
           "your input didn't match what was expected."):
    chk("recognised: %r" % _m[:48], _L._heal_means("must_match_each_other", _m.lower()))

# A SIZE LIMIT IS NOT AN EQUALITY, and widening the vocabulary is how the two get confused:
# "resize it to no more than 1920x1920" would have every image rewritten to match the others,
# which answers a question nobody asked and loses the one that was already right.
for _m in ("The image you uploaded is too large. Please resize it to no more than 1920x1920.",
           "Please select a valid image size: 512, 1024, 1536.",
           "Your video is too long. Please shorten it to 6 seconds or less.",
           "We could not detect a face in your image."):
    chk("  not confused by: %r" % _m[:42],
        not _L._heal_means("must_match_each_other", _m.lower()))

print()
print("AND THE SAME DEMAND ABOUT TIME INSTEAD OF PIXELS")
# Heygen v3 (Lipsync : Precision), 2026-08-30: "The audio and video you uploaded have different
# lengths. Please make sure they are similar in duration and try again." Every cure above is
# about pixels, and none of them can help — an audio file and a video file cannot be made the
# same SIZE, and rebuilding images does nothing for a clip four seconds too long. It is also
# intermittent, which is the hardest kind to attribute: it depends on which pair the sweep drew,
# so the model passes one run and fails the next on unchanged code.
for _m in ("The audio and video you uploaded have different lengths. Please make sure they "
           "are similar in duration and try again.",
           "Your audio and video must be the same length.",
           "The lengths do not match."):
    chk("recognised as a LENGTH disagreement: %r" % _m[:40],
        _L._heal_means("must_match_in_length", _m.lower()))

print("...and it is not confused with the complaints that look like it")
for _m, _why in [("The start and end images must be the same size.", "a SIZE equality"),
                 ("Your video is too long. Please shorten it to 6 seconds or less.", "a cap"),
                 ("The audio is too short. Please provide audio that is at least 5 seconds "
                  "long.", "a floor")]:
    chk("  not a length disagreement (%s)" % _why,
        not _L._heal_means("must_match_in_length", _m.lower()))

print("...and both uploads are aimed at ONE window, which is what makes them agree")
import json as _json                                                     # noqa: E402
import tempfile as _tf                                                   # noqa: E402

import oa_model_knowledge as _mk2                                        # noqa: E402
from oa_media_pools import trim_target_seconds as _trim_target           # noqa: E402

_sc = os.path.join(_tf.gettempdir(), "otoy_pair_length_probe.json")
if os.path.exists(_sc):
    os.remove(_sc)
_rp, _rc = _mk2._learned_constraints_path, _mk2._LEARNED_CONSTRAINTS
_mk2._learned_constraints_path = lambda: _sc
_mk2._LEARNED_CONSTRAINTS = None
try:
    _mk2._learn_both_inputs_at_one_length("Probe Lipsync", 5.0)
    _got = _json.load(io.open(_sc, encoding="utf-8")).get("Probe Lipsync") or {}
    _aud = _got.get("/input_audio_min_seconds") or {}
    _vid = _got.get("/input_video_min_seconds") or {}
    chk("the audio gets a window", bool(_aud.get("min") and _aud.get("max")))
    chk("the video gets the SAME window (%s)" % (_aud == _vid and "same" or
                                                 "%s vs %s" % (_aud, _vid)), _aud == _vid)
    # A WINDOW, NOT A FLOOR AND A CEILING BOLTED TOGETHER. The two existing learners add their
    # margins in OPPOSITE directions, so composing them with one number would leave the top
    # below the bottom and nothing could ever fit — which is why this is its own function.
    # A WINDOW, NOT A FLOOR AND A CEILING BOLTED TOGETHER: nothing can fit one whose top
    # sits below its bottom, which is what composing the two existing learners would give.
    chk("  and the window is not inside-out", _aud.get("min", 9) < _aud.get("max", 0))
    _t = _trim_target(_aud.get("min"), _aud.get("max"))
    chk("  and the trimmer aims inside it (%s), so both clips land together" % _t,
        _aud["min"] <= _t <= _aud["max"])
finally:
    _mk2._learned_constraints_path, _mk2._LEARNED_CONSTRAINTS = _rp, _rc
    if os.path.exists(_sc):
        os.remove(_sc)

# AND THE ENGINE REACHES IT — a bucket nothing consumes is the exact defect this file opens on.
# A bucket nothing consumes is the exact defect this file opens on — `must_match_each_other`
# sat unused for weeks. So the engine is asked whether it actually reaches this one.
chk("the healer answers the length case before the pixel machinery",
    "_learn_both_inputs_at_one_length(RUN.model_name" in io.open(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "oa_selfheal.py"), encoding="utf-8").read())

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
