"""The site refused a value and offered nothing in its place. Stop sending that value.

F5 TTS (Speech), run of 2026-08-30:

    "The voice you selected is no longer available. Please choose a different voice from the
     list to continue."

A field, a verdict, and no alternative at all. Every branch that repairs a choice needs the
message to say what WOULD work — a list, an example, a quoted value — and this offers none of
them, so nothing was learned and the sweep re-rolled the same twenty voices on the next attempt
with the refused one still among them. Three attempts, one lottery. It is the same shape as the
numeric ceilings this project fixed the same day: setting or picking a value is only half a
repair if nothing stops the next roll landing back on it.

WHAT WE SENT WAS ALREADY WRITTEN DOWN. RUN.enum_choices records the option pressed for each
choice field, under a comment reading "diagnostics only, so it can never change what a run
does". That standing is deliberately changed by this repair, which is worth stating plainly:
the record of what we chose is exactly the evidence needed to know what was refused. It still
cannot act alone — a rejection has to name the field first.

THE THREE GUARDS, and each is a way this could do harm rather than good:
  * a field whose every published value has been refused is telling us about the SITE, not
    about which value to send — emptying it would leave the control unset, which fails
    differently and less usefully;
  * with no record of what we sent there is nothing to blame, and guessing would retire a
    value that may be perfectly good;
  * a message that DOES name an alternative belongs to the branch that can repair the form
    now, not to this one, which only teaches the next attempt.
"""
import asyncio
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_field_pairs as P                                               # noqa: E402
import oa_model_knowledge as mk                                          # noqa: E402
import oa_selfheal as S                                                  # noqa: E402
from oa_current_model import RUN                                         # noqa: E402

NO_ALT = ("The voice you selected is no longer available. Please choose a different voice "
          "from the list to continue.")
NAMES_ALT = ("The rendering speed setting you chose is not valid. Please select one of the "
             "following options: 'TURBO', 'BALANCED', or 'QUALITY'.")
VOICES = ["Vivian", "Dylan", "Aaron"]

# THE SUITE DOES NOT WRITE INTO THE REAL LEARNING — a refusal filed against a model that does
# not exist would quietly retire a value for nobody, in a store every future run reads.
scratch = os.path.join(tempfile.gettempdir(), "otoy_refused_probe.json")
if os.path.exists(scratch):
    os.remove(scratch)
_rp, _rc, _rm = (mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS, mk._MODEL_CONSTRAINTS)
mk._learned_constraints_path = lambda: scratch
mk._LEARNED_CONSTRAINTS = None
mk._MODEL_CONSTRAINTS = None
try:
    RUN.model_name = RUN.platform_name = "Probe TTS"

    def offered():
        return P.the_values_worth_offering("Probe TTS", "Probe TTS", "voice", "voice",
                                           list(VOICES))[0]

    def refuse(v):
        RUN.enum_choices = {"Voice": v}
        return asyncio.run(S._heal_a_value_the_site_would_not_name(None, NO_ALT))

    print("\nONE REFUSAL")
    # LEARNED, not True: the refused value is retired for the NEXT roll; nothing on the page
    # changed, so this must not read as "fixed — press Create again".
    chk("the heal reports it learned something (LEARNED, not a repair of the page)",
        refuse("Vivian") is S.LEARNED)
    chk("  and the value is written down",
        mk.refused_options_for("Probe TTS", "Probe TTS", "voice") == ["Vivian"])
    chk("  and it is no longer offered", offered() == ["Dylan", "Aaron"], f"{offered()}")

    print("\nA SECOND REFUSAL ACCUMULATES — it does not erase the first")
    # The constraint merger copies a non-numeric key straight through, so writing this the
    # ordinary way would replace the whole list with one entry and the first lesson would be
    # lost every time. Merged by hand for exactly this reason.
    refuse("Dylan")
    chk("both are remembered",
        sorted(mk.refused_options_for("Probe TTS", "Probe TTS", "voice")) == ["Dylan", "Vivian"],
        f"{mk.refused_options_for('Probe TTS', 'Probe TTS', 'voice')}")
    chk("  and only the last one is left", offered() == ["Aaron"], f"{offered()}")

    print("\n...but the list is NEVER emptied")
    refuse("Aaron")
    chk("every value refused still offers the published list", offered() == VOICES,
        f"{offered()}: an unset control fails differently and less usefully, and a field where "
        f"everything has been refused is telling us about the site, not about what to send")

    print("\n...and the two ways it must decline")
    RUN.enum_choices = {}
    chk("no record of what we sent — nothing is blamed",
        asyncio.run(S._heal_a_value_the_site_would_not_name(None, NO_ALT)) is False,
        "guessing would retire a value that may be perfectly good")
    RUN.enum_choices = {"Rendering Speed": "FLASH"}
    chk("a message that NAMES an alternative is left to the branch that can use it",
        asyncio.run(S._heal_a_value_the_site_would_not_name(None, NAMES_ALT)) is False,
        "that branch repairs the form now; this one only teaches the next attempt")

    # AND THE ENGINE REACHES IT. A bucket nothing consumes is this project's recurring defect.
    import io                                                            # noqa: E402
    _src = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
    chk("the heal chain calls it",
        "await _heal_a_value_the_site_would_not_name(page, error_text)" in _src)
    _pairs = io.open(os.path.join(BASE, "oa_field_pairs.py"), encoding="utf-8").read()
    chk("  and the shared narrowing subtracts it, so every enum pass honours it",
        "refused_options_for(" in _pairs,
        "one pass knowing and the other not is how Hi3D lost two whole runs")
finally:
    mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS = _rp, _rc
    mk._MODEL_CONSTRAINTS = _rm
    if os.path.exists(scratch):
        os.remove(scratch)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
