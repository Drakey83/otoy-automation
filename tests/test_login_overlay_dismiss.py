"""Dismissing the "Session Expired" box must actually dismiss it.

THE FAILURE, on a fresh install from the installer: the box reappeared seconds after every
press of "OK, I'm logging in now", over and over, so there was no way to get to the site's
own Sign In control.

CAUSE: callers REDRAW the overlay every ~3 seconds, because the site's own navigation wipes
it and a prompt that vanishes is no use. But the only guard was "is it on screen right now",
so pressing the button just cleared the way for the next redraw.

The dismissal is now recorded TWICE, because neither record alone is enough: a window
variable (which the redraws cannot clear, but a navigation can) and sessionStorage (which
survives the sign-in navigation, but THROWS on an opaque origin and would silently record
nothing there). The first version of the fix used storage only, and this test caught it
still failing. Both are cleared when login is detected, so a genuinely new expiry prompts
again.

Runs the real JS in a real browser: this is a browser-behaviour bug, and a mocked DOM would
have proved nothing.
"""
import asyncio, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

from login_overlay import _LOGIN_OVERLAY_JS

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# The removal JS lives in otoy_automation; read it without importing the whole module's
# side effects by pulling the literal out of the source.
src = open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
_start = src.index('_LOGIN_OVERLAY_REMOVE_JS = """') + len('_LOGIN_OVERLAY_REMOVE_JS = """')
REMOVE_JS = src[_start:src.index('"""', _start)]

OVERLAY = "() => !!document.getElementById('__otoy_login_overlay__')"


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        br = await p.chromium.launch(headless=True)
        page = await br.new_page()
        # A REAL origin. On an opaque origin (about:blank, a data URL) sessionStorage
        # throws, so a storage-based dismissal records nothing — the app never runs on
        # one, and testing there hid the behaviour instead of proving it.
        async def _serve(route):
            await route.fulfill(status=200, content_type="text/html",
                                body="<html><body><h1>site</h1></body></html>")
        await page.route("**/*", _serve)
        await page.goto("https://otoy.test/studio")

        print("1) it appears when asked")
        await page.evaluate(_LOGIN_OVERLAY_JS)
        chk("the box is shown", await page.evaluate(OVERLAY))

        print("\n2) redrawing does not stack duplicates")
        await page.evaluate(_LOGIN_OVERLAY_JS)
        await page.evaluate(_LOGIN_OVERLAY_JS)
        n = await page.evaluate(
            "() => document.querySelectorAll('#__otoy_login_overlay__').length")
        chk("still exactly one", n == 1, n)

        print("\n3) pressing the button dismisses it — and REDRAWS DO NOT BRING IT BACK")
        await page.click("#__otoy_login_overlay_dismiss__")
        chk("it goes away on click", not await page.evaluate(OVERLAY))
        # This is the actual bug: the callers redraw every ~3s.
        for _i in range(5):
            await page.evaluate(_LOGIN_OVERLAY_JS)
        chk("five redraws later it is STILL gone", not await page.evaluate(OVERLAY),
            "this is exactly what reappeared seconds after every dismissal")

        print("\n4) the dismissal survives the sign-in navigation")
        # A page variable would be wiped here; sessionStorage is not.
        await page.goto("https://otoy.test/signin")   # same origin, real navigation
        await page.evaluate(_LOGIN_OVERLAY_JS)
        chk("still dismissed after the page content is replaced",
            not await page.evaluate(OVERLAY),
            "the redraw is there for navigation, so the dismissal must outlive it too")

        print("\n5) once logged in, a LATER genuine expiry prompts again")
        await page.evaluate(REMOVE_JS)          # what the code runs on login-detected
        await page.evaluate(_LOGIN_OVERLAY_JS)  # a new expiry, later
        chk("a fresh prompt is shown again", await page.evaluate(OVERLAY),
            "suppressing this forever would hide a real expiry")

        print("\n6) the backdrop never blocks the site's own Sign In control")
        # The outer layer must pass clicks through; only the card catches them.
        outer = await page.evaluate(
            "() => getComputedStyle(document.getElementById('__otoy_login_overlay__'))"
            ".pointerEvents")
        chk("the dimmed backdrop is click-through", outer == "none", outer)
        card = await page.evaluate(
            "() => getComputedStyle(document.querySelector("
            "'#__otoy_login_overlay__ > div')).pointerEvents")
        chk("but the box itself is clickable", card == "auto", card)

        await br.close()

asyncio.run(run())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
