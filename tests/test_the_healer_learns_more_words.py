"""The healing vocabulary is grown from the messages the site actually sent, not from guesses.

MEASURED, rather than brainstormed. Every distinct failure message across 87 run logs was run
through the healing vocabulary: **298 distinct messages, and 134 of them matched no meaning at
all** — the healer was handed those and told nothing it could act on, so three attempts went out
identical.

Sorted by how often they occurred, the largest actionable group was one complaint wearing four
different sentences:

    "The style ID you entered is incorrect. Please check that it is a valid
     32-character identifier."                                                  37x
    "The style ID you entered isn't valid. Please check that it's a correct
     32-character identifier and try again."                                    11x
    "The style ID provided is incorrect. Please use a valid 36-character code,
     such as a UUID."                                                            9x
    "The style ID you provided is invalid. Please ensure it is a valid ID."       7x

Nothing could invent a value that would be right — the thing has to exist on the account — so
the cure is always to leave the box EMPTY, and the schema rule that knows which boxes those are
already existed. What was missing was any way to recognise the site saying so.

AND THE SECOND KIND: two things that cannot be sent together. The schema declares that for some
models and the app obeys it there. For the rest the site only says so on refusal, and it usually
names the KINDS rather than the fields — "combine image and audio references" — which was
unreadable, so Bytedance - Seed Audio v1.0 sent both on every attempt of every run. The schema
says which field takes an image and which takes audio; two kinds resolve to two fields as surely
as two names do.

NOT EVERY UNMATCHED MESSAGE IS A GAP. Most of the remaining ones are the site's own transient
faults — "we're experiencing a temporary technical issue" — and matching those would be worse
than useless: there is no repair, and pretending there is turns a site outage into a retry loop.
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


from oa_learning import _HEAL_MEANINGS, _heal_means, remember_text_value  # noqa: E402
from oa_learning import _LEARNED_TEXT_VALUES                             # noqa: E402
from oa_model_knowledge import the_pair_a_refusal_forbids                # noqa: E402

STYLE_ID = [
    "The style ID you entered is incorrect. Please check that it is a valid 32-character "
    "identifier.",
    "The style ID you entered isn't valid. Please check that it's a correct 32-character "
    "identifier and try again.",
    "The style ID provided is incorrect. Please use a valid 36-character code, such as a UUID.",
    "The style ID you provided is invalid. Please ensure it is a valid ID.",
    "The style identifier you provided is not valid. Please ensure it is in the correct format.",
]

print("A BOX THAT MUST NAME SOMETHING REAL IS RECOGNISED, IN EVERY WORDING SEEN")
for _m in STYLE_ID:
    chk("  %s" % _m[:66], _heal_means('names_something_that_must_exist', _m))

print("\nAND THE CURE IS A LEARNED BLANK, WHICH THE TEXT PASS ALREADY HONOURS")
remember_text_value("A Test Model", "Style ID", "")
chk("the blank is learned against the box's own name",
    (_LEARNED_TEXT_VALUES.get("A Test Model") or {}).get("styleid") == "")
_heal = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("  and a rejection triggers it",
    "_heal_means('names_something_that_must_exist', e)" in _heal)
chk("  only for boxes the schema says must name an existing thing",
    "_field_must_name_something_that_exists(" in _heal,
    "blanking every box on a whim would empty the prompt")

print("\nTWO THINGS THAT CANNOT BE SENT TOGETHER — EVEN WHEN THE SITE NAMES KINDS")
_seed = "Bytedance - Seed Audio v1.0"
for _m in ("It looks like you've tried to combine image and audio references, but they can't "
           "be used together. Please try using only image or only audio references.",
           "I can only process either an image or audio at a time, not both together."):
    _pair = the_pair_a_refusal_forbids(_m, _seed)
    chk("  %s -> %s" % (_m[:50], _pair),
        _pair is not None and set(_pair) == {"image_url", "audio_urls"},
        "the schema says which field takes an image and which takes audio")
chk("  and an explicit pair of NAMES still reads as before",
    the_pair_a_refusal_forbids(
        "Cannot provide both image_url and video_url. Use image_url for first-frame-to-video.",
        "Wan v2.7") is not None)

print("\nAND IT STAYS SILENT ON MESSAGES THAT ARE NOT ABOUT THAT")
# A vocabulary that answers everything makes every answer worthless — and the site's own
# transient faults have no repair, so matching them would turn an outage into a retry loop.
for _m in ("We're experiencing a temporary technical issue. Please try again in a few moments.",
           "Your audio is too long. Please keep it under 15 seconds.",
           "We're sorry, but we encountered an unexpected error with our service."):
    chk("  %s" % _m[:60],
        not _heal_means('names_something_that_must_exist', _m)
        and the_pair_a_refusal_forbids(_m, _seed) is None)

print("\nAND THE VOCABULARY REALLY DID GROW")
chk("both new meanings exist",
    'names_something_that_must_exist' in _HEAL_MEANINGS
    and 'cannot_be_combined' in _HEAL_MEANINGS)
_total = sum(len(v) for v in _HEAL_MEANINGS.values())
chk("  and the phrasing count is well past where it started (%d)" % _total, _total >= 140,
    "126 before this work")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
