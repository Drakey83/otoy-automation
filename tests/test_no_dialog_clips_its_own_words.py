"""No dialog cuts the top off its own message.

REPORTED with a screenshot of "Discovery complete", the first line of its message sliced through
the middle: "lets check all of our pop ups to make sure this isnt happening with them also".

It was happening to all of them. Every dialog opened its message with a `-mt-2` — twelve of
them, across ten files — each closing the 16px gap the shared panel puts under the title. On any
other element that tightens the spacing and nothing else. On the FIRST child of a SCROLLING box
it moves the content above the scroll origin, and a scroll box cannot be scrolled to a negative
offset, so those eight pixels were not merely hidden: they were unreachable. The body of every
dialog in the app scrolls, because a tall one has to.

THE FIX IS ON THE BOX. A negative margin on the scrolling container moves its clipping edge with
it, so the same tightening costs nothing — and it is written once, in the shared dialog, instead
of being remembered by whoever writes the next one.

TWO CHECKS, DELIBERATELY DIFFERENT IN KIND:

  The mechanism, rendered. The broken arrangement and the fixed one are built against the real
  stylesheet and measured, so this suite states a fact about scroll boxes rather than a fact
  about our source.

  And the sweep the report actually asked for: no dialog pulls its own content upward any more.
  That one is a text search, and it is the honest shape for "check all of them" — the alternative
  is opening ten dialogs in a live app, which needs a signed-in session and a run that is not
  going, and would quietly check none of them the day either is missing.
"""

import asyncio
import glob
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


SRC = os.path.join(BASE, "frontend", "src")

print("1. THE MECHANISM, MEASURED")

sheets = glob.glob(os.path.join(BASE, "_ui", "assets", "*.css"))
if not sheets:
    print("   SECTION SKIPPED — _ui/ is not built — run build.bat")
else:
    CSS = io.open(max(sheets, key=os.path.getmtime), encoding="utf-8").read()
    # The shared dialog's real shape: a fixed-height scrolling body with a message inside it.
    PAGE = """<!doctype html><html><head><style>%s</style>
    <style>.box { height: 60px; width: 300px; }</style></head><body>
      <div id="broken" class="box overflow-y-auto"><div class="-mt-2">first line here</div></div>
      <div id="fixed" class="box -mt-2 overflow-y-auto"><div>first line here</div></div>
    </body></html>""" % CSS

    async def main():
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            b = await p.chromium.launch()
            try:
                pg = await b.new_page()
                await pg.set_content(PAGE)
                await pg.wait_for_timeout(150)
                m = await pg.evaluate("""() => {
                    const out = {}
                    for (const id of ['broken', 'fixed']) {
                        const box = document.getElementById(id)
                        const kid = box.firstElementChild
                        out[id] = Math.round(kid.getBoundingClientRect().top
                                             - box.getBoundingClientRect().top)
                    }
                    return out
                }""")
                chk("pulling the CONTENT up puts it above the box (%dpx)" % m["broken"],
                    m["broken"] < 0,
                    "the arrangement this suite exists to forbid no longer reproduces — if the "
                    "shared panel changed shape, this check is measuring nothing")
                chk("  and pulling the BOX up leaves the content inside it (%dpx)" % m["fixed"],
                    m["fixed"] >= 0,
                    "the fix does not actually keep the first line inside its scroll box")
            finally:
                await b.close()

    asyncio.run(main())

print("2. AND NO DIALOG PULLS ITS OWN CONTENT UPWARD")

# Every file that renders the shared dialog. Found rather than listed, so a new dialog is covered
# the day it is written instead of the day somebody remembers to add it here.
dialogs = []
for here, _dirs, files in os.walk(SRC):
    for fn in files:
        if not fn.endswith(".tsx"):
            continue
        path = os.path.join(here, fn)
        body = io.open(path, encoding="utf-8").read()
        if "<Modal" in body:
            dialogs.append((os.path.relpath(path, SRC).replace("\\", "/"), body))

chk("the dialogs are findable (%d of them)" % len(dialogs), len(dialogs) >= 8,
    "this search found almost nothing, so the sweep below is checking almost nothing")

for rel, body in sorted(dialogs):
    hits = re.findall(r'className="[^"]*(-m[trbl]?-[0-9.]+)', body)
    chk("  %s pulls nothing upward" % rel, not hits,
        "%s — a negative margin on the first thing inside a scrolling box moves it above the "
        "scroll origin, where it cannot be scrolled back into view. Tighten the box instead; "
        "the shared dialog already does." % ", ".join(sorted(set(hits))))

# AND THE SHARED DIALOG STILL DOES THE TIGHTENING, or removing the twelve just added 8px of gap
# to every dialog in the app and called it a fix.
modal = io.open(os.path.join(SRC, "components", "Modal.tsx"), encoding="utf-8").read()
# ASKED AS A PROPERTY, not as an exact class list. This matched the string
# '"-mt-2 min-h-0 flex-1 overflow-y-auto"' literally, so ADDING a class to that same element
# failed it — which is what happened when overflow-x-hidden went on to stop a full-bleed divider
# drawing a horizontal scrollbar. The tightening was still there; only the spelling had changed.
# What matters is that the scrolling body carries the negative top margin, whatever else it
# carries.
_body = re.search(r'className="([^"]*min-h-0[^"]*overflow-y-auto[^"]*)"', modal)
chk("the shared dialog has a scrolling body", bool(_body),
    "the element the children rely on has gone, so every dialog's own spacing is now its own "
    "problem")
chk("  and it tightens itself", bool(_body) and "-mt-2" in _body.group(1),
    "the tightening is gone from the box as well as from the children, so every dialog just "
    "gained the gap the children were removing. Found: %r"
    % (_body.group(1) if _body else None))
# AND THE BLEED IS CLIPPED RATHER THAN SCROLLED. Setting overflow-y to auto makes the other axis
# auto too, so a divider deliberately pulled past the padding draws a horizontal bar — reported
# as looking sloppy, and it was.
chk("  and does not scroll sideways", bool(_body) and "overflow-x-hidden" in _body.group(1),
    "a full-bleed divider inside it will draw a horizontal scrollbar across the bottom of the "
    "dialog")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
