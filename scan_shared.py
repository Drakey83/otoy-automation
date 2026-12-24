"""The primitives BOTH scanners share — extracted so they can stop drifting apart.

discover_models.py and sync_popular_favorites.py grew as siblings: the progress writer
and the pinned-favorites scrape were written twice and had already diverged in comments
and small behaviours while doing the same job (E6 in the defect ledger: 27% of the sync
file was a copy of the discovery file). One home each now; where the two callers
genuinely differ, the difference is a PARAMETER here rather than a second copy there.

The favourites scrape below is the sync file's implementation MOVED VERBATIM — it was
the superset (it also proves it reached the end of the favourites cluster, which is what
lets a genuine zero be a real answer) — with its three caller-specific pieces turned
into parameters: the opening navigation, the stop check, and the end-marker now being
RETURNED instead of stashed on the function object.

A leaf on purpose: imports the slot-boundary macros and nothing of the engine, so both
top-level scripts (which import otoy_automation and therefore sit above it) can depend
on this without a cycle.
"""

import json
import os

from oa_slot_boundary import with_slot_stop
import environment_config as _env_cfg

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_SCAN_PROGRESS_FILE = os.path.join(BASE_DIR, "scan_progress.json")


def write_progress(**fields):
    """Best-effort live status for the dashboard's ScanProgressBar.

    Read the existing file (server.py already wrote the initial kind/label/phase before
    launching the scanner), merge in whatever fields changed, write back. Never allowed
    to break the actual scan — any failure here is silently swallowed.

    torn-read-ok: this file is the progress bar's current position and nothing else.
    server.py rewrites it from scratch at the start of every scan, so there is no older
    state a fresh write could destroy."""
    try:
        if os.path.exists(_SCAN_PROGRESS_FILE):
            with open(_SCAN_PROGRESS_FILE, encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = {}
        data.update(fields)
        _env_cfg.atomic_write_json(_SCAN_PROGRESS_FILE, data, indent=None)
    except Exception:
        pass


async def collect_pinned_favorites(page, base_url, stop_requested, goto_first=False):
    """ONE-dialog favorited scrape (replaces the 8 per-page star scrapes). Opens
    the picker, selects the 'All' TYPE filter, then clicks the 'Pin favorites to
    the top of the list' control so every favorite floats to the top — we only
    scroll the short favorites cluster, not the whole ~950-model list. Reads the
    favorited names (a lit star = aria-label 'Remove from favorites'), stopping
    once the favorites run out.

    Returns (favorited_set_or_None, saw_the_end). None means the scrape failed and
    the caller should fall back; saw_the_end says whether an unlit star proved the
    pinned cluster genuinely ended — with favourites pinned to the top, the first
    'Add to favorites' star on screen means every favourite is already above it,
    which is what lets a complete set of NOTHING be a real answer rather than a
    failed scroll."""
    saw_the_end = False
    try:
        if goto_first:
            try:
                await page.goto(f"{base_url}/text-to-image", wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass
            await page.wait_for_timeout(1200)
        for _ in range(20):
            if stop_requested():
                return None, saw_the_end
            if await page.evaluate("""() => !!Array.from(document.querySelectorAll('button'))
                    .find(b => (b.getAttribute('aria-label')||'').includes('Selected model'))"""):
                break
            await page.wait_for_timeout(400)
        if not await page.evaluate("""() => { const b = Array.from(document.querySelectorAll('button'))
                .find(b => (b.getAttribute('aria-label')||'').includes('Selected model'));
                if (b) { b.click(); return true; } return false; }"""):
            return None, saw_the_end
        await page.wait_for_timeout(700)
        await page.evaluate("""() => { const b = Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label')||'').startsWith('All models')); if (b) b.click(); }""")
        await page.wait_for_timeout(300)
        # "All" TYPE filter → every type in one list.
        try:
            dd = page.locator('button[aria-label="Input type filter"]')
            if await dd.is_visible(timeout=2000):
                await dd.click(timeout=3000)
                await page.wait_for_timeout(400)
                await page.evaluate(r"""() => {
                    const dd = Array.from(document.querySelectorAll('[role="listbox"],[role="menu"]'))
                        .find(el => /All\s*\d/.test(el.textContent || ''));
                    if (!dd) return;
                    const opt = Array.from(dd.querySelectorAll('[role="option"],[role="menuitem"]'))
                        .find(e => /^All\s*\d+$/.test((e.textContent || '').trim()));
                    if (opt) opt.click();
                }""")
                await page.wait_for_timeout(500)
        except Exception:
            pass
        await page.evaluate("""() => { const i = document.querySelector('[role="dialog"] input[placeholder*="Search models"]');
            if (i) { i.value=''; i.dispatchEvent(new Event('input', {bubbles: true})); } }""")
        await page.wait_for_timeout(300)
        # PIN FAVORITES TO TOP — the key to a short scrape (user's tip).
        pinned = await page.evaluate("""() => {
            const el = document.querySelector('[aria-label="Pin favorites to the top of the list"]');
            if (el) { el.click(); return true; } return false;
        }""")
        await page.wait_for_timeout(700)
        print(f"  Favorites pinned to top: {pinned}; reading favorited cluster...", flush=True)
        # Scroll from the top; favorites are clustered, so stop once several
        # steps pass with no new favorited (we've scrolled past the cluster).
        fav = set()
        dry = 0
        for _ in range(80):
            if stop_requested():
                break
            step = await page.evaluate(with_slot_stop("""() => {
                VIS_DECL
                const d = document.querySelector('[role="dialog"]');
                if (!d) return {fav: [], atBottom: true};
                const root = d.querySelector('[data-radix-scroll-area-viewport]') || d;
                const names = [];
                for (const b of root.querySelectorAll('button')) {
                    if (!vis(b) || b.getAttribute('aria-label')) continue;
                    const t = (b.innerText || '').trim().split('\\n')[0].trim();
                    if (t && t.length > 1 && t.length < 100) {
                        const r = b.getBoundingClientRect();
                        names.push({t, cy: r.top + r.height / 2});
                    }
                }
                // UNLIT STARS ARE THE PROOF THAT THE CLUSTER ENDED, and the reason this
                // can now report a genuine zero. Favourites are pinned to the top, so the
                // moment an "Add to favorites" star is on screen every favourite is already
                // above it — whether that is six of them or none at all.
                let unlit = 0;
                for (const u of root.querySelectorAll('button[aria-label="Add to favorites"]')) {
                    if (vis(u)) unlit++;
                }
                const fav = [];
                for (const s of root.querySelectorAll('button[aria-label="Remove from favorites"]')) {
                    if (!vis(s)) continue;
                    const r = s.getBoundingClientRect(); const scy = r.top + r.height / 2;
                    let best = null, bd = 1e9;
                    for (const n of names) { const dd = Math.abs(n.cy - scy); if (dd < bd) { bd = dd; best = n; } }
                    if (best && bd < 40) fav.push(best.t);
                }
                const atBottom = root.scrollTop + root.clientHeight >= root.scrollHeight - 6;
                root.scrollTop += 500;
                return {fav, unlit, atBottom};
            }"""))
            before = len(fav)
            if step.get("unlit"):
                saw_the_end = True
            for n in step.get("fav", []):
                fav.add(n)
            await page.wait_for_timeout(75)
            if len(fav) == before:
                dry += 1
                # 6 consecutive steps with no new favorite = past the pinned
                # cluster. (Not on atBottom alone — a short favorites list never
                # reaches the bottom of the full model list.)
                if dry >= 6:
                    break
            else:
                dry = 0
            if step.get("atBottom"):
                break
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        await page.wait_for_timeout(200)
        print(f"  [Favorites] one-dialog scrape: {len(fav)} favorited"
              f"{'' if saw_the_end else ' (did NOT reach the end of the favourites — treating as incomplete)'}")
        return fav, saw_the_end
    except Exception as e:
        print(f"  [Favorites] one-dialog scrape failed ({e}) — DOM fallback")
        return None, saw_the_end
