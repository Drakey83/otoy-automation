"""A page showing the site's own crash screen is reloaded until it stops showing it.

REPORTED THREE TIMES IN ONE SITTING, with the page on screen and the run still working:

    "the automation page errored out but for some reason its not selecting refresh"
    "still stuck, it needs to reload untill it starts working again"
    "i just fixed it by manually clicking refresh twice, cant you watch for that code and
     keep refreshing if you see it?"

THE FIRST FIX WAS REAL AND IN THE WRONG PLACE. _wait_for_page_ready reloads a crashed page,
and it never fired, because the crash does not happen at the door. Models arrived, found their
form, filled it, and only then died — HeyGen Avatar 4 reported "No matching job ever appeared
in the account queue", which is what pressing Create on a page that died mid-fill looks like.
A check when the page LOADS cannot see a page that breaks later.

TWO WAS WHAT IT TOOK BY HAND, so two is the floor and not the ceiling. A fix pinned to the
number seen once fails the first time the site wants three. It reloads while the crash is still
there, up to a bound, then hands over to the patient outage wait — which is the honest place to
be once a page has thrown through several fresh loads.

AND THE PATIENT WAIT WAS THE WRONG TOOL, which is why this needed the distinction between kinds
of broken. That loop waits about twenty seconds between tries on purpose: dev sits behind an
HTTP Basic Auth prompt and re-navigating every few seconds wipes a half-typed sign-in box.
None of that applies to the site's own crash — there is no login box on that page, and waiting
cannot help, because a thrown exception does not un-throw. It clears on a reload or not at all.

ONE RULE, NOT TWO. The check returns WHICH kind it is rather than a second constant restating
the wording: 'app-crash', 'infrastructure', or the empty string. Every existing caller wanted a
yes/no and still gets one, because '' is falsy and either name is truthy.
"""

import asyncio
import ast
import io
import os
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

# EVERY recovery in this suite writes crash evidence, so the evidence file is sandboxed for
# the whole suite, not per section — the first version overrode it only in the evidence
# section, and sections 1-8 salted the REAL file with rows that say "in the suite".
import tempfile as _tmp                                                # noqa: E402
_EV_BOX = _tmp.mkdtemp(prefix="otoy_crashev_")
nav._evidence_path = lambda: os.path.join(_EV_BOX, "site_crash_evidence.jsonl")

# The exact sentence the site serves, from the screenshot of the stuck run.
CRASH = ("Application error: a client-side exception has occurred while loading "
         "dev.example.com (see the browser console for more information).")
GOOD = '<!doctype html><body><button aria-label="Selected model: X. Click to change.">X</button>'


async def page_that_heals_after(n_crashes, b, path):
    """A page served crashed for the first n_crashes loads, healthy after. The counter lives
    outside the page, so a reload really is a reload."""
    loads = {"n": 0}

    async def handler(route):
        loads["n"] += 1
        body = ("<!doctype html><body>%s</body>" % CRASH if loads["n"] <= n_crashes else GOOD)
        await route.fulfill(status=200, content_type="text/html", body=body)

    pg = await b.new_page()
    await pg.route("**/" + path, handler)
    await pg.goto("https://example.invalid/" + path, wait_until="domcontentloaded")
    return pg, loads


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            print("1. TWO RELOADS — WHAT IT TOOK BY HAND")
            pg, loads = await page_that_heals_after(2, b, "heals-after-two")
            healed = await nav.recover_if_the_page_crashed(pg, where="in the suite")
            chk("it recovered", bool(healed), "it returned False on a page showing the crash")
            chk("  and loaded the page %d times (needed 3: the first plus two reloads)"
                % loads["n"], loads["n"] >= 3,
                "it stopped short of what the owner did by hand with the refresh button")
            has = await pg.evaluate("(css) => !!document.querySelector(css)",
                                    nav._MODEL_SELECTOR_CSS)
            chk("  and the form is back", bool(has),
                "it returned on a page the run still cannot drive")
            await pg.close()

            print()
            print("2. AND MORE THAN TWO, BECAUSE TWO WAS ONE OBSERVATION")
            # The failure this guards: a fix pinned to the number seen once.
            pg2, loads2 = await page_that_heals_after(4, b, "heals-after-four")
            healed2 = await nav.recover_if_the_page_crashed(pg2, where="in the suite")
            chk("a page needing four reloads still recovers (%d loads)" % loads2["n"],
                bool(healed2) and loads2["n"] >= 5,
                "it gave up at the number that happened to work once, so the next time the "
                "site wants three the run dies again")
            await pg2.close()

            print()
            print("3. A HEALTHY PAGE IS NOT RELOADED, AND COSTS ONE QUESTION")
            # This runs before every Create in the whole run, so a needless reload is paid
            # by every model in the queue.
            pg3 = await b.new_page()
            loads3 = {"n": 0}

            async def ok_handler(route):
                loads3["n"] += 1
                await route.fulfill(status=200, content_type="text/html", body=GOOD)

            await pg3.route("**/always-fine", ok_handler)
            await pg3.goto("https://example.invalid/always-fine", wait_until="domcontentloaded")
            r = await nav.recover_if_the_page_crashed(pg3, where="in the suite")
            chk("a healthy page reports nothing to do", r is False,
                "it claims to have recovered a page that was never broken")
            chk("  and was loaded exactly once (%d)" % loads3["n"], loads3["n"] == 1,
                "every model in the queue now pays for a reload it does not need")
            await pg3.close()

            print()
            print("4. AN INFRASTRUCTURE FAILURE IS LEFT TO THE PATIENT WAIT")
            # The distinction is the whole point: a 5xx or dev's auth prompt must NOT be
            # hammered with fast reloads — that is what wiped a half-typed sign-in box.
            pg4 = await b.new_page()
            loads4 = {"n": 0}

            async def five_handler(route):
                loads4["n"] += 1
                await route.fulfill(status=200, content_type="text/html",
                                    body="<!doctype html><body>This page isn't working"
                                         "</body>")

            await pg4.route("**/five-oh-two", five_handler)
            await pg4.goto("https://example.invalid/five-oh-two",
                           wait_until="domcontentloaded")
            kind = await pg4.evaluate(nav._ERROR_PAGE_CHECK_JS)
            chk("it is recognised as infrastructure, not an app crash (%r)" % kind,
                kind == "infrastructure",
                "a 5xx is being treated as the site's own exception, so it gets fast reloads "
                "— which is exactly what wiped the sign-in box before")
            r4 = await nav.recover_if_the_page_crashed(pg4, where="in the suite")
            chk("  and the fast-reload path leaves it alone", r4 is False,
                "it reloaded %d times over an outage the patient loop owns" % loads4["n"])
            chk("  without reloading it", loads4["n"] == 1,
                "%d loads — the patient loop exists so a login can be typed" % loads4["n"])
            await pg4.close()

            print()
            print("5. AND THE SITE'S CRASH IS STILL RECOGNISED AS ONE")
            pg5 = await b.new_page()
            await pg5.set_content("<body>%s</body>" % CRASH)
            chk("the reported sentence reads as an app crash",
                await pg5.evaluate(nav._ERROR_PAGE_CHECK_JS) == "app-crash",
                "the exact text from the screenshot is not classified, so none of this runs")
            await pg5.set_content(GOOD)
            chk("  and a working page as neither",
                await pg5.evaluate(nav._ERROR_PAGE_CHECK_JS) == "",
                "a healthy page is classified as broken, which would reload the whole run")
            await pg5.close()
        finally:
            print()
            print("8. THE WATCHDOG RELOADS A PARKED PAGE, WITH NOBODY ASKING")
            # THE GAP THE CHECKPOINTS LEFT: between models, through a long wait, and on pages
            # that have no checkpoints at all, the crash screen sat unrefreshed — "why is this
            # not getting refreshed in the secondary browser whenever it shows up?"
            pg8, loads8 = await page_that_heals_after(1, b, "watchdog-heals")
            import asyncio as _aio
            task = nav.start_crash_watchdog(pg8, where="in the suite", interval_s=0.2)
            for _ in range(40):
                await _aio.sleep(0.2)
                if loads8["n"] >= 2:
                    break
            chk("the page was reloaded without any checkpoint being reached",
                loads8["n"] >= 2, "loads=%d — the watchdog never looked" % loads8["n"])
            healthy8 = False
            for _ in range(20):        # the reload that satisfied the counter may still be
                await _aio.sleep(0.2)  # rendering; health is a state to wait for, not a race
                try:
                    # The healthy marker is in the button's aria-label, which innerText
                    # never contains — the first draft of this check could only ever fail.
                    if await pg8.evaluate(
                            "() => { const b = document.querySelector('button[aria-label]');"
                            " return !!b && b.getAttribute('aria-label')"
                            ".includes('Selected model'); }"):
                        healthy8 = True
                        break
                except Exception:
                    pass
            chk("  and it is healthy afterwards", healthy8)
            await pg8.close()
            for _ in range(30):
                await _aio.sleep(0.2)
                if task.done():
                    break
            chk("  and the watchdog dies with its page", task.done(),
                "a task per page that never ends is a leak per model")

            print()
            print("9. A CRASH CARRIES ITS OWN CONSOLE ERRORS INTO THE EVIDENCE FILE")
            # The crash screen's own instruction is "see the browser console" — so the sniffer
            # keeps the page's last errors from birth and the recovery writes them down.
            import json as _json
            import os as _os
            import tempfile as _tmp
            box = _tmp.mkdtemp(prefix="otoy_crashev_")
            ev = _os.path.join(box, "site_crash_evidence.jsonl")
            _prior_path = nav._evidence_path
            nav._evidence_path = lambda: ev
            try:
                loads9 = {"n": 0}

                async def handler9(route):
                    loads9["n"] += 1
                    body = ("<script>setTimeout(()=>{throw new Error('boom-from-the-site')},0)"
                            "</script>ok" if loads9["n"] == 1
                            else "<body>%s</body>" % CRASH if loads9["n"] == 2 else GOOD)
                    await route.fulfill(status=200, content_type="text/html",
                                        body="<!doctype html>" + body)

                pg9 = await b.new_page()
                await pg9.route("**/evidence-case", handler9)
                # THROUGH THE WATCHDOG, deliberately — attaching the sniffer by hand here
                # let a watchdog that forgot to attach it pass this whole section.
                task9 = nav.start_crash_watchdog(pg9, where="in the suite", interval_s=60)
                await pg9.goto("https://example.invalid/evidence-case",
                               wait_until="domcontentloaded")
                await _aio.sleep(0.4)          # let the thrown error reach the listener
                await pg9.reload(wait_until="domcontentloaded")   # now showing the crash body
                await nav.recover_if_the_page_crashed(pg9, where="in the suite")
                rows = [_json.loads(x) for x in io.open(ev, encoding="utf-8")]                     if _os.path.exists(ev) else []
                chk("one evidence row was written", len(rows) == 1, rows)
                chk("  carrying the error the page threw before dying",
                    rows and any("boom-from-the-site" in e.get("text", "")
                                 for e in rows[0].get("errors", [])), rows and rows[0])
                chk("  and where it happened", rows and rows[0].get("url", "").endswith(
                    "evidence-case") and rows[0].get("page") == "in the suite", rows and rows[0])
                task9.cancel()
                await pg9.close()
            finally:
                nav._evidence_path = _prior_path
                import shutil as _sh
                _sh.rmtree(box, ignore_errors=True)


            await b.close()


asyncio.run(main())

print("6. THE CHECK IS ASKED WHERE THE CRASH ACTUALLY HAPPENS")
# The first fix was real and in the wrong place. These are the two moments that were missing.
CREATE = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("before pressing Create", "recover_if_the_page_crashed" in CREATE,
    "the submit path never asks, so a page that died during the fill is pressed anyway and "
    "the model is reported as never having reached the queue")
MAIN = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
tree = ast.parse(MAIN)
in_retries = ""
for node in ast.walk(tree):
    if getattr(node, "name", None) == "_run_one_model_with_retries":
        in_retries = "\n".join(MAIN.splitlines()[node.lineno - 1:node.end_lineno])
chk("and when an attempt fails, before the model is blamed",
    "recover_if_the_page_crashed" in in_retries,
    "a crash during model selection or the fill leaves the page dead for every model after "
    "it — recovering here is worth far more than the one attempt it saves")

print()
print()
print("10. AND EVERY LONG-LIVED PAGE IS BORN WITH THE WATCHDOG")
# The three pages that live for a whole run. A page the watchdog misses is a page where the
# crash screen can still sit forever — which is the report this exists to close.
for fname, birth in (("otoy_automation.py", "_pg = await _ctx.new_page()"),
                     ("oa_watcher.py", "watcher_page = await watcher_context.new_page()"),
                     ("oa_dashboard.py", 'pg = await page.context.new_page()')):
    body = io.open(os.path.join(BASE, fname), encoding="utf-8").read()
    i = body.index(birth)
    chk("%s starts the watchdog at its page's birth" % fname,
        "start_crash_watchdog(" in body[i:i + 700],
        "this page has no checkpoint recoveries — without the watchdog nothing ever reloads it")
chk("and the watchdog reuses the one recovery",
    "recover_if_the_page_crashed(page, where=where)"
    in io.open(os.path.join(BASE, "oa_navigation.py"), encoding="utf-8").read(),
    "two definitions of what a recovery is would drift within a week")

print("7. AND EVERY CRASH IS RECORDED AGAINST A MODEL AND A STEP")
# "it doesnt do it when manually using the app only in automation" — so the question is
# whether WE cause it. A count cannot answer that; a model and a step can.
for label, src in (("the submit path", CREATE), ("the failure path", in_retries)):
    # Sliced from the CALL, not the import. The first occurrence in the submit module is the
    # import line at the top of the file, so a window measured from there described a
    # completely different part of the module and failed a change that was correctly in place.
    _needle = "recover_if_the_page_crashed(page"
    seg = src[src.index(_needle):][:1800] if _needle in src else ""
    chk("%s records SITE_CRASHED" % label, 'SITE_CRASHED' in seg,
        "the recovery is silent, so nothing accumulates the evidence that decides whether "
        "the automation is triggering this")
    chk("  with the model and our own step", "our_step" in seg and "model=" in seg,
        "a bare count cannot distinguish 'the site is fragile' from 'we do something a "
        "person would not', which is the open question")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
