"""Minimize to Tray must hide the SCAN browser too, not just the model-run browser.

REPORTED LIVE, on the installed app, mid environment switch with a lot of new models being
added: "not hiding the secondary browser on minimize to tray."

A scan — an environment switch, "Update New Models", a Popular & Favorites sync, the trainer —
opens its own Chrome window on browser_profile_discovery, a separate profile from the run's so
the two can be on screen at once. tray_watch.py is what makes that window follow the button.

THE CAUSE, and it is a repeat of a bug already fixed elsewhere. tray_watch had its own window
finder, matching on the page TITLE, which refused to answer when more than one window matched:

    return matches[0] if len(matches) == 1 else None

The engine's finder had exactly that defect and was fixed for it — its docstring spells out
"return None whenever more than one window matched rather than guess... nothing was logged;
the button just appeared not to work." The fix never reached the copy. An environment switch is
precisely when it bites: a scan browser and a run browser are both on the OTOY site with the
same title, so the count is two, so the answer is None, so nothing hides and nothing is said.

There was a second, quieter half. The finder's last-resort strategy matches Chrome's command
line against OUR profile directory, and that was hard-coded to the RUN's profile — so a scan
asking "which window is mine?" could be handed the run's window.

This suite pins the shape (one implementation, no refuse-when-ambiguous, profile passed
through) and then does the thing that was reported: launches a real off-the-shelf Chromium as a
scan browser and drives the real tray_watch.watch over it.

SAFETY NOTE for anyone editing this: it passes a profile name that matches nothing real, so the
window lookup can only ever resolve through process descent — its own child browser. Without
that, a test run while a genuine scan is in progress could find and hide the USER's live scan
window.
"""
import asyncio
import io
import os
import re
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import oa_windows as ow
import tray_watch

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


def code_only(text):
    """Executable lines only — no comments, and no docstrings.

    Dropping only '#' lines is not enough, and this suite proved it on itself: the DOCSTRING
    that quotes the bad line of code counted as the bad line of code. A test that matches its
    own explanation of a bug reports the bug as still present forever.
    """
    import ast as _ast
    out, spans = [], []
    try:
        tree = _ast.parse(text)
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Expr) and isinstance(node.value, _ast.Constant) \
                    and isinstance(node.value.value, str):
                spans.append((node.lineno, getattr(node, "end_lineno", node.lineno)))
    except SyntaxError:
        pass
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("#"):
            continue
        if any(lo <= i <= hi for lo, hi in spans):
            continue
        out.append(line)
    return "\n".join(out)


print("1) there is ONE window implementation, not a copy per caller")
tw = code_only(read("tray_watch.py"))
chk("tray_watch uses the shared window module", "import oa_windows" in tw)
chk("it does not define its own window finder", "def _find_hwnd_by_title" not in tw,
    "a private copy is how the engine's fix failed to reach this path")
chk("it does not define its own hide", "def _set_hidden" not in tw,
    'its own comment called this a "faithful copy" — two copies of one thing')
chk("it does not define its own raise-to-front", "def _raise_to_front" not in tw)
chk("it calls the shared finder", "_win_find_automation_hwnd" in tw)
chk("and the shared hide", "_win_set_tray_hidden" in tw)

print("\n2) no window finder refuses to answer just because it is ambiguous")
# The exact shape of the reported bug. Picking the largest window is wrong far less often
# than picking nothing, and picking nothing is silent.
for f in ("oa_windows.py", "tray_watch.py", os.path.basename(__file__)):
    src = code_only(read(f) if f != os.path.basename(__file__)
                    else read(os.path.join("tests", f)))
    bad = re.findall(r"matches\[0\]\s+if\s+len\(matches\)\s*==\s*1\s+else\s+None", src)
    chk(f"{f} has no refuse-when-several-match finder", not bad, bad)

print("\n3) the scan's own profile is what identifies the scan's window")
win = read("oa_windows.py")
chk("the profile is a parameter of the pid lookup",
    "def _win_pids_holding_profile(profile_name=" in win,
    "hard-coded to the run's profile, a scan was handed the RUN's window")
chk("and of the window finder",
    "def _win_find_automation_hwnd(profile_name=" in win)
chk("the finder passes it down", "_win_pids_holding_profile(profile_name)" in win)
chk("tray_watch defaults to the scan profile",
    'SCAN_PROFILE = "browser_profile_discovery"' in read("tray_watch.py"))
chk("and hands it to the finder",
    "_win_find_automation_hwnd(profile_name)" in tw)
# Every scan script must actually be on that profile, or the default is a lie.
for f in ("discover_models.py", "sync_popular_favorites.py", "auto_trainer.py"):
    chk(f"{f} really uses browser_profile_discovery",
        "browser_profile_discovery" in read(f))

print("\n4) every scan script attaches the watcher at all")
for f, _tag in (("discover_models.py", "discovery"), ("sync_popular_favorites.py", "sync"),
               ("auto_trainer.py", "trainer")):
    body = code_only(read(f))
    chk(f"{f} starts tray_watch.watch", "tray_watch.watch(" in body,
        "without this its window ignores the button entirely")

print("\n5) a failure to find the window is SAID, not swallowed")
chk("tray_watch reports when it cannot hide the window",
    "could not find the" in tw and "stay on screen" in tw,
    "the old version failed silently, so this had to be reported by eye")

print("\n6) BEHAVIOUR — a real scan browser, hidden by the real watcher")
if sys.platform != "win32":
    print("  skip  not Windows")
else:
    import ctypes
    from ctypes import wintypes
    PROFILE = tempfile.mkdtemp(prefix="otoy_scan_tray_")
    FLAG = tray_watch.TRAY_MINIMIZE_FLAG
    had_flag = os.path.exists(FLAG)

    async def run():
        global ok
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(
                PROFILE, headless=False,
                args=["--window-position=150,150", "--window-size=1000,760"])
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto("about:blank")
            await asyncio.sleep(2.0)

            u32 = ctypes.windll.user32
            for fn in ("IsWindowVisible", "IsIconic"):
                getattr(u32, fn).argtypes = [ctypes.c_void_p]
            u32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            u32.GetWindowLongW.restype = ctypes.c_long
            TOOLWINDOW = 0x80

            # A profile name that matches nothing on disk, so the lookup can ONLY resolve via
            # process descent — this test's own child browser, never a live scan's window.
            NEVER = "__no_such_profile_for_tests"
            hwnd = ow._win_find_automation_hwnd(NEVER)
            chk("the scan browser window is found by process, not by title", bool(hwnd),
                f"hwnd={hwnd}")
            if not hwnd:
                await ctx.close()
                return
            chk("it starts visible", bool(u32.IsWindowVisible(hwnd)))

            # OPEN A SECOND WINDOW WITH THE SAME TITLE. This is the environment-switch
            # condition that broke the title-based finder: two windows, identical caption.
            second = await ctx.new_page()
            await second.goto("about:blank")
            await asyncio.sleep(1.0)

            task = asyncio.create_task(
                tray_watch.watch(page, "test-scan", poll_ms=200, profile_name=NEVER))
            try:
                with open(FLAG, "w", encoding="utf-8") as f:
                    f.write("1")
                await asyncio.sleep(2.0)
                # Three ways a window can be off the user's screen, and PARKED is the
                # deliberate one: a minimized (iconic) window freezes its renderer, which
                # froze thumbnails whenever the app sat in the tray — so the hide path now
                # moves the window to x=-32000 and never minimizes. The later sections of
                # this suite were taught that; this first check still called parked
                # "visible and not minimized" and failed the exact behaviour we want.
                rect = wintypes.RECT()
                u32.GetWindowRect(hwnd, ctypes.byref(rect))
                hidden = ((not u32.IsWindowVisible(hwnd)) or bool(u32.IsIconic(hwnd))
                          or rect.left <= -20000)
                chk("pressing Minimize to Tray hides the scan browser", hidden,
                    "visible, not minimized and on-screen = exactly what was reported")
                chk("and it leaves no taskbar button",
                    bool(u32.GetWindowLongW(hwnd, -20) & TOOLWINDOW),
                    "a tray hide that leaves a button behind is only half of it")

                os.remove(FLAG)
                await asyncio.sleep(2.0)
                chk("Restore brings it back",
                    bool(u32.IsWindowVisible(hwnd)) and not bool(u32.IsIconic(hwnd)),
                    "a window that cannot be restored is worse than one that never hid")
                chk("and its taskbar button returns",
                    not (u32.GetWindowLongW(hwnd, -20) & TOOLWINDOW))
            finally:
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
                await ctx.close()

    try:
        asyncio.run(run())
    except Exception as e:
        chk("the behavioural check ran", False, repr(e))
    finally:
        try:
            if os.path.exists(FLAG) and not had_flag:
                os.remove(FLAG)
            elif had_flag and not os.path.exists(FLAG):
                open(FLAG, "w").close()
        except OSError:
            pass
        shutil.rmtree(PROFILE, ignore_errors=True)
        print("  tray flag state restored")

print()
print("AND NOTHING DRAGS A HIDDEN BROWSER BACK ONTO THE SCREEN")
# THE OTHER HALF OF THE SAME REPORTED SYMPTOM. tray_watch hiding the window is useless if the
# positioning step then moves it to left:0 on the visible monitor and deliberately steals focus
# — which is exactly what a scan or a sync did, because _apply_window_position existed in FOUR
# copies and they had drifted into two disjoint halves:
#
#   the run's (oa_windows)      knew about the tray flag, knew nothing about saved prefs
#   the scan's and the sync's   knew about saved prefs, knew nothing about the tray flag
#
# So each was missing the other's fix, and the fix that mattered here — "a hidden run must not
# be snapped onto the screen" — had only ever been applied to one of the four.
#
# Driven against a fake CDP session rather than a real browser: what is being proven is which
# BOUNDS get sent, and that is a decision, not a rendering.
import ast as _ast     # noqa: E402
import json as _json  # noqa: E402


class _FakeCdp:
    def __init__(self):
        self.bounds = None

    async def send(self, method, params=None):
        if method == "Browser.getWindowForTarget":
            return {"windowId": 7}
        if method == "Browser.setWindowBounds":
            self.bounds = params["bounds"]
        return {}


class _FakeCtx:
    def __init__(self, cdp):
        self._cdp = cdp

    async def new_cdp_session(self, page):
        return self._cdp


class _FakePage:
    """A 4K screen — the resolution the user actually runs, and the one where a
    wrongly-restored saved bound would land the window off the edge."""
    async def evaluate(self, js):
        return {"aw": 3840, "ah": 2100}

    async def wait_for_timeout(self, ms):
        await asyncio.sleep(0)


_wtmp = tempfile.mkdtemp(prefix="otoy_winpos_")
_prefs = os.path.join(_wtmp, "window_prefs.json")
with io.open(_prefs, "w", encoding="utf-8") as _f:
    _json.dump({"screen": {"aw": 3840, "ah": 2100},
                "bounds": {"left": 640, "top": 40, "width": 1200, "height": 1600}}, _f)

_real_tray_flag = ow.TRAY_MINIMIZE_FLAG
ow.TRAY_MINIMIZE_FLAG = os.path.join(_wtmp, "tray.flag")     # never touch the real one


async def _bounds_for(tray):
    if tray:
        io.open(ow.TRAY_MINIMIZE_FLAG, "w").write("1")
    elif os.path.exists(ow.TRAY_MINIMIZE_FLAG):
        os.remove(ow.TRAY_MINIMIZE_FLAG)
    cdp = _FakeCdp()
    await ow._apply_window_position(_FakePage(), _FakeCtx(cdp))
    return cdp.bounds


try:
    # A STALE window_prefs.json IS WRITTEN ABOVE AND MUST CHANGE NOTHING.
    #
    # This used to read "where the user dragged it is remembered (the scan's half of the
    # logic)", and asserted the window came back at 640/1200 from that file. That behaviour is
    # what the owner reported as broken: the installed app's copy held 515x572 on a 2752-wide
    # screen, so the scan browser opened tiny in the corner, saved the same size on the way
    # out, and did it again next run. The specification is that the secondary browser opens
    # snapped to the left half, so the remembering is gone — reader, writer and file.
    #
    # The file is still created by this suite ON PURPOSE. An override that has been deleted
    # and an override that merely found no file to read look identical from the outside, and
    # only one of them stays fixed. See test_the_second_browser_takes_the_left_half for the
    # source-level half of this.
    _b = asyncio.run(_bounds_for(tray=False))
    chk("a stale saved position cannot shrink it — the left half, computed for THIS screen",
        _b and _b["left"] == 0 and _b["width"] == 1920, f"{_b} — a remembered size is being "
        f"honoured again, which is how 515x572 kept coming back")

    _b = asyncio.run(_bounds_for(tray=True))
    chk("MINIMIZED TO TRAY: it stays off-screen",
        _b and _b["left"] == ow._HIDDEN_WINDOW_X, f"{_b} — this is the reported flash: the "
        f"browser launches off-screen and is then dragged onto the visible monitor")
    chk("and is still sized like a visible run, so a sign-in prompt appears correctly",
        _b and _b["width"] == 1920 and _b["height"] == 2100, _b)
finally:
    ow.TRAY_MINIMIZE_FLAG = _real_tray_flag
    shutil.rmtree(_wtmp, ignore_errors=True)

# One definition, so the halves cannot drift apart again. playwright_mcp_server keeps its own:
# it is the MCP testing browser, launched by hand and never part of a run, and it has no ctx to
# open a CDP session from.
_defs = []
for _f in sorted(os.listdir(BASE)):
    if not _f.endswith(".py") or _f == "playwright_mcp_server.py":
        continue
    _s = io.open(os.path.join(BASE, _f), encoding="utf-8", errors="replace").read()
    for _n in _ast.walk(_ast.parse(_s)):
        if (isinstance(_n, (_ast.FunctionDef, _ast.AsyncFunctionDef))
                and _n.name == "_apply_window_position"
                and (_n.end_lineno - _n.lineno) > 12):     # a thin pass-through is not a copy
            _defs.append(f"{_f}:{_n.lineno}")
chk("only one real implementation of window positioning", len(_defs) == 1,
    f"{_defs} — four copies is how the tray fix ended up in one of them")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
