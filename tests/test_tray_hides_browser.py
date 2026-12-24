"""Minimize to Tray must hide the automation's browser — for the whole run, every time.

Two real failures this pins, both caught live:

1. The window stayed fully visible at (0,0) with the tray flag present. Cause: the
   watcher's heartbeat was `await page.wait_for_timeout(400)` inside a `try` that
   `return`ed on ANY exception. One transient page error — a navigation between models,
   a page torn down and replaced — ended the watcher permanently and silently, so every
   later minimize did nothing at all.

2. Fixing the browser flash by skipping the window sizing left Chrome at its own small
   default, so a hidden run flashed a little window instead of showing nothing. A hidden
   run must be the SAME size as a visible one, just parked off-screen.

Uses a real browser and real Windows window calls — the bugs were in exactly the layer a
mock would have replaced.
"""
import asyncio, os, shutil, sys, tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import otoy_automation as oa
# The win32 half lives in oa_windows.py now. oa still re-exports the functions the
# engine calls, but the off-screen constant is private to that module — the engine has
# no use for it — so it is read from where it is defined.
import oa_windows as ow

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) the watcher's heartbeat must not depend on the page")
# The window/tray code lives in oa_windows.py now — nine hundred lines of win32 that had
# nothing to do with driving a web form. Everything asserted below is unchanged; only which
# file it is read out of moved.
src = open(os.path.join(BASE, "oa_windows.py"), encoding="utf-8").read()
i = src.index("async def _watch_tray_minimize")
body = src[i:src.index("\ndef _embed_icon_in_module", i)]


def code_only(text):
    """Strip comment lines. What matters is what the code DOES — a comment explaining
    the old bug must not read as the bug still being there."""
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith("#"))


body_code = code_only(body)
chk("it does not await page.wait_for_timeout to pace itself",
    "page.wait_for_timeout" not in body_code,
    "one page error there killed the watcher for the rest of the run")
chk("it sleeps independently of the page", "asyncio.sleep" in body)
chk("it only gives up when the browser is actually gone", "ctx.pages" in body)
# The re-assert-every-tick behaviour is what beats things that pop the window back up.
chk("it re-asserts hidden on every tick, not just on change",
    "_win_set_tray_hidden(hwnd, True)" in body and "while True" in body)

print("\n2) a hidden run is sized like a visible one, just off-screen")
def body_of(text, start):
    """From a def to the next top-level def, or to the end of the file. The 'next def' anchor
    on its own broke the moment _apply_window_position became the LAST thing in its file."""
    ends = [text.find(pat, start + 10) for pat in ("\nasync def ", "\ndef ", "\nclass ")]
    ends = [e for e in ends if e != -1]
    return text[start:min(ends)] if ends else text[start:]


j = src.index("async def _apply_window_position")
apply_body = body_of(src, j)
chk("the hidden path still sets window bounds",
    "setWindowBounds" in apply_body.split("TRAY_MINIMIZE_FLAG")[1][:1200],
    "skipping the sizing is what left Chrome at its small default")
chk("it uses the same left-half/full-height maths", "aw // 2" in apply_body)
chk("it parks off-screen via the shared constant", "_HIDDEN_WINDOW_X" in apply_body)
_off_start = src.index("def _offscreen_args")
_off = src[_off_start:_off_start + 1400]
chk("the launch argument uses that same constant",
    "_HIDDEN_WINDOW_X" in _off, _off[-160:])
chk("a visible run is still snapped to the left and focused",
    '"left": 0, "top": 0' in apply_body and "AttachThreadInput" in src)

print("\n3) the real hide/restore, on a real window")
PROFILE = tempfile.mkdtemp(prefix="otoy_tray_probe_")


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            PROFILE, headless=False,
            args=["--window-position=200,200", "--window-size=900,700"])
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("about:blank")
        await asyncio.sleep(2.0)     # let the window materialise

        hwnd = oa._win_find_automation_hwnd()
        chk("our browser window is found", bool(hwnd), f"hwnd={hwnd}")
        if not hwnd:
            await ctx.close()
            return

        import ctypes
        from ctypes import wintypes as _wt
        u32 = ctypes.windll.user32
        u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        u32.IsIconic.argtypes = [ctypes.c_void_p]
        chk("it starts out visible", bool(u32.IsWindowVisible(hwnd)))

        def _parked():
            # The hide path PARKS at x=-32000 and never minimizes — a minimized (iconic)
            # window freezes its renderer, which froze thumbnails whenever the app sat in
            # the tray. Parked counts as hidden; this check predates that design.
            r = _wt.RECT()
            u32.GetWindowRect(hwnd, ctypes.byref(r))
            return r.left <= -20000

        oa._win_set_tray_hidden(hwnd, True)
        await asyncio.sleep(0.6)
        hidden = (not u32.IsWindowVisible(hwnd)) or bool(u32.IsIconic(hwnd)) or _parked()
        chk("hiding it actually takes it off the screen", hidden,
            "visible, not minimized and on a monitor = the reported bug")

        oa._win_set_tray_hidden(hwnd, False)
        await asyncio.sleep(0.6)
        chk("and it comes back when restored",
            bool(u32.IsWindowVisible(hwnd)) and not bool(u32.IsIconic(hwnd)),
            "a window that can't be restored is worse than one that never hid")

        await ctx.close()

async def run_offscreen():
    """The case that regressed: a window launched OFF-SCREEN, as a hidden run does.

    Section 3 above only ever launches at 200,200, so hide/restore was never exercised on a
    window parked off every monitor — and BOTH directions were broken there:

      * restoring moved the window BEFORE un-minimizing it, which Windows ignores, so it
        came back at off-monitor coordinates: a taskbar button and nothing on the desktop.
      * hiding could not minimize a window that was on no monitor, so the safety check
        undid the tool-window style and its taskbar button reappeared.

    Both were reported by the user after a closed-app scheduled run.
    """
    from playwright.async_api import async_playwright
    import ctypes
    prof = tempfile.mkdtemp(prefix="otoy_tray_off_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(
                prof, headless=False,
                args=[f"--window-position={ow._HIDDEN_WINDOW_X},0",
                      "--window-size=1200,900"])
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto("about:blank")
            await asyncio.sleep(2.0)

            u32 = ctypes.windll.user32
            for fn in ("IsWindowVisible", "IsIconic"):
                getattr(u32, fn).argtypes = [ctypes.c_void_p]

            from ctypes import wintypes as wt
            u32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            u32.GetWindowLongW.restype = ctypes.c_long
            TOOLWINDOW = 0x80

            hwnd = oa._win_find_automation_hwnd()

            def rect():
                r = wt.RECT()
                u32.GetWindowRect(hwnd, ctypes.byref(r))
                return r

            def has_taskbar_button():
                return not (u32.GetWindowLongW(hwnd, -20) & TOOLWINDOW)

            chk("the off-screen window is found", bool(hwnd), f"hwnd={hwnd}")
            if not hwnd:
                await ctx.close()
                return
            chk("it starts off every monitor", rect().left < -10000, rect().left)

            print("   hide it, as the tray watcher does")
            oa._win_set_tray_hidden(hwnd, True)
            await asyncio.sleep(0.9)
            chk("it hides even though it started off-screen",
                bool(u32.IsIconic(hwnd)) or not bool(u32.IsWindowVisible(hwnd))
                or rect().left <= -20000)   # parked off-screen counts as hidden (never iconic)
            chk("and its taskbar button is GONE", not has_taskbar_button(),
                "reported as 'does not hide itself on the taskbar'")

            print("   restore it, as opening the app from the tray does")
            oa._win_set_tray_hidden(hwnd, False)
            await asyncio.sleep(0.9)
            chk("it is visible", bool(u32.IsWindowVisible(hwnd))
                and not bool(u32.IsIconic(hwnd)))
            chk("it is ON a monitor, not parked off-screen", rect().left > -10000, rect().left)
            chk("and it has a taskbar button again", has_taskbar_button())

            print("   hide it a SECOND time")
            oa._win_set_tray_hidden(hwnd, True)
            await asyncio.sleep(0.9)
            chk("it hides again",
                bool(u32.IsIconic(hwnd)) or not bool(u32.IsWindowVisible(hwnd))
                or rect().left <= -20000)   # parked off-screen counts as hidden (never iconic)
            chk("and the taskbar button goes away again", not has_taskbar_button(),
                "the second hide is what the user reported failing")

            oa._win_set_tray_hidden(hwnd, False)
            await ctx.close()
    finally:
        shutil.rmtree(prof, ignore_errors=True)


try:
    asyncio.run(run())
    print("\n4) an OFF-SCREEN window survives hide -> restore -> hide")
    asyncio.run(run_offscreen())
finally:
    shutil.rmtree(PROFILE, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
