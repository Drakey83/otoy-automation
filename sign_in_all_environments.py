"""Sign in to every environment once, in one browser, and share the result everywhere.

    python -X utf8 sign_in_all_environments.py

WHY THIS EXISTS. The three environments have SEPARATE logins, and the app's shared session jar
is what lets one sign-in cover every browser it opens (a run, a catalogue scan, a sync, the
result viewer). But nothing ever offered to collect all three in one sitting — you signed in
whenever something happened to ask, which is how the jar ends up holding a session for one
environment and nothing for the others.

It opens the RUN's own profile deliberately, so the browser you sign into is the same one a run
opens, and saves to the shared jar after EACH environment rather than once at the end — stop
half way and the ones you did are still kept.

Cookies are per-domain and one browser context holds all three domains at once, so this
accumulates rather than overwriting: signing into dev does not evict betaprod.

Nothing here submits anything or costs credits. It navigates, waits for you, and saves.
"""
import asyncio
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import browser_session as _bsess          # noqa: E402
import environment_config as _env_cfg     # noqa: E402
from login_overlay import already_signed_in, wait_until_signed_in  # noqa: E402

PROFILE = os.path.join(BASE, "browser_profile")     # the RUN's profile, on purpose
ORDER = ["dev", "betaprod", "prod"]
PER_ENV_SECONDS = 15 * 60


async def _whose_account(page):
    """Who the site says is signed in, in words — or a plain admission that it cannot tell."""
    try:
        label = await page.evaluate(
            """() => { const e = document.querySelector('[aria-label*="Signed in"]');
                       return e ? (e.getAttribute('aria-label') || '') : ''; }""")
    except Exception:
        label = ""
    if not label:
        return "could not read which account"
    # "Signed in as NAME. Email: X. Open account settings..." — keep the first two sentences.
    return " ".join(label.split(". ")[:2]).strip().rstrip(".")


async def main():
    from playwright.async_api import async_playwright

    envs = _env_cfg.load_environments()
    print("=" * 66)
    print("  Sign in to each environment — one browser, three logins")
    print("=" * 66)
    print("  A browser window will open. For each site: sign in, then it moves on")
    print("  by itself. Nothing is submitted and no credits are spent.\n")

    done, skipped, failed = [], [], []
    async with async_playwright() as p:
        # Basic Auth differs per environment (dev has it, the others do not), and it can only
        # be set when the context is created — so the context is opened WITHOUT it and dev's
        # prompt, if it appears, is answered by hand like the rest of the sign-in.
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=PROFILE,
            headless=False,
            no_viewport=True,
            args=_bsess.launch_args(),
            ignore_https_errors=False,
            http_credentials=_env_cfg.get_http_credentials("dev"),
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        try:
            await _bsess.restore_async(ctx, "sign-in helper")
        except Exception as e:
            print(f"  [session] nothing to restore ({e})")

        try:
            for i, key in enumerate(ORDER, 1):
                cfg = envs.get(key) or {}
                url = cfg.get("base_url")
                label = cfg.get("label", key)
                if not url:
                    skipped.append(key)
                    continue

                print(f"\n[{i}/{len(ORDER)}] {label}  —  {url}")
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    await page.wait_for_timeout(2500)
                except Exception as e:
                    print(f"    could not open it: {e}")
                    failed.append(label)
                    continue

                if await already_signed_in(page):
                    # SAY WHOSE ACCOUNT IT FOUND, rather than just skipping. Silently
                    # deciding an environment needs no attention is not the helper's call to
                    # make — you asked to sign in three times, and "already signed in" is only
                    # useful if you can see it is the RIGHT account and not a stale one.
                    print(f"    already signed in — {await _whose_account(page)}")
                    print("      (skipped. If that is the wrong account, sign out in the "
                          "window and run this again.)")
                    done.append(label)
                    await _bsess.save_async(ctx, f"already signed in ({label})")
                    continue

                print("    >>> please sign in to THIS site in the browser window <<<")
                # stop_requested is a no-op here: this script has no Cancel button, and the
                # way out is closing the window. Passed explicitly rather than defaulted,
                # because the default is the RUN's stop flag and a stale one from an earlier
                # run would make this give up instantly on a sign-in nobody cancelled.
                ok = await wait_until_signed_in(
                    page, ctx, why=f"the {label} sign-in helper",
                    stop_requested=lambda: False,
                    deadline_s=PER_ENV_SECONDS)
                if ok:
                    print("    signed in — saved and shared with every browser the app opens")
                    done.append(label)
                else:
                    print(f"    gave up after {PER_ENV_SECONDS // 60} minutes")
                    failed.append(label)
        finally:
            print("\n" + "=" * 66)
            if done:
                print(f"  signed in : {', '.join(done)}")
            if failed:
                print(f"  NOT done  : {', '.join(failed)}")
            if skipped:
                print(f"  skipped   : {', '.join(skipped)} (no URL configured)")
            print("=" * 66)
            try:
                await ctx.close()
            except Exception:
                pass


if __name__ == "__main__":
    asyncio.run(main())
