"""A slider the site marks Required is given a value the FORM holds, not just one it shows.

WHAT THIS EXPLAINS. LTX v0.9.5 (Multi-cond.) [I2V] failed the run of 20 August with

    Could not click Create button — every required field is filled and the site gave no reason
    on the page

and its own log line was "Create has been disabled for 3.0s with nothing uploading — a required
field is empty, so waiting longer cannot help". Both statements were true and neither could name
the field.

MEASURED ON THE LIVE FORM, in this order, which is what settled it:

    fresh form                                    Create ENABLED
    one Images item added                         Create disabled
    a real picture uploaded and stored            Create STILL disabled
    one real ArrowRight on the slider (0 -> 8)    Create ENABLED

The site's own schema says only `prompt` is required of that model — Images and Videos are
optional arrays defaulting to empty. But adding one item brings two fields with it: an Image File
and a "Start Frame Num" the site marks Required, which is a Radix slider sitting at 0. That 0 is
the thumb's resting position, not a value the form holds. Nothing about the picture was ever
wrong.

WHY REAL KEY PRESSES. Already written on _set_radix_slider: events dispatched in one JavaScript
turn are batched by React, and fifty-five of them moved a slider a single step. A real press per
turn is the only thing that moves one of these — so this suite dispatches nothing and presses
keys through the browser.

WHY THERE AND BACK. Some passes choose a slider's value deliberately — the avatar cure sets a
frame count to its floor — and a one-step nudge would quietly undo that. Two presses in opposite
directions leave the number where it was and still make the form record it.

THE STAND-IN MODELS THE ONE BEHAVIOUR THAT MATTERS: Create stays dead until a real key press
lands on the required slider. That is what the site does, and it is the whole reason the bug
existed.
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


import oa_create as create                                             # noqa: E402

# THE FORM'S SHAPE, as the live one is built: the heading and the word Required sit in a block
# BESIDE the slider's own widget, not above it — which is why a walk up from the thumb misses
# them, and why this page reproduces that nesting exactly rather than flattening it.
PAGE = """<!doctype html><body><div class="form" style="width:600px">

  <div class="field">
    <div class="generation-field-label">Num Inference Steps</div>
    <div class="widget">
      <span role="slider" id="steps" tabindex="0"
            aria-valuenow="40" aria-valuemin="2" aria-valuemax="50">40</span>
      <span>Use arrow keys to adjust the value</span>
    </div>
  </div>

  <div class="field">
    <div class="generation-field-label">Start Frame Num</div>
    <div class="req">Required</div>
    <div class="widget">
      <span role="slider" id="startframe" tabindex="0"
            aria-valuenow="0" aria-valuemin="0" aria-valuemax="120">0</span>
      <span>Use arrow keys to adjust the value</span>
    </div>
  </div>

  <div class="field">
    <div class="generation-field-label">Strength</div>
    <div class="req">Required</div>
    <div class="widget">
      <span role="slider" id="atmax" tabindex="0"
            aria-valuenow="10" aria-valuemin="0" aria-valuemax="10">10</span>
    </div>
  </div>

  <button data-testid="submit-for-generation-button" disabled>Create</button>
</div>
<script>
  window.__keys = {}
  // A REAL KEY PRESS, AND NOTHING ELSE, moves one of these — and until the required one has
  // moved, Create stays dead. That is the site's behaviour and the reason for the bug.
  for (const id of ['steps', 'startframe', 'atmax']) {
    const el = document.getElementById(id)
    el.addEventListener('keydown', e => {
      if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
      window.__keys[id] = (window.__keys[id] || 0) + 1
      const now = parseFloat(el.getAttribute('aria-valuenow'))
      const min = parseFloat(el.getAttribute('aria-valuemin'))
      const max = parseFloat(el.getAttribute('aria-valuemax'))
      const step = 8                       // the live form moves in eights, not ones
      const next = e.key === 'ArrowRight' ? Math.min(max, now + step)
                                          : Math.max(min, now - step)
      el.setAttribute('aria-valuenow', String(next))
      el.textContent = String(next)
      if (id === 'startframe') window.__committed = true
      if (window.__committed) {
        document.querySelector('[data-testid=submit-for-generation-button]').disabled = false
      }
    })
  }
</script>
</body>"""


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 900, "height": 800})

        async def state():
            return await pg.evaluate("""() => ({
                createDisabled:
                    document.querySelector('[data-testid=submit-for-generation-button]').disabled,
                values: Object.fromEntries(['steps', 'startframe', 'atmax'].map(
                    id => [id, document.getElementById(id).getAttribute('aria-valuenow')])),
                keys: window.__keys,
            })""")

        await pg.set_content(PAGE)
        before = await state()
        chk("Create starts dead, as it does on the real form", before["createDisabled"] is True)

        await create._commit_required_sliders(pg)
        await pg.wait_for_timeout(300)
        after = await state()

        chk("the required slider gets a value the form holds",
            after["createDisabled"] is False,
            "Create is still dead, which is the failure: 'every required field is filled and "
            "the site gave no reason on the page'")
        chk("  and it was real key presses that did it (%s)" % after["keys"].get("startframe"),
            (after["keys"].get("startframe") or 0) >= 2,
            "dispatched events are batched by React and move one of these a single step — a "
            "real press per turn is the only thing that works")
        chk("  and the value is left where it started (%s)" % after["values"]["startframe"],
            after["values"]["startframe"] == before["values"]["startframe"],
            "a value some other pass chose on purpose was quietly changed — the avatar cure "
            "sets a frame count deliberately and a nudge would undo it")
        chk("  a slider already at its top is handled the other way round (%s)"
            % after["values"]["atmax"],
            after["values"]["atmax"] == before["values"]["atmax"]
            and (after["keys"].get("atmax") or 0) >= 2,
            "at the top of the range ArrowRight does nothing, so out-and-back drifts downwards")
        chk("  and a slider the site does not call Required is left alone",
            not after["keys"].get("steps") and after["values"]["steps"] == "40",
            "an optional slider nobody touched is a deliberate part of how this app explores a "
            "form; moving it changes what was tested")

        # AND IT FINDS THE FIELD THE WAY THE SITE BUILDS IT. Both simpler walks were tried
        # against the live form and both were wrong; this is the shape that survived.
        print()
        print("2) THE FIELD IS FOUND FROM THE SLIDER, THROUGH ITS OWN BLOCK")
        flat = PAGE.replace('<div class="req">Required</div>', "")
        await pg.set_content(flat)
        await create._commit_required_sliders(pg)
        await pg.wait_for_timeout(250)
        none_required = await state()
        chk("with nothing marked Required, nothing is touched",
            not none_required["keys"],
            "it is nudging every slider it can see, which changes settings nobody asked it to")

        await b.close()


asyncio.run(main())

# ── AND IT RUNS AT THE LAST MOMENT BEFORE CREATE ────────────────────────────────────────────
print()
print("3) WIRED WHERE NOTHING CAN UNDO IT")
src = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("the submit path calls it", "_commit_required_sliders(page)" in src,
    "written and wired to nothing, which is the state the URL-mode guard was deleted for")
# ANCHORED ON THE `await`, because "_commit_required_sliders(page)" also matches its own
# `async def` line — which sits above everything and made this read as out of order. Reading a
# function's definition where its call was meant is the oldest way a check here goes wrong.
chk("  after the passes that can ADD a slider",
    src.index("await _fill_ffmpeg_form(page)")
    < src.index("await _commit_required_sliders(page)"),
    "a slider that appears with a group added later is a slider nobody commits — the same "
    "reason the nested-timeline fill runs last")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
