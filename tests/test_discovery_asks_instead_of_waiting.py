"""Discovery asks the page instead of waiting on it — and asks once (§B, B41 and B42, 2026-09-10).

A full re-scan of the catalogue visits ~1,150 models. Two things made it slow for no reason:

  * capture_help_tooltips paid three FIXED sleeps per help button — 200 ms for a scroll to settle,
    250 ms for the popover to open, 120 ms for it to close — whether or not the thing waited for
    had already happened. 9,374 tooltips in the catalogue is 1.48 hours of standing still per
    re-scan. The waits are polls with the same ceilings now, so each ends the moment its own
    question answers yes.
  * select_model_and_scan read one unchanged form with FOUR separate evaluates; three of the round
    trips were avoidable, about 3,400 per full scan. It is one composite program now, each part
    try/caught inside the page so one part throwing cannot blank the other three.

Driven against a fake page that records every call, without a browser.
"""
import asyncio
import io
import os
import re
import sys

BASE = os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


import auto_trainer as T                                                 # noqa: E402
import discover_models as D                                              # noqa: E402


class _Keyboard:
    def __init__(self, log):
        self.log = log

    async def press(self, key):
        self.log.append(("press", key))


class _Mouse:
    def __init__(self, log):
        self.log = log

    async def click(self, x, y):
        self.log.append(("click", x, y))


class FakePage:
    """Three help buttons, on screen; a popover that is open right after a click and gone right
    after Escape. Every evaluate and every wait is recorded."""
    def __init__(self):
        self.log = []
        self.keyboard = _Keyboard(self.log)
        self.mouse = _Mouse(self.log)
        self.open = False

    async def evaluate(self, js, *args):
        self.log.append(("evaluate", js[:60]))
        if "Show help" in js and "length" in js and "getBoundingClientRect" not in js:
            return 3                                                  # the count
        if "getBoundingClientRect" in js and "label" in js:           # coords + label
            return {"label": f"Field {args[0]}", "x": 10, "y": 20 + args[0], "vh": 900}
        if "getBoundingClientRect" in js:                             # on-screen predicate
            return True
        if "role=\"dialog\"" in js or "role=\"tooltip\"" in js:
            if js.lstrip().startswith("() =>") and "!Array" in js:    # gone predicate
                return not self.open
            if "some(" in js:                                         # open predicate
                return self.open
            return "help text for this field" if self.open else ""   # the text read
        return None

    async def wait_for_timeout(self, ms):
        self.log.append(("wait", ms))


class _ClickOpens(FakePage):
    """The popover opens on the click and closes on Escape - as the real Radix dialog does."""
    async def evaluate(self, js, *args):
        return await super().evaluate(js, *args)

    def __init__(self):
        super().__init__()
        self.mouse = self
        self.keyboard = self

    async def click(self, x, y):
        self.log.append(("click", x, y))
        self.open = True

    async def press(self, key):
        self.log.append(("press", key))
        if key == "Escape":
            self.open = False


print("1) THE TOOLTIP CAPTURE NEVER SLEEPS (B41)")
pg = _ClickOpens()
tips = asyncio.run(T.capture_help_tooltips(pg))
waits = [e for e in pg.log if e[0] == "wait"]
evals = [e for e in pg.log if e[0] == "evaluate"]
chk(f"three help buttons captured ({len(tips)})", len(tips) == 3, tips)
chk(f"  with no fixed wait at all ({len(waits)})", not waits, waits[:4])
chk(f"  and a bounded number of page reads per button ({len(evals)} for 3)", len(evals) <= 1 + 3 * 5, len(evals))
chk("  each popover was opened and closed in turn",
    [e for e in pg.log if e[0] in ("click", "press")] == [("click", 10, 20), ("press", "Escape"),
                                                          ("click", 10, 21), ("press", "Escape"),
                                                          ("click", 10, 22), ("press", "Escape")],
    [e for e in pg.log if e[0] in ("click", "press")])
src = io.open(os.path.join(BASE, "auto_trainer.py"), encoding="utf-8").read()
body = src[src.index("async def capture_help_tooltips("):]
body = body[:body.index("\nasync def ", 10)]
chk("the function's own text carries no wait_for_timeout", "wait_for_timeout" not in body,
    "a fixed sleep is back beside the polls")

print("\n2) ONE READ OF THE FORM, NOT FOUR (B42)")


class _ScanPage(FakePage):
    async def evaluate(self, js, *args):
        self.log.append(("evaluate", js[:60]))
        if "part('settings'" in js:
            return {"settings": [{"label": "Size", "options": ["A", "B"]}], "deep": None,
                    "file_inputs": [{"accept": "image/*"}], "repeating_groups": []}
        return 0


_real_select, _real_tips = D._select_with_retry, D.capture_help_tooltips


async def _selected(page, name):
    return False                                                       # selected, and published


async def _no_tips(page):
    return []


D._select_with_retry, D.capture_help_tooltips = _selected, _no_tips
try:
    pg2 = _ScanPage()
    settings, extras = asyncio.run(D.select_model_and_scan(pg2, "Probe"))
    scans = [e for e in pg2.log if e[0] == "evaluate"]
    chk(f"the form is read in one round trip ({len(scans)})", len(scans) == 1, scans)
    chk("  and every part reached its field", settings and extras.get("file_inputs") == [{"accept": "image/*"}]
        and extras.get("repeating_groups") == [], (settings, extras.get("file_inputs")))
finally:
    D._select_with_retry, D.capture_help_tooltips = _real_select, _real_tips

dsrc = io.open(os.path.join(BASE, "discover_models.py"), encoding="utf-8").read()
chk("the composite is wrapped where it is defined", bool(re.search(r"^SCAN_ALL_JS = with_slot_stop\(", dsrc, re.M)),
    "an unwrapped program throws on its first VISIBLE( and blanks every model (the A9 shape)")
chk("  and no marker survives in it", "VISIBLE(" not in D.SCAN_ALL_JS.replace("VISIBLE(", "", 0) or
    not re.search(r"(?<![\w.])VISIBLE\(", D.SCAN_ALL_JS), "a marker reached the page")
chk("  and every part is guarded inside the page", D.SCAN_ALL_JS.count("part('") == 4 and "catch (e)" in D.SCAN_ALL_JS,
    D.SCAN_ALL_JS.count("part('"))
fn = dsrc[dsrc.index("async def select_model_and_scan("):]
fn = fn[:fn.index("\nasync def ", 10) if "\nasync def " in fn[10:] else len(fn)]
chk("  and the function evaluates only the composite (plus the tooltips it delegates)",
    fn.count("page.evaluate(") == 1, fn.count("page.evaluate("))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
