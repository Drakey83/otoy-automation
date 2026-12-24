"""The self-healing layer must understand what a rejection MEANS, not just the words it used.

TWICE NOW a wording change has silently switched healing off:

  * AI Avatar: "The audio is too short. Please provide audio that is at least 5.32 seconds
    long, or reduce the number of frames requested." — nothing matched, the advice was thrown
    away, and the next attempt repeated the mistake. A branch was added for it.
  * Wan v2.6 [T2V]: "Your audio is too brief. Please use a file that is at least 3 seconds long
    to ensure proper processing." — that branch tested for 'too short', the site said 'too
    brief', so it did not match either. Three attempts, three different source recordings, all
    cut to the same rejected two seconds.

These strings belong to the website and change without notice, so intent now lives in one
vocabulary (_HEAL_MEANINGS) and this suite feeds a corpus of real and plausible phrasings
through it. A wording the layer would not understand shows up here as a failing test instead of
as a run that quietly retried the same mistake.

It also pins the NEGATIVE cases. A false match is worse than a miss: it silently changes what
gets uploaded, on a model whose requirements nobody has confirmed.
"""
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


import otoy_automation as oa

# The real messages, first — both of the ones that got through.
REAL = [
    "Your audio is too brief. Please use a file that is at least 3 seconds long to ensure proper processing.",
    "The audio is too short. Please provide audio that is at least 5.32 seconds long, or reduce the number of frames requested.",
]
# Plausible rewordings of the same complaint. If the site says any of these tomorrow, the layer
# must still act.
PLAUSIBLE_SHORT = [
    "Audio file is too small. Minimum length is 3 seconds.",
    "The uploaded audio is not long enough — please use at least 3 seconds.",
    "Your sound file must be at least 4 seconds long.",
    "Insufficient length: audio must be longer than 3 seconds.",
    "This clip is too brief for processing. Upload a video of at least 2 seconds.",
]
# Messages that must NOT trigger the lengthen-the-clip cure.
MUST_NOT = [
    "Your audio is too long. Please use a file no more than 10 seconds.",
    "The prompt is too short. Please describe your scene in more detail.",
    "Insufficient credits to run this generation.",
    "The selected voice is not available for this model.",
    "Seed must be a positive integer.",
]

print("1) the two real messages are understood as 'not long enough'")
for m in REAL:
    chk(f"{m[:52]}…", oa._heal_means("too_short", m))

print("\n2) and so are plausible rewordings")
for m in PLAUSIBLE_SHORT:
    chk(f"{m[:52]}…", oa._heal_means("too_short", m))

print("\n3) it can tell a rejected FILE from a value we typed")
chk("the Wan message is about a file", oa._heal_means("about_a_file", REAL[0]))
chk("so is 'the uploaded audio is not long enough'",
    oa._heal_means("about_a_file", PLAUSIBLE_SHORT[1]))
chk("'describe your scene in more detail' is NOT about a file",
    not oa._heal_means("about_a_file", MUST_NOT[1]),
    "treating a prompt complaint as a file complaint would re-upload for no reason")

print("\n4) it picks the right medium")
chk("audio message reads as audio", oa._heal_means("audio", REAL[0]))
chk("video message reads as video", oa._heal_means("video", PLAUSIBLE_SHORT[4]))
chk("and an audio message is not read as video",
    not oa._heal_means("video", REAL[0]),
    "picking the wrong pool would upload a video where audio was wanted")

print("\n5) the opposite complaint is not mistaken for this one")
chk("'too long' is recognised as its own meaning", oa._heal_means("too_long", MUST_NOT[0]))
# NOTE, and this is deliberate: "The prompt is too short" DOES carry the too_short meaning —
# something genuinely is too short. The meaning layer is not what discriminates; the MEDIUM
# check is, and section 6 proves the branch stays quiet for it. Asserting the meaning itself
# were absent would be asserting the wrong thing, and would push the vocabulary towards
# over-specific phrases, which is the fragility this replaced.
chk("a prompt complaint is not read as being about a file",
    not oa._heal_means("about_a_file", MUST_NOT[1]))
for m in (MUST_NOT[2], MUST_NOT[3], MUST_NOT[4]):
    chk(f"carries no length meaning at all: {m[:40]}…",
        not oa._heal_means("too_short", m) and not oa._heal_means("too_long", m),
        "a false match silently changes what we upload")

print("\n6) the branch condition as the code actually evaluates it")
# THE REAL CONDITION, CALLED. This section kept a hand-written copy of the guard, with a comment
# saying "mirrors the real guard, so a change to either side shows up here". It would not have:
# only the copy was ever exercised, so the engine could have changed its mind about any of this and
# every assertion below would have gone on passing. The suite was measuring itself.
#
# The condition was a compound `if` inside an async function that needs a live browser page, which
# is WHY it was copied — you cannot call that from here. So it was extracted into two pure
# functions over a string, in oa_learning beside the vocabulary they are made of, and the engine
# now calls exactly what this calls.
from oa_learning import rejection_is_about_length as branch_fires        # noqa: E402
from oa_learning import rejection_wants_a_longer_file as file_cure_fires  # noqa: E402


for m in REAL + PLAUSIBLE_SHORT:
    chk(f"branch fires: {m[:44]}…", branch_fires(m))
chk("the FILE cure fires for the Wan message", file_cure_fires(REAL[0]),
    "this is the cure that was missing entirely — the layer only knew how to lengthen typed "
    "speech or reduce frames")
chk("the file cure does NOT fire for the AI Avatar message",
    not file_cure_fires(REAL[1]),
    "that one is generated speech; lengthening the text is the right cure there")
for m in MUST_NOT:
    chk(f"branch stays quiet: {m[:44]}…", not branch_fires(m))

print("\n7) the vocabulary stays readable, and is used rather than bypassed")
# The vocabulary lives with the rest of what a model has taught us — oa_learning.py — since
# reading a rejection's MEANING is remembering, not acting on a page.
src = open(os.path.join(BASE, "oa_learning.py"), encoding="utf-8").read()
chk("the meanings live in one place", "_HEAL_MEANINGS = {" in src)
# The vocabulary and its USE are now in different files on purpose: reading what a rejection
# MEANS is remembering (oa_learning), while acting on it needs a live page (the engine). So
# this assertion looks where the acting happens.
# THE SELF-HEALING CODE MOVED into oa_selfheal.py — 612 lines lifted out of the engine.
# Read the module that owns it; the engine no longer contains any of this.
engine_src = open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("and the branch asks for meaning, not a literal phrase",
    "rejection_is_about_length(e)" in engine_src,
    "going back to a hard-coded phrase is how this broke twice — the condition is a named "
    "function over the vocabulary now, which is the same rule made callable")
chk("every meaning has at least three phrasings",
    all(len(v) >= 3 for v in oa._HEAL_MEANINGS.values()),
    "one phrasing per meaning is the same fragility with extra steps")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
