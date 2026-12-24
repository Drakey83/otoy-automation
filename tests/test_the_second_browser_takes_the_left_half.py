"""The secondary browser opens snapped to the left half, every time.

THE OWNER'S SPECIFICATION, and it had been quietly overridable for as long as the override
existed: "The Secondary browser is supposed to open up full screen snapped to the left side."

WHAT WENT WRONG, and why it kept going wrong. The scan and the sync used to SAVE their window
bounds on the way out and RESTORE them next time — "remember where the user dragged it". The
installed app's window_prefs.json held:

    {"bounds": {"left": 0, "top": 0, "width": 515, "height": 572}, ...}

on a 2752-wide screen. So the scan browser opened 515x572 in the corner, saved that same size
again on its way out, and did it again the next run, and the next. The code was doing exactly
what it said; the DATA was the fault. And window_prefs.json is app-owned data that no deploy
replaces, so every fix shipped to the installed app left the bad value sitting there.

FOUR COPIES OF THE RESTORE, which is why fixing it once would not have finished it: the shared
positioner (read by the scan and the sync) and a fourth in playwright_mcp_server. That last one
read the same file and would have gone on applying 515x572 to the inspection browser after the
scan was fixed.

A SIZE GUARD IS THE WRONG FIX. "Ignore a saved size under 800px" keeps a mechanism whose whole
purpose is to override the stated layout, and leaves the next bad value to find a threshold that
lets it through. The override is gone instead. There is now no path by which the window is
anything but the left half.
"""

import asyncio
import inspect
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(name, cond, extra=""):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}" + ("" if cond else "   " + extra))
    ok = ok and bool(cond)
    return bool(cond)


import oa_windows as w   # noqa: E402


class FakeCdp:
    """Records what bounds were asked for, so the check reads the DECISION and not a screenshot."""

    def __init__(self):
        self.sent = []

    async def send(self, method, params=None):
        self.sent.append((method, params or {}))
        if method == "Browser.getWindowForTarget":
            return {"windowId": 7}
        return {}

    async def detach(self):
        pass


class FakePage:
    def __init__(self, aw, ah):
        self.aw, self.ah = aw, ah

    async def evaluate(self, js, *a):
        return {"aw": self.aw, "ah": self.ah}

    async def bring_to_front(self):
        pass

    @property
    def url(self):
        return "https://dev.example.com/"


class FakeCtx:
    def __init__(self, cdp):
        self._cdp = cdp

    async def new_cdp_session(self, page):
        return self._cdp


def bounds_asked_for(sent):
    for method, params in sent:
        if method == "Browser.setWindowBounds":
            return params.get("bounds") or {}
    return {}


async def position_on(aw, ah):
    cdp = FakeCdp()
    await w._apply_window_position(FakePage(aw, ah), FakeCtx(cdp))
    return bounds_asked_for(cdp.sent)


async def main():
    global ok
    # The owner's own screen, the one the bad value was saved on.
    print("\nthe left half of the owner's screen (2752x1108)")
    b = await position_on(2752, 1108)
    chk("it asks for the left half, full height",
        (b.get("left"), b.get("top"), b.get("width"), b.get("height")) == (0, 0, 1376, 1108),
        f"asked for {b}")
    chk("  and not the 515x572 that kept coming back",
        (b.get("width"), b.get("height")) != (515, 572), f"asked for {b}")
    chk("  as a normal window, not minimised", b.get("windowState") == "normal", f"{b}")

    # COMPUTED FRESH, not a constant. The owner uses more than one machine, and a hard-coded
    # 1376 would be wrong on every other screen while passing the check above.
    print("\ncomputed from the screen it is actually on")
    for aw, ah, want_w in ((1920, 1080, 960), (3840, 2160, 1920), (1366, 768, 683)):
        b = await position_on(aw, ah)
        chk(f"  {aw}x{ah} -> {want_w} wide, {ah} tall",
            (b.get("width"), b.get("height")) == (want_w, ah), f"asked for {b}")


asyncio.run(main())

print()
print("AND NO REMEMBERED SIZE CAN OVERRIDE IT AGAIN")
# The behavioural checks above pass whether or not window_prefs.json happens to exist on THIS
# machine, so on their own they would go green again the moment someone reintroduced the
# restore. These read the source instead.
sig = inspect.signature(w._apply_window_position)
chk("the positioner takes no saved-bounds argument", "saved_prefs" not in sig.parameters,
    f"signature is {sig} — a caller can still hand it a size to prefer")
chk("  and the reader that applied one is gone",
    not hasattr(w, "_saved_bounds"), "oa_windows._saved_bounds still exists")

READS = re.compile(r"window_prefs\.json")
offenders = []
for name in sorted(os.listdir(BASE)):
    if not name.endswith(".py"):
        continue
    src = io.open(os.path.join(BASE, name), encoding="utf-8").read()
    # Strip comments and docstrings — every module that fixed this MENTIONS the filename, and
    # a check that reads its own explanation is this project's most repeated blind spot.
    code = "\n".join(ln.split("#", 1)[0] for ln in src.splitlines())
    code = re.sub(r'"""[\s\S]*?"""', "", code)
    if READS.search(code):
        offenders.append(name)
chk(f"no module reads window_prefs.json any more ({len(offenders)} do)", not offenders,
    f"still read by: {', '.join(offenders)}")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
