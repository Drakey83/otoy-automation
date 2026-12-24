"""A repair survives the site rewording its own rejection.

THE COMPLAINT THIS ANSWERS, in the owner's words: "it should be smart enough to be able to find
something and not fail just because the wording changes."

They are right, and the old design could not do that. It parsed a rejection with one of four
hand-written sentence patterns, pulled a name out of the sentence, and then looked for a control
with that name. Every step depended on the site phrasing things the way it did on the day the
pattern was written. One extra word — "please enable texturing FIRST" — yielded the name
"texturingfirst", which matches no control on any form ever made, so nothing was flipped and
nothing was learned. Meshy v5 (Multi) failed three times in one run and never recovered.

A NAME PULLED OUT OF PROSE IS THE WRONG SOURCE OF TRUTH. The form already knows its own controls;
they are enumerable and their labels are exact. So the question is turned around: rather than "does
this form have the control the sentence names", ask "which of this form's controls is the message
talking about". The candidate set comes from the page, so a rewording cannot empty it — the site
has to name the setting somewhere, or its message would be useless to a person too.

WHAT KEEPS IT FROM DOING HARM, which matters more than what makes it fire. Knowing which controls a
message mentions does not say which DIRECTION the rule runs: "Remesh is unavailable with PBR"
mentions an off switch and an on one exactly like a prerequisite does, and acting on it would turn
Remesh ON — the opposite of what was asked, on a model that was otherwise fine. A wrong repair is
worse than none, because it changes what the run is testing and still looks like a pass. So the
message must read like something being REQUIRED, and must not be demanding that something go OFF
- which reads identically and means the opposite.

Both halves are tested here against the real shape of the site's form: switches with NO accessible
name, labelled by a sibling heading.
"""

import asyncio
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


import oa_form_prefill as fp                                             # noqa: E402

# THE REAL FORM'S SHAPE. Every switch on otoy.studio is a <button role=switch> with no aria-label,
# no name, no id and no wrapping <label> — its accessible name is EMPTY — and the visible label is
# a separate .generation-field-label heading in the same block. A fixture with helpful labels would
# pass while the live form failed, which is how the original rules came to be a no-op for weeks.
FORM = """<!doctype html><body>
  <div><h3 class="generation-field-label">Should Texture</h3>
       <button type="button" role="switch" aria-checked="false" value="on"></button></div>
  <div><h3 class="generation-field-label">Enable Pbr</h3>
       <button type="button" role="switch" aria-checked="true" value="on"></button></div>
  <div><h3 class="generation-field-label">Should Remesh</h3>
       <button type="button" role="switch" aria-checked="false" value="on"></button></div>
  <div><h3 class="generation-field-label">Is A T Pose</h3>
       <button type="button" role="switch" aria-checked="false" value="on"></button></div>
</body>"""

# Four ways of saying the same thing. Only the first is a shape the sentence patterns can parse;
# the last two cannot be parsed by any of them, which is the point.
MUST_HEAL = [
    ("the wording the patterns were built for",
     "To use advanced lighting (PBR), please ensure texturing is also enabled."),
    ("the wording the site actually used, one word longer",
     "To use Physically Based Rendering (PBR), please enable texturing first."),
    ("stated as an observation, no verb pattern at all",
     "PBR maps unavailable: texturing is switched off for this generation."),
    ("terse, no instruction at all",
     "Cannot render PBR without texturing."),
]

# And the ones where doing nothing is the correct answer. Two of these mention exactly the same two
# controls as the cases above — the only difference is what the site is telling us about them.
MUST_NOT_HEAL = [
    ("an unrelated failure", "We're experiencing a high volume of requests right now."),
    ("a conflict, worded like a requirement", "Remesh is unavailable with PBR enabled."),
    ("a conflict, stated plainly", "Should Remesh and Enable Pbr cannot be combined."),
    ("a content refusal", "Your prompt may violate our content guidelines."),
    ("nothing at all", ""),
    # NEITHER A REQUIREMENT NOR A CONFLICT — a message that merely REPORTS the state of two
    # controls. It names an off switch and an on one in exactly the arrangement a prerequisite
    # does, and says nothing about one needing the other. This is the only case the
    # requirement-signal guard protects on its own: with that guard removed, every other case here
    # is still stopped by mentioning no controls at all or by demanding something go off, so the
    # guard would look decorative while being the only thing between a status line and a wrong flip.
    ("a status line about two controls",
     "Generated with Should Remesh off and Enable Pbr on."),
    # A REQUIREMENT POINTING THE OTHER WAY — the most dangerous shape there is, because it reads
    # like a prerequisite in every respect: a real requirement word, an off control and an on one.
    # Acting on it would turn Remesh ON while the site was asking for PBR to go OFF. Turning
    # something off is the exclusion pass's job; this half only ever turns things on, so a demand
    # for off has to disqualify the message outright.
    ("a requirement that something be OFF",
     "Should Remesh requires Enable Pbr to be off."),
    ("the same, said as must", "Enable Pbr must be off to use Should Remesh."),
]


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            print("1. THE SAME RULE, SAID FOUR WAYS, IS REPAIRED EVERY TIME")
            for label, err in MUST_HEAL:
                pg = await b.new_page()
                await pg.set_content(FORM)
                healed = await fp.heal_prerequisite_from_error(pg, "Probe", err)
                chk(label, healed is True,
                    "the site said this and nothing was repaired — a rewording is not supposed to "
                    "be able to break the repair any more")
                await pg.close()

            print("2. AND NOTHING IS TOUCHED WHEN IT SHOULD NOT BE")
            for label, err in MUST_NOT_HEAL:
                pg = await b.new_page()
                await pg.set_content(FORM)
                healed = await fp.heal_prerequisite_from_error(pg, "Probe", err)
                chk(label, healed is False,
                    "something was flipped on the strength of this message. A wrong repair "
                    "changes what the run is testing and still looks like a pass")
                await pg.close()

            print("2b. AND IT SAYS NOTHING ABOUT CONTROLS ON A FAILURE THAT IS NOT ABOUT ONE")
            # The heal runs on EVERY failure, because a rejection that names a switch is not
            # marked as such. So it saw content refusals, service blips and wrong-sized images —
            # found no switch, correctly, since there is none — and had 'we could not work out
            # which control the site wanted turned on' appended to each of them on the card.
            # Fifteen failures in one run carried that line and not one was about a control.
            #
            # These are the exact messages from that run.
            import oa_current_model as cm
            NOT_ABOUT_CONTROLS = [
                "We're experiencing a temporary technical issue. Please try again in a few "
                "moments. We apologize for any inconvenience.",
                "We couldn't process your request. Please ensure your content doesn't violate "
                "our guidelines by avoiding sexually explicit or violent material, hate speech, "
                "or illegal activities.",
                "The image you uploaded isn't the right size. Please use an image that is 768 "
                "pixels wide and 512 pixels tall.",
                "Please choose a number of frames that is 6 plus a multiple of 12 (e.g., 18, 30, "
                "42). Values between 18 and 162 are accepted.",
                "Your video is too long for the current settings. For videos over 10 seconds, "
                "please use 25 FPS and 1080p resolution to proceed.",
                "We couldn't access the file. Please check the URL for typos, ensure it's "
                "publicly accessible, and that the file isn't password protected.",
                # A RULE ABOUT A VALUE, which reads to this pass exactly like a requirement: it
                # asks for something, and this form has a control whose label contains the word
                # it uses. It hunted a switch, found none, and appended "we could not work out
                # which control the site wanted turned on" to a message that was about a number
                # the whole time — beside the branch that then set the number correctly. Both
                # HeyGen avatars carried it in the run this comes from.
                "The speech speed you selected is too fast. Please choose a slower speed, "
                "such as 1.5 or less, for better clarity.",
                "Validation error: must be <= 2",
                # A value rule that offers its examples after "like" rather than "such as" —
                # same shape, different word, and the guard was matching the word rather than
                # the shape.
                "The 'Tile Stride' value needs to be an even number (like 2, 4, or 6). "
                "Please update it to proceed.",
                # A RANGE, stated with "between". The guard insisted on a digit right after
                # its phrase, and "must be between 3 and 15" has the word "between" there —
                # so Kling Video o3 [4k] Reference [V2V] carried the switch note on a message
                # about a number (2026-09-11).
                "The duration must be between 3 and 15.",
                "Please keep the value within 1 and 10.",
            ]
            for err in NOT_ABOUT_CONTROLS:
                pg = await b.new_page()
                await pg.set_content(FORM)
                cm.take_heal_gaps()
                await fp.heal_prerequisite_from_error(pg, 'Probe', err)
                chk('  quiet on: ' + err[:44] + '...', not cm.take_heal_gaps(),
                    'this failure has nothing to do with a control, and a note that appears on '
                    'everything tells you nothing about anything')
                await pg.close()

            # AND THE GENUINE MISS STILL SPEAKS. A message that reads as a requirement and names
            # none of this form's controls is exactly the case that went unnoticed for three
            # failures, so silencing it would trade one blind spot for another.
            pg = await b.new_page()
            await pg.set_content('<!doctype html><body></body>')
            cm.take_heal_gaps()
            await fp.heal_prerequisite_from_error(
                pg, 'Probe', 'To use PBR, please enable texturing first.')
            chk('  but a real prerequisite it cannot satisfy still reports',
                bool(cm.take_heal_gaps()),
                'the message asked for a control and none was found — that is the miss worth '
                'hearing about, and it is how the texturingfirst bug was finally caught')
            await pg.close()

            print("3. THE ONE IT FLIPS IS THE ONE THAT WAS OFF")
            # The direction comes from the FORM's state, not from the sentence: whatever is off gets
            # turned on, whatever is on is what depends on it.
            #
            # WHICH SWITCH WAS CLICKED, recorded as it happens. Two things make the obvious checks
            # useless here: a bare <button role=switch> in a fixture has no React behind it, so its
            # aria-checked does not change when clicked; and the tagging attribute is cleaned up
            # once the click lands, so looking for it afterwards finds nothing. A listener sees the
            # real event, which is the thing that matters.
            pg = await b.new_page()
            await pg.set_content(FORM)
            await pg.evaluate(
                '() => { window.__clicked = [];'
                ' for (const s of document.querySelectorAll("[role=switch]"))'
                '   s.addEventListener("click", () =>'
                '     window.__clicked.push(s.parentElement.querySelector("h3").textContent)); }')
            await fp.heal_prerequisite_from_error(
                pg, "Probe", "Cannot render PBR without texturing.")
            clicked = await pg.evaluate("() => window.__clicked")
            chk("it clicked Should Texture, the one that was off", clicked == ["Should Texture"],
                "it clicked %r — turning on the wrong switch is the failure mode that matters here"
                % (clicked,))
            await pg.close()

            # AND IT PICKS THE RIGHT ONE WHEN TWO SWITCHES SHARE A PREFIX. This form has two
            # controls beginning "Should", both off. A message naming one of them by that word
            # matches BOTH, and the tie is broken by label length — so without "should" being
            # treated as a stop word, "PBR requires Should Texture to be enabled" flips Should
            # REMESH, purely because its label is one character shorter. The site prefixes half its
            # switches this way, so this is the ordinary case rather than a contrived one.
            pg = await b.new_page()
            await pg.set_content(FORM)
            await pg.evaluate(
                '() => { window.__clicked = [];'
                ' for (const s of document.querySelectorAll("[role=switch]"))'
                '   s.addEventListener("click", () =>'
                '     window.__clicked.push(s.parentElement.querySelector("h3").textContent)); }')
            await fp.heal_prerequisite_from_error(
                pg, "Probe", "PBR requires Should Texture to be enabled.")
            clicked = await pg.evaluate("() => window.__clicked")
            chk("  and picks the right one of two switches sharing a prefix",
                clicked == ["Should Texture"],
                "it clicked %r — a word half the switches share cannot be what identifies one"
                % (clicked,))
            await pg.close()
        finally:
            await b.close()


asyncio.run(main())
# AND THE REAL ONE IS EXACTLY AS IT WAS.
_mk._learned_constraints_path = _real_learned_path
_shutil.rmtree(_SANDBOX, ignore_errors=True)
_after = (io.open(_REAL_STORE, encoding="utf-8").read()
          if os.path.exists(_REAL_STORE) else None)
chk("the real learning file is untouched", _after == _BEFORE,
    "this suite taught the app something about a model that does not exist, and the next suite "
    "to read the file paid for it")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
