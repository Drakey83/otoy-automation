"""A note about one rejection must not attach itself to a different one.

Bria - Fibo (Edit) reported this, verbatim, in the run of 26 August:

    "The guidance scale must be 5 or less. Please choose a lower value to proceed.
     · we could not tell which control the site meant - it mentions useurl, and none of
       them is on while another is off"

The note is about a URL switch. The sentence is about a number. They came from different
attempts on the same model, and the notes were accumulating across all of them and gluing
themselves to whichever rejection happened to be last.

IT COST REAL TIME. Reading that line, the obvious conclusion is that the healer is confused
about a control called 'useurl' — so that is what got investigated, and 'useurl' had nothing
to do with the guidance scale. A note that can appear under an unrelated failure is worse
than no note at all: it does not merely fail to explain, it actively misdirects.

Each note now carries the rejection it was written about, and only surfaces under that one.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oa_current_model import (_HEAL_GAPS, note_heal_gap,       # noqa: E402
                              take_heal_gaps, _the_same_rejection)

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


SWITCH = ("We couldn't access the image link you provided. Please check that it's a direct "
          "link to a publicly accessible image.")
NUMBER = "The guidance scale must be 5 or less. Please choose a lower value to proceed."
NOTE = ("could not tell which control the site meant - it mentions useurl, and none of them "
        "is on while another is off")

# ── 1. the real case ──────────────────────────────────────────────────────────────────────
print("\nthe case from the run of 26 August")
del _HEAL_GAPS[:]
note_heal_gap(NOTE, about=SWITCH)
chk("a note about the link error does NOT surface under the number error",
    take_heal_gaps(NUMBER) == [])

del _HEAL_GAPS[:]
note_heal_gap(NOTE, about=SWITCH)
chk("...and DOES surface under the link error it was written about",
    take_heal_gaps(SWITCH) == [NOTE])


# ── 2. the run wraps the site's words, so matching is on the complaint ────────────────────
print("\nthe run wraps the site's words in its own, and the note still matches")
for wrapped in (
        f"Create stayed disabled — the site says: {NUMBER}",
        f"{NUMBER} · attempt 2/3 — will retry",
        f"Server rejected generation: {NUMBER}"):
    del _HEAL_GAPS[:]
    note_heal_gap("tried something", about=NUMBER)
    chk(f"matches through {wrapped[:34]!r}...", take_heal_gaps(wrapped) == ["tried something"])

chk("two genuinely different rejections do not match",
    not _the_same_rejection(NUMBER, SWITCH))


# ── 3. what must not change ───────────────────────────────────────────────────────────────
print("\nand the silence this replaced is not made worse")
# A CALLER THAT CANNOT SAY WHAT IT WAS ANSWERING is no worse off than before, so its note
# still surfaces — the change tightens where a note CAN appear, it does not add a new way to
# lose one.
del _HEAL_GAPS[:]
note_heal_gap("an untagged note")
chk("a note with no rejection attached still surfaces",
    take_heal_gaps(NUMBER) == ["an untagged note"])

del _HEAL_GAPS[:]
note_heal_gap("a tagged note", about=NUMBER)
chk("asking for everything still returns everything", take_heal_gaps() == ["a tagged note"])

# TAKEN, NOT READ — the original guarantee, which this must not have broken: a note must
# never reach a later model that had nothing to do with it.
del _HEAL_GAPS[:]
note_heal_gap("first model's note", about=NUMBER)
take_heal_gaps(NUMBER)
chk("the notes are cleared even when they matched", take_heal_gaps(NUMBER) == [])

del _HEAL_GAPS[:]
note_heal_gap("first model's note", about=SWITCH)
take_heal_gaps(NUMBER)          # did not match, and must STILL be cleared
chk("...and cleared even when they did NOT match, so they cannot reach the next model",
    take_heal_gaps(SWITCH) == [])

del _HEAL_GAPS[:]
for i in range(9):
    note_heal_gap(f"note {i}", about=NUMBER)
chk("a run cannot accumulate notes forever", len(take_heal_gaps(NUMBER)) <= 4)

del _HEAL_GAPS[:]
note_heal_gap("same", about=NUMBER)
note_heal_gap("same", about=NUMBER)
chk("the same note is not recorded twice", len(take_heal_gaps(NUMBER)) == 1)

del _HEAL_GAPS[:]
note_heal_gap(None)
note_heal_gap("")
chk("rubbish in is silently ignored rather than raising", take_heal_gaps() == [])

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
