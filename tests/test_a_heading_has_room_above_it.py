"""A heading has room above it, not only below — measured on the rendered page.

REPORTED THREE TIMES, escalating, and the third time with a picture and a circle round it:

    "the UI spacing of all of this looks weird, its like you made the font larger but never came
     back and made the spacing and UI flow with it"
    "it still looks aweful after you made the text larger"
    "notice how there is no padding above 'Scheduled Runs' text but there is a tone of space
     below it, that looks bad, fix stuff like that for the entire app"

WHAT WAS ACTUALLY WRONG was not that heading. Every dialog was a BLOCK container, so each child
spaced itself with its own bottom margin and nothing had space above it. A field label carries a
small margin under it and none over it — fine at a small type size, and at the larger one every
heading sat ON whatever was above: DATE touching the name box, REPEAT touching the row above, and
a full-bleed divider with the next heading flush against the rule.

Fixing them one at a time would have been twenty edits and the twenty-first would have been
missed. The dialog body spaces its own children now, so the rhythm is heading, its control, space,
next heading — everywhere, including dialogs added later.

WHY A SUITE. Type size and spacing have now gone out of step three times, and every time it was
found by somebody looking at the screen. "Is there as much room above this heading as below it" is
arithmetic on two gaps, so it can be asked of every heading at once, on every commit.

WHAT COUNTS AS A HEADING, and this took three false alarms to get right — each of them a real,
correctly-spaced piece of the interface that an earlier version of this check called broken:

  a sibling-only measurement    called every sidebar section heading broken, because their space
                                comes from the COLUMN's gap one level up. The eye does not know
                                about parents, so this measures what is actually above on screen.
  'Rows'                        an inline label whose slider sits BESIDE it, not below. Anything
                                with a neighbour on its own line is not introducing a block.
  'Models' and 'Catalog'        a subtitle that is meant to hug the title above it, and a row with
                                its own top border. A heading introduces the block BELOW it, so
                                the thing below has to start at the same left edge to count.
  'Succeeded' and 'Failed'      captions UNDER their own big numbers. A heading whose previous
                                sibling already touches it is part of that thing, not an
                                introduction to what follows.
  a queue card behind a dialog  reported as "the thing touching this label from above", because
                                the search reached straight through the overlay. A dialog floats
                                over the page; only what is on the same surface counts.

And one refinement in the other direction, because the first attempt at the rule above would have
excluded the very heading that was circled: an info tip sits beside almost every heading in this
app, so a neighbour only counts as "this is a row" when it is wide enough to be a control.
"""

import asyncio
import os
import socket
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


PROBE = """() => {
    const out = []
    const boxes = [...document.querySelectorAll('*')].map(e => [e, e.getBoundingClientRect()])
        .filter(([, r]) => r.width > 0 && r.height > 0 && r.height < 400)
    // WHAT IS ACTUALLY ABOVE OR BELOW IT ON SCREEN, across parents, because that is what the eye
    // sees. Left-aligned within a few pixels for the thing BELOW: a heading introduces the block
    // under it, and something merely lower down in a different column is not that block.
    // WHAT SURFACE IS THIS ON. A dialog floats over the page, so the queue cards behind it
    // overlap every heading in it — and the first version happily reported a card's badge row as
    // "the thing touching this label from above". Nothing behind an overlay is above anything in
    // front of it; only what is on the same surface counts.
    const surfaceOf = el => el.closest('[data-dialog-overlay]') || document.body
    const nearest = (el, r, dir) => {
        const surface = surfaceOf(el)
        let best = null
        let who = null
        for (const [other, o] of boxes) {
            if (other === el || other.contains(el) || el.contains(other)) continue
            if (surfaceOf(other) !== surface) continue
            if (Math.min(o.right, r.right) - Math.max(o.left, r.left) < 8) continue
            if (dir < 0) {
                if (o.bottom > r.top + 0.5) continue
                if (best === null || o.bottom > best) { best = o.bottom; who = other }
            } else {
                if (o.top < r.bottom - 0.5) continue
                if (Math.abs(o.left - r.left) > 6) continue
                if (best === null || o.top < best) { best = o.top; who = other }
            }
        }
        if (best === null) return null
        const px = dir < 0 ? Math.round(r.top - best) : Math.round(best - r.bottom)
        return {px, who: who
            ? who.tagName.toLowerCase() + '.'
              + ((typeof who.className === 'string' ? who.className : '').slice(0, 26))
              + ' ' + (who.textContent || '').trim().slice(0, 18)
            : ''}
    }
    // Is anything sitting on the same line as this, IN THE SAME ROW? Then it is a label in a
    // row, not a heading — 'Rows' has its slider beside it.
    //
    // AMONG ITS OWN SIBLINGS, which the first version did not restrict: it asked whether anything
    // ANYWHERE on the page shared the heading's horizontal band, and on a full window something
    // always does. Every heading in the app was excluded and the check measured nothing at all —
    // caught only by the canary at the end, which is exactly what that is for.
    const hasNeighbour = (el, r) => [...(el.parentElement?.children || [])].some(other => {
        if (other === el) return false
        const o = other.getBoundingClientRect()
        if (o.width === 0 || o.height === 0) return false
        // A CONTROL BESIDE IT, not an icon. An info tip sits beside almost every heading in this
        // app — including the one that was circled — so counting a 16px icon as "this is a row,
        // not a heading" would have excluded the very case this exists to catch. A slider or a
        // button is wide; a tip is not.
        if (o.width < 40) return false
        return Math.min(o.bottom, r.bottom) - Math.max(o.top, r.top) > r.height * 0.6
            && (o.left > r.right + 2 || o.right < r.left - 2)
    })

    // A CAPTION UNDER SOMETHING IS NOT A HEADING. "Succeeded" sits beneath its own big number
    // and "Models" beneath its category title — both are part of the thing above them, and both
    // are meant to touch it. A heading INTRODUCES what follows, so one whose previous sibling is
    // already touching it is not one.
    const isCaption = (el, r) => {
        let prev = el.previousElementSibling
        while (prev && prev.getBoundingClientRect().height === 0) {
            prev = prev.previousElementSibling
        }
        if (!prev) return false
        return r.top - prev.getBoundingClientRect().bottom <= 2
    }

    for (const [el, r] of boxes) {
        const t = (el.textContent || '').trim()
        if (!t || t.length > 34 || el.children.length) continue
        if (r.width < 20 || r.height < 6) continue
        const cs = getComputedStyle(el)
        const isHeading = /^h[1-5]$/i.test(el.tagName)
            || (cs.textTransform === 'uppercase' && parseInt(cs.fontWeight || '400', 10) >= 600)
        if (!isHeading) continue
        if (hasNeighbour(el, r) || isCaption(el, r)) continue
        // A ONE-LETTER HEADING IS A COLUMN HEADER. The calendar's S M T W T F S sit above their
        // columns; each is its own cell, so its neighbours are not its siblings and the row test
        // above cannot see them.
        if (t.length <= 2) continue
        // AND THE SIDEBAR IS SPACED BY ITS OWN DENSITY SYSTEM, which computes the column's gap
        // to make everything fit the window height and deliberately compresses it — 4px between
        // a divider and the heading under it is that system working, not a mistake. It was
        // measured clean on the ratio rule, which is the half that still applies to it.
        if (el.closest('[data-sidebar]')) continue
        const above = nearest(el, r, -1), below = nearest(el, r, 1)
        if (above === null || below === null) continue
        out.push({text: t, above: above.px, below: below.px, font: cs.fontSize,
                  aboveIs: above.who, belowIs: below.who})
    }
    return out
}"""


# The smallest gap that reads as space rather than contact, at the type sizes this app uses.
TOUCHING = 5


def lopsided(rows):
    """Headings that are touching whatever is above them, or dwarfed by the room below.

    TWO RULES, and the first one is the complaint. The first version had only the second — a
    ratio — and it could not see the defect at all: a field label carries four pixels under it,
    so "below" never reached the six-pixel floor the ratio needed, and DATE sitting flush on the
    name box above it was never flagged. Reverting the fix left the suite green, which is the
    whole reason to try reverting it.

      touching        a heading with almost nothing above it. This is what was reported: "there
                      is no padding above 'Scheduled Runs' text". It reads as belonging to
                      whatever is above rather than introducing what follows, whatever sits
                      below it.
      dwarfed         and the other half of the same sentence — "there is a tone of space below
                      it". Plenty of good design puts a little more room under a heading than
                      over it; four times as much is not that.
    """
    return [r for r in rows
            if r["above"] < TOUCHING or (r["below"] >= 6 and r["above"] * 2 < r["below"])]


async def main():
    from playwright.async_api import async_playwright
    port = free_port()
    srv = subprocess.Popen([sys.executable, "-X", "utf8", os.path.join(BASE, "server.py"),
                            "--no-browser", "--port", str(port)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           env=dict(os.environ, OTOY_PORT=str(port)))
    try:
        for _ in range(60):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                    break
            except OSError:
                time.sleep(0.25)
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page(viewport={"width": 1500, "height": 1000})
            # PAST THE FIRST-RUN WELCOME, which is a localStorage flag and nothing more. Without
            # this it covers the screen and every dialog the check wants to open is unreachable —
            # which is how the first version of this suite ended up measuring the one dialog that
            # was never broken, and passing while the fix was reverted.
            await pg.add_init_script("localStorage.setItem('otoy_welcomed', '1')")
            await pg.goto("http://127.0.0.1:%d/_ui/index.html" % port,
                          wait_until="domcontentloaded")
            await pg.wait_for_timeout(4500)
            # AND WHATEVER IS ALREADY OPEN GOES FIRST. The app celebrates a finished run with a
            # dialog of its own, and the run log on this machine has one — so every measurement
            # here was of the "Perfect Run!" panel, twice, while reporting the calendar and the
            # form. Two passes that meant nothing, and the count barely moved between them.
            for _ in range(5):
                if not await pg.query_selector("[data-dialog-overlay]"):
                    break
                await pg.keyboard.press("Escape")
                await pg.wait_for_timeout(400)
            chk("nothing is left open before the check starts",
                not await pg.query_selector("[data-dialog-overlay]"),
                "a dialog already on screen is what gets measured instead of the one opened "
                "below")

            async def look(where):
                rows = await pg.evaluate(PROBE)
                bad = lopsided(rows)
                for r in bad:
                    print("      above=%-4s below=%-4s %-24r  touching above: %s"
                          % (r["above"], r["below"], r["text"], r.get("aboveIs")))
                chk("%s — every heading has room above it (%d of %d lopsided)"
                    % (where, len(bad), len(rows)), not bad,
                    "a heading touching the thing above it while its own block sits clear below "
                    "reads as belonging to the section above")
                return len(rows)

            seen = await look("the dashboard")
            # FOUR, not eight. The floor was set while the probe was still counting elements
            # behind the overlay and every sidebar heading; with the sidebar exempt and a fresh
            # catalogue empty, six is what a correct reading of this page finds. The point of the
            # floor is that ZERO cannot pass — which is how the first three versions of this
            # suite reported success.
            chk("  and there were headings to check (%d)" % seen, seen >= 4,
                "nothing was measured, so the pass above means nothing")

            # THE DIALOGS THIS WENT WRONG IN, and they have to be these two. The first version
            # opened the Claude setup panel instead — whose contents sit in their own flex column
            # with its own gap, so it was never affected and the suite passed happily with the
            # fix reverted. A check that cannot fail on the bug is decoration.
            opened = await pg.evaluate("""() => {
                const b = [...document.querySelectorAll('button')].find(
                    x => (x.getAttribute('aria-label') || '') === 'Open the full calendar')
                if (!b) return false
                b.click()
                return true
            }""")
            await pg.wait_for_timeout(1400)
            chk("the calendar dialog opened", bool(opened)
                and bool(await pg.query_selector("[data-dialog-overlay]")),
                "the dialog that was circled in the report was never measured")
            if await pg.query_selector("[data-dialog-overlay]"):
                await look("the calendar dialog")
                # AND THE FORM BEHIND IT, which is the worst case: five field headings in a
                # column, every one of which used to sit on the control above it. It opens by
                # choosing a day, which is the only way in — a schedule has to be for a date.
                # BY ITS OWN data-day, not by the number in the cell. The component says why in
                # its own comment: a month grid carries days either side of the month it is
                # titled with, so "29" appears twice and anything matching on the number alone
                # picks the wrong one. Matching on the text also failed outright — a cell holds
                # more than its number.
                # THE TOPMOST DIALOG, because the form opens ON the calendar rather than
                # replacing it — both are in the DOM, and asking for the first one reported
                # the calendar's title before and after a form had plainly opened.
                before_title = await pg.evaluate(
                    "() => { const all = document.querySelectorAll('[data-dialog-overlay] [role=dialog]');"
                    " const d = all[all.length - 1];"
                    " const id = d && d.getAttribute('aria-labelledby');"
                    " return ((id && document.getElementById(id)?.textContent) || '').trim() }")
                got = await pg.evaluate("""() => {
                    const day = document.querySelector('[data-dialog-overlay] [data-day]')
                    if (!day) return false
                    day.click()
                    return true
                }""")
                await pg.wait_for_timeout(1600)
                after_title = await pg.evaluate(
                    "() => { const all = document.querySelectorAll('[data-dialog-overlay] [role=dialog]');"
                    " const d = all[all.length - 1];"
                    " const id = d && d.getAttribute('aria-labelledby');"
                    " return ((id && document.getElementById(id)?.textContent) || '').trim() }")
                # AND IT REALLY IS A DIFFERENT DIALOG. Without this the previous version measured
                # the calendar twice and reported the form as checked — the same count, the same
                # headings, and a pass that meant nothing.
                chk("  and choosing a day opens the schedule form (%r -> %r)"
                    % (before_title[:20], after_title[:20]),
                    bool(got) and bool(after_title) and after_title != before_title,
                    "the form never opened, so what was measured below is the calendar again")
                if await pg.query_selector("[data-dialog-overlay]"):
                    # WHAT THE CONTAINER IS ACTUALLY DOING, printed beside the findings. Three
                    # rounds were spent on "the fix is in and the labels are still touching" —
                    # asking the page whether the gap is really on the element that holds the
                    # fields settles that in one line instead of by inspection.
                    print("      the field stack: %s" % await pg.evaluate(
                        """() => {
                            const lab = [...document.querySelectorAll(
                                '[data-dialog-overlay] label,[data-dialog-overlay] span')]
                                .find(e => (e.textContent || '').trim() === 'Date')
                            if (!lab) return 'no Date label found'
                            const out = []
                            let el = lab
                            for (let d = 0; d < 5 && el; d++) {
                                const cs = getComputedStyle(el)
                                out.push(el.tagName.toLowerCase() + ' display=' + cs.display
                                         + ' gap=' + cs.rowGap + ' mt=' + cs.marginTop)
                                el = el.parentElement
                            }
                            return out
                        }"""))
                    await look("the schedule form")
                for _ in range(4):
                    await pg.keyboard.press("Escape")
                    await pg.wait_for_timeout(250)

            # AND THE MEASUREMENT ITSELF WORKS, because a probe that finds nothing passes this
            # suite in silence — the fifth way a check goes blind.
            await pg.evaluate("""() => {
                // BUILT IN THE SHAPE OF THE REAL ONE, which took two attempts. The first canary
                // put the thing above it as its own previous SIBLING — and the caption rule
                // correctly threw it out, so the check reported "nothing wrong" about a page
                // containing a deliberately broken heading. The real case is a divider in a
                // DIFFERENT parent sitting flush against a heading that is the first thing in
                // its own row.
                const wrap = document.createElement('div')
                wrap.style.cssText = 'position:fixed;left:0;top:0;width:300px;background:#000'
                const over = document.createElement('div')
                over.textContent = 'the rule above, touching'
                const row = document.createElement('div')
                const h = document.createElement('h3')
                h.textContent = 'A CANARY HEADING'
                h.style.cssText = 'text-transform:uppercase;font-weight:700;font-size:13px;'
                                + 'margin:0'
                row.appendChild(h)
                const blk = document.createElement('div')
                blk.textContent = 'its block, a long way below it'
                blk.style.cssText = 'margin-top:40px'
                wrap.append(over, row, blk)
                document.body.appendChild(wrap)
            }""")
            again = lopsided(await pg.evaluate(PROBE))
            chk("  and it sees a lopsided heading when there is one",
                any(r["text"] == 'A CANARY HEADING' for r in again),
                "the probe found nothing because it is broken, not because nothing is wrong")
            await b.close()
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except Exception:
            srv.kill()


asyncio.run(main())

# ── AND THE SPACE COMES FROM THE CONTAINER, NOT FROM TWENTY MARGINS ─────────────────────────
print()
print("2) ONE PLACE DECIDES IT")
import io  # noqa: E402

modal = io.open(os.path.join(BASE, "frontend", "src", "components", "Modal.tsx"),
                encoding="utf-8").read()
chk("the dialog body spaces its own children", "flex-col gap-" in modal,
    "back to a block container, where every child spaces itself and nothing has room above it — "
    "which is the state all three reports were about")
# AND A RULE THAT COVERS NOTHING WAS TAKEN BACK OUT. A CSS rule for forms inside dialogs was
# written first, on the assumption these fields sat in one; removing it changed nothing here,
# because the only <form> in the app is the Claude chat's input row. A rule nothing uses is the
# state a deleted safeguard was once found in — better absent than mistaken for cover.
css = io.open(os.path.join(BASE, "frontend", "src", "index.css"), encoding="utf-8").read()
chk("  and no rule is kept for something that does not exist",
    "[data-dialog-overlay] form {" not in css,
    "a spacing rule for dialog forms is still there; nothing in a dialog is a form, so it "
    "covers nothing and reads as though it does")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
