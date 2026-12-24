"""Three guards that each exist because of a real shipped bug, and nothing tested any of them.

HOW THIS WAS FOUND. An independent reviewer broke three behaviours on purpose — the guard that
stops the automation clicking the account menu, the chokepoint that stops a picture being pushed
into an audio-only slot, and the clamp that keeps a random slider value inside its own range —
and every one of 83 fast suites plus the seven most relevant browser suites stayed green. The
only red line in the whole exercise came from the linter noticing an unused variable.

That is worth more than any score. A suite that cannot notice a guard being disabled is not
measuring what its passing count implies, and this project has a lot of passing counts.

WHY THESE THREE ARE THE RIGHT ONES TO START WITH. None is theoretical:

  * the account guard exists because the automation clicked the account menu over the Create
    button mid-run and the run stalled;
  * the type chokepoint exists because a PNG was pushed into a model's MP3-only slot — the live
    Wan v2.6 bug — after a context walk climbed to whole-form text on a single-input model;
  * the clamp exists because a slider advertising whole numbers was handed 133.47 frames, so the
    value on screen and the value we believed we set drifted apart and the site refused the job.

Each is a pure function. There was never a reason not to test them.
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


from oa_widgets import _is_account_ui                       # noqa: E402
from oa_profiles import _snap_to_step                       # noqa: E402


print("1) THE AUTOMATION NEVER TOUCHES THE ACCOUNT MENU")
# It did, over the Create button, mid-run. Everything here is text the site really puts on those
# controls; if any of it stops being recognised, the run starts clicking the wrong thing again.
MUST_REFUSE = [
    "Signed in as user@example.com",
    "Sign out",
    "1,240 credits remaining",
    "Credits available",
    "Click to purchase more",
    "Purchase more credits",
    "Notifications",
    "Account settings",
    "Open account menu",
    "first.last@example.com",
]
for text in MUST_REFUSE:
    chk(f"  refuses {text!r}", _is_account_ui(text),
        "this is account UI and clicking it during a run is the bug this guard exists for")

# AND IT MUST NOT REFUSE THE CONTROLS THE RUN NEEDS. A guard that rejects everything would also
# pass every check above, which is the way this kind of test is usually hollow.
MUST_ALLOW = [
    "Create",
    "Generate",
    "Upload image",
    "Select style",
    "Number of Frames",
    "Prompt",
    "Aspect ratio",
    "Seed",
]
for text in MUST_ALLOW:
    chk(f"  allows {text!r}", not _is_account_ui(text),
        "the run has to be able to press this; a guard that refuses everything is not a guard")

chk("  it reads every fragment it is given, not just the first",
    _is_account_ui("Create", "Signed in as somebody"),
    "the caller passes label, aria-label and text together precisely so any one of them can "
    "trip it")


print("\n2) A RANDOM SLIDER VALUE LANDS ON A STEP, INSIDE THE RANGE")
# The site's own control snaps the thumb, so a value that is not on a step means the number on
# screen and the number we believe we set are different — and a strict server refuses the job.
chk("a whole-number slider gets a whole number",
    _snap_to_step(133.47, 41, 161, 1) == 133,
    str(_snap_to_step(133.47, 41, 161, 1)))
chk("  steps are counted from the minimum, not from zero",
    _snap_to_step(44.6, 41, 61, 4) == 45,
    f"{_snap_to_step(44.6, 41, 61, 4)} — a slider's steps start at its own minimum (41, 45, 49…)")

# THE CLAMPS ARE THE PART THAT WAS BROKEN AND NOT NOTICED. Rounding can push a value past an end,
# and a value outside the advertised range is refused outright.
for raw, mn, mx, st in ((999, 41, 161, 1), (160.9, 41, 161, 4), (1e6, 1, 10, 1)):
    got = _snap_to_step(raw, mn, mx, st)
    chk(f"  {raw} never lands above {mx} (got {got})", got <= mx,
        "rounding pushed it past the top of the slider")
for raw, mn, mx, st in ((-5, 41, 161, 1), (0, 41, 161, 4), (-1e6, 1, 10, 1)):
    got = _snap_to_step(raw, mn, mx, st)
    chk(f"  {raw} never lands below {mn} (got {got})", got >= mn,
        "rounding pushed it under the bottom of the slider")

chk("a slider with no usable step is left alone rather than mangled",
    _snap_to_step(1.234, 0, 10, None) == round(1.234, 2),
    str(_snap_to_step(1.234, 0, 10, None)))


print("\n3) AN IMAGE IS NEVER PUSHED INTO AN AUDIO OR VIDEO SLOT")
# The live Wan v2.6 bug: a PNG shoved into an MP3/WAV-only slot, because a context walk climbed
# to whole-form text on a single-input model and mis-targeted the one slot there was. The fix was
# to make ONE chokepoint every image upload goes through, and ask the slot what it accepts.
import io                                                   # noqa: E402
up = io.open(os.path.join(BASE, "oa_upload.py"), encoding="utf-8").read()
start = up.index("async def _upload_image_smart")
body = up[start:up.index("\nasync def ", start + 10)]
_pool_start = up.index("def _pool_for(media_type):")
_pool_src = up[_pool_start:up.index(chr(10) + "def ", _pool_start + 10)]

chk("the chokepoint asks the slot what it accepts",
    "_slot_media_type_at(page, input_index)" in body,
    "without asking, it cannot know the slot is audio-only")
chk("  and diverts to the right kind rather than refusing and leaving it empty",
    "_slot_type in ('video', 'audio')" in body and "_pool_for(_slot_type)" in body,
    "the owner's directive was to supply the CORRECT type, not to give up")
# ...AND THAT THE HELPER REALLY RESOLVES THE PER-MODEL POOLS. The two names used to be read
# here; they moved into one lookup because two if/elif chains resolved them independently and
# only one had an 'image' case. Checking only the call site would pass a helper that returned
# nothing, so both halves are asked.
chk("  through a lookup that knows this model's own pools",
    "_video_pool_for_model" in _pool_src and "_audio_pool_for_model" in _pool_src
    and "_image_pool_for_model" in _pool_src,
    "a speech model's voices and a body-shot model's pictures live in their own folders")
chk("  an image is only remembered as the card's fallback when it really went into an image slot",
    "_slot_type not in ('video', 'audio')" in body and "record_uploaded_image" in body,
    "remembering a picture that was never uploaded puts a wrong thumbnail on the card")

# WHY THIS ONE IS READ RATHER THAN RUN, said plainly: the function needs a live page and a real
# file input. That makes it weaker than the two above, and it is the honest limit of what can be
# asserted here without a browser — `tests/test_file_type_scope.py` covers the browser half.
print("   (that third one reads the code — it needs a live page; the browser half is in "
      "test_file_type_scope.py)")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
