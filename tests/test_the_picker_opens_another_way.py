"""A swallowed click on the model button is not the end of the attempt.

TWENTY-FOUR MODELS FAILED A WHOLE RUN with "Model selection never switched to X — page still
shows Y", and the reason none of them could be diagnosed afterwards is that one sentence covers
two opposite failures:

    the picker never opened          → the button click went nowhere
    the picker opened and was used   → the option was clicked and the page did not change

The first was real and had exactly one cure wired up. The coordinate click is used deliberately
(locator.click() genuinely hangs on this React app mid-render) but it has its own failure mode
the code never checked for: anything painted over the button absorbs it, and a mouse click
reports success either way. Measured live against the real site with a point sitting under a
sticky panel — mouse click: no dialog; element.click(): dialog open. Both are one line, and
only one of them was ever tried.

So this drives the opener with a page where the coordinate click is swallowed and a real click
is not, and asserts it still opens. Remove the fallback and this fails.
"""
import asyncio
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_navigation as nav                                              # noqa: E402


class _Waiter:
    def __init__(self, page):
        self.page = page

    async def wait_for(self, state=None, timeout=None):
        if not self.page.dialog_open:
            raise RuntimeError("not visible")
        return True

    async def click(self, timeout=None, force=None):
        self.page.presses.append("forced")
        if self.page.opens_on == "forced":
            self.page.dialog_open = True


class _Locator:
    def __init__(self, page):
        self.first = _Waiter(page)


class _Mouse:
    def __init__(self, page):
        self.page = page

    async def click(self, x, y):
        self.page.presses.append("mouse")
        if self.page.opens_on == "mouse":
            self.page.dialog_open = True


class FakePage:
    """The smallest page the opener can be driven against.

    `opens_on` decides which press actually works, `covered` decides what the click point
    reports being under — the two things the real site varies and the code has to survive.
    """

    def __init__(self, opens_on, covered=False):
        self.opens_on = opens_on
        self.covered = covered
        self.dialog_open = False
        self.presses = []
        self.mouse = _Mouse(self)

    def locator(self, _sel):
        return _Locator(self)

    async def evaluate(self, js, arg=None):
        if "elementFromPoint" in js:
            return ({"hit": False, "what": "DIV.sticky"} if self.covered else {"hit": True})
        if "b.click()" in js:
            self.presses.append("element.click()")
            if self.opens_on == "element.click()":
                self.dialog_open = True
            return None
        if "dialogCount" in js:
            return {"dialogCount": int(self.dialog_open),
                    "searchInputCount": int(self.dialog_open)}
        return None

    async def wait_for_timeout(self, _ms):
        return None


def run(page):
    return asyncio.get_event_loop().run_until_complete(
        nav._press_the_picker_button(page, "button", "input", {"x": 10.0, "y": 20.0}))


asyncio.set_event_loop(asyncio.new_event_loop())

print("THE ORDINARY CASE IS UNCHANGED — the coordinate click still goes first")
p = FakePage(opens_on="mouse")
how, why = run(p)
chk("a working coordinate click opens it", how == "mouse", f"got {how!r} / {why!r}")
chk("  and nothing else is tried", p.presses == ["mouse"], str(p.presses))

print("\nA SWALLOWED COORDINATE CLICK FALLS BACK INSTEAD OF FAILING THE MODEL")
p = FakePage(opens_on="element.click()")
how, why = run(p)
chk("the picker still opens", how == "element.click()", f"got {how!r} / {why!r}")
chk("  and the coordinate click was genuinely tried first",
    p.presses[0] == "mouse", str(p.presses))

print("\nA COVERED CLICK POINT SKIPS STRAIGHT PAST THE CLICK THAT CANNOT WORK")
p = FakePage(opens_on="element.click()", covered=True)
how, why = run(p)
chk("the picker still opens", how == "element.click()", f"got {how!r} / {why!r}")
chk("  and no mouse click was wasted on a covered point",
    "mouse" not in p.presses, str(p.presses))

print("\nAND THE LAST RESORT IS TRIED TOO")
p = FakePage(opens_on="forced")
how, why = run(p)
chk("a forced click is reached", how == "a forced click", f"got {how!r} / {why!r}")

print("\nWHEN NOTHING WORKS IT SAYS SO, WITH WHAT IT SAW")
p = FakePage(opens_on="nothing")
how, why = run(p)
chk("it reports failure", how is None, f"got {how!r}")
chk("  and the reason names the state, not just 'failed'",
    bool(why) and "searchInputCount" in str(why), repr(why))

print("\nAND THE STORED FAILURE TELLS THE TWO CAUSES APART")
# The message that reaches run_log is the only record that survives the run, and for a whole
# run it said the same fourteen words whichever of the two had happened.
_src = io.open(os.path.join(BASE, "oa_navigation.py"), encoding="utf-8").read()
_i = _src.index("Model selection never switched to")
_tail = _src[_i:_i + 700]
chk("it carries the last attempt's own reason", "last attempt: {selection_error}" in _tail,
    "without this, 'never switched' cannot be told from 'never opened' after the fact")
chk("  and says so explicitly when the click DID land",
    "the page did not change" in _tail)

print("\nAND A REMEMBERED SELECTION IS DELETED, NOT JUST NAVIGATED AWAY FROM")
_j = _src.index("if verify_attempt > 0:")
_retry = _src[_j:_j + 1800]
chk("the retry clears the stored model keys", "removeItem" in _retry,
    "the bounce was written because the selection survives a reload — so it survives the "
    "bounce too")
chk("  and never touches anything that could be a sign-in",
    "auth|token|session" in _retry,
    "clearing storage wholesale would sign the browser out mid-run")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
