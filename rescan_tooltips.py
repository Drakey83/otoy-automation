"""Targeted tooltip-only re-scan.

Re-opens each model's on-page ⓘ "Show help" popovers and rewrites ONLY the
`help_tooltips` field in models_discovered_<env>.json — nothing else is touched.
This backfills the tooltips that the old capture dropped (it clicked below-the-
fold help icons at off-screen coordinates without scrolling them into view, so
long forms captured only the first few — see capture_help_tooltips in
auto_trainer.py, now fixed to scroll each icon into view first).

Safety rails:
  • RESUMABLE  — progress is checkpointed to _tooltip_rescan_progress.json after
    every model; re-running continues where it left off.
  • ONLY-OVERWRITE-IF-MORE — a model's tooltips are replaced only when the new
    capture finds MORE than it currently has, so a transient miss can never
    regress good data.
  • DEDUP by (url_path, site-name) — models that share one site model + page
    (e.g. Wan v2.6's [T2V]/[I2V]/... variants → all "Wan v2.6" on /text-to-video)
    are captured once and applied to every internal name that shares them.
  • Non-destructive — writes the JSON atomically after each update.

Usage:
  python rescan_tooltips.py --only "Hyper3D - Rodin"   # verify one model
  python rescan_tooltips.py                            # full catalog (resumable)
  python rescan_tooltips.py --active                   # only active models
  python rescan_tooltips.py --limit 25                 # first N (after filters)
Stop anytime: create a file named  stop_tooltip_rescan.flag  in this dir.
"""
import browser_session as _bsess
import asyncio, os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
from login_overlay import already_signed_in, wait_until_signed_in  # noqa: E402
os.chdir(os.path.dirname(os.path.abspath(__file__)))
import environment_config as env
import otoy_automation as auto
import auto_trainer as at
from playwright.async_api import async_playwright

BASE = env.base_url()
PROFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser_profile")
MODELS_FILE = env.models_file_path()
PROGRESS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tooltip_rescan_progress.json")
STOP_FLAG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stop_tooltip_rescan.flag")


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_json_atomic(path, data):
    env.atomic_write_json(path, data)                 # the one writer (E14); `env` is this module's alias


def _site_name(m):
    """The name the SITE shows in its picker — platform_name when present, else
    the internal name. NEVER the internal '[T2V]'-suffixed name for a model that
    has a platform_name (the picker won't find it)."""
    return m.get("platform_name") or m.get("name")


async def _live_site_names(page):
    """The authoritative set of model names currently on the site, from
    /api/models?category=all (same call discover_models.py uses). Used to SKIP
    ghost catalog entries — models removed from the site that still linger in
    models_discovered_*.json and can never be selected in the picker (that's why
    the re-scan kept hopelessly retrying Imagen 3 / Imagen 4 / etc.). Returns None
    if the API can't be reached (then we scan everything, as before)."""
    try:
        resp = await page.request.get(f"{BASE}/api/models?category=all", timeout=15000)
        if resp.status != 200:
            print(f"  [api] /api/models returned {resp.status} — cannot ghost-filter, scanning all")
            return None
        data = await resp.json()
        lst = data if isinstance(data, list) else (data.get("models") or data.get("data") or [])
        names = set()
        for m in lst:
            n = m.get("name") or m.get("title") or m.get("id")
            if n:
                names.add(n)
        print(f"  [api] live site has {len(names)} model(s) — ghosts will be skipped")
        return names
    except Exception as e:
        print(f"  [api] live-name fetch failed ({e}) — scanning all")
        return None


async def _wait_logged_in(page, ctx=None):
    """Wait for a sign-in, then hand it to every other browser the app opens.

    This was the third hand-written copy of the same polling loop. It did not share the
    session, so signing in here taught nothing and the next run or scan asked again in a
    different window — and it could not be stopped: its `while not ok:` loop had no exit
    at all, so the stop flag this script documents on its own first page was ignored for
    as long as the browser sat signed out.
    """
    if await already_signed_in(page):
        return True

    async def _allow_the_signin_click(v):
        try:
            await page.evaluate(
                "(v) => { try { localStorage.setItem('__otoyAuthAllowed', v); } catch(e){} }", v)
        except Exception:
            pass

    print("\n  Please log in to OTOY Studio in the browser window — the re-scan will start "
          "automatically once you're in...")
    await _allow_the_signin_click('1')
    # ITS OWN stop check: this script's Stop is stop_tooltip_rescan.flag, which no other
    # job's Cancel writes and which the run's check does not look at.
    # A real async closure, not `lambda: _allow_the_signin_click('1')`. The lambda works —
    # the caller awaits what it returns — but it manufactures a coroutine in a place where
    # nothing local awaits it, which is indistinguishable from the mistake that actually
    # ships: a forgotten await raises nothing at all and simply never runs the body. The
    # guard that watches for that flagged this correctly, so this is written so it can tell.
    async def _keep_the_signin_clickable():
        await _allow_the_signin_click('1')      # survives the site's own reload

    signed_in = await wait_until_signed_in(
        page, ctx, why="the tooltip re-scan",
        redraw=_keep_the_signin_clickable,
        stop_requested=lambda: os.path.exists(STOP_FLAG))
    await _allow_the_signin_click('0')
    if signed_in:
        print("  Logged in — starting re-scan.\n")
    else:
        print("  Stopped while waiting for the sign-in.\n")
    return signed_in


async def main():
    args = sys.argv[1:]
    only = None
    if "--only" in args:
        only = args[args.index("--only") + 1]
    active_only = "--active" in args
    limit = None
    if "--limit" in args:
        limit = int(args[args.index("--limit") + 1])

    retry_failed = "--retry-failed" in args

    data = _load_json(MODELS_FILE, {"models": []})
    models = data.get("models", [])

    # --retry-failed: re-attempt ONLY the (page,site) keys recorded as failed,
    # clearing them from done_keys + failed_keys first so they run again.
    retry_key_set = None
    if retry_failed:
        prog = _load_json(PROGRESS_FILE, {"done_keys": [], "failed_keys": []})
        retry_key_set = set(tuple(k) for k in prog.get("failed_keys", []))
        prog["done_keys"] = [k for k in prog.get("done_keys", []) if tuple(k) not in retry_key_set]
        prog["failed_keys"] = []
        _save_json_atomic(PROGRESS_FILE, prog)
        print(f"--retry-failed: re-attempting {len(retry_key_set)} previously-failed form(s)")

    # choose the working set
    work = []
    for m in models:
        if only and m.get("name") != only:
            continue
        if active_only and not m.get("active"):
            continue
        if retry_key_set is not None:
            k = (m.get("url_path") or "/", m.get("platform_name") or m.get("name"))
            if k not in retry_key_set:
                continue
        work.append(m)
    if limit:
        work = work[:limit]

    if not work:
        print("No models matched the filters.")
        return

    progress = _load_json(PROGRESS_FILE, {"done_keys": []})
    done_keys = set(tuple(k) for k in progress.get("done_keys", []))
    seen = {}   # (url_path, site_name) -> tips (this-session cache)

    print(f"Tooltip re-scan: {len(work)} model(s) | env base {BASE}")
    print(f"  (already-done keys from a prior run: {len(done_keys)})")

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=PROFILE, headless=False, no_viewport=True,
            args=_bsess.launch_args(),
            http_credentials=env.get_http_credentials(),
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(BASE, wait_until="domcontentloaded")
        await page.wait_for_timeout(2500)
        # ctx so the sign-in is shared with every other browser the app opens; and if the
        # user stopped it here, stop — scanning a signed-out page records nothing useful.
        if not await _wait_logged_in(page, ctx):
            await ctx.close()
            return

        # GHOST FILTER: drop catalog entries that are no longer on the live site,
        # so we never waste time hopelessly retrying a removed model in the picker.
        live = await _live_site_names(page)
        if live is not None:
            before = len(work)
            work = [m for m in work if (m.get("platform_name") or m.get("name")) in live]
            print(f"  ghost-filter: {before} -> {len(work)} models actually on the live site "
                  f"({before - len(work)} ghost(s) skipped)")

        updated = 0
        scanned = 0
        for i, m in enumerate(work):
            if os.path.exists(STOP_FLAG):
                print("  stop_tooltip_rescan.flag detected — stopping cleanly.")
                break
            name = m.get("name")
            site = _site_name(m)
            url_path = m.get("url_path") or "/"
            key = (url_path, site)

            if key in done_keys and key not in seen:
                # already captured in a PRIOR run for this (page, site) — but the
                # tips live in the JSON already; skip re-opening the browser.
                continue

            try:
                if key in seen:
                    tips = seen[key]
                else:
                    await page.goto(f"{BASE}{url_path}", wait_until="domcontentloaded")
                    await page.wait_for_timeout(3000)
                    await auto.ensure_table_view_and_close_nav(page)
                    await auto.select_model_on_page(page, site)
                    await page.wait_for_timeout(2500)
                    tips = await at.capture_help_tooltips(page)
                    seen[key] = tips
                    scanned += 1
                    print(f"  [{i+1}/{len(work)}] {name!r} (site {site!r} @ {url_path}) -> captured {len(tips)} tooltip(s)")

                # apply to THIS model only if it gains tooltips
                cur = m.get("help_tooltips") or []
                if len(tips) > len(cur):
                    m["help_tooltips"] = tips
                    updated += 1
                    _save_json_atomic(MODELS_FILE, data)   # checkpoint the catalog
                # checkpoint progress (SUCCESS)
                if key not in done_keys:
                    done_keys.add(key)
                    progress["done_keys"] = [list(k) for k in done_keys]
                    _save_json_atomic(PROGRESS_FILE, progress)
            except Exception as e:
                print(f"  [{i+1}/{len(work)}] {name!r} — ERROR: {str(e)[:100]}")
                # Checkpoint on ERROR too, so a model that persistently fails to
                # select (slow/absent in the picker) doesn't block completion or
                # loop forever. Record it in failed_keys for a targeted retry
                # (python rescan_tooltips.py --retry-failed) — its existing
                # tooltips are untouched (only-overwrite-if-more still holds).
                if key not in done_keys:
                    done_keys.add(key)
                    progress["done_keys"] = [list(k) for k in done_keys]
                    fk = progress.setdefault("failed_keys", [])
                    if list(key) not in fk:
                        fk.append(list(key))
                    _save_json_atomic(PROGRESS_FILE, progress)

        print(f"\nDone. scanned {scanned} unique (page,model) form(s); updated {updated} model record(s).")
        await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
