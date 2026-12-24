"""A crashed page is reloaded, at the point every model passes through.

ASKED DIRECTLY, after the detection was added: "are you going to make it refresh when ever it
runs into something like that?" The honest answer at the time was no. Recovery was called in two
places — the initial page load and the gate in front of the login check — and never once per
model. So the site crashing between models was noticed by nothing, and the run went on hunting
for controls on a dead page.

_wait_for_page_ready is the chokepoint: every model navigates to its own page and waits here for
the model selector to appear. It used to time out after ten seconds, pause another second and a
half, and return as though the page were fine.

A RELOAD FIRST, NOT THE PATIENT LOOP, and the distinction is the point. The site's own
client-side crash almost always clears on a reload. _wait_for_site_recovery is built for a real
outage and waits about twenty seconds between attempts — deliberately, so it cannot wipe a
half-typed sign-in box — so spending that on a crash a two-second reload fixes costs the run far
more than the crash does. Two quick reloads, then hand over to the patient loop, which by that
point means the site really is down rather than having thrown.

DRIVEN AGAINST REAL PAGES IN A REAL BROWSER, because this is about what happens when a selector
does not appear — which cannot be established by reading the source.
"""

import asyncio
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_navigation as nav                                            # noqa: E402

CRASH = ("Application error: a client-side exception has occurred while loading "
         "dev.example.com (see the browser console for more information).")

# The selector the wait is looking for, taken from the module rather than retyped — if that
# changes, this suite must change with it rather than quietly testing the wrong element.
SELECTOR_CSS = nav._MODEL_SELECTOR_CSS


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            # A PAGE THAT IS CRASHED UNTIL RELOADED, then healthy. Served from memory so the
            # reload really is a reload: the counter lives outside the page.
            loads = {"n": 0}

            async def handler(route):
                loads["n"] += 1
                body = ("<!doctype html><body>%s</body>" % CRASH if loads["n"] == 1
                        else '<!doctype html><body><button aria-label="Selected model: X. '
                             'Click to change.">X</button></body>')
                await route.fulfill(status=200, content_type="text/html", body=body)

            pg = await b.new_page()
            await pg.route("**/heals-on-reload", handler)
            await pg.goto("https://example.invalid/heals-on-reload",
                          wait_until="domcontentloaded")

            print("1. A CRASHED PAGE IS RELOADED, AND THE RELOAD IS NOTICED")
            await nav._wait_for_page_ready(pg, "/heals-on-reload")
            chk("the page was loaded more than once (%d times)" % loads["n"], loads["n"] >= 2,
                "it waited out the selector timeout and returned as though the page were fine, "
                "which is exactly the reported behaviour")
            has = await pg.evaluate("(css) => !!document.querySelector(css)", SELECTOR_CSS)
            chk("  and it came back to a working page", bool(has),
                "the reload happened and the form still is not there, so the wait returned on a "
                "page the run cannot drive")
            await pg.close()

            print()
            print("2. A HEALTHY PAGE IS NOT RELOADED AT ALL")
            # The cost of getting this wrong is every model paying for a reload it did not need.
            loads2 = {"n": 0}

            async def ok_handler(route):
                loads2["n"] += 1
                await route.fulfill(
                    status=200, content_type="text/html",
                    body='<!doctype html><body><button aria-label="Selected model: Y. '
                         'Click to change.">Y</button></body>')

            pg2 = await b.new_page()
            await pg2.route("**/always-fine", ok_handler)
            await pg2.goto("https://example.invalid/always-fine",
                           wait_until="domcontentloaded")
            await nav._wait_for_page_ready(pg2, "/always-fine")
            chk("loaded exactly once (%d)" % loads2["n"], loads2["n"] == 1,
                "a healthy page is being reloaded, so every model in the queue pays for it")
            await pg2.close()

            print()
            print("3. A SLOW-BUT-HEALTHY PAGE IS WAITED FOR, NOT RELOADED")
            # No selector and NOT an error page — the old fallback behaviour, which must survive.
            pg3 = await b.new_page()
            slow = {"n": 0}

            async def slow_handler(route):
                slow["n"] += 1
                await route.fulfill(status=200, content_type="text/html",
                                    body="<!doctype html><body>Loading your workspace…</body>")

            await pg3.route("**/slow", slow_handler)
            await pg3.goto("https://example.invalid/slow", wait_until="domcontentloaded")
            await nav._wait_for_page_ready(pg3, "/slow")
            chk("a page with no selector and no error is not reloaded (%d load)" % slow["n"],
                slow["n"] == 1,
                "a page that is merely slow is treated as crashed, so a slow site turns into a "
                "reload storm")
            await pg3.close()
        finally:
            await b.close()


asyncio.run(main())

print()
print("4. AND THE RULE FOR 'IS THIS PAGE BROKEN' IS WRITTEN ONCE")
# ASKED OF THE CALL SITES, not by counting words. The first version stripped triple-quoted
# strings to skip prose in docstrings — and the shared rule itself IS a triple-quoted string, so
# it stripped the one legitimate copy and then complained the count was wrong. What matters is
# that no CALL passes its own inline test: every one should hand over the shared constant.
import ast                                                             # noqa: E402
src = io.open(os.path.join(BASE, "oa_navigation.py"), encoding="utf-8").read()
tree = ast.parse(src)
inline = []
for node in ast.walk(tree):
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "evaluate" and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)):
        body = node.args[0].value
        if "This page isn't working" in body or "chrome-error" in body:
            inline.append(node.args[0].lineno)
chk("no call carries its own copy of the error-page test", not inline,
    "line(s) %s test for a broken page inline. The navigation retry did exactly that with a "
    "shorter list — no Cloudflare page, no worker exception, and not the site's own client-side "
    "crash — so a navigation onto a crashed page was retried by nothing and reported as a "
    "success" % inline)
chk("  and the shared constant is what the calls use",
    src.count("page.evaluate(_ERROR_PAGE_CHECK_JS)") >= 2,
    "only one place asks the shared question, so the others are asking something else or not "
    "asking at all")

print()
print("A DEAD PAGE IS NOT A CLOSED PAGE — the 2026-08-25 cascade")
# The run's loop asks, once per model, whether the browser is still there. It used to ask
# page.is_closed(), which a CRASHED page answers False to forever: ~180 models were selected
# and instantly failed "Page crashed" in forty seconds, none of them actually tried, because
# the relaunch that was sitting right there never fired. Driven, not read: a stand-in page
# that is not closed and cannot answer must read as dead.


class _CrashedPage:
    def is_closed(self):
        return False

    async def evaluate(self, _js):
        raise Exception("Page.evaluate: Page crashed")


class _FrozenPage:
    def is_closed(self):
        return False

    async def evaluate(self, _js):
        await asyncio.sleep(30)          # the site's infinite re-render: answers nothing


class _HealthyPage:
    def is_closed(self):
        return False

    async def evaluate(self, _js):
        return 1


class _ClosedPage:
    def is_closed(self):
        return True

    async def evaluate(self, _js):
        return 1


async def _ask_all():
    return [await nav.the_page_is_dead(p, ask_seconds=2)
            for p in (_CrashedPage(), _FrozenPage(), _HealthyPage(), _ClosedPage(), None)]


_verdicts = asyncio.run(_ask_all())
chk("a crashed page reads as dead even though it is not closed", _verdicts[0] is True,
    "this exact answer is what waved 180 untried models through as failures")
chk("  a frozen page — one that simply never answers — does too", _verdicts[1] is True,
    "a page that cannot answer 1+1 in seconds cannot fill a form")
chk("  a healthy page is left alone", _verdicts[2] is False,
    "relaunching a working browser would cost every run its page for nothing")
chk("  a closed page is dead", _verdicts[3] is True)
chk("  and no page at all is dead", _verdicts[4] is True)
chk("the queue loop asks THIS question, not is_closed()",
    "if await the_page_is_dead(page):" in io.open(
        os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read(),
    "the guard is reading a flag again, and a crashed page sets no flag")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
