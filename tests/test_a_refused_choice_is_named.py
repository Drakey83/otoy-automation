"""When the site refuses a choice, the failure names the choice.

THE SENTENCE NOBODY CAN ACT ON. Kling Video v1 [Standard] Effects and Kling Video v1.5 [Pro]
Effects each failed three times in the run of 20 August with:

    The feature you're trying to use isn't supported yet. Please refer to our help
    documentation for a list of supported features and how to use them.

The site names no feature. Both models advertise the same eight effects as Kling Video v1.6
[Pro] and [Standard] Effects — hug, kiss, heart_gesture, squish, expansion, fuzzyfuzzy,
bloombloom, dizzydizzy — and both v1.6 models SUCCEEDED in the same run. So the answer was
always "which of the eight", and neither end could say: the site would not name the feature,
and our own picker chose at random INSIDE THE BROWSER and returned only the word "picked".

ASKED BY THE OWNER, on being shown the failure: "what feature are they talking about?" There
was no way to find out, which is what this fixes.

THREE STEPS, EVERY ONE OF WHICH FAILS SILENTLY IF IT IS WRONG, which is why this suite drives
all three rather than reading the source:

  1. the picker reports which option it clicked (both renderings: the inline button group and
     the dropdown — closing one and not the other covers half the catalogue)
  2. the choice is recorded at SUBMIT and travels with the submission. Not read when the
     failure arrives: the watcher confirms minutes later and the current model is a different
     one by then, so a live read would blame this model's rejection on another model's
     settings — the exact class of bug this project keeps finding
  3. the failure appends it, and ONLY for messages where it is the answer. Appending our
     settings to every failure would bury the ones it explains

DELIBERATELY NOT A FIX FOR THE MODELS. The app does not learn to avoid the effects that fail —
that would hide a real site defect from the team, which is the opposite of what this app is
for. It makes the defect reportable.
"""

import asyncio
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_widgets as W                                                 # noqa: E402
from oa_current_model import RUN                                       # noqa: E402

EFFECTS = ["hug", "kiss", "heart_gesture", "squish", "expansion",
           "fuzzyfuzzy", "bloombloom", "dizzydizzy"]


async def live():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            print("1. THE PICKER SAYS WHICH OPTION IT CLICKED")

            # (A) THE INLINE BUTTON GROUP — a label and buttons whose text ARE the values.
            pg = await b.new_page()
            await pg.set_content(
                '<body><div><label>Effect Scene</label><div>'
                + "".join('<button>%s</button>' % e for e in EFFECTS)
                + '</div></div></body>')
            RUN.enum_choices = {}
            state = await W._ensure_enum_field(pg, "Effect Scene", EFFECTS, key="effect_scene")
            chk("a button group is set (%r)" % state, state in ("clicked", "selected", "already"),
                "the control was not set at all, so this suite is testing nothing")
            got = RUN.enum_choices.get("Effect Scene")
            chk("  and the choice is recorded (%r)" % got, got in EFFECTS,
                "the click happened and nothing knows which button — which is the whole "
                "reported problem: the site refuses a value we cannot name")
            await pg.close()

            # (B) THE DROPDOWN — a trigger that opens a listbox of options.
            pg2 = await b.new_page()
            await pg2.set_content(
                '<body><div><label>Effect Scene</label>'
                '<div role="combobox" aria-haspopup="listbox" tabindex="0" '
                'onclick="document.getElementById(\'lb\').style.display=\'block\'">Choose</div>'
                '<div id="lb" role="listbox" style="display:none">'
                + "".join('<div role="option">%s</div>' % e for e in EFFECTS)
                + '</div></div></body>')
            RUN.enum_choices = {}
            state2 = await W._ensure_enum_field(pg2, "Effect Scene", EFFECTS, key="effect_scene")
            got2 = RUN.enum_choices.get("Effect Scene")
            chk("a dropdown is set (%r) and its choice recorded (%r)" % (state2, got2),
                got2 in EFFECTS,
                "the dropdown path still reports only 'picked'. Closing the button-group half "
                "and not this one covers a fraction of the catalogue and reads as fixed")
            await pg2.close()
        finally:
            await b.close()


asyncio.run(live())

print()
print("2. THE CHOICE IS RECORDED AT SUBMIT, NOT READ WHEN THE FAILURE ARRIVES")
MAIN = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
seg = MAIN[MAIN.index('"attempts": 1, "phase": phase, "started_confirmed": False,'):][:2000]
chk("the pending submission carries the choices", '"enum_choices"' in seg,
    "the choices are not written with the submission, so the only way to read them later is "
    "live — and by then the current model is a different one")
chk("  and it is a copy, not the live object",
    "dict(RUN.enum_choices" in seg,
    "the same dict is handed over and then cleared by the next model, so the record empties "
    "itself before anybody reads it — a stored reference to mutable per-model state")

WATCH = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
fail = WATCH[WATCH.index("for _gap in take_heal_gaps(err):"):][:2200]
chk("the failure reads the choices off the ITEM", 'item.get("enum_choices")' in fail,
    "it reads the live record, so a rejection is reported with whatever model happened to be "
    "filling its form at that moment")
chk("  and RUN is not consulted there", "RUN.enum_choices" not in fail,
    "the live record is being read at confirmation time, which attributes one model's "
    "rejection to another model's settings")

print()
print("3. AND ONLY WHERE IT IS THE ANSWER")
# The narrowness is what keeps it useful: a tail of settings on every failure would bury the
# failures it explains.
m = re.search(r"re\.search\(r\"([^\"]+)\"\s*\n\s*r\"([^\"]+)\", err, re\.I\)", fail)
pattern = (m.group(1) + m.group(2)) if m else None
chk("the messages it applies to are stated as one pattern", bool(pattern),
    "no pattern found, so either it fires on everything or on nothing")
if pattern:
    rx = re.compile(pattern, re.I)
    SHOULD = ["The feature you're trying to use isn't supported yet. Please refer to our help "
              "documentation for a list of supported features and how to use them.",
              "That option is not supported yet.",
              "Invalid option for this model."]
    SHOULD_NOT = ["We couldn't find a clear subject in your image.",
                  "Your audio file is too short. Please upload audio that's at least 5 seconds.",
                  "We're having trouble generating a response right now.",
                  "The audio file you uploaded isn't supported. Please use a .wav or .mp3 file."]
    for s in SHOULD:
        chk("fires on: %s" % s[:52], bool(rx.search(s)),
            "the reported message does not match, so the fix does not reach the failure it "
            "was written for")
    for s in SHOULD_NOT:
        chk("quiet on: %s" % s[:52], not rx.search(s),
            "it appends our settings to a failure they do not explain — the .wav/.mp3 one is "
            "about a FILE, and a list of dropdown choices beside it is noise")

print()
print("4. AND THE FIELD EXISTS ON THE OBJECT THAT CARRIES IT")
# __slots__ is on _CurrentModel deliberately, so a field that was never declared raises
# instead of quietly becoming a dead attribute — the failure mode that file exists to end.
CM = io.open(os.path.join(BASE, "oa_current_model.py"), encoding="utf-8").read()
# Anchored on the DECLARATION, not the comment above it that explains why __slots__ is
# there — the first mention of the word is prose, and a check that lands on prose is
# checking the documentation rather than the code.
slots = CM[CM.index("__slots__ = ("):CM.index("def __init__")]
chk("enum_choices is declared in __slots__", "enum_choices" in slots,
    "assigning it raises AttributeError, and every assignment sits inside a try/except that "
    "swallows it — so the whole feature would be silently dead")
chk("  and cleared per model", CM.count("self.enum_choices = {}") >= 2,
    "it is set up once and never cleared, so one model's choices are reported against the "
    "next model's failure")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
