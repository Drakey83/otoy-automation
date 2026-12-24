"""A crashed site does not use up a model's attempts, and a named format is always learned.

TWO FAILURES FROM ONE RUN, both traced to the site serving its own crash page during it:

    AI Avatar (multi-text)      "No matching job ever appeared in the account queue"  x3
    Bytedance - OmniHuman v1.5  "use a .wav or .mp3 file"                             x3

THE FIRST reached success_pending — our own confirmation saw the job start — and nine minutes
later the queue said no such job existed. Pressing Create on a page showing "Application error:
a client-side exception has occurred" looks exactly like that, and counting it against the model
is both wrong and expensive: three strikes stops the model being tried again for the rest of the
run. So that branch now asks whether the site is serving an error page, and when it is, says so
and does NOT spend an attempt.

The honest limit is written into the code beside it: the question is asked of the watcher's page,
so it establishes "the site was crashing around now" rather than "this exact submission hit a
crashed page". Worth acting on either way — a crashed site is not the model's fault whichever
submission it caught — and worth saying, so the card stops pointing at a model that may be fine.

THE SECOND is simpler and was purely ours. The parser could read "use a .wav or .mp3 file"
perfectly well; the learning that stores it was gated on the error being CLASSIFIED as a format
problem, and that message classifies as UPLOAD_FAILED. So it never learned, and failed the same
way three times while the answer sat in the sentence. The gate on the classification was always
the wrong one: a message that names the formats it accepts has told us what to do regardless of
which bucket it fits.
"""

import io
import os
import re
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_learning as L                                                # noqa: E402

print("1. A NAMED FORMAT IS LEARNED WHATEVER BUCKET THE ERROR LANDED IN")

# SANDBOXED. model_hints.json is real accumulated knowledge about 1,100 models on this machine,
# and a suite that writes into it changes how every later run fills its forms.
SANDBOX = tempfile.mkdtemp(prefix="otoy_fmt_suite_")
_real_hints = L.HINTS_FILE
L.HINTS_FILE = os.path.join(SANDBOX, "model_hints.json")
try:
    CASES = [
        # The reported one. Classifies as UPLOAD_FAILED, names its formats in full.
        ("OmniHuman v1.5",
         "The audio file you uploaded isn't supported. Please use a .wav or .mp3 file.",
         {"audio": ["mp3", "wav"]}),
        # A genuine format error must keep working exactly as before.
        ("A Format Error",
         "Unsupported file type. Supported formats: png, jpg, webp",
         {"image": ["jpg", "png", "webp"]}),
        # And a message naming nothing must learn nothing — this is what keeps the rule narrow.
        ("Says Nothing", "We're sorry, something went wrong on our end.", None),
        # Nor must an unrelated message with a stray extension in it invent a rule.
        ("Unrelated", "We couldn't access the file from the provided link.", None),
    ]
    for name, msg, want in CASES:
        hints = {}
        L.record_failure(hints, name, msg, 0)
        got = (hints.get(name) or {}).get("allowed_formats")
        chk("%-46s -> %s" % ((L.classify_error(msg) + ": " + msg[:34]), got), got == want,
            "expected %r. The parser can read this sentence; if the learning does not run, the "
            "model fails the same way every attempt with the answer sitting in the message"
            % (want,))

    print()
    print("2. AND force_local STAYS ON THE STRONGER SIGNAL")
    # It stops the model exercising platform picks at all, so it should keep needing a real
    # FILE_FORMAT classification rather than riding along with the format learning.
    hints = {}
    L.record_failure(hints, "Upload Failed Only",
                     "The audio file you uploaded isn't supported. Please use a .wav file.", 0)
    chk("an UPLOAD_FAILED message does not force local uploads",
        not (hints.get("Upload Failed Only") or {}).get("force_local"),
        "the bigger hammer now fires on the weaker signal, so a model stops exercising platform "
        "picks — which is what this app is for — on the strength of one rejection")
    hints = {}
    # PROVENANCE IS PART OF THE CONTRACT NOW (2026-08-22): the latch additionally
    # requires that a platform pick was actually involved — a format error caused by
    # one of our own pool files must not ban the picker. This suite's premise is the
    # true-positive case, so a platform pick is on record.
    L.note_upload_source("image", "platform")
    try:
        L.record_failure(hints, "Real Format Error",
                         "Unsupported file type. Supported formats: png, jpg", 0)
    finally:
        L.reset_upload_sources()
    chk("  but a real format error still does",
        (hints.get("Real Format Error") or {}).get("force_local") is True,
        "the FILE_FORMAT behaviour was lost while moving the format learning out from under it")
    chk("  and the latch is mortal — timestamped so it expires for a retest",
        bool((hints.get("Real Format Error") or {}).get("force_local_at")),
        "an un-timestamped latch reads as the pre-2026-08-22 poisoned era and expires on "
        "sight, so it would be stillborn")
finally:
    L.HINTS_FILE = _real_hints

print()
print("3. AND A CRASHED SITE DOES NOT SPEND A MODEL'S ATTEMPT")
src = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
# ANCHORED ON THE CONDITION, NOT ON THE MESSAGE. This looked for the literal sentence, and the
# sentence changed the day the watcher learned to say WHICH side of the wire the job died on —
# a press that sent nothing versus a request the site swallowed. The branch is the same branch;
# only its wording moved, and an anchor that brittle turns a real improvement into a red suite.
branch = src[src.index("if age > QUEUE_API_MISS_GRACE_S:"):]
branch = branch[:branch.index("if _n < MAX_MODEL_ATTEMPTS")]
code = re.sub(r"^\s*#.*$", "", branch, flags=re.M)
# THE QUESTION ITSELF LIVES IN _why_a_job_never_appeared since 2026-09-10 — lifted out of the
# resolver's loop when the streak rule (A15) and the exception wrap (A16) grew that function past
# the long-function ratchet. The branch asks it and acts on the answer; each half is checked
# where it now lives.
helper = src[src.index("async def _why_a_job_never_appeared"):]
helper = helper[:helper.index("\nasync def ", 10)]
helper_code = re.sub(r"^\s*#.*$", "", helper, flags=re.M)
chk("the branch asks whether the site is showing an error page",
    "_why_a_job_never_appeared(" in code and "_ERROR_PAGE_CHECK_JS" in helper_code,
    "a run that happens during an outage parks every model that was in flight, three strikes "
    "each, and none of them was ever really tried")
chk("  and skips the strike when it is",
    "if _crashed:" in code
    and code.index("still_pending.append(item)") < code.index("_model_fail_counts[name]"),
    "it detects the crash and counts the failure anyway, which is the expensive half")
chk("  and says the model was never really tried",
    "never really tried" in helper,
    "the card still reads as the model's failure, so somebody goes looking at a model that is "
    "probably fine")
chk("  and the fallback is to treat it as NOT crashed",
    "except" in helper_code and "_crashed = False" in helper_code.split("except", 1)[1],
    "if the probe itself throws, the safe answer is 'not crashed' — otherwise an unreadable "
    "page would excuse every failure in the run and nothing would ever be reported")

print("3. AND A FORMAT COMPLAINT ABOUT A TYPED VALUE IS NOT A FILE-FORMAT ERROR")
# FILE_FORMAT is the bucket that latches force_local for a WEEK, so a wrong classification
# here is expensive in a way most are not. The loose arm asked only for the words "format"
# and "please use", both of which appear in a sentence about a value someone keyed in:
#
#     "The aspect ratio you entered is invalid. Please use 'auto' or a W:H format (e.g., 16:9)"
#
# Vidu Q2 Pro (Reference) was pushed onto local uploads for seven days by a bad aspect ratio,
# live on 2026-08-26. The site reserves "entered", "typed", "chose" and "selected" for things
# a person keys in; an upload is "uploaded".
from oa_learning import classify_error as _C            # noqa: E402
for _m, _who in (
        ("The aspect ratio you entered is invalid. Please use 'auto' or a W:H format "
         "(e.g., 16:9).", "Vidu Q2 Pro (Reference)"),
        ("The image size you entered isn't valid. Please use the format 'WIDTHxHEIGHT', "
         "like '1920x1080'.", "Smart Resize — mentions an image, but you ENTER a size"),
        ("The sync mode you entered isn't valid. Please choose from: 'cut_off', 'loop'.",
         "Sync Lipsync v2")):
    chk(f"a typed value is not a file format — {_who}", _C(_m) != "FILE_FORMAT",
        f"classified {_C(_m)!r}; FILE_FORMAT bans the picker for a week")

# AND THE REAL ONES STILL LAND THERE, or the fix would have traded one silent failure for
# another. Each of these is about a FILE, in the site's own words.
for _m in ("The video format you submitted isn't supported. Please use .mp4 or .mov files.",
           "Unsupported file type. Supported formats: JPG, PNG.",
           "The file you uploaded is in a format that is not supported. Please use .png"):
    chk(f"a real file-format error still lands there — {_m[:44]}",
        _C(_m) == "FILE_FORMAT", f"classified {_C(_m)!r}")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
