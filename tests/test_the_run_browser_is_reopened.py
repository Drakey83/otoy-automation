"""Closing the run browser mid-run does not end the run — it is reopened.

ASKED TWICE, in the same words both times: "what happens if i accidentally close the secondary
browser when its in the middle of a run?"

WHAT HAPPENED: the run ended. Every model after the close failed on a page that no longer
existed. Anything already submitted kept generating on the site and stayed in the account's
history, but nothing could confirm it, so those cards were left unconfirmed and the rest of the
queue was simply not done.

THE ASYMMETRY WAS AN OVERSIGHT, NOT A DESIGN, which is the part worth recording. The hidden
confirmation watcher has rebuilt ITSELF on exactly this fault for months — it notices its page
is gone, relaunches its own browser, and the run never knows. The visible browser, the one a
person can actually click the X on, had no such thing. Nobody had hit it.

ONE DEFINITION FOR BOTH LAUNCHES. The setup is a hundred lines — the session restore, the
account-click guard, the console forwarder, the dialog and submit recorders, the extra-tab
sweep — and every line of it is needed identically on a rebuild. Two copies would drift, and
this project has the scar: the "Restore pages?" flags were fixed in one launch and not the
others, so eleven browsers kept asking for months.

AND DELIBERATELY NOT EVERYTHING around the first launch. Three steps there must happen exactly
once and would do real harm on a rebuild — clearing the pending confirmations would throw away
every generation still waiting to be confirmed, resetting the run log would erase the run so
far, and the main-browser flag is already written. The shared part makes a browser and a page,
and nothing else. That boundary is the thing most likely to be got wrong later, so it is
checked below rather than described.
"""

import ast
import asyncio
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


MAIN = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
TREE = ast.parse(MAIN)


def body_of(name):
    for node in ast.walk(TREE):
        if getattr(node, "name", None) == name:
            return "\n".join(MAIN.splitlines()[node.lineno - 1:node.end_lineno])
    return ""


print("1. THE QUEUE LOOP CAN REBUILD ITS OWN BROWSER")
loop = body_of("_work_through_the_queue")
chk("the loop was found", bool(loop), "renamed or removed")
chk("it is given a way to reopen the browser", "relaunch" in loop.split("\n")[0]
    or "relaunch=None" in loop,
    "the loop cannot recover a closed browser, so every model after the close fails on a page "
    "that no longer exists")
# ASKED OF THE CODE, comments stripped — the comment beside this check describes the very
# thing being checked for, and a check that matches its own explanation proves nothing.
CODE = ast.unparse(ast.parse(loop))
# ASKS A REAL QUESTION, not is_closed(). A crashed page answers is_closed() False forever,
# and on 2026-08-25 that waved ~180 untried models through as instant "Page crashed"
# failures — see tests/test_a_crashed_page_gets_reloaded.py, which drives the distinction.
chk("  and it asks whether the page can still be driven", "the_page_is_dead" in CODE,
    "nothing notices the browser is gone (or crashed), so the recovery never runs")
chk("  and adopts the rebuilt page", "page = await relaunch()" in CODE,
    "it rebuilds and then keeps using the dead page — the same failure with an extra browser")
chk("  before anything is spent on the model",
    CODE.index("the_page_is_dead") < CODE.index("consecutive_failures"),
    "the check happens after the model's work has started, so the first model after a close "
    "is still lost")

print()
print("2. ONE DEFINITION, USED BY BOTH LAUNCHES")
main_fn = body_of("main")
chk("there is a shared launcher", "open_a_browser_for(" in main_fn,
    "the rebuild has its own copy of the browser setup, which will drift from the first one — "
    "the 'Restore pages?' flags were fixed in one launch and not the others for months")
chk("  and the first launch uses it", "context, page = await open_a_browser_for(" in main_fn,
    "the launcher exists but the initial path still has its own inline copy, so there are two "
    "again")
chk("  and the rebuild uses it too",
    "_relaunch_run_browser" in main_fn
    and "open_a_browser_for(" in body_of("_relaunch_run_browser"),
    "the rebuild does its own thing")
chk("  and only ONE launch_persistent_context call remains",
    MAIN.count("launch_persistent_context(") == 1,
    "%d copies of the launch — that is the drift this is meant to prevent"
    % MAIN.count("launch_persistent_context("))

print()
print("3. AND THE REBUILD DOES NOT REDO WHAT MUST HAPPEN ONCE")
# THE BOUNDARY MOST LIKELY TO BE GOT WRONG LATER. Each of these would do real harm on a
# rebuild, and each is a plausible thing for somebody to move into the shared part while
# tidying up.
shared = body_of("open_a_browser_for") + body_of("_relaunch_run_browser")
for danger, cost in (
        ("save_pending_confirmations([])",
         "every generation still waiting to be confirmed would be thrown away, so work that "
         "succeeded on the site would be reported as never having started"),
        ("MAIN_BROWSER_FLAG",
         "the flag would be rewritten and its atexit handler registered again"),
        ("_mark_browser_profile_clean",
         "the profile would be re-marked mid-run")):
    chk("the rebuild does not %s" % danger, danger not in shared, cost)
# ...but it MUST redo the things a fresh browser has none of.
for needed, why in (
        ("restore_async", "a rebuilt browser would have no signed-in session"),
        ("_BLOCK_ACCOUNT_CLICKS_JS", "the account-menu guard would be gone, and a stray click "
                                     "on the credits pill breaks a run"),
        ("_install_submit_recorder", "the site could submit on its own and nothing would see "
                                     "it — that is the double-charge detector"),
        ("_forward_guard_log", "a blocked stray click would stop being visible in the log")):
    chk("  but it does redo %s" % needed, needed in body_of("open_a_browser_for"), why)

print()
print("3b. AND THE EDIT ROUND OPENS ITS BROWSER THE SAME WAY (E17)")
# The edit round carried a hand copy of the launch that lacked the profile trim, the session
# restore and the crash watchdog - and it had no Stop bridge, so its watcher could not hear the
# Stop button for the whole of its drain. One bring-up, one bridge, both callers.
EDIT = io.open(os.path.join(BASE, "oa_edit_round.py"), encoding="utf-8").read()
EDIT_CODE = "\n".join(ln for ln in EDIT.splitlines() if not ln.strip().startswith("#"))
chk("the edit round launches through the shared bring-up",
    '_oa.open_a_browser_for(p, profile_dir, "edit_run"' in EDIT_CODE,
    "a second copy of the launch is the drift this suite exists to prevent")
chk("  and has no launch of its own", "launch_persistent_context" not in EDIT_CODE,
    "the hand copy lacked trim, restore and the crash watchdog")
chk("  and its watcher hears Stop", "_oa._bridge_stop_flag(_watcher_stop)" in EDIT_CODE,
    "without the bridge the edit round's confirmations run on after Stop for the whole drain")
chk("  through the same bridge the main run uses",
    "asyncio.create_task(_bridge_stop_flag(_watcher_stop))" in body_of("main"),
    "two bridges would be the two-copies problem again")


async def live():
    """AND THE REAL THING: close a real browser and see whether a page comes back.

    The shape checks above cannot tell whether a relaunch actually produces a usable page, and
    that is the whole claim.
    """
    global ok
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=os.path.join(BASE, "_test_reopen_profile"), headless=True)
        pg = await ctx.new_page()
        await pg.set_content("<body>first</body>")

        async def relaunch():
            nonlocal ctx
            try:
                await ctx.close()
            except Exception:
                pass
            ctx = await p.chromium.launch_persistent_context(
                user_data_dir=os.path.join(BASE, "_test_reopen_profile"), headless=True)
            new = await ctx.new_page()
            await new.set_content("<body>reopened</body>")
            return new

        # The close a person does: the window goes, and with a persistent context the page
        # goes with it.
        await ctx.close()
        gone = True
        try:
            gone = pg.is_closed()
        except Exception:
            gone = True
        chk("closing the browser really does close the page", gone,
            "the premise of the whole fix is wrong — a closed window leaves a usable page")

        pg = await relaunch()
        chk("  and a rebuilt page is usable",
            (await pg.evaluate("() => document.body.innerText")) == "reopened",
            "the rebuild returned something the run cannot drive")
        try:
            await ctx.close()
        except Exception:
            pass


print()
print("4. AGAINST A REAL BROWSER")
asyncio.run(live())

# Leave nothing behind — a profile directory in the repo would be picked up by the packaging
# checks as shippable data.
import shutil                                                          # noqa: E402
shutil.rmtree(os.path.join(BASE, "_test_reopen_profile"), ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
