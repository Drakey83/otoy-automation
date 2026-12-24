"""An upload that was asked for and did not happen is recorded, not discarded.

THE DEFECT. The three public uploaders return False to mean "I tried every route and the slot
is still empty". Forty-two call sites threw that away as a bare statement:

    await upload_image_from_platform(page)          # <- the answer goes nowhere

`profile_gpt_image_2_edit` is the plainest case: an EDIT model, whose entire subject is the
image it edits, submitting without one and being written down as a clean success. The run then
reports that the model works, when the half of it worth testing was never tried. For an app
whose only product is "which of these 1,147 models are broken", a false clean is the worst
possible output.

WHAT IS *NOT* WRONG, and the distinction is the whole design. An empty optional slot is not a
defect — `_finalize_form_against_create`'s part B leaves most of them empty on purpose and
fills one to three at random, the way a curious person would. A check on "are any slots empty"
would fire on almost every model and be switched off within a week. What is recorded here is
narrower and always wrong: INTENT followed by FAILURE — a profile asked for an image, and no
image arrived.

WHERE IT IS RECORDED, and why not everywhere. The inner helpers (`_upload_local_file`,
`_upload_image_smart`, `_upload_image_via_label_chooser`) return False constantly and correctly
— that is how the local-file path hands over to the platform picker — and every one of their
call sites already reads it. Only the outermost function knows every route has been spent. So
the recording sits on those three and nowhere else, as a decorator, because between them they
have ten separate `return False` exits and the eleventh would have been the one nobody
remembered.
"""
import ast
import asyncio
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_platform_picks as up     # the odds functions live here (E5)   # noqa: E402
from oa_current_model import RUN, _records_a_failed_upload               # noqa: E402

PUBLIC = ("upload_image_from_platform", "select_video_from_platform",
          "select_audio_from_platform")


print("1) A FAILED UPLOAD LANDS ON THE RUN, WHATEVER THE CALLER DOES WITH IT")
# Driven through the REAL decorated functions with their bodies replaced, so what is being
# tested is the recording wrapper the app actually calls — not a copy of it.
for name in PUBLIC:
    fn = getattr(up, name)
    inner = getattr(fn, "__wrapped__", None)
    chk(f"{name} is wrapped by the recorder", inner is not None,
        "an unwrapped uploader can fail silently at every one of its call sites")

RUN.media_upload_failures = []


async def _drive(name, answer):
    async def fake(*a, **k):
        return answer
    # Rebuild the wrapper around a body with a known answer. Same decorator, same code path.
    return await _records_a_failed_upload({"upload_image_from_platform": "an image",
                                           "select_video_from_platform": "a video",
                                           "select_audio_from_platform": "an audio clip"}
                                          [name])(fake)()


for name, word in zip(PUBLIC, ("an image", "a video", "an audio clip")):
    RUN.media_upload_failures = []
    asyncio.run(_drive(name, False))
    chk(f"a failed {word.split()[-1]} upload is recorded even though nobody read the answer",
        RUN.media_upload_failures == [word], str(RUN.media_upload_failures))

    RUN.media_upload_failures = []
    asyncio.run(_drive(name, True))
    chk("  and a successful one records nothing", RUN.media_upload_failures == [],
        str(RUN.media_upload_failures))

# The routine case that must NOT be recorded: a helper returning None (several of these paths
# end without an explicit answer). Only an explicit False means "spent every route".
RUN.media_upload_failures = []
asyncio.run(_drive("upload_image_from_platform", None))
chk("a helper that answers nothing at all is not counted as a failure",
    RUN.media_upload_failures == [], str(RUN.media_upload_failures))
RUN.media_upload_failures = []


print("\n2) IT IS PER MODEL, NOT PER RUN")
# A failure carried over from the previous model would be reported against this one — the
# report would name the wrong model, which is worse than not reporting it.
RUN.media_upload_failures = ["an image"]
RUN.begin_model(name="Next [T2V]", platform_name="Next", model_type="T2V",
                text_fields=[], help_tooltips=[], started_at=0.0)
chk("starting a model clears the previous model's failures", RUN.media_upload_failures == [],
    str(RUN.media_upload_failures))
RUN.media_upload_failures = ["an image"]
RUN.reset_for_run()
chk("and so does resetting between phases", RUN.media_upload_failures == [])

# __slots__ is what makes this a real field rather than a typo that silently does nothing.
try:
    RUN.media_upload_failues = ["typo"]          # noqa: B018  (deliberate misspelling)
    typo_allowed = True
except AttributeError:
    typo_allowed = False
chk("a misspelling of the field is rejected rather than silently created", not typo_allowed,
    "RUN.__slots__ must list media_upload_failures — a dead attribute reports nothing forever")


print("\n3) THE RUN SAYS SO BEFORE IT SUBMITS")
src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
tree = ast.parse(src)
fn = next((f for f in ast.walk(tree)
           if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name == "run_profile"),
          None)
chk("run_profile is still where the form is finished", fn is not None)
if fn:
    # THE GUARD, NOT A MENTION OF IT. Searching the text for "RUN.media_upload_failures" passed
    # happily when the `if` around it was replaced by `if False:` — the name still appeared, one
    # line lower, inside the block that no longer runs. So this asks for an `if` whose CONDITION
    # is the field: something that can actually be true.
    def _tests_the_field(node):
        return any(isinstance(d, ast.Attribute) and d.attr == "media_upload_failures"
                   for d in ast.walk(node.test))

    guards = [n for n in ast.walk(fn) if isinstance(n, ast.If) and _tests_the_field(n)]
    chk("  it reports what it could not supply", bool(guards),
        "the failures are collected and nothing ever tests them, so nothing is ever said")
    if guards:
        reports = any(isinstance(c, ast.Call)
                      and getattr(c.func, "id", getattr(c.func, "attr", "")) == "print"
                      for g in guards for c in ast.walk(g))
        chk("  and says it out loud rather than only counting it", reports)
        # AFTER create-truth, deliberately: that pass repairs most of them (a missing REQUIRED
        # input leaves Create disabled, and its part A fills every empty slot). Reporting before
        # it would name inputs that get supplied one line later.
        # THE NAME, NOT THE CALL SHAPE. This wanted a Call whose callee was
        # _finalize_form_against_create. Every fill step is handed to a timer now —
        # `_timed('name', fn, page)` — so the callee is the timer, the pass read as absent, and
        # the failure said the report came too early when the order had not changed at all.
        # Inside this one function the name appears exactly where the pass runs, however it is
        # spelled, so the name is the anchor.
        finalize = min((n.lineno for n in ast.walk(fn) if isinstance(n, ast.Name)
                        and n.id == "_finalize_form_against_create"), default=0)
        chk("  and only after the last thing that could still fill it",
            0 < finalize < min(g.lineno for g in guards),
            "reported before create-truth, so it names inputs that get supplied straight after")


print("\n4) NO PUBLIC UPLOADER'S ANSWER IS DISCARDED WITHOUT THE RECORDER")
# THE CLASS. Forty-two of these existed. They are allowed to stay — rewriting forty-two call
# sites to check a value they have no useful reaction to would be churn, and the decorator
# already catches every one. What must not happen is a NEW public uploader that fails silently
# because nobody wrapped it.
up_src = io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
up_tree = ast.parse(up_src)
unwrapped = []
for f in ast.walk(up_tree):
    if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
        continue
    if f.name.startswith("_"):
        continue                                   # private helpers hand over on purpose
    returns_false = any(isinstance(r, ast.Return) and isinstance(r.value, ast.Constant)
                        and r.value.value is False for r in ast.walk(f))
    if not returns_false:
        continue
    decorated = any("_records_a_failed_upload" in (ast.get_source_segment(up_src, d) or "")
                    for d in f.decorator_list)
    # (the decorator itself lives in oa_current_model — see its docstring for why — so this
    #  matches the NAME as written at the def, not a function defined in this file)
    if not decorated:
        unwrapped.append(f"{f.name}:{f.lineno}")
chk(f"every public uploader that can report an empty slot is wrapped ({len(unwrapped)} not)",
    not unwrapped, "; ".join(unwrapped)
    + " — add @_records_a_failed_upload so its callers cannot lose the answer")

print("\n5) A VIDEO UPLOAD IS WAITED FOR, NOT SLEPT THROUGH")
# The image path waits for the upload to appear on the wire and says "✓ stored" only when it
# has. The video and audio path beside it attached the file, slept a flat 800ms and declared
# it done — no check that the site ever took it. A clip is tens of megabytes where a picture
# is hundreds of kilobytes, so a fixed 800ms is the one duration certain to be wrong, and the
# run then presses Create against a file the site is still reading. Workflow Utilities (Blend
# Video) is refused with "We can't process this video. Please upload a video in .mp4 or .mov
# format" while being handed two genuine H.264 MP4s, which is what an unfinished upload looks
# like from the far side.
#
# STRUCTURAL, and said so plainly: this reads the branch rather than driving an upload, so it
# proves the waiting is written, not that a real clip lands. Only a live run proves that.
prof = io.open(os.path.join(BASE, "oa_profiles.py"), encoding="utf-8").read()
_i = prof.find("await page.locator('input[type=\"file\"]').nth(idx).set_input_files(local)")
chk("the typed-slot video upload is where it was", _i > 0)
_branch = prof[max(0, _i - 400):_i + 900]
chk("it waits on the upload actually happening",
    "_UPLOAD_TRACKER['writes']" in _branch,
    "the branch attaches the file and moves on, so Create can be pressed mid-upload")
chk("...and drains before going on when it sees one",
    "_wait_uploads_idle" in _branch)
chk("...and says so out loud when no upload is ever seen",
    "no upload was seen" in _branch,
    "a run that never saw the upload happen must not report it as though it did")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
