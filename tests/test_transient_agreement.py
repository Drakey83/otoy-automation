"""What counts as a "temporary site problem" must mean the same thing in both places.

REPORTED LIVE, looking at a card: "Your audio needs to be at least 3 seconds long. Please try
again with a longer clip." shown as an amber "Slight hiccup — retrying" — i.e. as the site
having a moment. It is not. We built the clip too short; it is our bug, and dressing it as a
site hiccup is the opposite of what this project is supposed to do with its own failures.

CAUSE: two lists that must agree, with nothing making them. The engine's classify_error had
bare "try again" REMOVED on 2026-07-14 — its own comment explains why: "lots of DETERMINISTIC
rejections (content-policy, validation) also end with a polite '…please try again', and
mislabeling those as transient made the automation resubmit them the full 3x AND never
learn/surface their real cause." The card's copy of that list never got the change.

The consequence is not only cosmetic. Amber means "not a real failure, it is being retried", so
a bug of ours reads as weather — and weather is not something anyone investigates.

This suite derives the engine's list from its source and asserts the card's regex matches it,
so the two cannot drift again. Plus the case that started it, in both directions.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


# ── the engine's list, taken from its source rather than copied here ──────────────────────
src = read("oa_learning.py")
i = src.index('        return "TRANSIENT"')
block = src[:i]
j = block.rindex("if any(p in e for p in (")
phrases_src = block[j:]
engine = set(re.findall(r'"([^"]{4,40})"', phrases_src))
chk("the engine's transient list was found", len(engine) >= 8, f"parsed {sorted(engine)}")

# ── the card's regex ──────────────────────────────────────────────────────────────────────
card = read("frontend/src/components/QueueCard.tsx")
m = re.search(r"const TRANSIENT_RE = /([^/]+)/i", card)
chk("the card's transient regex was found", m is not None)
card_terms = set(m.group(1).split("|")) if m else set()

# THE REAL CLASSIFIER, NOT A COPY OF WHAT IT DOES. This suite decided whether a message was
# transient with `any(p in msg.lower() for p in engine)` — the engine's rule, rewritten here. It
# passes whether or not the engine still works that way, and it would go on passing if
# classify_error grew a special case, changed its order, or started returning something else
# entirely. A test that re-implements the thing it is testing measures the test.
#
# The phrase-list comparison against the card stays as source-reading, because that IS a
# source-agreement question: two lists in two languages that must say the same thing.
import oa_learning as _learning  # noqa: E402


def is_transient(message):
    """What the ENGINE says about this message, by asking it."""
    return _learning.classify_error(message) == "TRANSIENT"


print("\n1) the two lists agree")
only_engine = sorted(engine - card_terms)
only_card = sorted(card_terms - engine)
chk("nothing the engine calls transient is missing from the card", not only_engine,
    f"missing from the card: {only_engine}")
chk("the card calls nothing transient that the engine does not", not only_card,
    f"extra on the card: {only_card} — this is how 'try again' survived here after being "
    f"removed from the engine")

print("\n2) the reported message is NOT treated as a site hiccup")
REAL_BUGS_OF_OURS = [
    "Your audio needs to be at least 3 seconds long. Please try again with a longer clip.",
    "Your audio is too brief. Please use a file that is at least 3 seconds long.",
    "We can't generate the image in the requested format. Please choose 'jpeg' or 'png'.",
    "Last provided file: Dimensions 281x281 are not supported. Please try again with a "
    "larger image.",
]
card_re = re.compile(m.group(1), re.I) if m else None
for msg in REAL_BUGS_OF_OURS:
    chk(f"card: not amber — {msg[:46]}…", not (card_re and card_re.search(msg)),
        "showing our own bug as a site hiccup stops anyone investigating it")
    chk(f"engine: not TRANSIENT — {msg[:46]}…",
        not is_transient(msg),
        "a TRANSIENT classification also stops it counting as a strike, so it retries "
        "3x unchanged and never surfaces")

print("\n3) genuinely temporary site problems still are")
REAL_SITE_BLIPS = [
    "We're having trouble processing your request right now due to high demand. Please try "
    "again in a few moments.",
    "Service unavailable. Please retry.",
    "Internal server error",
    "Something went wrong. Please try again in a few moments.",
    "The service is temporarily unavailable.",
]
for msg in REAL_SITE_BLIPS:
    chk(f"still amber — {msg[:46]}…", bool(card_re and card_re.search(msg)))
    chk(f"still TRANSIENT — {msg[:46]}…", is_transient(msg))

print("\n4) the removal that started this is documented where it can be seen")
# THREE SEPARATE CHECKS, NOT ONE COMPOUND. This was written as
#     "try again in a few" in card and "DETERMINISTIC" in card.upper() or "our bug" in card.lower()
# which parses as (A and B) or C — so a file containing the words "our bug" anywhere satisfied it
# on its own and the first two clauses never had to be true. The same collapse was already found
# and fixed once in this project, in test_watcher_recovers_honestly.
chk("the card keeps the specific transient phrasing", "try again in a few" in card,
    "the next person to 'helpfully' re-add bare 'try again' needs the reason in front of them")
chk("...and says why the bare form is not on the list",
    "DETERMINISTIC" in card.upper() or "our bug" in card.lower())

print(chr(10) + "5) a message that says NOTHING is a failure, not weather")
# Owner's call, 13 August: "something went wrong", with no other qualifier, used to sit on the
# transient list and so never consumed an attempt — the watcher re-queued it on every pass,
# bounded only by the run's overall clock. A model the site simply cannot run was resubmitted for
# as long as the run lasted, spending real credits, and was never reported as failed.
#
# The QUALIFIED form stays transient, and that distinction is the whole point: "Something went
# wrong. Please try again in a few moments" names a condition and is worth another go. "Something
# went wrong." on its own is the site declining to say.
VAGUE = ["Something went wrong.", "something went wrong", "Error: something went wrong"]
for msg in VAGUE:
    chk(f"counted as a failure — {msg[:40]}", not is_transient(msg),
        "back on the transient list, so it retries for the whole run and never reaches the report")
    chk(f"  ...and not shown as a hiccup — {msg[:40]}", not (card_re and card_re.search(msg)))
chk("the qualified form is still weather — 'Something went wrong. Please try again in a few…'",
    is_transient("Something went wrong. Please try again in a few moments."))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
