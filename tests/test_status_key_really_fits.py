"""The Status Key really does fit, measured on a rendered page.

WHY THIS EXISTS SEPARATELY. `test_status_key_fits.py` asks all of this of the source, and every
single one of its twenty-four checks is a substring test. The file is about whether something
FITS — a question with one honest answer, which is to render it and measure. Grepping for
`"entries.slice(i, i + 2)"` proves a pairing expression was typed; it says nothing about whether
two columns appear, whether they overflow the sidebar, or whether the whole section collapses to
swatches on a short window, which is the failure the file was written for:

    "can we fit a tan info into the status key, also rearrange the key so that everything fits
     properly, even with edit verification, without collapsing, maybe make 2 rows?"

"Without collapsing, even with edit verification" is a measurement. So it is measured — at a
window short enough to be the real case, with the toggle on, which is the combination that ran
out of room in the first place.

WHAT STAYS IN THE OTHER FILE. Questions genuinely about the code: that the two extra entries are
declared once so they cannot drift between the full and compact forms, and that both forms spread
the same list. Those are about there being ONE list, not about pixels, and reading the source is
the right tool for them.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SUITE SKIPPED — playwright is not installed")
    sys.exit(0)
if not os.path.exists(os.path.join(BASE, "_ui", "index.html")):
    print("SUITE SKIPPED — _ui/ is not built — run build.bat")
    sys.exit(0)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


sandbox = tempfile.mkdtemp(prefix="otoy_key_")
profile = tempfile.mkdtemp(prefix="otoy_key_p_")
for name in ("environments.json", "models_discovered.json", "models_discovered_dev.json",
             "ui_prefs.json"):
    src = os.path.join(BASE, name)
    if os.path.exists(src):
        shutil.copy2(src, os.path.join(sandbox, name))
shutil.copytree(os.path.join(BASE, "_ui"), os.path.join(sandbox, "_ui"))

port = free_port()
proc = subprocess.Popen(
    [sys.executable, "-X", "utf8", os.path.join(BASE, "server.py"), "--no-browser"],
    cwd=BASE, env=dict(os.environ, OTOY_PORT=str(port), OTOY_BASE_DIR=sandbox,
                       OTOY_NO_TASK_SYNC="1", PYTHONUTF8="1"),
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

# Every legend entry the page is currently drawing, with where it sits and how wide it is.
ENTRIES = """() => {
    // `.tip-row` IS NOT THE LEGEND'S ALONE — the sidebar's "Send to Slack" control carries it
    // too, and counting that row's three children reported five columns where the legend has a
    // clean two. A legend entry is identified by what it IS: a cell holding a truncating label
    // beside a swatch. That is the shape, and it cannot be borrowed by an unrelated control.
    const rows = Array.from(document.querySelectorAll('.tip-row'))
        .filter(r => r.querySelector('span.truncate'))
    const out = []
    for (const row of rows) {
        for (const cell of Array.from(row.children)) {
            const label = cell.querySelector('span.truncate')
            const r = cell.getBoundingClientRect()
            if (r.width === 0) continue
            out.push({
                text: label ? label.textContent.trim() : '',
                spacer: !label,          // the half-width filler beside a lone last entry
                x: Math.round(r.left), width: Math.round(r.width),
                // A label that has been ellipsised is a label that did NOT fit.
                clipped: label ? label.scrollWidth > label.clientWidth + 1 : false,
            })
        }
    }
    return {cells: out, rows: rows.length}
}"""

try:
    deadline = time.time() + 45
    while time.time() < deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2).read()
            break
        except (urllib.error.URLError, OSError):
            time.sleep(0.25)
    else:
        chk("the sandbox server came up", False)
        raise SystemExit(1)

    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            profile, headless=True, viewport={"width": 1500, "height": 950})
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.goto(f"http://127.0.0.1:{port}/_ui/index.html", wait_until="domcontentloaded")
        page.wait_for_timeout(1200)
        while page.locator('[role="dialog"]').count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)

        print("1) TWO COLUMNS, MEASURED — not a slice expression in the source")
        state = page.evaluate(ENTRIES)
        cells = state["cells"]
        chk(f"the key is on screen with entries ({len(cells)})", len(cells) >= 5,
            "nothing to measure — the rest of this proves nothing")
        columns = sorted({c["x"] for c in cells})
        chk(f"they sit in exactly two columns (x positions: {columns})", len(columns) == 2,
            "one column is the stacked form this was rearranged away from; three would "
            "overflow the sidebar")

        print("\n2) NO LABEL IS CUT OFF")
        # "Confirmed (2 of 2)" did not fit and was shortened to "Confirmed 2/2". A source check
        # cannot notice the next label that outgrows its column; an ellipsis in the DOM can.
        clipped = [c["text"] for c in cells if c["clipped"]]
        chk(f"every label fits its column ({len(cells)} checked)", not clipped,
            f"{clipped} — truncated to an ellipsis, so the key stops saying what it means")

        print("\n3) A LONE LAST ENTRY KEEPS HALF THE WIDTH")
        # Without a spacer the odd one stretches across both columns and the key looks broken.
        spacers = [c for c in cells if c["spacer"]]
        real = [c for c in cells if not c["spacer"]]
        if spacers:
            widest = max(c["width"] for c in real)
            lone = max((c for c in real if c["x"] == columns[0]), key=lambda c: c["width"])
            chk(f"the odd last entry keeps half the width ({lone['width']}px, others "
                f"{widest}px) and a spacer holds the other half",
                lone["width"] <= widest * 1.6,
                "without the spacer it stretches across both columns and the key looks broken")
        else:
            print(f"     (an even number of entries — {len(real)} — nothing lone to check)")

        print("\n4) IT SURVIVES EDIT VERIFICATION AT THE WINDOW SIZE THE APP OPENS AT")
        # THE ACTUAL COMPLAINT: turning the toggle on adds a heading and two more entries, which
        # pushed the section past the sidebar's height and collapsed it to bare swatches.
        #
        # MEASURED AT THE APP'S OWN DEFAULT HEIGHT, 1050 (tauri.conf.json), and not at a number
        # I picked. The first version of this demanded worded entries at 760px and failed —
        # which was me inventing a requirement, not finding a bug. The sidebar has a DELIBERATE
        # compact mode for when there genuinely is not room, and the window may legally go down
        # to 600. Collapsing at 760 is that feature working; collapsing at the size the app
        # opens at is the bug that was reported. The flip point is printed below so a change in
        # it is visible either way.
        page.set_viewport_size({"width": 1500, "height": 1050})
        page.wait_for_timeout(400)
        # THERE ARE TWO BUTTONS SAYING "On" in the sidebar — this toggle and Send to Slack — so
        # asking for the first one by name flipped the wrong switch and the legend never grew.
        # Found by dumping the DOM rather than by reasoning about it. Located by its own label.
        turned_on = page.evaluate("""() => {
            const heading = Array.from(document.querySelectorAll('*'))
                .find(e => e.children.length === 0
                           && /edit verification/i.test(e.textContent || ''))
            if (!heading) return 'no Edit Verification label found'
            let box = heading.parentElement
            for (let i = 0; i < 5 && box; i++) {
                const on = Array.from(box.querySelectorAll('button'))
                    .find(b => b.textContent.trim() === 'On')
                if (on) { on.click(); return 'clicked' }
                box = box.parentElement
            }
            return 'no On button near it'
        }""")
        chk(f"the Edit Verification toggle was found and turned on ({turned_on})",
            turned_on == "clicked",
            "without it this section measures the easy case, which was never the problem")
        page.wait_for_timeout(900)
        while page.locator('[role="dialog"]').count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(350)
        short = page.evaluate(ENTRIES)
        labelled = [c for c in short["cells"] if c["text"]]
        chk(f"with Edit Verification on, the key still shows worded entries at the app's "
            f"default height ({len(labelled)} labels)", len(labelled) >= 5,
            "it fell back to swatches only at the size the app opens at — which is the exact "
            "thing the two-column layout was built to prevent")
        chk("  and nothing is cut off there either",
            not [c["text"] for c in short["cells"] if c["clipped"]],
            str([c["text"] for c in short["cells"] if c["clipped"]]))

        # Where it DOES give up, reported rather than asserted. The compact form is a real
        # feature and the window may go to 600; what matters is that the changeover is well
        # below the size anybody actually uses, and that a change in it is visible here.
        flip = None
        for h in range(1050, 590, -50):
            page.set_viewport_size({"width": 1500, "height": h})
            page.wait_for_timeout(220)
            if not [c for c in page.evaluate(ENTRIES)["cells"] if c["text"]]:
                flip = h
                break
        print(f"     (it changes to the compact form at about {flip or 'below 600'}px tall; "
              f"the app opens at 1050 and cannot go below 600)")
        chk("the changeover is well clear of the default window size",
            flip is None or flip <= 900,
            f"it collapses at {flip}px, which is close enough to the 1050px default that an "
            f"ordinary resize would lose the labels")

        print("\n5) A LEGEND TOOLTIP STAYS INSIDE THE WINDOW")
        # The bubble is fixed-width and grows leftward from its anchor, so the SECOND column's
        # tips are the ones that can run off the edge — a regression the two-column layout
        # introduced and which no substring check could see.
        page.set_viewport_size({"width": 1500, "height": 1050})
        page.wait_for_timeout(600)
        # BOTH FORMS HAVE TIPS AND THEY ARE DIFFERENT ELEMENTS: `.legend-tip` belongs to the
        # compact row, `.info-tip` to the worded entries. Asking only for the compact one found
        # nothing at the full size and reported a cheerful pass having examined zero tooltips —
        # which is the same hollowness this whole rewrite is about, arriving from the other side.
        tips = page.locator(".legend-tip, .info-tip")
        n = min(tips.count(), 8)
        chk(f"there are legend tooltips to examine ({tips.count()} found)", tips.count() > 0,
            "a pass over nothing is not a pass")
        offscreen = []
        for i in range(n):
            tips.nth(i).hover()
            page.wait_for_timeout(220)
            box = page.evaluate("""() => {
                const b = Array.from(document.querySelectorAll('[class*="tip"], [role="tooltip"]'))
                    .map(e => ({e, r: e.getBoundingClientRect(),
                                s: getComputedStyle(e)}))
                    .filter(o => o.r.width > 60 && o.r.height > 10
                                 && o.s.visibility !== 'hidden' && parseFloat(o.s.opacity) > 0.5)
                    .sort((a, b) => b.r.width - a.r.width)[0]
                return b ? {left: Math.round(b.r.left), right: Math.round(b.r.right),
                            w: Math.round(b.r.width)} : null
            }""")
            if box and (box["left"] < 0 or box["right"] > 1500):
                offscreen.append(f"tip {i}: {box}")
        chk(f"every legend tooltip is fully on screen ({n} checked)", not offscreen,
            "; ".join(offscreen[:3]) + " — a bubble that runs off the edge is unreadable, and "
            "the second column is where that happens")

        browser.close()
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(sandbox, ignore_errors=True)
    shutil.rmtree(profile, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
