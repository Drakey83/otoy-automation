"""Three rejections the app could act on and was throwing away.

Each one is the site stating plainly what is wrong with something WE sent, in words the
self-healing layer did not recognise — so the advice was discarded and the next attempt
repeated the mistake exactly. Between them they cost seven attempts in one run.

  LTX 2.3 [Quality] Water Simulation
      "The video you uploaded is too long or too high resolution. Please try a shorter video,
       fewer frames, or a lower resolution (e.g., 480p)."
      Nothing in the vocabulary carried "resolution", so nothing happened.

  Ideogram (Object Removal)
      "The image is 2816x1536 pixels, but the mask is 1024x1024. Please resize your mask."
      Both files are ours. This is not a size LIMIT, it is an equality between two things we
      chose — entirely within our power and not recognised at all.

  LTX v2.3 - [Quality] Outpaint
      "please choose an aspect ratio that differs from your video's original"
      Outpainting extends the frame, so asking for the same shape asks it to extend by
      nothing. We sent 16:9 into 16:9 three times; nine of the ten videos in the pool are
      16:9. The site had already told us this on an earlier run and we stored the message
      without using it.

WHY "PREFER THE SMALLEST" AND NOT A NUMBER. The site names three different dimensions of
too-big — duration, frame count, resolution — and commits to none of them, so there is no
value to fit against. There IS an obvious action: stop sending the largest thing in the pool.
Smallest on disk is a fair proxy for all three, because shorter, fewer frames and lower
resolution all make a file smaller.

AND IT MUST NOT APPLY TO EVERY MODEL. Picking randomly from the pool is what gives a run its
variety and its coverage. This narrows the choice only for a model that has actually said its
uploads are too big, and it persists, so the next run does not rediscover it by failing.
"""
import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import oa_media_pools as mp  # noqa: E402
import oa_model_knowledge as mk  # noqa: E402
from oa_current_model import RUN  # noqa: E402
from oa_learning import _heal_means  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


REAL_ERRORS = {
    "too_big_for_model": "The video you uploaded is too long or too high resolution. Please "
                         "try a shorter video, fewer frames, or a lower resolution (e.g., 480p).",
    "must_match_each_other": "The image and mask you provided must have matching dimensions. "
                             "The image is 2816x1536 pixels, but the mask is 1024x1024. "
                             "Please resize your mask to match.",
    "needs_a_different_shape": "For outpainting, please choose an aspect ratio that differs "
                               "from your video's original, or set a custom target size with "
                               "a new aspect ratio to avoid issues.",
}

print("1) THE REAL REJECTION TEXT IS RECOGNISED")
for meaning, text in REAL_ERRORS.items():
    chk(f"{meaning} matches its rejection", _heal_means(meaning, text), text[:60])

# The second wording of the same Ideogram failure, from the same run.
chk("the other wording of the mask mismatch matches too",
    _heal_means("must_match_each_other",
                "The image and mask you provided must be the same size. Please ensure their "
                "dimensions match before trying again."))

print("\n2) AND DOES NOT FIRE ON ANYTHING ELSE")
UNRELATED = [
    "We couldn't find a clear subject in your video.",
    "Please provide at least one Trellis.2 LoRA checkpoint URL.",
    "Your audio needs to be at least 3 seconds long.",
    "Images and audio can't be combined in one request.",
    "",
]
# THE `else` HERE WAS ATTACHED TO THE `for`, NOT TO THE `if`.
# A for/else runs its else whenever the loop finishes WITHOUT a `break`, and this loop has no
# break — so `chk(..., True)` printed PASS on every meaning, including on the very iteration
# where the loop above had just recorded a wrong match. The section reported both "wrongly
# matched" and "stays quiet" for the same input and was counted as passing.
for meaning in REAL_ERRORS:
    wrong = [text for text in UNRELATED if _heal_means(meaning, text)]
    chk(f"{meaning} stays quiet on unrelated errors", not wrong,
        f"matched {[t[:40] for t in wrong]} — a false match here heals the wrong field")

print("\n3) THE LEARNING PERSISTS — it must outlive the process")
# The verification round is a separate program, and tomorrow's run should not rediscover this
# by failing again. Redirected to a throwaway file so the real learned-constraints file is
# never touched — it is load-bearing data.
# THIS SECTION WROTE INTO THE REAL FILE FOR ITS WHOLE LIFE, and the comment above says it does
# not. The redirect was `mk.LEARNED_CONSTRAINTS_FILE if hasattr(mk, "LEARNED_CONSTRAINTS_FILE")`
# — and there is no such attribute; the path comes from `_learned_constraints_path()`. So
# `real_path` was None, every `if real_path:` body was skipped, `_learn_prefer_smallest` wrote to
# the live `learned_constraints.json`, and the headline assertion at the end — "it really reached
# the file" — never executed at all.
#
# A fabricated model called "Probe Model" was sitting in the app's live learned-knowledge file as
# a result, consulted on every future run. It has been removed.
#
# The `if` was the whole problem: a seam that cannot be found should STOP the section, not let it
# run unprotected against production data. It asserts the seam now, and patches the function
# rather than a name that never existed.
tmp = tempfile.mkdtemp(prefix="otoy_learn_")
real_path_fn = getattr(mk, "_learned_constraints_path", None)
chk("the redirect seam exists, so this cannot touch the real file", callable(real_path_fn),
    "oa_model_knowledge._learned_constraints_path is how the path is resolved; without it this "
    "section must not run at all")
if callable(real_path_fn):
    sandbox = os.path.join(tmp, "learned.json")
    try:
        mk._learned_constraints_path = lambda: sandbox
        mk._LEARNED_CONSTRAINTS = None
        mk._learn_prefer_smallest("Probe Model", "video")
        chk("the flag reads back", mk._prefers_smallest("Probe Model", "video"))
        chk("and only for the medium it was learned for",
            not mk._prefers_smallest("Probe Model", "audio"),
            "a video rejection must not narrow the audio pool")
        chk("and only for the model that said so",
            not mk._prefers_smallest("Some Other Model", "video"),
            "one model's limit is not every model's limit")
        chk("it really reached the file", os.path.exists(sandbox)
            and "Probe Model" in json.load(io.open(sandbox, encoding="utf-8")),
            "the learning has to outlive the process, and this is the assertion that says so")
    finally:
        mk._learned_constraints_path = real_path_fn
        mk._LEARNED_CONSTRAINTS = None
        shutil.rmtree(tmp, ignore_errors=True)

    # AND THE LIVE FILE IS UNTOUCHED — asserted, not assumed, because assuming is what happened.
    live = real_path_fn()
    if os.path.exists(live):
        chk("the real learned-constraints file has no test data in it",
            "Probe Model" not in json.load(io.open(live, encoding="utf-8")),
            f"{live} — a suite has written into load-bearing production data")

print("\n4) THE PICKER ACTUALLY PICKS SMALLER — the half that matters")
pool = tempfile.mkdtemp(prefix="otoy_pool_")
try:
    # Three real files of very different sizes.
    for name, kb in (("big.mp4", 400), ("medium.mp4", 120), ("tiny.mp4", 8)):
        with open(os.path.join(pool, name), "wb") as f:
            f.write(b"\0" * (kb * 1024))

    RUN.reset_for_run()
    RUN.begin_model(name="Size Fussy Model", platform_name="Size Fussy Model",
                    model_type="V2V", text_fields=[], help_tooltips=[], started_at=0)

    # WITHOUT the flag: the pick must stay varied. Sampling repeatedly, because asserting
    # "not the smallest" once would pass by luck one time in three.
    picks = {os.path.basename(mp._pick_local_media(pool, {"mp4"}, media_type="video") or "")
             for _ in range(25)}
    chk("with no rejection recorded, the pick still varies", len(picks) > 1,
        f"{picks} — always choosing one file would gut the run's coverage")

    _real = mk._prefers_smallest
    mk._prefers_smallest = lambda m, t: True
    mp._prefers_smallest = lambda m, t: True
    try:
        got = [os.path.basename(mp._pick_local_media(pool, {"mp4"}, media_type="video") or "")
               for _ in range(5)]
        chk("after the rejection, it always picks the smallest", set(got) == {"tiny.mp4"}, got)
    finally:
        mk._prefers_smallest = _real
        mp._prefers_smallest = _real
finally:
    shutil.rmtree(pool, ignore_errors=True)

print("\n5) THE HEALER IS WIRED TO IT, and checks size BEFORE length")
# THE SELF-HEALING CODE MOVED into oa_selfheal.py — 612 lines lifted out of the engine.
# Read the module that owns it; the engine no longer contains any of this.
src = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("the engine calls the learner", "_learn_prefer_smallest(RUN.model_name" in src)
# THE LENGTH CONDITION IS A NAMED FUNCTION NOW, not a spelled-out `_heal_means('too_short', …)`.
# It was extracted so the suite that checks it could CALL it instead of keeping a copy — this
# check reads the same branch and had to follow it.
i_big = src.index("_heal_means('too_big_for_model'")
i_short = src.index("rejection_is_about_length(e)")
chk("the too-big branch is tested BEFORE the too-short one", i_big < i_short,
    "'too long or too high resolution' contains 'too long', which the LENGTH vocabulary also "
    "matches — checked second, the size cure would never run")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
