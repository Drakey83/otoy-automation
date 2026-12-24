"""A hover bubble goes away when the pointer does.

REPORTED: "the tool tip speech bubbles pop up and then stay even after you move your mouse cursor
away from the hover location that it is supposed to be providing you information about."

THE CAUSE, and it is one word. The rule that shows a bubble had three selectors: :hover,
:focus-visible, and :focus-within. The first two are right. :focus-within matches HOWEVER the
focus arrived — and clicking a control with the mouse focuses it. So: hover the control, the
bubble appears; click it; move the pointer away; :hover stops matching and :focus-within carries
on matching for as long as that control keeps the focus, which is until you click something else.
The bubble just sits there over the interface.

The line directly above it already had this right. :focus-visible is the browser's own answer to
"did this focus come from the keyboard", and a mouse click does not qualify. There is no
:focus-within-visible, so the same question is asked about a descendant with :has().

WHY :focus-within WAS THERE, which is the thing not to break while fixing this. Several bubbles
hang on a WRAPPER around a real control — the search box, the Update-All button — so the
explanation belongs to an element that can never be focused itself, and tabbing to the control
inside revealed nothing at all. That case is the reason the selector exists and it still works.

MEASURED IN A BROWSER, on the shipped stylesheet, through the real sequence: hover, click, leave.
No amount of reading the CSS tells you what a pointer leaving actually does.
"""

import asyncio
import glob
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


sheets = glob.glob(os.path.join(BASE, "_ui", "assets", "*.css"))
if not sheets:
    print("SUITE SKIPPED — _ui/ is not built — run build.bat")
    sys.exit(0)
CSS = io.open(max(sheets, key=os.path.getmtime), encoding="utf-8").read()

# TWO SHAPES, because they fail differently. The first is a trigger that IS the control; the
# second is a wrapper around one, which is the case :focus-within was added for.
PAGE = """<!doctype html><html><head><style>%s</style></head>
<body style="padding:60px">
  <button id="direct" class="hover-tip" data-tip="What this button does">A button</button>
  <div id="wrap" class="hover-tip" data-tip="What the field is for" style="margin-top:40px">
    <input id="inner" type="text" placeholder="a field">
  </div>
  <div id="wrapbtn" class="hover-tip" data-tip="What the inner button does"
       style="margin-top:40px"><button id="innerbtn">inner</button></div>
  <button id="elsewhere" style="margin-top:40px">somewhere else</button>
</body></html>""" % CSS


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            pg = await b.new_page(viewport={"width": 900, "height": 600})
            await pg.set_content(PAGE)
            await pg.wait_for_timeout(150)

            async def shown(sel):
                return await pg.evaluate(
                    "(s) => parseFloat(getComputedStyle(document.querySelector(s), '::after')"
                    ".opacity)", sel)

            print("1. THE POINTER")
            await pg.hover("#direct")
            await pg.wait_for_timeout(300)
            chk("hovering shows the explanation", await shown("#direct") > 0.5,
                "the bubble does not appear on hover at all, which is its whole job")

            # THE REPORTED SEQUENCE. Clicking is what makes it stick, so the click is the point:
            # a check that only hovered and left would pass on the broken stylesheet.
            await pg.click("#direct")
            await pg.mouse.move(10, 10)
            await pg.wait_for_timeout(400)
            chk("  and moving away hides it again, even after a click",
                await shown("#direct") < 0.05,
                "the bubble is still on screen with the pointer nowhere near it — the control "
                "kept the focus from the click, and the rule that shows bubbles was matching on "
                "focus of any kind rather than keyboard focus")

            print("2. THE WRAPPER CASE, which is why the selector exists")
            await pg.hover("#wrap")
            await pg.wait_for_timeout(250)
            chk("hovering the wrapper shows its explanation", await shown("#wrap") > 0.5)
            await pg.click("#inner")
            await pg.mouse.move(10, 10)
            await pg.wait_for_timeout(400)
            chk("  and clicking INTO the field then leaving hides it too",
                await shown("#wrap") < 0.05,
                "this is the same stick, on the shape that made the offending selector necessary")

            print("3. AND THE KEYBOARD STILL GETS THE EXPLANATION")
            # THE THING THAT MUST NOT BE LOST. Tabbing to a control inside a wrapper is exactly
            # what the wrapper selector was added for; a fix that simply deleted it would leave
            # all thirty-nine of these unreadable without a mouse again. Reached by a real Tab
            # press rather than .focus(), because :focus-visible is a question about how the
            # focus arrived and a scripted focus is not a keyboard.
            await pg.evaluate("() => document.getElementById('inner').focus()")
            await pg.keyboard.press("Tab")
            await pg.wait_for_timeout(250)
            where = await pg.evaluate("() => document.activeElement.id")
            chk("tabbing to a control inside a wrapper shows its explanation",
                where == "innerbtn" and await shown("#wrapbtn") > 0.5,
                "focus reached %r — the keyboard pass exists so these are readable without a "
                "mouse, and this is the shape that needed the wrapper selector" % where)

            # AND A TEXT FIELD DELIBERATELY DOES NOT, which is a decision rather than a gap.
            # Browsers apply :focus-visible to text-entry controls however the focus arrived, so
            # this is also the only way to stop the search box's explanation hanging over the
            # interface for as long as you type in it. Every one of these fields carries a
            # placeholder saying what it is for.
            await pg.evaluate("() => document.getElementById('elsewhere').focus()")
            await pg.keyboard.press("Tab")
            await pg.wait_for_timeout(200)
            await pg.evaluate("() => document.getElementById('inner').focus()")
            await pg.wait_for_timeout(250)
            chk("  and a text field being typed into does not",
                await shown("#wrap") < 0.05,
                "the explanation sits over the interface for as long as the field has the "
                "focus, which is the half of the report about bubbles that stay")
        finally:
            await b.close()


asyncio.run(main())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
