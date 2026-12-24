"""The magnifier inside a search box does not sit on the text.

REPORTED: "the magnifying glass is clashing with the text in the search bars" — both of them,
because they are one shared component.

THE PART WORTH REMEMBERING. The component already asked for the clearance. It carried a
`pl-[26px]` utility on the input, which reads perfectly and did nothing at all: the base rule for
form fields is `input:not([type="range"])`, an element plus an attribute selector, and that
outscores any single class. So the field asked for 26px, was given 10px, and the glyph ran from
9px to 16px — the text starting six pixels inside the icon.

That is not a fact about search boxes. EVERY utility on EVERY input in this app loses the same
argument, silently, and several fields elsewhere carry padding and background classes that are
being discarded right now. Fixing that centrally would restyle those fields, which is the owner's
call and not a side effect to slip into a bug fix — so it is written down here and the clearance
is defined where it can win.

MEASURED IN A BROWSER AGAINST THE SHIPPED STYLESHEET, not read out of the source. Reading the
source is what made this invisible: the source says 26px and always did. Only the rendered result
knows that something else won.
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


sheets = glob.glob(os.path.join(BASE, "_ui", "assets", "*.css"))
if not sheets:
    print("SUITE SKIPPED — _ui/ is not built — run build.bat")
    sys.exit(0)
CSS = io.open(max(sheets, key=os.path.getmtime), encoding="utf-8").read()

# THE REAL MARKUP, taken from the component rather than invented: the wrapper is relative, the
# glyph is absolutely placed at --search-icon-x, and the input carries the clearance class.
PAGE = """<!doctype html><html><head><style>%s</style></head><body>
<div class="hover-tip relative" style="width:320px">
  <span aria-hidden class="pointer-events-none absolute top-1/2 -translate-y-1/2 text-ui-sm
        text-muted" style="left:var(--search-icon-x)">&#8981;</span>
  <input id="s" type="text" placeholder="Search models to add&#8230;"
         class="search-field-input w-full">
</div></body></html>""" % CSS


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            pg = await b.new_page()
            await pg.set_content(PAGE)
            await pg.wait_for_timeout(200)
            m = await pg.evaluate("""() => {
                const inp = document.getElementById('s')
                const icon = document.querySelector('[aria-hidden]')
                const ir = icon.getBoundingClientRect(), br = inp.getBoundingClientRect()
                return {
                  pad: parseFloat(getComputedStyle(inp).paddingLeft),
                  iconStart: ir.left - br.left,
                  iconEnd: ir.right - br.left,
                }
            }""")
            chk("the text starts clear of the magnifier "
                "(icon ends at %.0fpx, text starts at %.0fpx)" % (m["iconEnd"], m["pad"]),
                m["pad"] >= m["iconEnd"],
                "the glyph is drawn over the first letter of the placeholder. The clearance is "
                "almost certainly being asked for as a utility class again, which the base "
                "input rule outscores and discards")

            # AND NOT SO FAR CLEAR THAT IT LOOKS LIKE AN ACCIDENT. A field indented half an inch
            # reads as broken in the other direction, and would pass a check that only asked for
            # "more than the icon".
            chk("  and not absurdly far clear of it (%.0fpx of gap)" % (m["pad"] - m["iconEnd"]),
                m["pad"] - m["iconEnd"] <= 24,
                "the text is indented well past the icon, which reads as a broken field too")

            # THE GLYPH IS STILL INSIDE THE FIELD. Moving the clearance and the icon apart is the
            # way this breaks next: push the icon out of the box and the check above passes
            # trivially, with no magnifier on screen at all.
            chk("  and the magnifier is still inside the field (%.0fpx in)" % m["iconStart"],
                0 < m["iconStart"] < m["iconEnd"] <= 40,
                "the icon has left the box, which satisfies 'not overlapping' by disappearing")
        finally:
            await b.close()


asyncio.run(main())

print()
print("AND THE TWO HALVES CANNOT DRIFT APART")
# They were two literals in one file with nothing tying them together — 9px for the glyph and
# 26px for the text — so moving one silently broke the other. One token each, both read by the
# component, is what stops the next adjustment reopening this.
src = io.open(os.path.join(BASE, "frontend", "src", "components", "SearchField.tsx"),
              encoding="utf-8").read()
chk("the icon's position comes from the token", "var(--search-icon-x)" in src,
    "the glyph is back to a hardcoded offset, so moving it no longer moves the text")
chk("  and the clearance is not asked for as a utility",
    not re.search(r"className=\"[^\"]*\bpl-\[", src),
    "a pl-[..] utility on the input is discarded by the base rule — that is the original bug, "
    "written again")

css_src = io.open(os.path.join(BASE, "frontend", "src", "index.css"), encoding="utf-8").read()
chk("  and the clearance outscores the base input rule",
    "input.search-field-input:not([type=\"range\"])" in css_src,
    "written at or below the base rule's score, so which one wins depends on which appears "
    "later in the file — something nobody should have to remember when moving a block")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
