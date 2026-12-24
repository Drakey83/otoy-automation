"""A start/end pair is put in order, the message is blamed on us, and it is printed in full.

THREE FAILURES FROM ONE RUN, all reported in one breath, and all about the same model:

    "The start time must be earlier than the end time. Please check your start and end time
     values to ensure the start is before the end."
    "It looks like your start time is after your end time."
    "Your audio segment is too short. Please provide a segment that is at least 1 second long."

And the verdict on them, which was right: "this is bullshit, the actual error tells what happened
and it was the automation's fault, that should have learned how to fix it."

THREE THINGS WERE WRONG, one per section here:

  the app chose the values     every slider is given its value independently, which is right for
                               a tool that explores forms and wrong the moment two values have to
                               agree with each other. Random Start and End land the wrong way
                               round about half the time.
  the report would not own it  the "names something we supplied" rule was written for FILES —
                               uploaded, provided, your image — so a message about the NUMBERS
                               the app typed matched nothing and landed in "nothing decided
                               these", which is the pile for messages nobody recognises.
  the message was cut off      at 150 characters, mid-word, with nothing to say it had been:
                               "…· we could not wo". The site's exact wording is the most
                               valuable thing in the file.
"""

import io
import os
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


import oa_create as C                                                    # noqa: E402
import qa_report as Q                                                    # noqa: E402

print("1) THE PAIRS ARE FOUND BY WHAT THE HEADINGS SAY")
CASES = [
    ([{"i": 0, "label": "Start S"}, {"i": 1, "label": "End S"}], 1, "the real form's two"),
    # EITHER WAY ROUND. A form is free to lay End out first, and pairing by position would then
    # correct a pair that was already fine into one that is not.
    ([{"i": 0, "label": "End Frame Num"}, {"i": 1, "label": "Start Frame Num"}], 1,
     "listed end-first"),
    ([{"i": 0, "label": "Num Samples"}, {"i": 1, "label": "Inference Steps"}], 0,
     "two unrelated sliders"),
    # A LONE HALF IS NOT A PAIR: nudging it would be guessing what it should agree with.
    ([{"i": 0, "label": "Start S"}], 0, "a start with no end"),
    # AND TWO DIFFERENT PAIRS ON ONE FORM STAY SEPARATE.
    ([{"i": 0, "label": "Start S"}, {"i": 1, "label": "End S"},
      {"i": 2, "label": "Start Frame"}, {"i": 3, "label": "End Frame"}], 2, "two pairs"),
    # THE TRAP IN THE WORD LIST: "to" means end, but not inside another word.
    ([{"i": 0, "label": "Top P"}, {"i": 1, "label": "Bottom Threshold"}], 0,
     "words that merely contain to"),
]
for marks, want, why in CASES:
    got = C._pair_up_starts_and_ends(marks)
    chk("  %-28s -> %d pair(s)" % (why, want), len(got) == want,
        "got %s" % [(a.get("label"), b.get("label")) for a, b in got])

pair = C._pair_up_starts_and_ends([{"i": 5, "label": "End S"}, {"i": 4, "label": "Start S"}])[0]
chk("  and the start is the first of the pair, not the first on the form",
    pair[0]["label"] == "Start S" and pair[1]["label"] == "End S",
    "%s then %s — the correction would drive them further apart the wrong way"
    % (pair[0]["label"], pair[1]["label"]))

print()
print("2) A PAIR IS ONLY TOUCHED WHEN IT IS ACTUALLY WRONG")
# ASKS THE DECISION, NOT THE WINDOW. Driving a real Radix slider needs a browser; what matters
# here is whether it decides to act, so the page is a recorder.


class Thumb:
    def __init__(self, value, steps):
        self.value, self.steps, self.keys = value, steps, []

    async def count(self):
        return 1

    async def focus(self):
        Page.focused = self

    async def get_attribute(self, _name):
        return str(self.value)


class Locator:
    def __init__(self, thumb):
        self.first = thumb


class Page:
    focused = None

    def __init__(self, thumbs):
        self.thumbs = thumbs
        self.keyboard = self

    def locator(self, sel):
        i = int(sel.split('"')[1])
        return Locator(self.thumbs[i])

    async def press(self, key):
        t = Page.focused
        t.keys.append(key)
        if key == "Home":
            t.value = t.steps["min"]
        elif key == "ArrowRight":
            t.value += t.steps["step"]

    async def wait_for_timeout(self, _ms):
        return None


import asyncio                                                           # noqa: E402

# THE REAL NUMBERS off the form that failed: Start runs 1-9, End runs 2-10, and the clip that
# was uploaded is 5.6 seconds long — which is why the cure pins both LOW instead of taking End
# to its maximum.
marks = [{"i": 0, "label": "Start S", "min": 1, "max": 9},
         {"i": 1, "label": "End S", "min": 2, "max": 10}]

# a) the broken case: start after end
thumbs = {0: Thumb(7, {"min": 1, "step": 1}), 1: Thumb(3, {"min": 2, "step": 1})}
asyncio.run(C._put_a_start_before_its_end(Page(thumbs), marks))
chk("a start after its end is corrected", thumbs[0].value < thumbs[1].value,
    "start %g, end %g" % (thumbs[0].value, thumbs[1].value))
chk("  and the segment is at least a whole step long",
    thumbs[1].value - thumbs[0].value >= 1,
    "the site's other complaint was a segment under one second: %g to %g"
    % (thumbs[0].value, thumbs[1].value))
chk("  without running off the end of a 5.6s clip", thumbs[1].value <= 5.6,
    "End went to %g, which is past the audio — one failure traded for another" % thumbs[1].value)

# b) equal is also rejected by the site — "at or after"
thumbs = {0: Thumb(4, {"min": 1, "step": 1}), 1: Thumb(4, {"min": 2, "step": 1})}
asyncio.run(C._put_a_start_before_its_end(Page(thumbs), marks))
chk("a start EQUAL to its end is corrected too", thumbs[0].value < thumbs[1].value,
    "start %g, end %g" % (thumbs[0].value, thumbs[1].value))

# c) already fine: not one key press
thumbs = {0: Thumb(2, {"min": 1, "step": 1}), 1: Thumb(8, {"min": 2, "step": 1})}
asyncio.run(C._put_a_start_before_its_end(Page(thumbs), marks))
chk("a pair already in order is left completely alone",
    not thumbs[0].keys and not thumbs[1].keys and thumbs[0].value == 2 and thumbs[1].value == 8,
    "%s / %s — this must cost nothing on the forms that were never broken"
    % (thumbs[0].keys, thumbs[1].keys))

# d) a slider that will not move must not spin forever
class Stuck(Thumb):
    async def press(self, key):
        return None


thumbs = {0: Thumb(7, {"min": 1, "step": 0}), 1: Thumb(3, {"min": 3, "step": 0})}
asyncio.run(C._put_a_start_before_its_end(Page(thumbs), marks))
chk("  and a slider that will not move is given up on",
    len(thumbs[1].keys) <= 25,
    "%d presses — an unbounded loop here holds up every submission" % len(thumbs[1].keys))

print()
print("3) AND THE COMMIT PASS ACTUALLY CALLS IT")
src = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
commit = src.index("async def _commit_required_sliders(")
nxt = src.index("\nasync def ", commit + 10)
chk("the ordering pass runs as part of committing the sliders",
    "await _put_a_start_before_its_end(page, marks)" in src[commit:nxt],
    "defined and never called, which is the one way a fix like this ships broken")

print()
print("4) THE REPORT CALLS THESE OURS")
FOURS = [
    "The start time must be earlier than the end time. Please check your start and end time "
    "values to ensure the start is before the end.",
    "It looks like your start time is after your end time. Please make sure the start time "
    "comes before the end time.",
    "Your audio segment is too short. Please provide a segment that is at least 1 second long.",
    "There's a problem with the structure of your content. Please make sure that the 'start' "
    "value of each section is always before its 'end' value.",
    "The audio quality setting you entered isn't valid. Please use a number for the bitrate, "
    "like \"128\" or \"192\", to represent standard audio quality.",
]
for m in FOURS:
    who, _why = Q.whose_problem(m)
    chk("  ours: %s" % m[:52], who == "ours",
        "filed as %r — 'nothing decided these' is the pile for messages nobody recognises, and "
        "putting known ones in it is how that pile stops being read" % who)

# AND THE SITE'S OWN TROUBLE IS STILL THE SITE'S. A rule that swept everything into "ours" would
# pass every check above and hide the web team's bugs, which is the opposite of the point.
for m in ("We're experiencing a temporary technical hiccup. Please try again in a few moments.",
          "Access denied",
          "Something went wrong on our end."):
    who, _why = Q.whose_problem(m)
    chk("  the site's: %s" % m[:52], who == "site",
        "swept into the app's pile, so the web team never hears about it")

print()
print("5) AND THE WHOLE MESSAGE IS PRINTED, NOT THE FIRST 150 CHARACTERS")
long_one = FOURS[0] + (" · we could not work out which control the site wanted turned on, from "
                       "the message or from this form's own controls")
lines = Q._wrapped(long_one)
chk("nothing is dropped", " ".join(x.strip() for x in lines) == " ".join(long_one.split()),
    "the report ended mid-word at 'we could not wo'")
chk("  and no line runs off the page", all(len(x) <= 94 for x in lines),
    "longest is %d" % max(len(x) for x in lines))
chk("  an empty message still gets a line", len(Q._wrapped("")) == 1)
chk("  and one enormous unbroken token is split rather than left to run",
    all(len(x) <= 94 for x in Q._wrapped("x" * 400)))

# THE REPORT ITSELF, not just the helper: the section that had the truncation must use it.
rsrc = io.open(os.path.join(BASE, "qa_report.py"), encoding="utf-8").read()
chk("the listing prints through the wrapper", '_wrapped(e["error"]' in rsrc)
chk("  and the fixed-width cut is gone", 'e["error"][:150]' not in rsrc,
    "both are present, so which one runs depends on the order of two lines")

built = Q.build_qa_report(
    {"Mirelo Ai - SFX v1.6 (Inpaint Audio)": {"status": "failed", "duration": 6.8,
                                              "error": long_one}},
    env_label="dev", started_iso="2026-08-21T16:00:00", ask=None)
# WHITESPACE COLLAPSED BEFORE LOOKING, because the whole point is that the message is WRAPPED:
# any phrase long enough to be worth checking will have a line break somewhere inside it, so
# searching the raw file for one is a check that fails on a correct report. (It did.)
_flat = " ".join(built.split())
chk("a real report contains the whole message, to its last word",
    " ".join(long_one.split()) in _flat,
    "the last words are still being cut off in the file people actually read")
chk("  and files it under the app's own failures",
    "THE APP'S FAULT" in built
    and built.index("THE APP'S FAULT") < built.index("Mirelo"),
    "it is in some other section")

print()
print("AND A START/END IMAGE PAIR IS A PAIR EVEN WHEN NOBODY SAYS 'FRAME'")
# Rife's two slots are labelled "Start Image File" and "End Image File". The pair filler
# demanded the word "frame", refused to see them, and both slots were filled independently
# from different sources — so the site answered "The start and end images must have the same
# width and height" while the curated pair that satisfies it (2048x2048 on both halves) sat
# unused. And Ideogram v2 (Edit) showed the other half of the same lesson: a slot can be
# supplied by a FILE or by a URL, the site reads the URL when both are present, so a pairing
# pass that writes only files can be silently un-paired by a leftover link.
import asyncio as _aio4                                                 # noqa: E402
import oa_form_fillers as _FF                                           # noqa: E402
from oa_current_model import RUN as _RUN4                               # noqa: E402

_RIFE_FORM = """<!doctype html><html><body>
 <div><div class="generation-field-label">Start Image File</div>
   <input type="file" accept=".jpg,.png"><textarea>https://cdn.example.com/stale.png</textarea></div>
 <div><div class="generation-field-label">End Image File</div>
   <input type="file" accept=".jpg,.png"><textarea></textarea></div>
</body></html>"""


async def _drive_the_pair():
    from playwright.async_api import async_playwright
    async with async_playwright() as _pw:
        _b = await _pw.chromium.launch(headless=True)
        _pg = await _b.new_page()
        await _pg.goto("about:blank")
        await _pg.set_content(_RIFE_FORM)
        _RUN4.model_name = _RUN4.platform_name = "Rife"
        _got = await _FF._fill_paired_frame_images(_pg)
        _names = await _pg.evaluate(
            "() => Array.from(document.querySelectorAll('input[type=file]'))"
            ".map(i => (i.files && i.files[0] ? i.files[0].name : ''))")
        _urls = await _pg.evaluate(
            "() => Array.from(document.querySelectorAll('textarea')).map(t => t.value)")
        await _b.close()
        return _got, _names, _urls


_paired, _names, _urls = _aio4.run(_drive_the_pair())
chk("a start/end IMAGE pair is recognised without the word 'frame'", _paired is True,
    "Rife's slots say 'Start Image File' / 'End Image File' and were refused")
chk("  both halves come from the curated matched pair",
    all(_names) and _names[0] != _names[1],
    f"{_names} — two independent picks is exactly what the site refused")
chk("  and a stale URL cannot override the pair we just matched", _urls == ["", ""],
    f"{_urls} — the site reads the URL when a slot has both, which is how an image and its "
    f"mask were reported as different sizes minutes after being set to the same picture")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
