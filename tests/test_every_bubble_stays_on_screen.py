"""Every hover bubble is fully on screen, wherever its trigger sits.

REPORTED TWICE, WITH SCREENSHOTS, and fixed per-variant both times — which is why this checks the
whole surface rather than the two that were complained about.

  * Hovering "Unpublished", the last pill in a row, showed its explanation on the FAR LEFT beside
    a different control. `.hover-tip--row` deliberately pinned every bubble in a row to the row's
    left edge, so that the leftmost pills would not overflow a narrow column. It worked for those
    and was wrong for all the others.
  * The theme switch sits hard against the top of the window and its bubble grew UPWARD, so it was
    cut in half by the window edge. The `--below` variant existed for exactly this and had to be
    hand-applied by whoever wrote the markup, so a control nobody thought about did not get it.

Both are placement decided from what the markup says instead of from where the trigger actually
is. It is measured at hover now — centred on the trigger, nudged only as far as it takes to stay
on screen, flipped below when there is no room above — by one listener covering the whole app.

THIS RENDERS AND MEASURES. There is no reading of the stylesheet here: the previous two rounds of
this bug were both invisible to source inspection, one because a declaration lost a specificity
fight and one because a custom property set on a pseudo-element quietly beat the same property set
on its trigger. The only question worth asking is where the box ended up.
"""

import asyncio
import glob
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


sheets = sorted(glob.glob(os.path.join("_ui", "assets", "*.css")))
if not sheets:
    print("SUITE SKIPPED: no built stylesheet on this machine — run build.bat")
    sys.exit(0)
CSS = io.open(sheets[0], encoding="utf-8").read()

# THE PLACEMENT LOGIC ITSELF, transpiled from the shipped source. A copy of the maths in this file
# would agree with itself forever, which is the failure this project keeps hitting — so the module
# the app actually loads is what gets exercised.
#
# TRANSPILED BY THE REAL COMPILER, not by stripping annotations with string replaces. That was the
# first attempt and it left one colon behind, so the script threw on load, nothing was placed, and
# every check failed with a plausible-looking measurement. A hand-rolled TypeScript stripper is a
# second implementation of a compiler, and it rots exactly the way this one did within minutes.
import subprocess                                                        # noqa: E402

nl_js = chr(10)

_SRC = os.path.join(BASE, "frontend", "src", "utils", "tipPlacement.ts")
_TSC = os.path.join(BASE, "frontend", "node_modules", "typescript", "bin", "tsc")
if not os.path.exists(_TSC):
    print("SUITE SKIPPED: no TypeScript compiler — run npm install in frontend/")
    sys.exit(0)
_OUT = os.path.join(BASE, "tests", "_tip_placement_probe")
os.makedirs(_OUT, exist_ok=True)
_r = subprocess.run(["node", _TSC, _SRC, "--outDir", _OUT, "--target", "es2020",
                     "--module", "none", "--removeComments", "--ignoreConfig"],
                    capture_output=True, text=True)
_js = os.path.join(_OUT, "tipPlacement.js")
if not os.path.exists(_js):
    print("SUITE SKIPPED: could not transpile the placer — " + (_r.stdout or _r.stderr)[:200])
    sys.exit(0)
# THE COMPILER EMITS CommonJS whatever `--module none` is asked for once a tsconfig is in play,
# so the output opens with `exports.placeTip = ...` and a bare <script> throws 'exports is not
# defined' before anything is registered. Handing it an `exports` to write into is honest and
# stable; guessing at flags until the output shape changes is not.
PLACER = ("var exports = {}, module = {exports: exports};" + nl_js + io.open(_js, encoding="utf-8").read())

LONG = ("Unpublished &mdash; models the site has not published yet, so they may not actually "
        "generate. This one TOGGLES: leave a type code selected to see just that kind.")
SHORT = "Switch to light mode"


def page(trigger_style, classes, tip):
    return (
        '<!doctype html><html data-theme="dark"><head><style>' + CSS + '</style></head>'
        '<body style="margin:0;background:#0c1820;height:100vh">'
        '<div class="tip-row" style="position:absolute;' + trigger_style + '">'
        '<button id="t" class="' + classes + ' rounded-control border px-2 py-1 text-ui-2xs" '
        'data-tip="' + tip + '">trigger</button></div>'
        '<script>' + PLACER + 'exports.watchTipPlacement();</script></body></html>')


# Every corner and edge a trigger can be in, plus the middle. The two reported bugs are the
# top-left and the right cases; the rest are here because fixing those two individually is what
# has already been tried twice.
SPOTS = [
    ("hard against the top-left", "top:4px;left:4px"),
    ("hard against the top-right", "top:4px;right:4px"),
    ("top centre", "top:4px;left:50%"),
    ("bottom-left", "bottom:4px;left:4px"),
    ("bottom-right", "bottom:4px;right:4px"),
    ("the middle of the page", "top:50%;left:50%"),
    ("far left, mid height", "top:50%;left:0"),
    ("far right, mid height", "top:50%;right:0"),
]


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            for tip_name, tip in (("a long tip", LONG), ("a short tip", SHORT)):
                print("%s" % tip_name.upper())
                for spot, style in SPOTS:
                    pg = await b.new_page(viewport={"width": 900, "height": 400})
                    await pg.set_content(page(style, "hover-tip hover-tip--row", tip))
                    await pg.hover("#t")
                    await pg.wait_for_timeout(200)
                    # The pseudo-element has no rect, so its box is reconstructed from the values
                    # the engine resolved for it plus the trigger's own position — the same inputs
                    # the placer used, read back independently.
                    m = await pg.evaluate("""() => {
                        const el = document.getElementById('t');
                        const cs = getComputedStyle(el, '::after');
                        const r  = el.getBoundingClientRect();
                        const w  = parseFloat(cs.width), h = parseFloat(cs.height);
                        const below = el.className.includes('--below');
                        // left: 50% of the trigger, then translateX(--tip-x)
                        const tx = getComputedStyle(el).getPropertyValue('--tip-x').trim();
                        const px = tx.endsWith('%') ? -w / 2
                                 : parseFloat(tx.replace('calc(-50% + ', '').replace('px)', ''))
                                   - w / 2;
                        const left = r.left + r.width / 2 + px;
                        const gap = parseFloat(getComputedStyle(el).getPropertyValue('--tip-gap')) || 7;
                        const top = below ? r.bottom + gap : r.top - gap - h;
                        return {left, right: left + w, top, bottom: top + h,
                                vw: innerWidth, vh: innerHeight, below};
                    }""")
                    fits = (m["left"] >= -0.5 and m["right"] <= m["vw"] + 0.5
                            and m["top"] >= -0.5 and m["bottom"] <= m["vh"] + 0.5)
                    chk("%s: the whole bubble is on screen" % spot, fits,
                        "it spans x %.0f..%.0f of %d and y %.0f..%.0f of %d%s"
                        % (m["left"], m["right"], m["vw"], m["top"], m["bottom"], m["vh"],
                           " (flipped below)" if m["below"] else ""))
                    await pg.close()

            print("AND IT STILL POINTS AT THE THING IT EXPLAINS")
            # The row hack put a bubble beside an unrelated control, which is worse than clipping:
            # it is confidently wrong. A bubble must overlap its own trigger horizontally.
            pg = await b.new_page(viewport={"width": 900, "height": 400})
            await pg.set_content(page("top:50%;right:4px", "hover-tip hover-tip--row", LONG))
            await pg.hover("#t")
            await pg.wait_for_timeout(200)
            near = await pg.evaluate("""() => {
                const el = document.getElementById('t');
                const cs = getComputedStyle(el, '::after');
                const r = el.getBoundingClientRect(), w = parseFloat(cs.width);
                const tx = getComputedStyle(el).getPropertyValue('--tip-x').trim();
                const px = tx.endsWith('%') ? -w / 2
                         : parseFloat(tx.replace('calc(-50% + ', '').replace('px)', '')) - w / 2;
                const left = r.left + r.width / 2 + px;
                return {overlaps: left < r.right && left + w > r.left};
            }""")
            chk("a bubble overlaps the control it belongs to", near["overlaps"],
                "the bubble is nowhere near its trigger — that is the row-anchoring bug, where "
                "hovering the last pill explained it next to the first one")
            await pg.close()

            print("AND AN 'i' IN THE MIDDLE OF THE SIDEBAR STAYS INSIDE THE SIDEBAR")
            # THE THIRD REPORT, with a screenshot: the run ETA's explanation read
            # "...ated from 2 model(s)" — its first words cut off by the sidebar's left wall.
            #
            # .info-tip is pinned right:0 and grows LEFTWARD, which is safe only while the
            # trigger sits at the right edge of its column. The stylesheet said so and left it
            # as a convention for whoever writes the markup — exactly the shape of the two bugs
            # this file already exists for. This one sits immediately after its own text,
            # mid-column, so 170px of bubble grew straight out through a 228px sidebar.
            #
            # The window is NOT the edge that matters here and the bubble was always inside it,
            # which is why the eight spots above all passed while the bug was live.
            for label, left_pct in (("mid-column", "40%"), ("near the left wall", "6%"),
                                    ("at the right edge", "auto")):
                pg = await b.new_page(viewport={"width": 900, "height": 400})
                # margin-left on a block row, so "at the right edge" really is the right edge —
                # `right:` on a relatively-positioned box moves it the OTHER way, which this
                # check caught when it read "nudged 159px when it needed nothing".
                row = ("display:flex;justify-content:"
                       + ("flex-end" if left_pct == "auto" else "flex-start")
                       + (";padding-left:" + left_pct if left_pct != "auto" else ""))
                await pg.set_content(
                    '<!doctype html><html data-theme="dark"><head><style>' + CSS + '</style>'
                    '</head><body style="margin:0;background:#0c1820;height:100vh">'
                    '<div id="bar" style="position:absolute;top:0;left:0;width:228px;'
                    'height:100vh;overflow-x:hidden;overflow-y:auto;padding:0 14px">'
                    '<div style="margin-top:120px;' + row + '">'
                    '<span id="t" class="info-tip" data-tip="' + LONG + '">i</span>'
                    '</div></div>'
                    '<script>' + PLACER + 'exports.watchTipPlacement();</script></body></html>')
                await pg.hover("#t")
                await pg.wait_for_timeout(200)
                m = await pg.evaluate("""() => {
                    const el = document.getElementById('t');
                    const bar = document.getElementById('bar').getBoundingClientRect();
                    const cs = getComputedStyle(el, '::after');
                    const r = el.getBoundingClientRect();
                    const w = parseFloat(cs.width);
                    // right:0 anchors the bubble's right edge to the trigger's, then --tip-x
                    // slides it. No -50% is involved, so the nudge is plain pixels.
                    const tx = parseFloat(
                        getComputedStyle(el).getPropertyValue('--tip-x')) || 0;
                    const right = r.right + tx;
                    return {left: right - w, right, w,
                            barLeft: bar.left, barRight: bar.right, tx};
                }""")
                inside = (m["left"] >= m["barLeft"] - 0.5
                          and m["right"] <= m["barRight"] + 0.5)
                chk("%s: the whole bubble is inside the sidebar" % label, inside,
                    "bubble spans x %.0f..%.0f, sidebar is %.0f..%.0f (nudged %.0fpx, %.0f wide)"
                    % (m["left"], m["right"], m["barLeft"], m["barRight"], m["tx"], m["w"]))
                if left_pct == "auto":
                    # A trigger already at the right edge must not be shoved off it.
                    chk("  and one already at the edge is not moved", abs(m["tx"]) < 0.5,
                        "nudged %.0fpx when it needed nothing" % m["tx"])
                await pg.close()

            print("AND A LEFT-ANCHORED 'i' GROWS RIGHTWARD — AND STAYS INSIDE THE SIDEBAR TOO")
            # THE FOURTH REPORT, with a screenshot (2026-09-28): the two Environment-panel tips
            # carry .info-tip--left-anchor (right:auto; left:0), so their bubble starts at the
            # trigger's LEFT edge and grows RIGHTWARD. The placer's info-tip arithmetic assumed
            # the other direction and computed a correction for an overhang on the side the
            # bubble was not on — it nudged them ~140px further RIGHT, out of the sidebar. A
            # left-anchored tip is now pulled LEFT by what pokes out, never past the room on
            # its left; one already at the left edge is not moved.
            for label, left_pct in (("left-anchored, mid-column", "40%"),
                                    ("left-anchored, near the right wall", "70%"),
                                    ("left-anchored, at the left edge", "0%")):
                pg = await b.new_page(viewport={"width": 900, "height": 400})
                row = "display:flex;justify-content:flex-start;padding-left:" + left_pct
                await pg.set_content(
                    '<!doctype html><html data-theme="dark"><head><style>' + CSS + '</style>'
                    '</head><body style="margin:0;background:#0c1820;height:100vh">'
                    '<div id="bar" style="position:absolute;top:0;left:0;width:228px;'
                    'height:100vh;overflow-x:hidden;overflow-y:auto;padding:0 14px">'
                    '<div style="margin-top:120px;' + row + '">'
                    '<span id="t" class="info-tip info-tip--left-anchor" data-tip="' + LONG
                    + '">i</span></div></div>'
                    '<script>' + PLACER + 'exports.watchTipPlacement();</script></body></html>')
                await pg.hover("#t")
                await pg.wait_for_timeout(200)
                m = await pg.evaluate("""() => {
                    const el = document.getElementById('t');
                    const bar = document.getElementById('bar').getBoundingClientRect();
                    const cs = getComputedStyle(el, '::after');
                    const r = el.getBoundingClientRect();
                    const w = parseFloat(cs.width);
                    // left:0 anchors the bubble's LEFT edge to the trigger's, then --tip-x
                    // slides it. Plain pixels, no -50%.
                    const tx = parseFloat(
                        getComputedStyle(el).getPropertyValue('--tip-x')) || 0;
                    const left = r.left + tx;
                    return {left, right: left + w, w,
                            barLeft: bar.left, barRight: bar.right, tx};
                }""")
                inside = (m["left"] >= m["barLeft"] - 0.5
                          and m["right"] <= m["barRight"] + 0.5)
                chk("%s: the whole bubble is inside the sidebar" % label, inside,
                    "bubble spans x %.0f..%.0f, sidebar is %.0f..%.0f (nudged %.0fpx, %.0f wide)"
                    % (m["left"], m["right"], m["barLeft"], m["barRight"], m["tx"], m["w"]))
                if left_pct != "0%":
                    chk("  and it was pulled LEFT, never right", m["tx"] <= 0.5,
                        "nudged %+.0fpx — the wrong direction, the 2026-09-28 defect" % m["tx"])
                else:
                    chk("  and one already at the left edge is not moved", abs(m["tx"]) < 0.5,
                        "nudged %.0fpx when it needed nothing" % m["tx"])
                await pg.close()
        finally:
            await b.close()


asyncio.run(main())
print()
# The transpiled probe is a build artefact, not a source file — leaving it behind would put a
# stale copy of the placer in tests/ for someone to read and believe.
try:
    import shutil
    shutil.rmtree(_OUT, ignore_errors=True)
except Exception:
    pass

print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
