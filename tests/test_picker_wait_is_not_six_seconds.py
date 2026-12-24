"""Waiting for the model picker to close does not cost six seconds a model.

WHAT WAS WRONG. After clicking a model in the picker, selection waited for the dialog to go
away with `wait_for_selector('[role="dialog"]', state="detached")`. That selector matches EVERY
dialog on the page, and `state="detached"` means "wait until none of them is in the document" —
so one dialog left mounted and hidden anywhere makes the wait impossible to satisfy. It then
spends its entire 6 s timeout on every single model, after the picker has already closed.

HOW BIG. An independent review measured a 67-model run and found the select stage had a median
of 6.03 s and a hard floor of 5.3 s for 64 of the 67 — a fixed toll, not variable work. I could
not re-verify that log (a launch deletes it), so the per-run figure stays the reviewer's
inference. The MECHANISM is not inferred: it is demonstrated below on a page built to the same
shape, where the old wait times out at ~6,000 ms with the picker already shut.

Across a 1,147-model run, six seconds a model is close to two hours.

WHY IT IS NOT SIMPLY DELETED. The wait is a real readiness check — it is what stops the next
step running against a picker that never registered the click. So the test that matters most
here is the second one: a picker that genuinely stays open must STILL make it wait. A fix that
returns immediately would look identical on the clock and quietly remove the check.
"""
import asyncio
import io
import os
import shutil
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


try:
    from playwright.async_api import async_playwright
except ImportError:
    print("SUITE SKIPPED — playwright is not installed")
    sys.exit(0)

# THE REAL CONDITION, read out of the module rather than copied, so this cannot pass about a
# version of the wait that is no longer shipped.
from oa_slot_boundary import with_slot_stop                          # noqa: E402

SRC = io.open(os.path.join(BASE, "oa_navigation.py"), encoding="utf-8").read()
start = SRC.find("await page.wait_for_function(")
CONDITION = None
if start != -1:
    body = SRC[start:start + 600]
    a, b = body.find('"""'), body.find('"""', body.find('"""') + 3)
    if a != -1 and b != -1:
        # EXPANDED, exactly as the engine expands it before the browser sees it. The condition
        # is read out of the module rather than copied — which is right — but the module now
        # writes the shared VISIBLE( marker, and that is not JavaScript until with_slot_stop has
        # turned it into some. Running the raw text asks the browser about a function nobody
        # defined, and the failure looks like the wait being broken rather than the reading.
        CONDITION = with_slot_stop(body[a + 3:b])

# A page shaped like the site's: a dialog that stays mounted and hidden, plus the picker that
# really does close when an option is chosen.
PAGE = """<!doctype html><html><body>
  <div role="dialog" aria-hidden="true" style="display:none">a dialog that never goes away</div>
  <div id="picker" role="dialog"><button id="opt">Some Model</button></div>
  <script>
    document.getElementById('opt').addEventListener('click', () => {
      document.getElementById('picker').remove()
    })
  </script>
</body></html>"""
STAYS_OPEN = PAGE.replace("document.getElementById('picker').remove()", "0")


async def main():
    profile = tempfile.mkdtemp(prefix="otoy_pick_wait_")
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch_persistent_context(profile, headless=True)
            page = browser.pages[0] if browser.pages else await browser.new_page()

            print("1) THE OLD WAIT REALLY DOES BURN ITS WHOLE TIMEOUT")
            # Demonstrated rather than asserted from memory, because the whole argument for the
            # change rests on it.
            await page.set_content(PAGE)
            await page.click("#opt")
            gone = await page.evaluate("() => !document.getElementById('picker')")
            chk("the picker has genuinely closed", gone,
                "if it is still there the rest of this measures the wrong thing")
            t = time.perf_counter()
            timed_out = False
            try:
                await page.wait_for_selector('[role="dialog"]', state="detached", timeout=2500)
            except Exception:
                timed_out = True
            old_ms = (time.perf_counter() - t) * 1000
            chk(f"'wait for every dialog to detach' times out anyway ({old_ms:.0f} ms)",
                timed_out and old_ms > 2000,
                "one hidden mounted dialog is enough to make it unsatisfiable — this is the "
                "six seconds that was being paid per model")

            print("\n2) THE WAIT WE SHIP RETURNS AT ONCE")
            chk("the shipped condition was found in oa_navigation.py", bool(CONDITION),
                "the wait changed shape — update this test with it rather than deleting it")
            if CONDITION:
                await page.set_content(PAGE)
                await page.click("#opt")
                t = time.perf_counter()
                try:
                    await page.wait_for_function(CONDITION, timeout=2500)
                    new_ms = (time.perf_counter() - t) * 1000
                    chk(f"it resolves as soon as the picker closes ({new_ms:.0f} ms)",
                        new_ms < 500, f"{new_ms:.0f} ms")
                except Exception as e:
                    chk("it resolves as soon as the picker closes", False, str(e)[:120])

                print("\n3) BUT A PICKER THAT STAYS OPEN STILL MAKES IT WAIT")
                # THE HALF THAT MATTERS. A wait that always returns immediately would look
                # identical on the clock and silently remove the readiness check.
                await page.set_content(STAYS_OPEN)
                await page.click("#opt")
                still_open = await page.evaluate("() => !!document.getElementById('picker')")
                chk("the fixture's picker really did stay open", still_open)
                t = time.perf_counter()
                waited = False
                try:
                    await page.wait_for_function(CONDITION, timeout=1200)
                except Exception:
                    waited = True
                held_ms = (time.perf_counter() - t) * 1000
                chk(f"it waits rather than waving the click through ({held_ms:.0f} ms)",
                    waited and held_ms > 1000,
                    "returning immediately here is the same as having no readiness check")

            await browser.close()
    finally:
        shutil.rmtree(profile, ignore_errors=True)


asyncio.run(main())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
