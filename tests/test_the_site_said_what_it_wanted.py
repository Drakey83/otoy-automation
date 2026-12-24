"""The six that were still failing, and what each of them was actually saying.

WHY THIS SUITE EXISTS AT ALL. The stuck-Create message used to be "a required field is likely
missing or invalid" — a sentence containing no information — so six models failed for months
without anyone being able to say why. With the real reason now carried through, one targeted run
of those six produced a diagnosis for every one of them in six minutes, and three turned out to be
the site telling us the exact cure in plain English while nothing was listening.

    HeyGen Avatar 3 / 4   The speech speed you selected is too fast. Please choose a slower
                          speed, such as 1.5 or less, for better clarity.
    Krea - Wan :14B       Please choose a number of frames that is 6 plus a multiple of 12
                          (e.g., 18, 30, 42). Values between 18 and 162 are accepted.
    Heygen v3 (Agent)     We couldn't access the file. Please check the URL for typos, ensure
                          it's publicly accessible, and that the file isn't password protected.

The first two are read now. The third was OUR doing and is the more interesting failure, so it
gets the behavioural half of this suite.

WHAT THE THIRD ONE WAS. Heygen v3 (Agent) is T2V — text in, video out — and carries an optional
"File Urls" group. A rule written for two models that genuinely had nowhere to put a required
image opened that group, the sweep filled the revealed box with a pooled url, and the site failed
the generation on a file it had never asked for. Three attempts, all lost to an input we
volunteered. The models the rule was written for are I2V and I2I; the first letter of a model's
type is what it eats, and a T2* model eats text.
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

# THE REAL LEARNING FILE IS NOT A SCRATCH PAD. Everything below drives the genuine healing code,
# and a heal that succeeds WRITES what it learned — so these fixtures were quietly teaching the
# app that a model called "Probe" needs Should Texture on with Enable Pbr. That entry then made
# a different suite fail, forty minutes away from the thing that wrote it, which is the worst
# kind of failure to chase. The store is redirected to a temporary folder for the whole run and
# the real file is checked afterwards.
import shutil as _shutil                                                # noqa: E402
import tempfile as _tempfile                                            # noqa: E402
import oa_model_knowledge as _mk                                        # noqa: E402
_SANDBOX = _tempfile.mkdtemp(prefix="otoy_learn_sandbox_")
_real_learned_path = _mk._learned_constraints_path
_mk._learned_constraints_path = lambda: os.path.join(_SANDBOX, "learned_constraints.json")
_mk._LEARNED_CONSTRAINTS = {}
_REAL_STORE = os.path.join(BASE, "learned_constraints.json")
_BEFORE = (io.open(_REAL_STORE, encoding="utf-8").read()
           if os.path.exists(_REAL_STORE) else None)


import oa_profiles as pr                                                # noqa: E402
import oa_selfheal as sh                                               # noqa: E402
from oa_current_model import RUN                                       # noqa: E402

print("1. A NUMBER THE SITE SPELLS OUT IS READ, WHATEVER SHAPE IT COMES IN")

# THE MODULE'S OWN FUNCTION, CALLED DIRECTLY. This used to pull the patterns out of the source
# with a regex and rebuild them here — so it tested a copy, and it broke the moment the reading
# grew from one pattern to three ordered ones. The reading is a pure function now precisely
# because it keeps having to grow.
def reads(msg):
    got = sh.numbers_the_message_offers(msg)
    return got or None


# THE DECIMAL IS THE POINT. This control is a 0.1-step field: rounding 1.5 to 1 or 2 either
# changes what is being tested or repeats the rejection, so a whole-numbers-only parse is
# not a partial win here, it is the failure.
chk("HeyGen's '1.5 or less' is read as 1.5",
    reads("The speech speed you selected is too fast. Please choose a slower speed, "
          "such as 1.5 or less, for better clarity.") == [1.5],
    "the site named the exact value it wanted and it was unreadable — two digits were "
    "required, so '1.5' was not a number, and 'speed' was not something a number could "
    "be about")

# A RULE STATED AS ARITHMETIC cannot be read off a sentence, but the examples beside it can,
# and anything the site offers as an example is by definition a value it accepts.
chk("Krea's worked examples are read",
    reads("Please choose a number of frames that is 6 plus a multiple of 12 "
          "(e.g., 18, 30, 42). Values between 18 and 162 are accepted.") == [18, 30, 42],
    "the only usable part of the message was the examples and they were treated as prose")

# THE SAME RULE, WORDED A THIRD WAY. HeyGen restated its speed limit as "Please choose a
# video speed of 1.5 or less" — no "such as" at all, the value simply following "of". Seen on
# a live retry after the first two wordings were already handled, which is the point: the
# site rewords, and each wording has to be read without breaking the ones before it.
chk("  and 'a video speed of 1.5 or less' is read as 1.5",
    reads("Please choose a video speed of 1.5 or less to ensure clear audio.") == [1.5],
    "the value follows 'of' rather than 'such as', and was missed entirely")

# AND "OF" DOES NOT WIN OVER WORKED EXAMPLES, which is why it is asked last. Krea's sentence
# contains "a multiple OF 12", and 12 is not a valid frame count — the examples beside it are
# the answer. A flat alternation reads this as 12 and sets a value the site will refuse.
chk("  and 'a multiple of 12' still yields the examples, not 12",
    reads("Please choose a number of frames that is 6 plus a multiple of 12 "
          "(e.g., 18, 30, 42).") == [18, 30, 42],
    "the fallback overtook the examples, so the repair now sets a number the site rejects")

chk("  and a count that is not a setting is still ignored",
    reads("You have used a total of 4 images this month.") is None,
    "'of' now matches any sentence with a number in it")

chk("  and the plural the site actually writes is understood",
    reads("Values between 18 and 162 are accepted, such as 24.") is not None,
    "'Values' is the site's house style and the singular-only list could not see it")

# AND IT STAYS OUT OF MESSAGES THAT ARE NOT ABOUT A NUMBER. Setting a field on the strength
# of a stray digit changes what the run is testing and still looks like a pass.
for msg in ("We're experiencing a temporary technical issue. Please try again in a few "
            "moments.",
            "We couldn't process your request. Please ensure your content doesn't violate "
            "our guidelines.",
            "Your account has insufficient credits."):
    chk("  nothing read from: " + msg[:40] + "...", reads(msg) is None,
        "a value was pulled out of a message that names no setting")

print("2. AND A MODEL THAT EATS TEXT IS NEVER HANDED A FILE")

# THE REAL FORM'S SHAPE: a collapsed optional group, no file input anywhere, exactly as Heygen
# v3 (Agent) presents it. Not marked Required — that is what puts it in this branch at all.
FORM = """<!doctype html><body>
  <div><h3>File Urls</h3>
       <button type="button" aria-label="Add another File Urls">Add another File Urls</button></div>
  <div><span>Prompt</span><textarea></textarea></div>
  <script>
    window.__opened = [];
    for (const b of document.querySelectorAll('button'))
      b.addEventListener('click', () => window.__opened.push(b.textContent));
  </script>
</body>"""


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            for mtype, should_open, why in (
                ("T2V", False, "text in, video out — there is no input media, so an empty "
                               "media group is not a gap and filling it can only add something "
                               "that goes wrong"),
                ("T2I", False, "same reasoning, the other text-in shape"),
                ("I2V", True, "this model consumes an image, so a form with nowhere to put one "
                              "really is incomplete — the case the rule was written for"),
                ("I2I", True, "the second model the rule was written for"),
            ):
                pg = await b.new_page()
                await pg.set_content(FORM)
                RUN.begin_model(name="Probe", platform_name="Probe", model_type=mtype,
                                text_fields=[], help_tooltips={}, started_at=0)
                await pr.fill_missing_required_groups(pg)
                opened = await pg.evaluate("() => window.__opened")
                chk("%s: the optional media group is %s"
                    % (mtype, "opened" if should_open else "left closed"),
                    bool(opened) == should_open, why)
                await pg.close()

            # A GROUP THE SITE MARKS REQUIRED IS UNAFFECTED, whatever the model eats. The new
            # rule lives entirely inside the not-marked-required branch, and a check that only
            # covered the optional case would pass just as well on a rule that had swallowed
            # both — which would strand every text-in model that really does need a group open.
            REQUIRED = FORM.replace("<h3>File Urls</h3>",
                                    "<h3>File Urls</h3><span>Required</span>")
            pg = await b.new_page()
            await pg.set_content(REQUIRED)
            RUN.begin_model(name="Probe", platform_name="Probe", model_type="T2V",
                            text_fields=[], help_tooltips={}, started_at=0)
            await pr.fill_missing_required_groups(pg)
            chk("  and a REQUIRED group still opens on a text-in model",
                bool(await pg.evaluate("() => window.__opened")),
                "the site said it needs this one — declining it leaves Create disabled forever")
            await pg.close()
        finally:
            await b.close()


asyncio.run(main())

print("3. AND THE TYPES THAT EAT MEDIA ARE NAMED ONCE")
# This tuple was written out twice before it grew a third reader, and the third is the one that
# cost a real failure. Three copies of a list that must agree is how they stop agreeing.
prof = open(os.path.join(BASE, "oa_profiles.py"), encoding="utf-8").read()
chk("there is one name for it", "MEDIA_IN_TYPES = (" in prof,
    "the set of media-consuming types has no name, so each place that needs it writes its own")
chk("  and no copy of the tuple survives beside it",
    prof.count("'I2I', 'I2V', 'I23D', 'V2V', 'A2A'") == 1,
    "a literal copy is back — the next type the site adds will be added to one of them")


print("4. AND AN AVATAR THAT REFUSES A STYLE GETS THE STYLE DROPPED, NOT THE AVATAR")

# THE SITE'S OWN RECORD SETTLED THIS ONE. HeyGen Avatar 4 kept failing with
#
#     This video avatar doesn't support the requested feature. Please choose another avatar or
#     a different video generation option.
#
# — two knobs named and no way to tell which from the sentence. The owner got the model through
# by hand, and reading both attempts back off the site showed the only difference that mattered:
# their style was Auto, ours were Steampunk / Anime Figure / Classic Anime / Vintage. One of our
# attempts used the SAME avatar framing as theirs with a Classic Anime style and failed anyway,
# which is what rules the framing out and the style in.
#
# WHICH KNOB IS BACKED OFF IS THE POINT. The avatar is the thing being tested and the style is
# decoration on top of it, so dropping the decoration keeps the model under test while swapping
# the avatar would quietly test an easier one and still look like a pass.

STYLED = """<!doctype html><body>
  <button aria-label="Select style">Select style</button>
  <div id="pop" hidden>
    <div role="radio">Auto</div><div role="radio">Steampunk</div>
    <div role="radio">Classic Anime</div>
  </div>
  <script>
    window.__picked = null;
    document.querySelector('button[aria-label="Select style"]')
      .addEventListener('click', () => { document.getElementById('pop').hidden = false; });
    for (const r of document.querySelectorAll('[role=radio]'))
      r.addEventListener('click', () => { window.__picked = r.textContent; });
  </script>
</body>"""

REFUSALS = [
    "This video avatar doesn't support the requested feature. Please choose another avatar or "
    "a different video generation option.",
    # The same refusal, worded the other way the site writes it.
    "Please choose another avatar — this one cannot be used with the selected option.",
]
# AND THE ONES IT MUST NOT TOUCH. Resetting the style on an unrelated failure changes what the
# run is testing and still reports itself as a repair.
NOT_REFUSALS = [
    "We're experiencing a temporary technical issue. Please try again in a few moments.",
    "The speech speed you selected is too fast. Please choose a slower speed, such as 1.5 or "
    "less, for better clarity.",
    "We couldn't process your request. Please ensure your content doesn't violate our "
    "guidelines.",
]


async def styles():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            for err in REFUSALS:
                pg = await b.new_page()
                await pg.set_content(STYLED)
                healed = await sh._reactive_self_heal(pg, err)
                picked = await pg.evaluate("() => window.__picked")
                chk("refusal healed by setting the style to Auto: " + err[:36] + "...",
                    healed is True and picked == "Auto",
                    "healed=%r style=%r — the site refused and nothing was changed, so the "
                    "retry sends the same rejected combination again" % (healed, picked))
                await pg.close()

            for err in NOT_REFUSALS:
                pg = await b.new_page()
                await pg.set_content(STYLED)
                await sh._reactive_self_heal(pg, err)
                picked = await pg.evaluate("() => window.__picked")
                chk("  style left alone on: " + err[:36] + "...", picked is None,
                    "the style was reset on a failure that says nothing about the avatar")
                await pg.close()

            # AND A PICKER THAT DOES NOT OFFER AUTO MUST NOT CLAIM A REPAIR EITHER. This is
            # the case the no-picker check cannot reach: the popup opens, the list is searched,
            # nothing matches, and the old code returned exactly the same nothing whether it had
            # clicked a style or not. A repair that reports a success it did not achieve sends
            # the run back to press Create on an unchanged form, and files the cause as fixed.
            NO_AUTO = STYLED.replace('<div role="radio">Auto</div>', '')
            pg = await b.new_page()
            await pg.set_content(NO_AUTO)
            healed = await sh._reactive_self_heal(pg, REFUSALS[0])
            chk("  and a picker with no Auto option reports no repair",
                healed is not True and await pg.evaluate("() => window.__picked") is None,
                "it said it had set the style to Auto on a form that does not offer one")
            await pg.close()

            # AND A MODEL WITH NO STYLE PICKER MUST NOT CLAIM A REPAIR. Most models have none,
            # so a heal that reported success here would send every one of them straight back
            # into the same failure with nothing changed.
            pg = await b.new_page()
            await pg.set_content("<!doctype html><body><textarea></textarea></body>")
            chk("  and a form with no style picker reports no repair",
                await sh._reactive_self_heal(pg, REFUSALS[0]) is not True,
                "there was no style to change and it said it had changed one")
            await pg.close()
        finally:
            await b.close()


asyncio.run(styles())

# AND THE REAL ONE IS EXACTLY AS IT WAS.
_mk._learned_constraints_path = _real_learned_path
_shutil.rmtree(_SANDBOX, ignore_errors=True)
_after = (io.open(_REAL_STORE, encoding="utf-8").read()
          if os.path.exists(_REAL_STORE) else None)
chk("the real learning file is untouched", _after == _BEFORE,
    "this suite taught the app something about a model that does not exist, and the next suite "
    "to read the file paid for it")


print("5. A LONGER VIDEO GETS THE SETTINGS THE SITE SAYS IT NEEDS")

# LTX 2 (Fast) publishes the rule in its own Duration tooltip — "Durations longer than 10
# seconds (12, 14, 16, 18, 20) are only supported with 25 FPS and 1080p resolution" — and we
# submitted 16 seconds at 2160p, and 12 seconds at 50 FPS. Read back off the site's API
# afterwards, those records carry exactly that refusal.
#
# THE DURATION IS KEPT AND THE OTHER TWO MOVE. A longer video is the more interesting thing to
# be testing and the site is not objecting to it — it is objecting to the combination.
# Shortening the clip would satisfy the rule by giving up the part under test.

PICKERS = """<!doctype html><body>
  <div><span>Duration</span>
       <select id="dur"><option>6</option><option selected>16</option></select></div>
  <div><span>Frames per Second</span>
       <select id="fps"><option>25</option><option selected>50</option></select></div>
  <div><span>Resolution</span>
       <select id="res"><option>1080p</option><option selected>2160p</option></select></div>
</body>"""

REAL = [
    "Your video is too long for the current settings. For videos over 10 seconds, please use "
    "25 frames per second (FPS) and 1080p resolution.",
    "For videos longer than 10 seconds, please use 25 frames per second (FPS) and 1080p "
    "resolution.",
]
# AND THE ONES IT MUST NOT TOUCH. Changing a picker on an unrelated failure changes what the
# run is testing and still reports itself as a repair.
NOT_REAL = [
    "We're experiencing a temporary technical issue. Please try again in a few moments.",
    "Please choose a number of frames that is 6 plus a multiple of 12 (e.g., 18, 30, 42).",
    "The image you uploaded isn't the right size. Please use an image that is 768 pixels wide "
    "and 512 pixels tall.",
]


async def durations():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            for err in REAL:
                pg = await b.new_page()
                await pg.set_content(PICKERS)
                healed = await sh._reactive_self_heal(pg, err)
                got = await pg.evaluate(
                    "() => ({fps: document.getElementById('fps').value,"
                    " res: document.getElementById('res').value,"
                    " dur: document.getElementById('dur').value})")
                chk("healed: " + err[:44] + "...",
                    healed is True and got["fps"] == "25" and got["res"] == "1080p",
                    "healed=%r settings=%r — the site named both values and neither was set, so "
                    "the retry sends the same rejected combination" % (healed, got))
                chk("  and the duration is left alone (%s)" % got["dur"], got["dur"] == "16",
                    "the clip was shortened, which satisfies the rule by giving up the thing "
                    "being tested")
                await pg.close()

            for err in NOT_REAL:
                pg = await b.new_page()
                await pg.set_content(PICKERS)
                await sh._reactive_self_heal(pg, err)
                got = await pg.evaluate(
                    "() => document.getElementById('fps').value + '/' "
                    "+ document.getElementById('res').value")
                chk("  untouched by: " + err[:40] + "...", got == "50/2160p",
                    "the pickers were moved on a failure that says nothing about them")
                await pg.close()
        finally:
            await b.close()


asyncio.run(durations())


print("6. AND THE RULE IS APPLIED BEFORE PRESSING, NOT ONLY AFTER BEING REFUSED")

# The repair above works, and it costs an attempt every time. LTX 2 (Fast) publishes the rule in
# its own Duration tooltip — "Durations longer than 10 seconds (12, 14, 16, 18, 20) are only
# supported with 25 FPS and 1080p resolution" — so it was on the page before we pressed anything.
# Watched live, the settings sweep chose 16s at 2160p and 50 FPS on consecutive attempts.
import oa_form_prefill as fp                                            # noqa: E402
from oa_current_model import RUN as _RUN                                # noqa: E402

TIP = [{"label": "Duration",
        "help": "The duration of the generated video in seconds. The fast model supports 6-20 "
                "seconds. Note: Durations longer than 10 seconds (12, 14, 16, 18, 20) are only "
                "supported with 25 FPS and 1080p resolution."}]

FORM_T = """<!doctype html><body>
  <div><span>Duration</span>
    <button role="radio" aria-checked="%s">6s</button>
    <button role="radio" aria-checked="%s">16s</button></div>
  <div><span>Frames per Second</span>
    <select id="fps"><option>25</option><option selected>50</option></select></div>
  <div><span>Resolution</span>
    <select id="res"><option>1080p</option><option selected>2160p</option></select></div>
</body>"""


async def conditional():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            # A LONG CLIP: both settings are corrected, and the clip stays long.
            pg = await b.new_page()
            await pg.set_content(FORM_T % ("false", "true"))
            _RUN.begin_model(name="Probe", platform_name="Probe", model_type="T2V",
                             text_fields=[], help_tooltips=TIP, started_at=0)
            did = await fp._apply_conditional_setting_rules(pg)
            got = await pg.evaluate("() => document.getElementById('fps').value + '/' "
                                    "+ document.getElementById('res').value")
            chk("a 16s clip is given 25 FPS at 1080p before Create", did and got == "25/1080p",
                "applied=%r settings=%r — the rule was on the page and the form went to the site "
                "breaking it, which costs a whole attempt to be told so" % (did, got))

            # A SHORT ONE IS LEFT ENTIRELY ALONE. The rule only bites over the stated limit, and
            # correcting a legal form would quietly narrow what the run tests.
            pg2 = await b.new_page()
            await pg2.set_content(FORM_T % ("true", "false"))
            did2 = await fp._apply_conditional_setting_rules(pg2)
            got2 = await pg2.evaluate("() => document.getElementById('fps').value + '/' "
                                      "+ document.getElementById('res').value")
            chk("  and a 6s clip keeps whatever was chosen", not did2 and got2 == "50/2160p",
                "applied=%r settings=%r — a legal form was changed" % (did2, got2))

            # AND A MODEL THAT PUBLISHES NO SUCH RULE IS UNTOUCHED — most of the catalogue.
            pg3 = await b.new_page()
            await pg3.set_content(FORM_T % ("false", "true"))
            _RUN.begin_model(name="Probe", platform_name="Probe", model_type="T2V",
                             text_fields=[], help_tooltips=[{"label": "Duration",
                                                             "help": "How long the video is."}],
                             started_at=0)
            did3 = await fp._apply_conditional_setting_rules(pg3)
            chk("  and a model with no such rule is untouched", not did3,
                "a rule was invented for a model that never published one")
        finally:
            await b.close()


asyncio.run(conditional())

# AND IT IS ACTUALLY CALLED. A pass that works perfectly and is wired to nothing looks exactly
# like a working feature — this suite drove the function directly, so deleting the call left it
# green. Asserted at the submit chokepoint specifically: the rules are applied there because
# pressing Create is the only moment the form's state matters, and several other code paths press
# it too.
_create = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("the rule is applied before Create is pressed",
    "_apply_conditional_setting_rules(page)" in _create,
    "nothing calls it, so the form still goes to the site breaking a rule that was on the page")
chk("  beside the switch rules, at the same moment",
    _create.index("_enforce_published_field_rules(page")
    < _create.index("_apply_conditional_setting_rules(page")
    < _create.index("for i in range(60)"),
    "it runs somewhere other than immediately before the press, which is what let a later pass "
    "undo the switch rules for months")


print("7. AND A FIELD THE SITE NAMES IN QUOTES IS THE FIELD THAT GETS CHANGED")

# Verbatim, from Patina - Material:
#
#     The 'Tile Stride' value needs to be an even number (like 2, 4, or 6). Please update it.
#
# Two things stopped this being readable. The values are offered after "like", which was not one
# of the words that introduces a list; and the only subject word in the sentence is "value",
# which says a number is being discussed and nothing about WHICH number. A subject-less search is
# what once wrote into SEED — the one numeric input that always has a value — so the quoted name
# is used instead, which is the site telling us the label to look for.

# SEED COMES FIRST ON PURPOSE. With it second, a subject-less search finds the right field by
# luck of document order and the check passes whether or not the quoted name is being read —
# which is exactly what happened to the first version of this. Seed is the one numeric input that
# always carries a value, so a form that offers it first is the form that catches the mistake.
QUOTED_FORM = """<!doctype html><body>
  <div><span>Seed</span><input id="seed" type="number" min="0" max="999999" value="424242"></div>
  <div><span>Tile Stride</span><input id="stride" type="number" min="1" max="16" value="3"></div>
  <textarea>a prompt</textarea>
</body>"""


async def quoted():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            pg = await b.new_page()
            await pg.set_content(QUOTED_FORM)
            healed = await sh._reactive_self_heal(
                pg, "The 'Tile Stride' value needs to be an even number (like 2, 4, or 6). "
                    "Please update it to proceed.")
            got = await pg.evaluate(
                "() => ({stride: document.getElementById('stride').value,"
                " seed: document.getElementById('seed').value})")
            chk("the named field is set to a value the site offered",
                healed is True and got["stride"] in ("2", "4", "6"),
                "healed=%r fields=%r — the site named the field and an acceptable value, and "
                "neither was used" % (healed, got))
            chk("  and SEED is not touched (%s)" % got["seed"], got["seed"] == "424242",
                "the seed was overwritten — it is the one numeric input that always has a value, "
                "which is exactly why a subject-less search found it before")
            await pg.close()
        finally:
            await b.close()


asyncio.run(quoted())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)