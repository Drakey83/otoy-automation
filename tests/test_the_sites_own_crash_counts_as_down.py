"""The site crashing its own application counts as an error page.

REPORTED with the page on screen: "the automation page errored out but for some reason its not
selecting refresh in order to recover". It was not refusing to recover — it never knew anything
was wrong.

    Application error: a client-side exception has occurred while loading dev.example.com
    (see the browser console for more information).

Every other test in the error-page check is for an INFRASTRUCTURE failure: a Cloudflare page, an
HTTP 5xx, a worker that threw, a chrome-error: URL. A client-side exception in the site's own
application is served as an ordinary 200 with a plain sentence in the body — so the check
answered "the page is fine", recovery was never entered, and the run carried on driving a dead
page.

IT ALSO EXPLAINS A SEPARATE COMPLAINT that looked unrelated: model selections failing with "page
still shows 'unknown'". There is no model-selector button to read on a crashed page, so the
readback comes back empty and three attempts plus two page bounces are spent before giving up.
Nine other selection failures name a real model; that one named nothing, which was the clue.

WHAT IS CHECKED, and the false-positive side is the half that matters. This test decides whether
the run stops everything and waits, so a page wrongly called broken would stall a healthy run
indefinitely. The healthy pages here are real text off the live site.
"""

import asyncio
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

BROKEN = [
    # Verbatim, from the screenshot.
    ("the reported client-side crash",
     "Application error: a client-side exception has occurred while loading dev.example.com "
     "(see the browser console for more information)."),
    # The site emits either wording depending on where it threw.
    ("the server-side wording",
     "Application error: a server-side exception has occurred (see the server logs)."),
    ("mixed case, since this is prose and not a code constant",
     "APPLICATION ERROR: A CLIENT-SIDE EXCEPTION HAS OCCURRED"),
    # The cases that already worked, which must keep working.
    ("a Cloudflare error page", "Error 1016 Ray ID: 8ab2 Cloudflare"),
    ("an HTTP 5xx", "This page isn't working dev.example.com is currently unable HTTP ERROR 500"),
    ("a worker that threw", "Worker threw exception"),
]

# REAL TEXT OFF THE LIVE SITE. A page wrongly called broken stalls a healthy run for as long as
# it lasts, which is worse than the bug being fixed.
FINE = [
    ("a model form", "Text to Image Reset Model Selection Patina - Material Material-focused "
                     "generator STYLE 3D Render PROMPT Enhance CREDITS REQUIRED: 48 Create"),
    ("the history page", "All Generations All Statuses Newest First text-to-image Download "
                         "Share Generation Design in Photopea Edit"),
    ("the model picker", "Select Generation Model Search models, descriptions, or vendors... "
                         "All 157 General 127 Edit 5 Upscale 19 Removal 5 Utilities 2"),
    # THE WORD "ERROR" ON A HEALTHY PAGE. A generation whose own failure message is shown on the
    # history page must not read as the whole site being down.
    ("a healthy page showing a generation's own error",
     "All Generations Failed We're sorry, something went wrong on our end. Please try again."),
    ("a page mentioning an application, innocently",
     "Application Settings Error Reporting Off"),
]


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            pg = await b.new_page()
            print("1. THE SITE'S OWN CRASH IS RECOGNISED")
            for label, text in BROKEN:
                await pg.set_content("<!doctype html><body>%s</body>" % text)
                broken = await pg.evaluate(nav._ERROR_PAGE_CHECK_JS)
                chk(label, bool(broken),
                    "the run carries on driving a dead page, and every model after this one "
                    "fails for a reason that has nothing to do with the model")
            print()
            print("2. AND A HEALTHY PAGE IS NEVER CALLED BROKEN")
            for label, text in FINE:
                await pg.set_content("<!doctype html><body>%s</body>" % text)
                broken = await pg.evaluate(nav._ERROR_PAGE_CHECK_JS)
                chk(label, not broken,
                    "a healthy page reads as an outage, so the run stops and waits — worse "
                    "than the bug this was written for, because nothing recovers from it")
        finally:
            await b.close()


asyncio.run(main())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
