"""
Lightweight sync: reads Popular badge + Favorites star from model picker cards
and updates popular/favorited fields in the ACTIVE environment's own model
list. These badges are genuinely per-site — a model can be Popular on Dev but
not Beta-Prod — so this always targets whichever environment is currently
active, same as discover_models.py, and is also run automatically as part of
every environment-switch catch-up (see server.py's _switch_environment).

Launched automatically by "Sync Popular & Favorites" in the catalog, and
by every environment switch.
"""
import browser_session as _bsess
from oa_slot_boundary import with_slot_stop
import asyncio, json, os, sys
import no_console  # noqa: F401  (import applies it; stops helper subprocesses
                   #  flashing console windows - see the module docstring)
import environment_config as _env_cfg
from scan_shared import collect_pinned_favorites, write_progress as _shared_write_progress
# Import-guarded (behind `if __name__ == "__main__":`), verified safe/cheap
# elsewhere in this codebase (discover_models.py, backfill_model_costs.py
# both already do this) — reused here for refresh_balance_only().
import otoy_automation as _auto
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
from login_overlay import wait_until_signed_in
from login_overlay import _LOGIN_OVERLAY_JS
import tray_watch

BASE_URL      = _env_cfg.base_url()
BASE_DIR      = os.path.dirname(os.path.abspath(__file__))
OUT_FILE      = _env_cfg.models_file_path()
_ACTIVE_ENV_KEY = _env_cfg.get_active_environment_key()
_STOP_FLAG    = os.path.join(BASE_DIR, "stop_sync.flag")
_RUNNING_FLAG = os.path.join(BASE_DIR, "sync_running.flag")
_SCAN_PROGRESS_FILE = os.path.join(BASE_DIR, "scan_progress.json")

# _write_progress MOVED to scan_shared.write_progress (E6) — the two copies had
# already drifted in their comments while writing the same file the same way.
_write_progress = _shared_write_progress

_RESULT_FILE  = os.path.join(BASE_DIR, "sync_result.json")

KNOWN_PAGE_TYPES = [
    {"type": "T2I",  "url": "/text-to-image"},
    {"type": "I2I",  "url": "/image-to-image"},
    {"type": "T2V",  "url": "/text-to-video"},
    {"type": "I2V",  "url": "/image-to-video"},
    {"type": "V2V",  "url": "/video-to-video"},
    {"type": "I23D", "url": "/image-to-3d"},
    {"type": "T2A",  "url": "/text-to-audio"},
    {"type": "A2A",  "url": "/audio-to-audio"},
]

# Reads name + popular badge + favorited star + unpublished badge from all
# visible model picker cards. Works on all items in the DOM after scrolling
# (items stay mounted once loaded).
# Popular / Unpublished: any leaf text node inside the card button that says
# "popular" / "unpublished" respectively — same detection, different word.
# Favorited: lit-up star detected by yellow/amber computed fill on any SVG in the same row.
_READ_CARDS_JS = with_slot_stop("""() => {
    const d = document.querySelector('[role="dialog"]');
    if (!d) return [];
    const scrollVP = d.querySelector('[data-radix-scroll-area-viewport]');
    const root = scrollVP || d;
    const SKIP = new Set([
        'close','cancel','back','next','ok','done','submit','clear',
        'all models','favorites','featured','selected','search','load more',
        'text to image','image to image','text to video','image to video',
        'video to video','image to 3d','text to audio','audio to audio'
    ]);

    function isYellowAmber(fill) {
        // Tailwind yellow-400/500 and amber-400/500 — the gold "lit-up" star range.
        // Handles both rgb() (computed style) and hex (presentation attribute).
        if (!fill) return false;
        const hex = fill.match(/^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})/i);
        if (hex) {
            const [, r, g, b] = hex.map(s => parseInt(s, 16));
            return r > 200 && g > 120 && b < 75;
        }
        const rgb = fill.match(/rgb[a]?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/);
        if (rgb) {
            const [, r, g, b] = rgb.map(Number);
            return r > 200 && g > 120 && b < 75;
        }
        return false;
    }

    function starIsLit(starBtn) {
        // Check every way Chrome might expose the yellow star colour:
        //   1. computed CSS fill on the <svg> (resolves currentColor)
        //   2. computed CSS color on the <svg> (parent cascade for currentColor icons)
        //   3. computed CSS fill on the first child shape (<path>, <polygon>, …)
        //   4. fill presentation attribute directly on the shape
        const svg = starBtn.querySelector('svg');
        if (!svg) {
            // No SVG — icon is likely a Unicode glyph; fall back to label text
            return (starBtn.getAttribute('aria-label') || '').toLowerCase().includes('remove');
        }
        const cs = window.getComputedStyle(svg);
        if (isYellowAmber(cs.fill) || isYellowAmber(cs.color)) return true;
        const fp = svg.querySelector('path, polygon, circle, rect');
        if (fp) {
            const fps = window.getComputedStyle(fp);
            if (isYellowAmber(fps.fill) || isYellowAmber(fps.color)) return true;
            if (isYellowAmber(fp.getAttribute('fill'))) return true;
        }
        return false;
    }

    // ── Step 1: collect model-name buttons with their vertical centre ──────
    const SKIP_LABELS = new Set([...SKIP]);
    const seen = new Set();
    const nameItems = [];
    for (const btn of root.querySelectorAll('button')) {
        if (!VISIBLE(btn) || btn.getAttribute('aria-label')) continue;
        const name = (btn.innerText || '').trim().split('\\n')[0].trim();
        if (!name || name.length <= 3 || name.length >= 100
                || SKIP_LABELS.has(name.toLowerCase()) || seen.has(name)) continue;
        seen.add(name);
        const popular = Array.from(btn.querySelectorAll('*'))
            .some(el => el.children.length === 0
                && el.textContent.trim().toLowerCase() === 'popular');
        const unpublished = Array.from(btn.querySelectorAll('*'))
            .some(el => el.children.length === 0
                && el.textContent.trim().toLowerCase() === 'unpublished');
        const r = btn.getBoundingClientRect();
        nameItems.push({ name, popular, unpublished, cy: r.top + r.height / 2 });
    }

    // ── Step 2: collect all star buttons with their vertical centre ────────
    const starItems = Array.from(root.querySelectorAll('button[aria-label*="avorite"]'))
        .filter(b => VISIBLE(b))
        .map(b => {
            const r = b.getBoundingClientRect();
            return { btn: b, cy: r.top + r.height / 2 };
        });

    // ── Step 3: for each model, find the star on the same row (nearest cy) ─
    const results = [];
    for (const { name, popular, unpublished, cy } of nameItems) {
        let bestBtn = null, bestDist = Infinity;
        for (const { btn, cy: scy } of starItems) {
            const dist = Math.abs(scy - cy);
            if (dist < bestDist) { bestDist = dist; bestBtn = btn; }
        }
        // Accept the match only if it's on the same visual row (within 40 px)
        const favorited = bestBtn && bestDist < 40 ? starIsLit(bestBtn) : false;
        results.push({ name, popular, favorited, unpublished });
    }
    return results;
}""")


def _stop_requested():
    return os.path.exists(_STOP_FLAG)

def _clear_stop_flag():
    try: os.remove(_STOP_FLAG)
    except OSError: pass

def load_creds():
    # Only the active environment's needs_basic_auth flag matters here — dev
    # needs it, betaprod/prod never do. See environment_config.py.
    return _env_cfg.get_http_credentials(_ACTIVE_ENV_KEY)


async def _wait_interruptible(page, ms, step=300):
    remaining = ms
    while remaining > 0:
        if _stop_requested():
            return True
        chunk = min(step, remaining)
        await page.wait_for_timeout(chunk)
        remaining -= chunk
    return False


# Shared with the run and the scan — see oa_windows. The copy that used to live here had the
# saved-prefs half of the logic but not the tray half, so a sync started while the app is
# minimized dragged its own off-screen browser onto the visible monitor and stole focus.
from oa_windows import _apply_window_position as _shared_apply_window_position


async def _apply_window_position(page, ctx):
    await _shared_apply_window_position(page, ctx)


async def _load_api_flags(page):
    """popular + unpublished for EVERY model from ONE /api/models call. popular ==
    weight 100 (the site's curated set — verified: 76 ≈ the catalog's 75). Returns
    {name: {popular, unpublished}} or None (caller falls back to the DOM scrape).
    favorited is NOT here — /api/account/models is account-GLOBAL (175), not this
    env's ~50 — so it comes from the live picker (see _collect_all_favorited).

    Retries a few times before giving up to the DOM scrape: a single transient /
    slow / not-yet-authenticated response used to drop the whole run onto the
    fragile screen-scrape path. Same hardening discovery's _load_api_models got."""
    for _attempt in range(4):
        if _stop_requested():
            return None
        try:
            r = await page.request.get(f"{BASE_URL}/api/models?category=all", timeout=20000)
            if r.status == 200:
                data = await r.json()
                arr = data if isinstance(data, list) else (data.get("models") or data.get("data") or [])
                if arr:
                    flags = {}
                    for m in arr:
                        nm = m.get("name")
                        if nm:
                            flags[nm] = {"popular": m.get("weight") == 100,
                                         "unpublished": bool(m.get("unpublished"))}
                    pop = sum(1 for f in flags.values() if f["popular"])
                    unp = sum(1 for f in flags.values() if f["unpublished"])
                    print(f"  [API] {len(flags)} models — {pop} popular, {unp} unpublished")
                    return flags
                print(f"  [API] /api/models returned an empty list (attempt {_attempt+1}/4) — retrying")
            else:
                print(f"  [API] /api/models returned {r.status} (attempt {_attempt+1}/4) — retrying")
        except Exception as e:
            print(f"  [API] flags fetch failed (attempt {_attempt+1}/4: {e}) — retrying")
        await page.wait_for_timeout(1500 * (_attempt + 1))
    print("  [API] /api/models unavailable after retries — DOM fallback")
    return None


# WHY THERE IS NO API SHORTCUT HERE, recorded because it looks like there should be and two
# attempts were made at one.
#
# /api/account/models returns one record per favourite with a `favoritedAt` timestamp, which
# reads exactly like the authoritative list. It is not. Measured on dev as the app's own account
# on 20 August: that endpoint returned NINE records, dated February and July, while the picker
# showed ONE lit star and the person looking at the same page in the same account saw none.
#
# It is a HISTORICAL record that does not shrink when a favourite is removed. Gating on it would
# have made clearing a favourite permanently impossible — the exact bug being fixed, welded
# shut. That disagreement is worth reporting to the web team; it is not something to build on.
#
# The picker's own stars are the live truth, which is what the scrape below reads.


# _collect_all_favorited MOVED VERBATIM to scan_shared.collect_pinned_favorites (E6):
# it was one of two drifting copies of the same scrape. The goto, the stop check and
# the saw-the-end marker are parameters/return values there.


async def collect_card_data(page, page_type):
    """Open the model picker for page_type, scroll all cards, return list of {name, popular, favorited}."""
    try:
        await page.goto(f"{BASE_URL}{page_type['url']}", wait_until="domcontentloaded", timeout=30000)
    except Exception:
        pass
    if await _wait_interruptible(page, 1500):
        return []
    try:
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(150)
    except Exception:
        pass
    if _stop_requested():
        return []

    # Wait for the model picker button to appear
    for _ in range(20):
        if _stop_requested():
            return []
        ready = await page.evaluate("""() => !!Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label') || '').includes('Selected model'))""")
        if ready:
            break
        await page.wait_for_timeout(500)
    else:
        print(f"  Picker button never appeared — skipping {page_type['url']}")
        return []

    # Open picker
    opened = await page.evaluate("""() => {
        const btn = Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label') || '').includes('Selected model'));
        if (btn) { btn.click(); return true; }
        return false;
    }""")
    if not opened:
        return []
    if await _wait_interruptible(page, 800):
        await page.keyboard.press("Escape")
        return []

    # Switch to "All models" tab
    await page.evaluate("""() => {
        const btn = Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label') || '').startsWith('All models'));
        if (btn) btn.click();
    }""")
    if await _wait_interruptible(page, 300):
        await page.keyboard.press("Escape")
        return []

    # Clear any search input
    await page.evaluate("""() => {
        const inp = document.querySelector('[role="dialog"] input[placeholder*="Search models"]');
        if (inp) { inp.value = ''; inp.dispatchEvent(new Event('input', {bubbles: true})); }
    }""")
    if await _wait_interruptible(page, 400):
        await page.keyboard.press("Escape")
        return []

    # Scroll to load all cards into DOM
    print("  Scrolling to load all cards...", flush=True)
    prev_count = 0
    stable_ticks = 0
    for _ in range(80):
        if _stop_requested():
            break
        await page.evaluate("""() => {
            const vp = document.querySelector('[data-radix-scroll-area-viewport]');
            if (vp) vp.scrollTop += 800;
        }""")
        await page.wait_for_timeout(100)
        count = await page.evaluate(with_slot_stop("""() => {
            const d = document.querySelector('[role="dialog"]');
            if (!d) return 0;
            return Array.from(d.querySelectorAll('button'))
                .filter(b => VISIBLE(b) && !b.getAttribute('aria-label')
                    && b.innerText.trim().length > 2).length;
        }"""))
        if count > 0 and count == prev_count:
            stable_ticks += 1
            if stable_ticks >= 2:
                break
        else:
            stable_ticks = 0
        prev_count = count

    cards = []
    try:
        cards = await page.evaluate(_READ_CARDS_JS)
    except Exception as e:
        print(f"  Error reading cards: {e}")

    await page.keyboard.press("Escape")
    await page.wait_for_timeout(200)
    return cards


# WRITE WHAT THE SYNC FOUND, and only when it finished.
#
# A cancelled sync writes NOTHING. Half a sweep looks exactly like a complete one on disk —
# every model it never reached would read as "not popular, not favourited" — and the next thing
# to consult the catalog would act on that.
def _write_sync_results(cancelled, discovered, total_models, total_popular,
                        total_favorited, total_unpublished, total_updated):
    if not cancelled:
        from datetime import datetime
        discovered["last_sync"] = datetime.now().isoformat()
        # Atomic — same catalog, same "truncated reads as empty" hazard.
        _env_cfg.atomic_write_json(OUT_FILE, discovered)
        # ATOMIC, like the discovery twin of this file. It is a ONE-SHOT: the server
        # reads it once and deletes it in the same breath, so a torn read is not
        # retried later — it is the only chance to report what this sync found, and
        # a truncating write is the one thing that can lose a finished multi-hour
        # sweep's whole report.
        _env_cfg.atomic_write_json(_RESULT_FILE, {
            "popular":   total_popular,
            "favorited": total_favorited,
            "updated":   total_updated,
            "total":     total_models,
        })
        print(f"\n{'=' * 55}")
        print(f"  Done!  {total_popular} popular, {total_favorited} favorited, {total_unpublished} unpublished")
        print(f"  {total_updated} entries updated in catalog")
        print(f"{'=' * 55}")
    else:
        print(f"\n{'=' * 55}")
        print("  Sync cancelled.")
        print(f"{'=' * 55}")



# APPLY WHAT THE SITE'S OWN API SAID, when it answered.
#
# The API path is the fast one: a single request gives every model's popular / favourited /
# unpublished flags, where walking the pages costs a visit each. When it works, the flags are
# written straight onto the catalog and the page walk is skipped entirely.
def _apply_api_flags(used_api, discovered, api_flags, fav_set, _fav_reliable):
    total_popular = total_favorited = total_unpublished = total_updated = 0
    if used_api:
        _write_progress(detail="Applying popular/favorited/unpublished (API + pinned favorites)…")
        for m in discovered.get("models", []):
            nm = m.get("platform_name", m["name"])
            f = api_flags.get(nm)
            new_pop = f["popular"] if f else bool(m.get("popular"))
            new_unp = f["unpublished"] if f else bool(m.get("unpublished"))
            new_fav = (nm in fav_set) if _fav_reliable else bool(m.get("favorited"))
            if (bool(m.get("popular")) != new_pop or bool(m.get("favorited")) != new_fav
                    or bool(m.get("unpublished")) != new_unp):
                total_updated += 1
            m["popular"] = new_pop; m["favorited"] = new_fav; m["unpublished"] = new_unp
            if new_pop: total_popular += 1
            if new_fav: total_favorited += 1
            if new_unp: total_unpublished += 1
        print(f"  Applied via API+favorites: {total_popular} popular, {total_favorited} favorited, {total_unpublished} unpublished")
    # All four counts go back: the caller prints them and writes them into the
    # result file, and the page-walk path fills the same four when this one is
    # skipped — so both routes have to hand back the same shape.
    return total_popular, total_favorited, total_unpublished, total_updated



# THE SLOW PATH: walk every category page and read the flags off each one.
#
# Returns the four counts and whether it was cancelled. Only runs when the API path did not
# answer — one request there replaces a visit per category here, and the counts have to come
# back in the same shape from either route or the report says different things depending on
# which one happened to work.
#
# Cancelled mid-walk means the counts are PARTIAL, which is why that flag travels with them:
# writing partial counts as if complete would mark every category it never reached as having
# no popular or favourited models at all.
async def _walk_every_category_page(page, model_lookup, used_api, discovered, *,
                                    total_popular, total_favorited, total_unpublished,
                                    total_updated, cancelled):
    for cat_i, page_type in enumerate(KNOWN_PAGE_TYPES, 1):
        if used_api or cancelled:
            break   # fast path already populated everything
        if _stop_requested():
            print("\n⚠ Stop requested — shutting down sync gracefully.")
            _clear_stop_flag()
            cancelled = True
            break

        print(f"\n── {page_type['url']} ──")
        _write_progress(category_index=cat_i, category_label=page_type["url"].lstrip("/"),
                         detail=f"Reading Popular/Favorited badges on {page_type['url'].lstrip('/')}…")
        cards = await collect_card_data(page, page_type)

        if _stop_requested():
            _clear_stop_flag()
            cancelled = True
            break

        matched = 0
        for card in cards:
            key = (card["name"], page_type["type"])
            if key in model_lookup:
                m = model_lookup[key]
                if (m.get("popular") != card["popular"] or m.get("favorited") != card["favorited"]
                        or m.get("unpublished") != card["unpublished"]):
                    total_updated += 1
                m["popular"]     = card["popular"]
                m["favorited"]   = card["favorited"]
                m["unpublished"] = card["unpublished"]
                if card["popular"]:     total_popular     += 1
                if card["favorited"]:   total_favorited   += 1
                if card["unpublished"]: total_unpublished += 1
                matched += 1

        page_fav = [c["name"] for c in cards if c["favorited"]]
        print(f"  {len(cards)} cards read, {matched} matched — {len(page_fav)} favorited")
        if page_fav:
            sample = ", ".join(page_fav[:5])
            print(f"    ★ sample: {sample}{'...' if len(page_fav) > 5 else ''}")
        _write_progress(detail=f"{page_type['url'].lstrip('/')}: {matched} matched, {len(page_fav)} favorited")
    # THE COUNTS AND THE CANCEL FLAG TOGETHER. Cancelled mid-walk means these are
    # PARTIAL, and writing partial counts as if complete marks every category it
    # never reached as having no popular or favourited models at all.
    return (total_popular, total_favorited, total_unpublished, total_updated,
            cancelled)


def _favourites_scrape_looks_complete(models, fav_set, reached_the_end=False):
    """Is this favourites scrape trustworthy enough to write? Returns (reliable, rows_scraped).

    ROWS ON BOTH SIDES OF THE COMPARISON. The scrape returns distinct SITE names — one card per
    name — while the catalog holds a ROW per input type, and several rows share one site name.
    Comparing a name count against a row count compares different units: on the live catalog 9
    favourited rows collapse to 6 names, so a perfectly healthy scrape already looks like a
    third have vanished, and a genuinely bad one can slip under the trigger. Projecting the
    scrape onto rows first makes both sides mean the same thing.

    The discovery twin of this guard had the identical bug and was fixed hours earlier; this
    copy was missed, which is the argument for the guard living in one place — noted rather
    than done, because the two callers apply the result differently.

    Below five favourited rows it always reports reliable: there is no baseline worth judging
    against, and a user with two favourites must still be able to clear them.
    """
    if fav_set is None:
        return False, 0
    existing = sum(1 for m in models if m.get("favorited"))
    scraped_rows = sum(1 for m in models
                       if m.get("platform_name", m["name"]) in fav_set)
    # THE SITE'S OWN COUNT SETTLES IT, when we could read it.
    #
    # Everything below this is inference, and inference cannot tell "the user cleared their
    # favourites" from "the scroll missed them": both look like a collapse. Reported exactly
    # that way — six favourites unstarred on the site, sync run, app still showing six,
    # because clearing all six tripped the very guard meant to protect them.
    #
    # When the picker's own Favorites filter tells us how many there are, a scrape that found
    # that many is complete BY DEFINITION, and a zero it agrees with is a fact.
    # A SCRAPE THAT PROVED IT REACHED THE END IS COMPLETE, whatever it found.
    #
    # This is what lets a genuine clear-out through. Favourites are pinned to the top of the
    # picker, so once an UNLIT star is on screen every favourite is already above it. Reported:
    # six favourites removed on the site, sync run, app still showing six — because clearing
    # them all tripped the guard meant to protect them, and nothing could tell "you cleared
    # them" from "the scroll missed them". Seeing the end tells them apart.
    if reached_the_end:
        return True, scraped_rows
    reliable = not (existing >= 5 and scraped_rows < existing / 2)
    return reliable, scraped_rows


def _claim_the_running_flag_if_nobody_has_it():
    """Make a HAND-RUN sync visible to the app, without stealing an app-launched one's flag.

    Claimed only when nobody holds it. An app-launched sync runs inside a `cmd /c bat` whose
    PID the server stamped into the flag, and that parent outlives this process — overwriting
    it with our own PID is precisely the bug the catalogue scan had: this process exits first,
    so the flag's owner looks dead, it self-heals away, and the app cheerfully starts a second
    scan onto a browser profile this one is still holding.

    Running `python sync_popular_favorites.py` by hand now registers, shows up in the
    interface, and blocks a scan — which it silently did not do before.

    Releasing it is deliberately NOT this script's job either way; see the note at the end of
    main().
    """
    if os.path.exists(_RUNNING_FLAG):
        return
    try:
        with open(_RUNNING_FLAG, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass          # a flag we cannot write is not worth failing a sync over

def _load_the_catalog_and_announce_the_sync():
    """The catalog to sync, or None when there is nothing to sync yet.

    Everything that happens before the browser opens, in one named step: claim the running
    flag, read the catalog, and move the progress record into its sync phase — so main() is
    the sync itself rather than the sync plus its preamble.
    """
    if not os.path.exists(OUT_FILE):
        print(f"No model list found for '{_ACTIVE_ENV_KEY}' — run Update New Models first.")
        # No flag is released here: it belongs to whoever claimed it, which for an
        # app-launched sync is the parent .bat. See the note at the end of main().
        return None

    _claim_the_running_flag_if_nobody_has_it()

    with open(OUT_FILE, encoding="utf-8") as f:
        discovered = json.load(f)

    print(f"Models in catalog: {len(discovered.get('models', []))}")
    print("Opening browser...\n")
    # Transitions the SAME progress record from discovery-phase to sync-phase when chained
    # right after an environment switch (kind/label from server.py's _start_scan_progress
    # stay "Switching to X" the whole time); a no-op re-set for the standalone Sync button,
    # which already starts in phase="sync".
    _write_progress(phase="sync", category_index=0, category_total=len(KNOWN_PAGE_TYPES),
                    category_label="", detail="Starting sync…")
    return discovered


async def main():
    if "--help" in sys.argv or "-h" in sys.argv:
        # ASKED, NOT STARTED (D9, 2026-09-10): there was no help branch, so `--help` began a sync.
        print(__doc__ or "sync_popular_favorites.py - mirror the site's Popular and Favourites flags")
        return
    from playwright.async_api import async_playwright

    print("=" * 55)
    print("  OTOY Popular & Favorites Sync")
    print("=" * 55)

    discovered = _load_the_catalog_and_announce_the_sync()
    if discovered is None:
        return
    total_models = len(discovered.get("models", []))

    profile_dir = os.path.join(BASE_DIR, "browser_profile_discovery")

    async with async_playwright() as p:
        # Brand the browser Chromium with the OTOY icon before launch (sync opens
        # its own browser window too). No-op when already current.
        try:
            _auto._ensure_browser_icon_branded(p.chromium.executable_path)
        except Exception:
            pass
        # Record that THIS script opened a browser, in the same permanent log the run
        # writes to. Two browser windows on screen at once could not be explained from
        # any log — there was no record of which code opened which window. Now every
        # launch names itself, so the answer comes from the log instead of guesswork.
        try:
            _auto._ledger("browser_open", which="popular_favorites_sync",
                          profile=os.path.basename(profile_dir),
                          hidden=os.path.exists(_auto.TRAY_MINIMIZE_FLAG))
        except Exception:
            pass
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=profile_dir, headless=False, slow_mo=0,
            no_viewport=True,
            # OFF-SCREEN WHEN THE APP IS IN THE TRAY.
            #
            # This browser runs on browser_profile_discovery — a DIFFERENT profile from the
            # run's — so it can and does sit on screen at the same time as a run's browser.
            # That is the second window the user kept reporting: not the main/edit handoff,
            # but this one, appearing during an environment switch, "Update New Models", or
            # a Popular & Favorites sync, including the sync a scheduled run triggers.
            # Nothing here knew about the tray flag, so it showed up even during a run that
            # is supposed to be invisible. Same shared constant as the run's browser.
            args=_bsess.launch_args(_auto._offscreen_args()),
            http_credentials=load_creds(),
        )
        page = await ctx.new_page()

        for _p in list(ctx.pages):
            if _p != page:
                try: await _p.close()
                except Exception: pass

        try:
            await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=30000)
            for _ in range(9):
                if _stop_requested(): break
                await page.wait_for_timeout(300)
        except Exception:
            pass

        await _apply_window_position(page, ctx)
        # Mirror the desktop shell's "Minimize to Tray" onto this sync browser too,
        # so it hides with the dashboard mid-sync (previously it ignored the button).
        asyncio.create_task(tray_watch.watch(page, "sync"))
        # setWindowBounds only moves/resizes the window — it doesn't raise it,
        # so it was opening BEHIND whatever else was already on screen.
        # bring_to_front() activates the tab, which also raises the native
        # window at the OS level.
        try:
            await page.bring_to_front()
        except Exception:
            pass

        # Wait for login if needed
        logged_in = False
        try:
            logged_in = await page.evaluate("""() =>
                !!document.querySelector('[aria-label*="Signed in"], [aria-label*="credits available"]')
            """)
        except Exception:
            pass
        if not logged_in:
            # SAY SO IN THE BROWSER, not just on a console.
            #
            # This printed "please log in" and waited. The window the user is looking at is
            # the BROWSER, which is a different window from whatever produced that line —
            # and there may be no visible console at all. So pressing "Sync Popular &
            # Favorites" opened a browser that appeared to sit there doing nothing, on a
            # page giving no hint it was waiting on them. Reported exactly that way.
            #
            # Same overlay a run draws, from the one shared definition (login_overlay.py).
            # Anything that opens this browser and might find it signed out should do this.
            try:
                await page.evaluate(_LOGIN_OVERLAY_JS)
            except Exception as _e:
                print(f"  (could not draw the sign-in overlay: {_e})")
            print("Not logged in — please log in to OTOY Studio in the browser window.")
            print("Sync will start automatically once you are logged in...")
            # THE SHARED WAIT. This was its own copy of the same loop, and it never shared
            # the session afterwards — so signing in for a sync taught no other browser and
            # the next run asked again. See login_overlay.wait_until_signed_in.
            async def _redraw_overlay():
                await page.evaluate(_LOGIN_OVERLAY_JS)

            # ITS OWN stop check — Cancel on a sync writes stop_sync.flag.
            logged_in = await wait_until_signed_in(
                page, ctx, redraw=_redraw_overlay, why="Popular & Favourites sync",
                stop_requested=_stop_requested)
            # Take the overlay down once logged in. This path only ever STOPPED redrawing
            # it, so the last one drawn stayed on screen over a perfectly signed-in page
            # until some later navigation happened to wipe it. Uses the run's own removal,
            # so the dismissal record gets cleared here too.
            try:
                await page.evaluate(_auto._LOGIN_OVERLAY_REMOVE_JS)
            except Exception:
                pass
            print("Logged in — starting sync!\n")

        # Refresh the credit widget's balance right now, not just after a
        # real generation run (2026-07-10, user request) — this page is
        # already loaded and confirmed signed in, so it's a free read.
        await _auto.refresh_balance_only(page)

        # Build lookup: (platform_name, type) -> model entry
        model_lookup = {}
        for m in discovered.get("models", []):
            platform_name = m.get("platform_name", m["name"])
            model_lookup[(platform_name, m["type"])] = m

        total_popular     = 0
        total_favorited   = 0
        total_unpublished = 0
        total_updated     = 0
        cancelled         = False

        # ── FAST PATH: popular/unpublished from /api/models + favorited from ONE
        # pinned-to-top dialog scrape (vs 8 per-page scrapes). Falls back to the
        # per-page loop if the API or the favorites scrape fails.
        api_flags = await _load_api_flags(page)
        fav_set, _saw_the_end = (await collect_pinned_favorites(page, BASE_URL, _stop_requested, goto_first=True)
                                 if (api_flags is not None and not _stop_requested()) else (None, False))
        # ASK THE SITE HOW MANY THERE SHOULD BE, so the scrape can be checked against the truth
        # rather than against what we happened to have last time.

        if _stop_requested():
            _clear_stop_flag(); cancelled = True
        used_api = (not cancelled) and api_flags is not None and fav_set is not None

        # Favorites-wipe SAFETY GUARD: the fast path sets each model's favorited to
        # "is it in this scrape", so an incomplete/empty favorites scroll would WIPE
        # the favorited flag on everything it missed. A scrape that finds far fewer
        # than the catalog already has is almost certainly an under-scroll (favorites
        # not fully pinned/loaded), not the user genuinely un-favoriting most of them.
        # In that case keep each model's EXISTING favorited (popular/unpublished still
        # refresh from the API). Genuine favorite edits still apply on a healthy scrape.
        _models = discovered.get("models", [])
        _existing_fav = sum(1 for m in _models if m.get("favorited"))
        _fav_reliable, _scraped_rows = _favourites_scrape_looks_complete(
            _models, fav_set,
            reached_the_end=_saw_the_end)
        if used_api and not _fav_reliable:
            print(f"  [Favorites] scrape found only {_scraped_rows} vs {_existing_fav} already "
                  f"favorited — likely incomplete; keeping existing favorites this run")

        (total_popular, total_favorited, total_unpublished,
         total_updated) = _apply_api_flags(used_api, discovered, api_flags,
                                           fav_set, _fav_reliable)

        # KEYWORD-ONLY: four same-typed counters in a row, where a swapped pair raises
        # nothing and simply reports the wrong figures.
        (total_popular, total_favorited, total_unpublished, total_updated,
         cancelled) = await _walk_every_category_page(
            page, model_lookup, used_api, discovered,
            total_popular=total_popular, total_favorited=total_favorited,
            total_unpublished=total_unpublished, total_updated=total_updated,
            cancelled=cancelled)

        _write_sync_results(cancelled, discovered, total_models, total_popular,
                            total_favorited, total_unpublished, total_updated)

        # THE FLAG IS NOT RELEASED HERE, for the same reason the catalogue scan stopped
        # releasing its own: it belongs to whoever claimed it. For an app-launched sync that
        # is the parent `cmd /c bat`, whose PID the server stamped into it. Deleting it here
        # freed the flag while THIS process still held browser_profile_discovery — and it
        # happened one line before the browser was even closed, so there was a window where
        # the app believed the profile was free and a scan could be started onto a locked
        # directory. _watch_scan_completion waits on the whole chain's process handle and
        # releases it when the chain has actually exited.
        #
        # This also removes the crash path for free: the release is no longer inside main(),
        # which has no try/finally, so an exception anywhere above no longer stranded it.
        await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
