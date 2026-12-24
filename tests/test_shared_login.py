"""Signing in once must cover every browser the app opens.

Reported: signed in to Beta-Prod during an environment sync, and minutes later the run
for that same environment put up "Session Expired" and asked again.

Nothing was wrong with the session. Two browser profiles exist on disk - browser_profile
for a run, browser_profile_discovery for a scan - because Chrome takes an exclusive lock
on a profile directory, so two processes cannot share one. Two profiles meant two cookie
stores: the sync's sign-in went into the scanner's, and the run opened the other one,
which had never seen that environment.

The folders still cannot be shared. The cookies are, through one jar both read and write.
This exercises that with two REAL, separate browser profiles - the actual condition that
broke - rather than calling the helpers on their own.

Uses its own throwaway profiles and its own jar; the real ones are never opened.
"""
import asyncio, io, os, shutil, sys, tempfile
import time as _time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
import browser_session as bs  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


TMP = tempfile.mkdtemp(prefix="otoy_sharedlogin_")
real_jar = bs.SESSION_FILE
bs.SESSION_FILE = os.path.join(TMP, "browser_session.json")   # never touch the real one

# A stand-in for the site: any origin will do, since what is being proven is that a
# cookie set in one profile is present in the other.
ORIGIN = "https://example.com"


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        # 1. The "scanner" profile signs in.
        prof_a = os.path.join(TMP, "profile_scan")
        ctx_a = await p.chromium.launch_persistent_context(prof_a, headless=True)
        await ctx_a.add_cookies([{
            "name": "otoy_session", "value": "signed-in-once",
            "domain": "example.com", "path": "/",
            "expires": 2000000000, "httpOnly": False, "secure": True, "sameSite": "Lax",
        }])
        saved = await bs.save_async(ctx_a, "test")
        chk("a signed-in browser writes to the shared jar", saved)
        chk("and the jar exists on disk", os.path.exists(bs.SESSION_FILE))
        await ctx_a.close()

        # 2. A DIFFERENT profile — the run's — opens fresh and must inherit it.
        prof_b = os.path.join(TMP, "profile_run")
        ctx_b = await p.chromium.launch_persistent_context(prof_b, headless=True)
        before = [c["name"] for c in await ctx_b.cookies(ORIGIN)]
        chk("the second profile starts with no session of its own",
            "otoy_session" not in before, before)

        restored = await bs.restore_async(ctx_b, "test")
        chk("it restores the shared session", restored)
        after = {c["name"]: c["value"] for c in await ctx_b.cookies(ORIGIN)}
        chk("and now HAS the login from the other browser",
            after.get("otoy_session") == "signed-in-once", after)
        await ctx_b.close()

        # 3. Sharing must work in the other direction too, or the user still signs in
        #    twice — just in the opposite order.
        ctx_c = await p.chromium.launch_persistent_context(prof_b, headless=True)
        await ctx_c.add_cookies([{
            "name": "otoy_session", "value": "renewed-by-the-run",
            "domain": "example.com", "path": "/",
            "expires": 2000000000, "httpOnly": False, "secure": True, "sameSite": "Lax",
        }])
        await bs.save_async(ctx_c, "test")
        await ctx_c.close()

        ctx_d = await p.chromium.launch_persistent_context(prof_a, headless=True)
        await bs.restore_async(ctx_d, "test")
        got = {c["name"]: c["value"] for c in await ctx_d.cookies(ORIGIN)}
        chk("a renewed session flows back the other way",
            got.get("otoy_session") == "renewed-by-the-run", got)
        await ctx_d.close()

        # 4. A missing jar must be a quiet no-op, not an error — the first ever launch.
        os.remove(bs.SESSION_FILE)
        ctx_e = await p.chromium.launch_persistent_context(
            os.path.join(TMP, "profile_new"), headless=True)
        chk("no jar yet is handled quietly",
            await bs.restore_async(ctx_e, "test") is False)
        await ctx_e.close()


try:
    asyncio.run(run())
finally:
    bs.SESSION_FILE = real_jar
    shutil.rmtree(TMP, ignore_errors=True)
    chk("the real shared jar was never touched", bs.SESSION_FILE == real_jar)

print()
print("ONE WAIT, NOT FOUR — the sharing only works if every caller does it")
# The polling loop that waits for a sign-in existed FOUR times: the run, the edit round, the
# catalogue scan and the Popular/Favourites sync. They had drifted in exactly the way copies
# do, and not cosmetically — the run saved the session afterwards and two of the others did
# not, so signing in for a sync or an edit round taught no other browser and the user was
# asked again, in a different window, for no visible reason.
#
# That is this very suite's bug wearing a different hat: the jar is only shared if the code
# that finishes a sign-in actually writes to it. Which is why the wait lives in one place now,
# and why saving happens THERE rather than being remembered separately by each caller.
import re as _re  # noqa: E402

_shared = io.open(os.path.join(BASE, "login_overlay.py"), encoding="utf-8").read()
chk("the shared wait exists", "async def wait_until_signed_in" in _shared)
chk("and it shares the session itself", "save_async" in _shared,
    "if the caller has to remember, one of them will not — and two of them did not")
chk("it can be interrupted by a Stop", "_stop_requested" in _shared,
    "a browser sitting on a login page must not make Stop wait out the interval")

_copies = []
for _f in sorted(os.listdir(BASE)):
    if not _f.endswith(".py") or _f == "login_overlay.py":
        continue
    _src = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    # The signature of a private copy: its own loop around the site's signed-in markers.
    if _re.search(r"while not (?:already_)?logged_in", _src):
        _copies.append(_f)
chk("nothing keeps its own copy of the wait", not _copies, _copies)

_users = [f for f in sorted(os.listdir(BASE)) if f.endswith(".py")
          and "wait_until_signed_in" in io.open(os.path.join(BASE, f), encoding="utf-8").read()
          and f != "login_overlay.py"]
chk("and the scripts that need it use it", len(_users) >= 2, _users)

print()
print("A STOP MEANS THE CALLER'S OWN STOP, not the run's")
# THE REGRESSION THIS EXISTS FOR, introduced by the very unification above and found by an
# adversarial read rather than by any suite. There are THREE stop flags, one per job:
#
#     a run              stop_automation.flag
#     a catalogue scan   stop_discovery.flag
#     a Popular sync     stop_sync.flag
#
# and the button that cancels each writes ONLY its own. The first shared wait imported the
# RUN's check and used it for everybody, which broke two things in opposite directions:
#
#   * Cancel pressed while a SCAN sat on the sign-in overlay did nothing at all — the wait was
#     watching a flag Cancel never writes, so it would have waited forever;
#   * and a stale stop_automation.flag from an earlier run made the wait report "stopped" for a
#     scan nobody had cancelled, after which the caller carried on against a signed-out page.
#
# Driven for real: the wait is called with a fake page that never signs in, and each job's own
# flag is dropped on disk. It has to come back False for its OWN flag and ignore the others.

from login_overlay import wait_until_signed_in  # noqa: E402


class _Page:
    """A page that is up, responds, and carries one particular account label.

    `marker` is the aria-label substring this page renders — "Signed in", "credits
    available", or None for a page that is never signed in. It answers the real query by
    asking whether the code being run actually looks for THIS page's marker.

    Written the obvious way first, as `self.label in js`, which reported the signed-OUT page
    as signed IN: the empty string is a substring of every string. A fake that says yes to
    everything proves nothing, and it passed.

    ITS WAIT ACTUALLY SLEEPS, and that detail matters. A stub whose wait_for_timeout returns
    immediately never yields to the event loop — awaiting a coroutine that itself awaits
    nothing does not hand control back — so the polling loop becomes a busy spin and
    asyncio.wait_for can never fire its timeout. The bounded test below then hangs forever
    while appearing to have a deadline. It did exactly that, here, before this sleep existed.

    It also counts what it was ASKED to wait, because a fake page returns instantly and so
    wall-clock says nothing about whether a deadline was honoured.
    """
    def __init__(self, marker=None):
        self.marker = marker
        self.waited_ms = 0

    async def evaluate(self, js="", *a, **k):
        if "Signed in" not in js and "credits available" not in js:
            return False
        return bool(self.marker) and f'aria-label*="{self.marker}"' in js

    async def wait_for_timeout(self, ms):
        self.waited_ms += ms
        await asyncio.sleep(0.005)


_NeverSignedIn = _Page      # one fake page, two names it is used under


_sandbox = tempfile.mkdtemp(prefix="otoy_stopflag_")


def _flag(name):
    return os.path.join(_sandbox, name)


def _waits_stop_on(flag_name, watched_name, budget=3.0):
    """Does the wait stop when `flag_name` exists, while watching `watched_name`?

    Returns the wait's own answer, or the string "waited forever" when it never returns.

    BOUNDED, because the failure being tested IS an endless wait. Watching a flag that nothing
    writes, against a page that never signs in, is precisely the scan-cannot-be-cancelled bug —
    and a test that reproduces it without a deadline hangs the whole suite. It did, once,
    exactly here.
    """
    async def _bounded():
        try:
            return await asyncio.wait_for(
                wait_until_signed_in(
                    _NeverSignedIn(), None,
                    stop_requested=lambda: os.path.exists(_flag(watched_name))),
                timeout=budget)
        except asyncio.TimeoutError:
            return "waited forever"

    _p = _flag(flag_name)
    io.open(_p, "w").write("1")
    try:
        return asyncio.run(_bounded())
    finally:
        os.remove(_p)


chk("its OWN flag stops it",
    _waits_stop_on("stop_discovery.flag", "stop_discovery.flag") is False,
    "a scan that cannot be cancelled from its own Cancel button waits forever — which is what "
    "the shared wait did when it watched the run's flag for everybody")
chk("and another job's flag does NOT",
    _waits_stop_on("stop_automation.flag", "stop_discovery.flag") == "waited forever",
    "a stale flag from a DIFFERENT job made this report 'stopped' for a scan nobody had "
    "cancelled, and the caller then went on to scan a signed-out page")

_src_shared = io.open(os.path.join(BASE, "login_overlay.py"), encoding="utf-8").read()
chk("the stop check is a parameter, not an import decided for everyone",
    "stop_requested=None" in _src_shared)
for _f, _job in (("discover_models.py", "the catalogue scan"),
                 ("sync_popular_favorites.py", "the sync")):
    _t = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    chk(f"{_job} passes its own", "stop_requested=_stop_requested" in _t,
        "without this it is watching the RUN's flag")

print()
print("ALL FOUR CALLERS, and two things the copies got wrong on their own")
# The four hand-written copies are gone, but "gone" is not the interesting claim — each copy
# had a defect the shared one does not, and those are what to pin.

from login_overlay import already_signed_in  # noqa: E402


# (1) THE NARROW DETECTOR. The run's own per-model check accepted ONLY
#     '[aria-label*="credits available"]'; every other check in the app also accepts
#     "Signed in". A page rendering the account label but not the credits element therefore
#     read as signed OUT on a browser that was signed in — and since that check runs before
#     EVERY model, it drew the session-expired overlay and blocked ten minutes, then raised
#     "Login timeout", once per model.
chk("the signed-in test accepts BOTH of the site's markers",
    asyncio.run(already_signed_in(_Page("Signed in"))) is True
    and asyncio.run(already_signed_in(_Page("credits available"))) is True,
    "accepting only one of the two blocks a signed-in browser for ten minutes per model")
chk("and a page with neither is signed out",
    asyncio.run(already_signed_in(_Page(None))) is False,
    "a fake that answers yes to everything proves nothing — see the note in _Page")
_eng = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chk("the run's per-model check uses the shared test",
    "_already_signed_in(page)" in _eng,
    "its own narrower query is what blocked a signed-in run")
chk("and no private credits-only query is left in the engine",
    '!!document.querySelector(\'[aria-label*="credits available"]\')' not in _eng)

# (2) A BOUNDED WAIT MUST ACTUALLY EXPIRE. The run cannot sit forever — a session it cannot
#     get back has to become a reported failure. The scanners' copy had the opposite bug: it
#     polled, discarded the answer, and logged "Logged in" unconditionally.
_never = _Page(None)


async def _bounded_deadline_wait():
    """The deadline check, itself under a deadline.

    A test for "this must not hang forever" whose own failure mode IS hanging forever is
    not a test — it stops the whole suite with no message, which is precisely the mistake
    already made once in this file (see _waits_stop_on). Removing the deadline from the
    real wait must produce a named FAILURE, not a stalled run.
    """
    try:
        return await asyncio.wait_for(
            wait_until_signed_in(_never, None, stop_requested=lambda: False, deadline_s=6),
            timeout=20)
    except asyncio.TimeoutError:
        return "waited forever"


_bounded = asyncio.run(_bounded_deadline_wait())
chk("a wait with a deadline returns False instead of hanging", _bounded is False,
    f"got {_bounded!r} — a run whose session expires mid-queue has to become a reported "
    f"failure, not a browser sitting on a login page for the rest of the night")
# Measured in what the wait ASKED THE PAGE TO WAIT, not in wall-clock. A fake page returns
# from wait_for_timeout immediately, so wall-clock here is ~0.3s for a 6-second deadline —
# the first version of this check asserted on the clock and failed for that reason, which
# would have read as "the deadline does not work".
chk("and it waits about as long as it was told to",
    5500 <= _never.waited_ms <= 9000,
    f"asked the page to wait {_never.waited_ms}ms for a 6000ms deadline")

for _f, _job, _why in (
    ("scan_models.py", "the requirements scan", "it announced 'Logged in' whether or not it was"),
    ("rescan_tooltips.py", "the tooltip re-scan", "its loop had no exit at all"),
):
    _t2 = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    chk(f"{_job} uses the shared wait", "wait_until_signed_in" in _t2, _why)
    chk(f"{_job} passes its context, so the sign-in is shared", "context" in _t2 or "ctx" in _t2)
    chk(f"{_job} acts on the ANSWER", "if not await" in _t2,
        "polling and then proceeding regardless is worse than not checking")
chk("the requirements scan refuses to scan a signed-out page",
    "refusing to scan" in io.open(os.path.join(BASE, "scan_models.py"), encoding="utf-8").read(),
    "it walked the whole catalog and wrote the result into model_scan_results.json, which is "
    "what model_requirements.json is built from")

print()
print("NO SHARED WAIT CAN BE ESCAPED ONLY BY THE RUN'S FLAG")
# THE CLASS, not the two instances above. The sign-in wait was the first shared helper the scan
# and the sync started calling, and it took the run's Cancel check with it. The site-down wait
# was the second — same shape, same trap: a `while broken:` loop whose only exit is a stop
# check, sitting on the exact path a first-ever scan against dev hits (the HTTP Basic Auth
# prompt). Any future helper lifted out of the engine and shared arrives with the same defect
# unless it takes the caller's check.
#
# So this asks the general question by reading the code: for every function in the shared
# modules that BLOCKS on a stop check, if a scanner or the sync calls it, does it accept the
# caller's stop check? A helper only the run calls is fine as it is — the point is that sharing
# one is what makes the flag wrong.
import ast as _ast  # noqa: E402

_SHARED = [f for f in sorted(os.listdir(BASE))
           if (f.startswith("oa_") or f == "login_overlay.py") and f.endswith(".py")]
_OTHER_JOBS = {"discover_models.py": "the catalogue scan",
               "sync_popular_favorites.py": "the sync",
               "auto_trainer.py": "the trainer",
               "verify_catalog.py": "catalog verification"}
_wrong_flag = []
for _f in _SHARED:
    _s = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    for _n in _ast.walk(_ast.parse(_s)):
        if not isinstance(_n, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
            continue
        _seg = "\n".join(_s.splitlines()[_n.lineno - 1:_n.end_lineno])
        # Blocking on a stop check is what makes it dangerous: a loop whose escape it is.
        #
        # Match `stop_requested` with NO leading \b, so this catches both the module-level
        # `_stop_requested()` and the parameter form `stop_requested()`. Anchoring it as
        # `\b_stop_requested\(\)` is what made this check silently inert: the moment a helper
        # was fixed to use the parameter, it stopped matching, so the very helpers most worth
        # watching fell out of scope. Caught by mutation, twice.
        if not _re.search(r"stop_requested\b", _seg):
            continue
        if not _re.search(r"\b(while|for)\b", _seg):
            continue
        # ASK AT THE CALL SITE, NOT AT THE DEFINITION. Checking only that the helper
        # ACCEPTS a stop_requested= parameter is what this check did first, and it was
        # useless: the parameter defaults to the run's flag, so a caller that simply
        # forgets to pass it is silently back to the original bug while the definition
        # still looks correct. Proven by mutation — dropping the argument at the scan's
        # one call site passed the earlier version of this check.
        _takes_it = any(a.arg == "stop_requested"
                        for a in list(_n.args.kwonlyargs) + list(_n.args.args))
        for _caller, _job in _OTHER_JOBS.items():
            _cp = os.path.join(BASE, _caller)
            if not os.path.exists(_cp):
                continue
            _cs = io.open(_cp, encoding="utf-8").read()
            if not _takes_it:
                if _re.search(rf"\b{_re.escape(_n.name)}\s*\(", _cs):
                    _wrong_flag.append(f"{_f}::{_n.name} is called by {_job} but takes no "
                                       f"stop check, so only the run's Cancel can escape it")
                continue
            # Names this caller knows the helper by, including `import X as Y`.
            _names = {_n.name}
            for _imp in _ast.walk(_ast.parse(_cs)):
                if isinstance(_imp, _ast.ImportFrom):
                    for _al in _imp.names:
                        if _al.name == _n.name and _al.asname:
                            _names.add(_al.asname)
            for _call in _ast.walk(_ast.parse(_cs)):
                if not isinstance(_call, _ast.Call):
                    continue
                _fn = (_call.func.attr if isinstance(_call.func, _ast.Attribute)
                       else getattr(_call.func, "id", ""))
                if _fn not in _names:
                    continue
                if not any(k.arg == "stop_requested" for k in _call.keywords):
                    _wrong_flag.append(
                        f"{_caller}:{_call.lineno} calls {_fn}() without stop_requested=, "
                        f"so {_job} cannot cancel out of it")
chk("every shared blocking wait a scanner reaches takes the caller's stop check",
    not _wrong_flag, "; ".join(_wrong_flag))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
