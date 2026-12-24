"""The interface fits — measured, per window size, per state, with the tray button REAL.

WHY THIS SUITE EXISTS, 2026-08-22, after three fit bugs shipped in one day: a header pill
that grew past the window's right edge during a run, a tray button lost below the fold at
1080p, and a "pinned" footer that floated mid-air with a divider showing through it. Each
one lived in a place the screenshots of the day never measured: a state (credits expanded,
Edit Verification on) or an element the harness silently lacked — MinimizeToTrayButton
renders nothing outside the desktop shell, so every previous fit check ran WITHOUT the one
element that kept breaking. The owner's instruction stands verbatim: "spend a lot of time
making sure everything fits UI wise in all different aspect ratios and resolutions and
actually do it correctly this time."

So this drives the real interface at TEN window sizes — 16:9 laptops up to 4K, 16:10,
ultrawide, and the half-snapped windows the owner actually works in — times THREE states
(default, Edit Verification on, credits expanded), with the desktop shell faked so the
tray button exists, and asserts NUMBERS:

  * no horizontal scrolling, page or sidebar;
  * the tray button is visible, entirely inside the window, UNOBSTRUCTED at its centre
    (elementFromPoint — this is the check that catches "a line running through it"), and
    within arm's reach of the sidebar's bottom edge when the column fits;
  * the header pill stays inside the window and never overlaps Reset / Start Run;
  * every sidebar section heading is inside the window;
  * the main column's own controls (Add Models, the run-log buttons) stay reachable.
"""

import asyncio
import json
import os
import sys
import threading

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(BASE, "test-results", "uifits")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import environment_config as env_cfg                                   # noqa: E402
import server                                                          # noqa: E402
import server_state                                                    # noqa: E402

PORT = 8808
PREFS = os.path.join(SCRATCH, "ui_prefs_fit.json")
CATALOG = os.path.join(SCRATCH, "models_fit.json")
prefs = json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8"))
prefs["animationsEnabled"] = False           # measuring geometry, not motion
json.dump(prefs, open(PREFS, "w", encoding="utf-8"))
data = json.load(open(env_cfg.models_file_path(), encoding="utf-8"))
models = [m for m in data.get("models", []) if not m.get("hidden")]
for i, m in enumerate(models):
    m["active"] = i < 70
data["models"] = models
json.dump(data, open(CATALOG, "w", encoding="utf-8"))
env_cfg.models_file_path = lambda *a, **k: CATALOG
server_state._UI_PREFS = PREFS
server.PORT = PORT

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


# The owner's real windows: full screens from small laptop to 4K, 16:10, ultrawide,
# and the half-snapped shapes that exposed the header pill (1054 wide) and the short
# 150%-scaled snap that exposed the clipped main column (688 tall).
SIZES = [
    (1280, 720), (1366, 768), (1536, 864), (1920, 1080), (1920, 1200),
    (2560, 1440), (3440, 1440), (3840, 2160),
    (960, 1040), (1054, 1140), (1280, 688),
]

MEASURE_JS = r"""() => {
  const doc = document.documentElement;
  const vis = el => el && el.offsetParent !== null;
  const out = {violations: []};
  const V = (rule, detail) => out.violations.push(rule + ': ' + detail);

  if (doc.scrollWidth > doc.clientWidth + 1)
    V('page scrolls sideways', doc.scrollWidth + ' > ' + doc.clientWidth);

  const sb = document.querySelector('[data-sidebar]');
  if (sb) {
    // VISIBLE geometry only: scrollWidth counts the opacity-0 hover bubbles that
    // legitimately occupy layout, so it cries wolf on every cell. A defect is an
    // element someone can SEE crossing the sidebar's right edge.
    const sbr = sb.getBoundingClientRect();
    for (const el of sb.querySelectorAll('button, span, input, [class*="label" i], div[class*="rounded-full"], [aria-label]')) {
      if (!vis(el)) continue;
      if (getComputedStyle(el).opacity === '0') continue;
      const r = el.getBoundingClientRect();
      // dots and icon-only controls carry no text — a clipped STATUS dot is exactly
      // the 1080p complaint (owner screenshot, 2026-08-22 18:11), so width alone counts.
      if (r.width && r.right > sbr.right + 2)
        V('sidebar content crosses its right edge',
          (el.textContent || '').trim().slice(0, 24) + ' +' + Math.round(r.right - sbr.right) + 'px');
    }
    // every section heading inside the window
    for (const h of sb.querySelectorAll('div')) {
      const t = (h.textContent || '').trim();
      if (!/^(RUN CONTROLS|QUICK GROUPS|STATUS|EDIT VERIFICATION|ENVIRONMENTS|SCHEDULED RUNS|CLAUDE|SLACK)/i.test(t)) continue;
      if (h.children.length > 3) continue;
      const r = h.getBoundingClientRect();
      if (r.width && (r.right > innerWidth + 1 || r.left < -1))
        V('sidebar heading outside window', t.slice(0, 18));
    }

    // THE TRAY BUTTON — the element the old harness never had.
    const tray = Array.from(sb.querySelectorAll('button'))
      .find(b => /minimize to tray/i.test(b.textContent || ''));
    const sbScrolls = sb.scrollHeight > sb.clientHeight + 1;
    if (!tray) {
      V('tray button missing', 'shell fake not honoured or button dropped');
    } else if (!vis(tray)) {
      V('tray button invisible', 'display/none in this state');
    } else {
      const r = tray.getBoundingClientRect();
      if (r.bottom > innerHeight + 1) {
        // Below the fold is acceptable ONLY when the column genuinely overflows —
        // then it is reachable by scrolling, and the ladder should have compacted.
        if (!sbScrolls) V('tray button below the window', Math.round(r.bottom) + ' > ' + innerHeight);
      } else {
        if (r.right > innerWidth + 1 || r.left < -1)
          V('tray button clipped horizontally', Math.round(r.left) + '..' + Math.round(r.right));
        // Nothing may sit on top of it — the "line running through it" check.
        const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        if (!(hit && (hit === tray || tray.contains(hit))))
          V('tray button obstructed at centre', hit ? (hit.tagName + '.' + String(hit.className).slice(0, 30)) : 'nothing');
        // EQUAL SPACING IS THE OWNER'S SPEC (2026-08-22): "I want all of these fields
        // and buttons to be equally centered from each other both horizontally and
        // vertically." Measure the actual gaps between consecutive sections: they must
        // agree with each other, and the space under the tray button must not exceed
        // the uniform gap itself — a giant pocket anywhere is a failing build.
        if (!sbScrolls) {
          const kids = [...sb.children].filter(k => k.getBoundingClientRect().height > 0);
          const gaps = [];
          for (let i = 1; i < kids.length; i++) {
            const prev = kids[i - 1].getBoundingClientRect();
            const cur = kids[i].getBoundingClientRect();
            const g = cur.top - prev.bottom;
            if (g >= 0) gaps.push(g);
          }
          if (gaps.length > 3) {
            const mx = Math.max(...gaps), mn = Math.min(...gaps);
            if (mx - mn > Math.max(10, mx * 0.35))
              V('sidebar gaps are not equal', Math.round(mn) + '..' + Math.round(mx) + 'px');
            const below = sb.getBoundingClientRect().bottom - r.bottom;
            if (below > Math.max(40, mx * 1.25))
              V('void under the tray button exceeds the uniform gap',
                Math.round(below) + 'px vs gaps of ~' + Math.round(mx) + 'px');
            if (below < -1) V('tray button clipped at the bottom', Math.round(below) + 'px past the edge');
          }
        }
      }
    }
  } else {
    V('sidebar missing', 'data-sidebar not found');
  }

  // THE HEADER PILL vs its neighbours.
  const pill = document.querySelector('.hd-center-box');
  if (pill && vis(pill)) {
    const pr = pill.getBoundingClientRect();
    if (pr.right > innerWidth + 1) V('header pill past right edge', Math.round(pr.right) + ' > ' + innerWidth);
    if (pr.left < -1) V('header pill past left edge', Math.round(pr.left));
    for (const b of document.querySelectorAll('button')) {
      const t = (b.textContent || '').trim();
      if (!vis(b) || !(t === 'Reset' || /^Start Run/.test(t) || t === 'Cancel' || t === 'Stop')) continue;
      if (pill.contains(b)) continue;
      const br = b.getBoundingClientRect();
      const overlap = !(pr.right <= br.left + 1 || br.right <= pr.left + 1 ||
                        pr.bottom <= br.top + 1 || br.bottom <= pr.top + 1);
      if (overlap) V('header pill overlaps a control', t);
    }
  }

  // The main column's own reachable controls.
  for (const label of ['Add Models to Queue']) {
    const b = Array.from(document.querySelectorAll('button, [role="button"], div'))
      .find(el => vis(el) && (el.textContent || '').trim().startsWith(label) && el.children.length < 6);
    if (b) {
      const r = b.getBoundingClientRect();
      if (r.bottom > innerHeight + 1) V('main control below the window', label);
    }
  }
  return out;
}"""


async def drive():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        for (w, h) in SIZES:
            page = await browser.new_page(viewport={"width": w, "height": h})
            await page.add_init_script(
                "localStorage.setItem('otoy_welcomed','1');"
                "window.__TAURI_INTERNALS__ = {invoke: async () => null};")
            await page.goto(f"http://127.0.0.1:{PORT}/_ui/index.html",
                            wait_until="domcontentloaded")
            await page.wait_for_timeout(2600)
            for name in ("Got it", "Close"):
                try:
                    await page.get_by_role("button", name=name).first.click(timeout=800)
                    await page.wait_for_timeout(300)
                except Exception:
                    pass

            async def measure(state, page=page, w=w, h=h):   # bind loop vars (B023)
                # Dismiss any dialog RIGHT before measuring — at 4K the welcome/run
                # popups can mount after the one-time dismissal above, and a backdrop
                # over the tray button is then a harness artifact, not a defect.
                for _ in range(2):
                    try:
                        gone = await page.evaluate('''() => {
                            const dlg = document.querySelector('[role="dialog"]');
                            if (!dlg || !dlg.offsetParent) return true;
                            const b = [...dlg.querySelectorAll('button')].find(x =>
                                /^(close|got it|ok)$/i.test((x.textContent || '').trim()));
                            if (b) b.click();
                            return false;
                        }''')
                        if gone:
                            break
                        await page.wait_for_timeout(400)
                    except Exception:
                        break
                await page.wait_for_timeout(900)   # let the spacing/placement settle
                got = await page.evaluate(MEASURE_JS)
                v = got.get("violations") or []
                chk(f"{w}x{h} [{state}] fits", not v, "; ".join(v)[:220])

            await measure("default")

            # Edit Verification ON adds rows to the Status Key — the state the owner's
            # first clipped-sidebar screenshot was in. SCOPED to that section: a bare
            # "On" matched the Claude row's switch first and unmounted the whole
            # Dashboard, which the first matrix run reported as "sidebar missing".
            try:
                await page.evaluate('''() => {
                    const sb = document.querySelector('[data-sidebar]');
                    const heads = [...sb.querySelectorAll('div')];
                    const h = heads.find(d => /edit verification/i.test(d.textContent || '')
                                              && d.children.length < 4);
                    if (!h) return;
                    let p = h.parentElement;
                    for (let k = 0; k < 4 && p; k++) {
                        const on = [...p.querySelectorAll('button')]
                            .find(b => (b.textContent || '').trim() === 'On');
                        if (on) { on.click(); return; }
                        p = p.parentElement;
                    }
                }''')
            except Exception:
                pass
            # The toggle opens its cost-warning dialog by design — a person reads it
            # and closes it; the measurement happens on the settled page after.
            await page.wait_for_timeout(500)
            for _ in range(2):
                try:
                    await page.keyboard.press("Escape")
                    await page.wait_for_timeout(300)
                except Exception:
                    pass
            try:
                await page.evaluate('''() => {
                    for (const b of document.querySelectorAll('[role="dialog"] button')) {
                        const t = (b.textContent || '').trim().toLowerCase();
                        if (/^(ok|got it|close|turn on|confirm|yes)/.test(t)) { b.click(); return; }
                    }
                }''')
            except Exception:
                pass
            # PROVE the state engaged before measuring it. The first version measured
            # "edit-on" cells that were still in the default state — the toggle click had
            # silently failed — and passed 33/33 while the owner's real 1080p sidebar
            # clipped a STATUS dot in exactly that state. A state the harness cannot
            # verify is a state it has not measured.
            _edit_on = await page.evaluate("""() => {
                const sb = document.querySelector('[data-sidebar]');
                const h = [...sb.querySelectorAll('div')].find(d =>
                    /edit verification/i.test(d.textContent || '') && d.children.length < 4);
                let p = h && h.parentElement;
                for (let k = 0; k < 4 && p; k++) {
                    const on = [...p.querySelectorAll('button')]
                        .find(b => (b.textContent || '').trim() === 'On');
                    if (on) return /accent|active|glow/.test(String(on.className));
                    p = p.parentElement;
                }
                return false;
            }""")
            chk(f"{w}x{h} edit-verification actually engaged", bool(_edit_on),
                "the toggle click silently failed — an unmeasured state is how the "
                "owner's clipped STATUS dot got past 33 green cells")
            await measure("edit-on")

            # Credits expanded is what a RUN does to the header pill.
            try:
                await page.evaluate("""() => {
                    const b = [...document.querySelectorAll('button')].find(
                        x => (x.dataset.tip || '').toLowerCase().includes('cost')
                          || (x.dataset.tip || '').toLowerCase().includes('credits panel'));
                    if (b) b.click();
                }""")
            except Exception:
                pass
            await measure("credits-open")
            await page.close()
        await browser.close()


threading.Thread(target=server.run, daemon=True).start()
import time                                                            # noqa: E402
time.sleep(2)
asyncio.run(drive())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
