"""
One-time backfill: populate model_costs_{env}.json for models that have never
been run, so the credits-awareness estimate has real data instead of "cost
unknown". Built 2026-07-10 for Beta-Prod/Production specifically — those two
environments have no "Update All Models" shortcut (that button/flag is
Dev-only, see project_otoy_feature_backlog memory), so this is their only path
to a full cost backfill. Costs ZERO credits: it only opens each model's page
and reads the "CREDITS REQUIRED" label, never clicks Create.

Uses a CLONED browser profile (browser_profile_costsync), not the live
browser_profile, so this can run for a long time without blocking the user
from starting a real automation run.

Usage:  python backfill_model_costs.py betaprod prod
        python backfill_model_costs.py betaprod        (one environment only)
"""
import browser_session as _bsess
import asyncio, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import environment_config as _env_cfg
# Reuse proven, already-verified logic instead of a second implementation:
#   - discover_models.py: _select_model_for_discovery, wait_for_picker_btn,
#     _wait_for_site_recovery, _wait_interruptible (navigation/selection)
#   - otoy_automation.py: _read_credits_required (pure — takes a page, returns
#     an int, no dependency on any environment-scoped global)
# Both are import-guarded behind `if __name__ == "__main__":` — safe to import.
import discover_models as _disc


def _never_stop():
    """This script has NO Cancel button, so it must not inherit anyone else's.

    The shared site-down wait defaults to the RUN's stop flag, and a leftover stop_automation.flag
    from an earlier cancelled run would abort this maintenance pass for no reason the user could
    see. It previously called discovery's private copy of that wait, which used the SCAN's flag —
    equally arbitrary, just a different wrong one. Saying "never" out loud is the only honest
    answer for a script nobody can cancel.
    """
    return False
import otoy_automation as _auto

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROFILE_DIR = os.path.join(BASE_DIR, "browser_profile_costsync")


def _load_costs(path):
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _save_costs(path, costs):
    _env_cfg.atomic_write_json(path, costs)           # the one writer (E14)


def _load_catalog(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("models", data) if isinstance(data, dict) else data


async def backfill_environment(env_key, limit=None):
    label = _env_cfg.get_environment(env_key)["label"]
    base_url = _env_cfg.base_url(env_key)
    costs_path = _env_cfg.costs_file_path(env_key)
    catalog_path = _env_cfg.models_file_path(env_key)
    http_credentials = _env_cfg.get_http_credentials(env_key)

    catalog = _load_catalog(catalog_path)
    costs = _load_costs(costs_path)
    todo = [m for m in catalog if m.get("name") and m["name"] not in costs]
    if limit:
        todo = todo[:limit]

    print(f"\n{'='*60}\n{label} ({env_key}): {len(catalog)} total models, "
          f"{len(todo)} missing cost data\n{'='*60}")
    if not todo:
        print("  nothing to do")
        return {"env": env_key, "attempted": 0, "succeeded": 0, "failed": 0}

    # Group by category (url_path) so each category page is visited once,
    # not once per model — mirrors _scan_or_copy_names' own approach.
    by_category = {}
    for m in todo:
        by_category.setdefault(m.get("url_path", "/"), []).append(m)

    from playwright.async_api import async_playwright
    succeeded = 0
    failed = 0
    attempted = 0
    t0 = time.time()

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR, headless=True, no_viewport=True,
            args=_bsess.launch_args(),
            http_credentials=http_credentials,
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        for extra in list(ctx.pages)[1:]:
            try: await extra.close()
            except Exception: pass

        # Smoke check: confirm this profile is actually signed in for this
        # environment before spending time on hundreds of models. A login
        # redirect/wall would otherwise silently produce garbage readings.
        try:
            await page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
            await _disc._wait_for_site_recovery(page, base_url,
                                                stop_requested=_never_stop)
            signed_in = await page.evaluate(
                "() => !!document.querySelector('[aria-label*=\"credits available\"], [aria-label*=\"Signed in\"]')"
            )
            if not signed_in:
                print(f"  !! Not signed in to {label} in this profile — skipping this environment. "
                      f"(Log into {base_url} once through the app first, then re-run.)")
                await ctx.close()
                return {"env": env_key, "attempted": 0, "succeeded": 0, "failed": 0, "skipped_no_login": True}
            print(f"  signed in to {label} — proceeding")
        except Exception as e:
            print(f"  !! Could not verify login for {label}: {e} — skipping.")
            await ctx.close()
            return {"env": env_key, "attempted": 0, "succeeded": 0, "failed": 0, "skipped_no_login": True}

        for url_path, models in by_category.items():
            try:
                await page.goto(f"{base_url}{url_path}", wait_until="domcontentloaded", timeout=30000)
                await _disc._wait_for_site_recovery(page, base_url,
                                                stop_requested=_never_stop)
            except Exception as e:
                print(f"  category {url_path}: navigation failed ({e}) — skipping its {len(models)} model(s)")
                failed += len(models)
                continue
            await _disc.wait_for_picker_btn(page)

            for m in models:
                name = m["name"]
                search_name = m.get("platform_name") or name
                attempted += 1
                try:
                    unpublished = await _disc._select_model_for_discovery(page, search_name)
                    if unpublished is None:
                        print(f"  [{attempted}/{len(todo)}] {name} ... ✗ could not select")
                        failed += 1
                        continue
                    cost = await _auto._read_credits_required(page)
                    if cost is None:
                        print(f"  [{attempted}/{len(todo)}] {name} ... ✗ no cost label found")
                        failed += 1
                        continue
                    costs[name] = {"estimated": cost, "measured_at": _auto.datetime.now().isoformat()}
                    _save_costs(costs_path, costs)   # incremental save — safe against a mid-run crash
                    succeeded += 1
                    print(f"  [{attempted}/{len(todo)}] {name} ... ✓ ~{cost}cr")
                except Exception as e:
                    print(f"  [{attempted}/{len(todo)}] {name} ... ✗ {str(e)[:80]}")
                    failed += 1

        await ctx.close()

    elapsed = time.time() - t0
    print(f"\n{label}: {succeeded} succeeded, {failed} failed, "
          f"{elapsed/60:.1f} min elapsed\n")
    return {"env": env_key, "attempted": attempted, "succeeded": succeeded, "failed": failed}


async def main():
    envs = [a for a in sys.argv[1:] if not a.startswith("--")] or ["betaprod", "prod"]
    limit = None
    for a in sys.argv[1:]:
        if a.startswith("--limit="):
            limit = int(a.split("=", 1)[1])

    unknown = [e for e in envs if e not in _env_cfg.ENVIRONMENT_KEYS]
    if unknown:
        print(f"Unknown environment key(s): {unknown} — valid: {_env_cfg.ENVIRONMENT_KEYS}")
        return

    results = []
    for env_key in envs:
        results.append(await backfill_environment(env_key, limit=limit))

    print(f"\n{'='*60}\nBACKFILL COMPLETE\n{'='*60}")
    for r in results:
        print(f"  {r['env']}: {r}")


if __name__ == "__main__":
    asyncio.run(main())
