"""Clicking a card reaches its generation without rebooting the site every time.

REPORTED: "when i click on a queue card to bring up the generation on the secondary browser
window, it takes forever to get that opened, is there any way we can speed that up?"

MEASURED BEFORE GUESSING, against the real site on dev:

    starting the viewer process                     0.1s   — not it
    navigating to /history?search=<model>           0.5s   — not it
    waiting for the site to render its tiles        5.2s   <- nearly all of it
    finding and clicking the right tile             1.2s
    presenting it                                  up to 3.2s on a result with no sound

and, decisively, the same window reaching a different result two ways:

    open a new tab and navigate                     5.7s until the wanted generation is on screen
    type into the site's own search box             1.7s

Almost the whole difference is the site's application booting from scratch. A fresh tab has to
load and start it again before it can even ask for results, and it did that on every click,
throwing away a perfectly good running copy each time. Nothing about the site is slow here.

RESULT: first click 8.7s -> 6.5s, every click after it 7.0s -> 2.0s.

THE TWO SLEEPS were found the same way and are worth as much as the tab: a flat 1.2s before
checking whether the panel had opened, and eight 400ms retries hunting for audio in results that
have none. Both now stop as soon as the answer is known.

WHAT THIS SUITE GUARDS is the part that could silently rot: that the fast path waits for the
generation actually asked for. The first measurement of it was worthless because the previous
model's tiles were still on screen — "something is showing" was true the whole time, so the
search looked instant while displaying the wrong results. A fast path that opens the wrong
generation is worse than a slow one.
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


import open_generation as og                                             # noqa: E402

WANT = "aaaaaaaa-1111-2222-3333-bbbbbbbbbbbb"
OTHER = "cccccccc-4444-5555-6666-dddddddddddd"

# A history page with the PREVIOUS search's tiles still on it, which is the real starting state
# and the one that made the first measurement of this lie. Typing swaps them after a delay.
PAGE = """<!doctype html><body>
  <input type="search" placeholder="Search">
  <div id="grid"><div data-generation-id="%s">old result</div></div>
  <script>
    const box = document.querySelector('input[type=search]');
    box.addEventListener('input', () => {
      const q = box.value;
      setTimeout(() => {
        if (!q) return;
        document.getElementById('grid').innerHTML =
          '<div data-generation-id="%s">' + q + '</div>';
      }, 300);
    });
  </script>
</body>""" % (OTHER, WANT)

# The same page where the search never produces the wanted result — a model whose generation has
# aged off the first page, or a search the site answers differently. The fast path must give up
# and let the caller open a tab the old way rather than clicking whatever happens to be there.
PAGE_NEVER = PAGE.replace('\' + q + \'</div>', 'nothing</div>').replace(
    '<div data-generation-id="%s">' % WANT, '<div data-generation-id="%s">' % OTHER)

TARGET = {"url": "https://dev.example.com/history?search=Kling%20Video%20v3%20%5BPro%5D",
          "gid": WANT, "thumb": None, "edit": False}


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            print("1. IT FINDS THE GENERATION THAT WAS ASKED FOR")
            pg = await b.new_page()
            await pg.set_content(PAGE)
            got = await og._search_in_place(pg, TARGET)
            chk("the wanted generation is on screen before it reports success", got is True,
                "the fast path gave up on a page that does produce the result")
            chk("  and it is really there", bool(await pg.locator(
                '[data-generation-id="%s"]' % WANT).count()),
                "it reported success with the wanted generation absent")
            chk("  and the previous search's result is gone",
                not await pg.locator('[data-generation-id="%s"]' % OTHER).count(),
                "the old tiles are still up — this is exactly what made the first measurement "
                "of this look instant while showing the wrong model")
            await pg.close()

            print("2. AND IT GIVES UP RATHER THAN SETTLING FOR WHAT IS THERE")
            pg = await b.new_page()
            await pg.set_content(PAGE_NEVER)
            chk("a search that never produces it returns false",
                await og._search_in_place(pg, TARGET) is False,
                "it accepted a page that does not contain the generation, so the click that "
                "follows lands on somebody else's result — worse than being slow")
            await pg.close()

            # NO SEARCH BOX AT ALL — an edit form, a signed-out page, a site redesign. The fast
            # path has to decline so the caller opens a tab the old way; a crash here would make
            # cards stop opening entirely.
            pg = await b.new_page()
            await pg.set_content("<!doctype html><body><h1>No search here</h1></body>")
            chk("  and a page with no search box declines quietly",
                await og._search_in_place(pg, TARGET) is False,
                "the fast path must never be the reason a card fails to open")
            await pg.close()

            # A RESULT STILL OPEN OVER THE GRID. Escape closes it on the real site; if something
            # is still covering the page, typing underneath it is not a situation to force.
            pg = await b.new_page()
            await pg.set_content(PAGE.replace("<body>",
                                              "<body><div role=dialog>still open</div>"))
            chk("  and a dialog that will not close declines too",
                await og._search_in_place(pg, TARGET) is False,
                "it typed into a page with a result still open over it")
            await pg.close()
        finally:
            await b.close()


asyncio.run(main())

print("3. AND NEITHER SLEEP CAME BACK")
src = io.open(os.path.join(BASE, "open_generation.py"), encoding="utf-8").read()
code = re.sub(r"^\s*#.*$", "", src, flags=re.M)
code = re.sub(r'""".*?"""', "", code, flags=re.S)

chk("the panel check asks repeatedly instead of waiting 1.2s",
    "await page.wait_for_timeout(1200)" not in code,
    "every result that opened promptly — nearly all of them — stands there for the full second "
    "and a bit before anyone asks whether it opened")

chk("  and the audio hunt stops once the dialog says there is none",
    'if what != "no dialog":' in code,
    "eight retries at 400ms whatever the answer, so a still image or a mesh spends three and a "
    "quarter seconds discovering it has no sound, on every single open")

chk("  and the page already open is reused when it can be",
    "_search_in_place(current, target)" in code,
    "every result gets a fresh tab again, and a fresh tab boots the whole site before it can "
    "ask for anything — the four seconds this was all about")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
