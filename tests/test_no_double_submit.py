"""One Create press must never produce two generations.

Measured on a real run, not theorised. A single logged submission

    21:47:33 -> XAI - Grok Imagine (Edit) [T2V]

produced TWO jobs in the site's own history, 1.5 seconds apart:

    job_1785725253749_y5acc8jf1   21:47:33.749
    job_1785725255262_shy88wqel   21:47:35.262

click_create clicked the button through a locator, and on ANY exception fell through to a
second click at raw coordinates. The assumption was that a click which raised did not
happen. That is false: a click can submit and then raise, because submitting is precisely
what detaches the button and moves the page out from under Playwright's post-click checks.
So the fallback re-submitted, and the run paid for two generations.

The app already had the right way to decide - _resubmit_if_queue_says_nothing_started
presses Create again only when the account queue positively shows no job for us. The
fallback skipped that guard entirely.

Exercises the real click_create against a button that submits and then makes the click
raise, which is the exact shape of the failure.
"""
import ast, asyncio, io, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
import otoy_automation as o  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# A Create button that counts presses and then REMOVES ITSELF, which is what a real
# submission does — and what makes Playwright's click raise after it has already landed.
PAGE = (
    "<button data-testid='submit-for-generation-button'>Create</button>"
    "<script>window.__submits = 0;"
    "const b = document.querySelector('button');"
    "b.addEventListener('click', () => { window.__submits++;"
    "  setTimeout(() => b.remove(), 10); });"
    "</script>"
)


class _MouseThatLandsThenRaises:
    """A mouse whose click SUBMITS and then raises — the shape of the real failure.

    THIS TEST WAS DEAD FOR AS LONG AS IT HAS EXISTED, and an independent review found it.
    It injected the failure into `page.locator`, because click_create used to press through a
    locator — the docstring at the top of this file still describes it that way. The code moved
    to `page.mouse.click` (see oa_create.py, "This used to be locator.click()"), the stub stopped
    being called by anything, and the three assertions below quietly began passing on an
    ORDINARY SUCCESSFUL CLICK. The branch this whole file is named after — the one that exists
    because a single Create press produced two jobs and two lots of credits — had never once
    been executed.

    The tell was in the output all along: line 95 PRINTS `reason=` and never asserted it, and it
    printed `reason=ok` where this scenario must give `clicked_with_error`. It does now, and that
    assertion is the one that would have caught this.
    """

    def __init__(self, page):
        self._page = page
        self.presses = 0

    async def click(self, _x=0, _y=0, **_kw):
        # It cannot be faked with page markup: the real failure is the click LANDING and the
        # post-click work then erroring because submitting detached the button. Removing the
        # button from a test page does not reproduce it — the click simply succeeds.
        self.presses += 1
        await self._page.evaluate("document.querySelector('button')?.click()")
        raise RuntimeError("Element is not attached to the DOM")


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        br = await p.chromium.launch()
        pg = await br.new_page()
        await pg.set_content(PAGE)

        # INJECTED WHERE THE CODE ACTUALLY PRESSES. click_create presses with
        # page.mouse.click — patching page.locator, as this did for its whole life, injects a
        # failure into something click_create never calls, so the run below was an ordinary
        # successful click and the error branch was never reached.
        fake_mouse = _MouseThatLandsThenRaises(pg)
        pg.mouse.click = fake_mouse.click        # type: ignore[method-assign]

        result = await o.click_create(pg)
        await pg.wait_for_timeout(600)
        submits = await pg.evaluate("window.__submits")

        print(f"     click_create returned {result}, reason={o.click_create.last_reason}")
        chk(f"the injected failure was actually reached ({fake_mouse.presses} press attempt(s))",
            fake_mouse.presses >= 1,
            "the stub was never called, so this test is measuring an ordinary click — which is "
            "exactly how it sat green for its whole life")
        chk("the button was pressed", submits >= 1, submits)
        chk("and pressed EXACTLY ONCE", submits == 1,
            f"{submits} submissions — each one is a real generation and real credits")
        chk("it reports the press so the caller can verify it", result is True, result)
        # THE ASSERTION THAT WOULD HAVE CAUGHT THIS. The reason was printed and never checked;
        # 'ok' means the click succeeded and the recovery branch never ran.
        chk("and it says the press landed WITH an error, so the queue check decides",
            o.click_create.last_reason == 'clicked_with_error',
            f"reason={o.click_create.last_reason!r} — 'ok' means the error path was never "
            f"entered and the double-charge guard is untested")
        await br.close()


asyncio.run(run())


# ---------------------------------------------------------------------------
# The structural invariant, which is what makes this fix cover EVERY model
# rather than the one it was reported on.
#
# There is exactly one function in the codebase that presses Create. Every model,
# and both phases (a normal run and the edit round, which both submit through
# _confirm_generation_started), go through it. If a second submit path is ever
# added, or if this one goes back to locator.click(), the double-charge returns
# for all ~1,100 models at once — so both facts are asserted here rather than
# left as something to remember.
# ---------------------------------------------------------------------------
print("\nstructural invariant: one submit path, no retrying click")
# The engine is several files now. Read them all, so a rule this suite enforces cannot be
# satisfied merely by the code having moved — and so no single move silently empties the check.
#
# EVERY ENGINE FILE, DISCOVERED — never a list. The list that used to be here named ten files
# and missed oa_watcher.py, which holds a real second call to click_create (the resubmit
# guard). The code was right; the check simply was not looking at it, so oa_watcher could have
# grown its own coordinate press and this suite would have stayed green — on the one thing in
# the app that spends money.
#
# A hand-written list of files is the same failure as a hand-written list of tests in a build
# script: it is correct on the day it is written and silently wrong afterwards.
_src = ""
_scanned = sorted(f for f in os.listdir(BASE)
                  if f.endswith(".py") and (f.startswith("oa_") or f in (
                      "otoy_automation.py", "run_scheduled.py", "server.py")))
for _f in _scanned:
    with open(os.path.join(BASE, _f), encoding="utf-8") as _fh:
        _src += _fh.read() + chr(10)
_lines = _src.split("\n")
chk("the scan covers the whole engine, including the watcher",
    "oa_watcher.py" in _scanned and len(_scanned) >= 15, _scanned)


# (A helper called _enclosing_def lived here, defined and never called by anything. Removed —
# apparatus that runs nowhere reads like coverage and is not.)


# A CHECK THAT WAS HERE AND COULD NOT FAIL, removed rather than patched.
#
# It read `any(f.startswith("async def click_create") for f in _press_fns)` — true the moment
# click_create presses the button, whatever ELSE also presses it. The one check whose entire
# purpose is to forbid a second presser would have stayed green when a second one arrived.
#
# Comparing that set instead of searching it does not repair it, because a coordinate click
# proves nothing on its own: a dozen functions click file choosers, dialogs and preview modals
# exactly that way, and click_create no longer holds both halves anyway — the button is located
# by _read_the_create_buttons_state and pressed by click_create, so no single function contains
# a coordinate press AND the button's name. Any rule phrased over coordinate clicks is either
# vacuous or wrong, so there is no such rule here now.
#
# What IS enforceable is the property below, which reads every engine file rather than a list
# of ten: whatever names the Create button, only click_create may be capable of pressing
# anything at all. That catches a second submit path, and it is mutation-proven to.
def _function_bodies():
    """Every function in the engine, as (signature, body).

    A function ENDS at the first line that starts in column one, not at the next `def`. Slicing
    to the next def swallows everything between them — and the very first run of this check
    flagged _open_edit_form_for for holding the Create button's test id, which is a module-level
    constant defined six lines AFTER that function ends. A body that reaches past its own
    function makes every check built on it read the wrong code."""
    starts = [i for i, l in enumerate(_lines)
              if l.startswith("async def ") or l.startswith("def ")]
    for i in starts:
        end = i + 1
        while end < len(_lines) and (not _lines[end].strip()
                                     or _lines[end][:1] in (" ", "\t")):
            end += 1
        yield _lines[i].strip(), "\n".join(_lines[i:end])


# THE CREATE BUTTON, BY EITHER OF ITS NAMES. Matching only the constant let a function that
# hardcodes the site's own test id escape this check completely, and the constant and the raw
# string are equally usable ways to reach that button.
_NAMES_CREATE = ("_CREATE_BTN_SELECTOR", "_CREATE_BTN_TESTID", "submit-for-generation-button")
_sel_fns = {sig for sig, body in _function_bodies()
            if any(n in body for n in _NAMES_CREATE)}
# ANYTHING ELSE THAT NAMES THE CREATE BUTTON MUST BE PROVABLY INCAPABLE OF PRESSING IT.
#
# An allow-list of names would rot: the next function extracted out of click_create would be
# added to it on the strength of sounding harmless. So the rule is the PROPERTY — a function
# other than click_create may mention this selector only if it contains no way to press
# anything. That is checked, not assumed, and it is why _read_the_create_buttons_state (the
# 37-line probe lifted out of the retry loop) is allowed: it reads the button's position and
# state and returns them, and cannot click, type or dispatch an event.
_PRESSING = (".click(", "mouse.click", "dispatchEvent", ".press(", "press_sequentially",
             "set_input_files", ".fill(", ".tap(")
_can_press = []
for _f in _sel_fns:
    if _f.startswith("async def click_create"):
        continue                      # the one function whose whole job is pressing it
    # Its OWN body — not everything up to the next `async def`, which reached past the end of
    # the function into whatever module-level constants happened to follow it.
    _fbody = next(b for sig, b in _function_bodies() if sig == _f)
    _found = [w for w in _PRESSING if w in _fbody]
    if _found:
        _can_press.append(f"{_f.strip()} -> {_found}")
chk("nothing but click_create can press the Create button", not _can_press,
    f"{_can_press} — a second path to that button is a second charge")
chk("...and the check saw something to judge", len(_sel_fns) >= 2, _sel_fns)

# locator.click() must never come back for this button: Playwright re-runs the
# whole action when the element detaches, and submitting detaches it.
_cc_start = _src.index("async def click_create")
_cc_body = _src[_cc_start:_src.index("\nasync def ", _cc_start + 10)]
chk("click_create does not use locator.click()",
    ".click(timeout=" not in _cc_body and ".last.click(" not in _cc_body,
    "locator.click() retries on detach = a second real submission")
chk("click_create presses via page.mouse.click", "page.mouse.click(" in _cc_body)

# Both phases must reach that one path. run_edit_test has no submit of its own —
# it submits through _confirm_generation_started, same as run_model.
for _name in ("run_edit_test", "run_model"):
    _i = _src.index(f"async def {_name}(")
    _b = _src[_i:_src.index("\nasync def ", _i + 10)]
    chk(f"{_name} submits via the shared confirm path",
        "_confirm_generation_started" in _b and "mouse.click(coords" not in _b)

# Every press is ledgered, so a double is provable next time without an API dig.
#
# ASKED OF THE PARSE TREE. This was `_cc_body.index("_ledger_press(")`, a search of raw source —
# which finds the name in a COMMENT just as happily as in a call. Commenting the call out
# (`pass  # _ledger_press(...)`) left this check green while no press was ever recorded. A
# comment is not code, and only the parser knows the difference.
_ca = ast.parse(io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read())
_cc_node = next((n for n in ast.walk(_ca)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name == "click_create"), None)
chk("click_create is still a function we can read", _cc_node is not None)
_ledger_at, _click_at = [], []
for _n in ast.walk(_cc_node) if _cc_node else []:
    if not isinstance(_n, ast.Call):
        continue
    if isinstance(_n.func, ast.Name) and _n.func.id == "_ledger_press":
        _ledger_at.append(_n.lineno)
    if isinstance(_n.func, ast.Attribute) and _n.func.attr == "click" \
       and isinstance(_n.func.value, ast.Attribute) and _n.func.value.attr == "mouse":
        _click_at.append(_n.lineno)
chk("click_create really calls _ledger_press", bool(_ledger_at),
    "not mentioned-in-a-comment — an actual call, in the parse tree")
chk("...and the press is pressed through page.mouse.click", bool(_click_at))
chk("click_create records the press BEFORE clicking",
    bool(_ledger_at) and bool(_click_at) and min(_ledger_at) < min(_click_at),
    "logging after the click misses a click that submits and then raises")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
