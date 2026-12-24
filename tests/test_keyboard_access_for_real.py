"""The interface really can be operated without a mouse — asked of a running page.

WHY THERE ARE TWO OF THESE. `test_keyboard_access.py` reads the source and says so in its own
docstring: "it proves the mechanisms are wired, not that a real tab order is sensible". That is
an honest limit and it is also the whole problem. Every one of its claims is about something a
browser decides:

  * `":focus-visible" in CSS` proves a rule was typed. It cannot see that the ring is drawn in a
    colour indistinguishable from the panel, that a later rule overrides it, or that the element
    it targets is never focused.
  * `"Escape" in code` proves the word appears. This project has already shipped Escape handling
    that never ran once — both pickers had it, correct and unreachable, because the dialog took
    the key first in the capture phase.
  * `"focus()" in code` proves a call exists somewhere, not that focus lands anywhere useful.
  * `group-focus-within:opacity-100` proves a class name is present, not that a keyboard can
    reach the control or that anything becomes visible when it does.

So this asks the page instead: press the keys, read what the browser computed, look at where
focus actually went. The source-reading file keeps the checks that ARE about source — how widely
a rule is applied, how many files share the dialog — because those are questions about the code,
not about the running app.

THE HOVER-ONLY RULE IS THE ONE THAT MATTERS MOST and the one a source check is weakest at. A
control revealed only by `group-hover` is invisible to a keyboard: tabbing to something invisible
is worse than the control not existing. The only way to know is to put focus on it and read its
opacity.
"""
import json
import os
import re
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


sandbox = tempfile.mkdtemp(prefix="otoy_kbd2_")
profile = tempfile.mkdtemp(prefix="otoy_kbd2_p_")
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

# What the browser computed for whatever currently has focus, and whether any of it is visible.
FOCUS_STATE = """() => {
    const a = document.activeElement
    if (!a || a === document.body) return {none: true}
    const s = getComputedStyle(a)
    const r = a.getBoundingClientRect()
    return {
        tag: a.tagName,
        label: a.getAttribute('aria-label') || a.id || (a.textContent || '').trim().slice(0, 28),
        outlineWidth: parseFloat(s.outlineWidth) || 0,
        outlineStyle: s.outlineStyle,
        boxShadow: s.boxShadow,
        opacity: parseFloat(s.opacity),
        visible: r.width > 0 && r.height > 0 && s.visibility !== 'hidden',
        inDialog: !!a.closest('[role="dialog"]'),
    }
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

        print("1) TABBING SHOWS A RING THAT CAN ACTUALLY BE SEEN")
        # "IS THERE A RING" IS THE WRONG QUESTION, and the first version of this asked it. When
        # the app's own focus-visible rule was deleted as a test, this still passed — because
        # Chromium draws its OWN default outline and something was therefore always present. The
        # check proved the browser has a fallback, which was never in doubt.
        #
        # The reason the app defines its own ring is that the default is a dark blue-black, which
        # against these dark panels is very nearly invisible. So the property worth asserting is
        # CONTRAST: whatever ring is drawn has to stand out from the surface behind it. That is
        # the thing a keyboard user needs, it is measurable, and a deleted rule fails it.
        RING = """() => {
            const a = document.activeElement
            if (!a || a === document.body) return null
            const s = getComputedStyle(a)
            // EVERY LAYER, NOT THE FIRST ONE. The ring here is two box-shadows: a dark 1px
            // separator so it reads against a light surface, then the bright cyan 3px ring
            // itself. Taking the first colour found picks the dark separator, measures it
            // against a dark panel, and reports 1.06:1 — which is how the first version of this
            // check confidently accused a perfectly visible ring of being invisible.
            const rings = []
            if (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) {
                rings.push(s.outlineColor)
            }
            if (s.boxShadow && s.boxShadow !== 'none') {
                for (const m of s.boxShadow.matchAll(/rgba?\\([^)]*\\)/g)) rings.push(m[0])
            }
            if (!rings.length) return {label: a.getAttribute('aria-label') || a.id || a.tagName,
                                       rings: []}
            // The first opaque background behind it — what the ring is seen against.
            let el = a, bg = null
            while (el && el !== document.documentElement) {
                const c = getComputedStyle(el).backgroundColor
                const m = c && c.match(/rgba?\\(([^)]+)\\)/)
                if (m) {
                    const p = m[1].split(',').map(x => parseFloat(x))
                    if (p.length < 4 || p[3] > 0.55) { bg = c; break }
                }
                el = el.parentElement
            }
            return {label: a.getAttribute('aria-label') || a.id || a.tagName,
                    rings, bg: bg || getComputedStyle(document.body).backgroundColor}
        }"""

        def rgb(text):
            m = re.match(r"rgba?\(([^)]+)\)", (text or "").strip())
            if not m:
                return None
            parts = [float(x) for x in m.group(1).split(",")]
            return tuple(parts[:3])

        def lum(c):
            def ch(v):
                v /= 255.0
                return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
            return 0.2126 * ch(c[0]) + 0.7152 * ch(c[1]) + 0.0722 * ch(c[2])

        def contrast(a, b):
            la, lb = lum(a), lum(b)
            hi, lo = max(la, lb), min(la, lb)
            return (hi + 0.05) / (lo + 0.05)

        seen, checked, faint, worst = [], 0, [], (99.0, "")
        for _ in range(14):
            page.keyboard.press("Tab")
            page.wait_for_timeout(45)
            st = page.evaluate(RING)
            if not st:
                continue
            checked += 1
            seen.append(str(st["label"])[:18])
            bg = rgb(st.get("bg"))
            layers = [rgb(c) for c in (st.get("rings") or [])]
            layers = [c for c in layers if c]
            if not layers or not bg:
                faint.append(f"{st['label']}: no ring at all")
                continue
            # A multi-layer ring is visible if ANY of its layers stands out — that is what the
            # dark-plus-bright pairing is for, so that one of the two always reads.
            r = max(contrast(c, bg) for c in layers)
            if r < worst[0]:
                worst = (r, str(st["label"])[:24])
            if r < 3.0:
                faint.append(f"{st['label']}: {r:.2f}:1")
        chk(f"the keyboard reaches real controls ({checked} of 14 presses landed on one)",
            checked >= 8, f"landed on: {seen}")
        chk(f"every focus ring stands out from what is behind it "
            f"(worst {worst[0]:.2f}:1 on {worst[1]})",
            checked > 0 and not faint,
            "; ".join(faint[:4]) + " — the browser's default ring is a dark blue-black and is "
            "very nearly invisible on these panels, which is the whole reason the app draws its "
            "own. A ring that is merely PRESENT is what the deleted-rule case also produces")

        print("\n2) A HOVER-REVEALED CONTROL APPEARS FOR THE KEYBOARD TOO")
        # THE ONE A SOURCE CHECK IS WEAKEST AT. `group-focus-within:opacity-100` in the class
        # list proves a name was typed; only focusing the thing shows whether it becomes visible.
        page.get_by_role("button", name="catalog").click()
        page.wait_for_selector('[role="button"][aria-pressed="false"]', timeout=25000)
        page.wait_for_timeout(700)
        page.locator('[role="button"][aria-pressed="false"]').first.click()
        page.wait_for_timeout(1200)
        page.get_by_role("button", name="dashboard").click()
        page.wait_for_timeout(1400)

        hidden_before = page.evaluate("""() => {
            const b = document.querySelector("[data-name] button[aria-label*='emove'], "
                    + "[data-name] button[title*='emove'], [data-name] .opacity-0")
            return b ? parseFloat(getComputedStyle(b).opacity) : null
        }""")
        revealed = page.evaluate("""() => {
            const b = document.querySelector("[data-name] button[aria-label*='emove'], "
                    + "[data-name] button[title*='emove'], [data-name] .opacity-0")
            if (!b) return null
            b.focus()
            return parseFloat(getComputedStyle(b).opacity)
        }""")
        if revealed is None:
            chk("a hover-revealed control was found on a queue card", False,
                "no card action button on screen — the rest of this section cannot run")
        else:
            chk(f"it is hidden at rest (opacity {hidden_before})", (hidden_before or 0) < 0.5)
            chk(f"and focusing it makes it visible (opacity {revealed})", revealed > 0.9,
                "invisible and focusable is worse than not existing — the keyboard stops on "
                "something nobody can see")

        print("\n3) A DIALOG BEHAVES LIKE ONE, WITH REAL KEYS")
        opener = "button[aria-label*='chedule'], button:has-text('Schedule')"
        page.locator(opener).first.click()
        page.wait_for_timeout(800)
        chk("it opened", page.locator('[role="dialog"]').count() >= 1)
        st = page.evaluate(FOCUS_STATE)
        chk(f"focus moved inside it (on {st.get('label', '')!r})", bool(st.get("inDialog")),
            "a dialog that opens without taking the keyboard leaves it on the page underneath")
        chk("it tells assistive tech it is modal",
            page.evaluate("() => !!document.querySelector('[role=\"dialog\"][aria-modal]')"))
        chk("and it is labelled by its own title",
            page.evaluate("""() => {
                const d = document.querySelector('[role="dialog"]')
                const id = d && d.getAttribute('aria-labelledby')
                return !!(id && document.getElementById(id)
                          && document.getElementById(id).textContent.trim())
            }"""),
            "aria-labelledby pointing at nothing is the same as no label at all")

        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        chk("Escape closes it", page.locator('[role="dialog"]').count() == 0,
            "this project has shipped Escape handling that never ran — the dialog took the key "
            "first, in the capture phase, and both pickers' own handlers were unreachable")
        back = page.evaluate("() => document.activeElement?.textContent?.trim().slice(0,24) ?? ''")
        chk(f"and the keyboard goes back where it came from ({back!r})", bool(back),
            "otherwise the next Tab restarts from the top of the page")

        print("\n4) MOTION IS OPTIONAL, AS THE BROWSER SEES IT")
        page.emulate_media(reduced_motion="reduce")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(1000)
        durations = page.evaluate("""() => {
            const out = []
            for (const el of Array.from(document.querySelectorAll('*')).slice(0, 900)) {
                const s = getComputedStyle(el)
                const d = parseFloat(s.animationDuration) || 0
                if (d > 0.15) out.push(`${el.tagName}.${(el.className || '').toString().slice(0,24)} ${s.animationDuration}`)
            }
            return out
        }""")
        chk(f"with reduced motion asked for, nothing keeps animating ({len(durations)} still do)",
            len(durations) == 0, "; ".join(durations[:3]))
        page.emulate_media(reduced_motion="no-preference")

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
