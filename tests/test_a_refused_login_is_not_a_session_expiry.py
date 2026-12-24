"""A refused username and password must not be reported as an expired session.

THE FAILURE, reported live on 2026-09-11 with both windows on screen: the web team changed
Development's gate password. The automation browser showed the web server's bare
"Authentication required" page, and the app put "Session Expired — please log back in" over
it. Logging back in cannot possibly help: the gate sits in FRONT of the site, so there is no
sign-in control behind that page to click. The run sat for its ten-minute ceiling and failed.

"Not signed in" had always been read as one thing and it is three — the session expired, the
SITE is broken (`_wait_for_site_recovery` was written for that one, and runs first), or the
credentials were REFUSED. This is the third one: recognising it, saying so, asking for a new
login in the window that can actually take one, and reopening the browser with it, because a
Chromium is handed its credentials when it is created and keeps them for life.

No browser here on purpose. Every claim below is about a decision — which status code means
refused, which order the questions are asked in, when the flag goes up and when it comes down
— and a real Chromium would only make those slower to ask, not truer.
"""
import ast
import asyncio
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import login_overlay                                                     # noqa: E402
import server_state as _state                                            # noqa: E402

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


class _Answer:
    def __init__(self, status):
        self.status = status


class _Request:
    def __init__(self, status=None, raises=False):
        self._status, self._raises = status, raises
        self.asked = []

    async def get(self, url, timeout=None):
        self.asked.append(url)
        if self._raises:
            raise RuntimeError("the probe could not be sent")
        return _Answer(self._status)


class _Page:
    """Only the two things the code under test touches."""

    def __init__(self, status=None, raises=False):
        self.request = _Request(status, raises)
        self.drawn = 0

    async def evaluate(self, script, *args):
        self.drawn += 1
        return None


print("1) WHICH ANSWER MEANS 'REFUSED'")
# Read as the protocol, not as the page's words: the body of a 401 is the web server's own and
# changes with its configuration, while the status code is fixed. A test that matched the text
# "Authentication required" would pass here and fail on the day someone edits an nginx config.
for status, expected, why in ((401, True, "the gate refused what we sent"),
                              (200, False, "the site answered normally"),
                              (403, False, "forbidden is not a wrong password"),
                              (500, False, "the site is broken — a different overlay owns that"),
                              (404, False, "a missing page is not a refusal")):
    page = _Page(status)
    got = asyncio.run(login_overlay.the_gate_refused_our_login(page, "https://dev.example/"))
    chk(f"  {status} -> {'refused' if expected else 'not refused'} ({why})", got is expected, got)

# A PROBE THAT COULD NOT BE SENT IS NOT EVIDENCE. Answering True here would put a box that
# cannot be dismissed over a run whose login was fine all along.
page = _Page(raises=True)
chk("  a probe that throws is not a refusal",
    asyncio.run(login_overlay.the_gate_refused_our_login(page, "https://dev.example/")) is False)
chk("  and it really did ask the site rather than read the page",
    _Page(401).request.asked == [] and len(page.request.asked) == 1, page.request.asked)


print("\n2) THE RUN PARKS, AND THE FLAG IS THE DIALOG")
import otoy_automation as oa                                             # noqa: E402

_FLAG = os.path.join(BASE, "tests", "_credentials_refused_test.flag")
login_overlay._CREDENTIALS_REFUSED_FLAG = _FLAG   # the stub goes on the module that READS it
login_overlay._CREDENTIALS_POLL_S = 0.02
login_overlay._CREDENTIALS_WAIT_S = 1.5

_OLD = {"username": "olduser", "password": "oldpass"}


def _park(reads, stop_after=None):
    """Run the wait with a scripted sequence of saved-credential reads."""
    seen = {"n": 0, "flag_while_waiting": False}
    seq = list(reads)

    def _fake_read(env_key=None):
        i = min(seen["n"], len(seq) - 1)
        seen["n"] += 1
        seen["flag_while_waiting"] = seen["flag_while_waiting"] or os.path.exists(_FLAG)
        return seq[i]

    def _fake_stop():
        return stop_after is not None and seen["n"] >= stop_after

    _real_read, _real_stop = login_overlay._env_cfg.get_http_credentials, login_overlay._stop_requested
    login_overlay._env_cfg.get_http_credentials, login_overlay._stop_requested = _fake_read, _fake_stop
    try:
        page = _Page()
        got = asyncio.run(login_overlay.wait_for_a_new_login(page))
        # CAPTURED HERE, NOT ASSERTED LATER. The cleanup below removes the flag itself, so a
        # check that looked at the disk after _park returned could never fail however the wait
        # behaved — it would have been asserting against this helper, not against the code.
        seen["flag_after"] = os.path.exists(_FLAG)
        return got, seen, page
    finally:
        login_overlay._env_cfg.get_http_credentials, login_overlay._stop_requested = _real_read, _real_stop
        try:
            os.remove(_FLAG)
        except OSError:
            pass


got, seen, page = _park([_OLD, _OLD, {"username": "newuser", "password": "newpass"}])
chk("a login that CHANGED ends the wait", got is True)
chk("  and the flag was up the whole time it was waiting", seen["flag_while_waiting"])
chk("  and it is gone once the wait ends", seen["flag_after"] is False)
chk("  and the browser box was redrawn, not drawn once", page.drawn >= 2, page.drawn)

# THE BUG THIS ONE GUARDS. "There is a username saved" is the state we are already in — it is
# the one that was just refused — so returning on merely-present credentials reopens the browser
# with the same refused password and comes straight back here, forever.
got, _seen, _page = _park([_OLD] * 400)
chk("the SAME login never ends the wait", got is False)
chk("  and the flag is cleared when the wait runs out", _seen["flag_after"] is False)

got, _seen, _page = _park([_OLD] * 400, stop_after=2)
chk("a Stop ends the wait", got is False)
chk("  and the flag is cleared on a Stop too — a dialog nobody is waiting behind is a lie",
    _seen["flag_after"] is False)


print("\n3) A DEAD RUN CANNOT STRAND THE DIALOG")
# The flag carries a PID like every other flag, so the same liveness check the app already runs
# on every poll clears this one. Without that, a crashed run leaves the window asking for a
# password that nothing is listening for.
io.open(_state._CREDENTIALS_REFUSED_FLAG, "w", encoding="utf-8").write(str(os.getpid()))
chk("a flag owned by a live process reads as live",
    _state._flag_is_live(_state._CREDENTIALS_REFUSED_FLAG) is True)
io.open(_state._CREDENTIALS_REFUSED_FLAG, "w", encoding="utf-8").write("999999999")
chk("  one owned by a dead process reads as not live",
    _state._flag_is_live(_state._CREDENTIALS_REFUSED_FLAG) is False)
chk("  and it deleted it rather than leaving it to ask again forever",
    not os.path.exists(_state._CREDENTIALS_REFUSED_FLAG))

_status_src = io.open(os.path.join(BASE, "server_routes_run.py"), encoding="utf-8").read()
chk("the status answer carries it, keyed on that flag",
    '"credentials_refused": _flag_is_live(_state._CREDENTIALS_REFUSED_FLAG)' in _status_src)


print("\n4) THE ORDER THE THREE CAUSES ARE ASKED IN")
# DRIVEN FIRST, then read. The lexical checks further down cannot tell a live call from one
# standing behind a condition that is never true, which is exactly how a check about ordering
# goes green on code that no longer does it. So the function is actually run, on a page whose
# gate refuses, and asked which box it drew.
_drew = []


async def _no_op(*a, **k):
    return None


async def _not_signed_in(*a, **k):
    return False


async def _drew_signin(page):
    _drew.append("session-expired")


async def _drew_refused(page):
    _drew.append("refused")


_saved = (oa._wait_for_site_recovery, oa._already_signed_in,
          oa._show_the_login_overlay, oa._show_credentials_refused, oa._raise_if_cancelled)
oa._wait_for_site_recovery, oa._already_signed_in = _no_op, _not_signed_in
oa._show_the_login_overlay, oa._show_credentials_refused = _drew_signin, _drew_refused
oa._raise_if_cancelled = lambda *a, **k: None
try:
    _raised = ""
    try:
        asyncio.run(oa._ensure_logged_in(_Page(401)))
    except Exception as _e:
        _raised = str(_e)
finally:
    (oa._wait_for_site_recovery, oa._already_signed_in,
     oa._show_the_login_overlay, oa._show_credentials_refused, oa._raise_if_cancelled) = _saved

chk("a signed-out page whose gate REFUSED us draws the refused box", _drew == ["refused"], _drew)
chk("  and never the session-expired one — it offers a remedy that cannot work",
    "session-expired" not in _drew, _drew)
chk("  and the model fails with the real reason rather than 'Login timeout'",
    "refused" in _raised.lower() and "app window" in _raised.lower(), _raised)

# Order IS the behaviour here: each question is only meaningful once the ones before it have
# been ruled out, and the reported bug was entirely a question asked too late.
_src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
_tree = ast.parse(_src)


def _calls_in(fn_name):
    for node in ast.walk(_tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == fn_name:
            out = {}
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    name = getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
                    if name and name not in out:
                        out[name] = sub.lineno
            return out
    return {}


_ens = _calls_in("_ensure_logged_in")
chk("the site is ruled out first", "_wait_for_site_recovery" in _ens)
chk("  then 'are we signed in'", _ens.get("_already_signed_in", 0) > _ens.get("_wait_for_site_recovery", 0),
    _ens)
chk("  then 'were we refused' — BEFORE the sign-in box is drawn",
    0 < _ens.get("_the_gate_refused_our_login", 0) < _ens.get("_show_the_login_overlay", 10 ** 9),
    _ens)
chk("  and a refusal draws the refused box, not the sign-in one",
    "_show_credentials_refused" in _ens)

_queue = _calls_in("_work_through_the_queue")
chk("the queue loop asks too, since it holds the handle that reopens the browser",
    "_the_gate_refused_our_login" in _queue and "_wait_for_a_new_login" in _queue)
chk("  and the cheap DOM question gates the request",
    _queue.get("_already_signed_in", 10 ** 9) < _queue.get("_the_gate_refused_our_login", 0), _queue)
# Scoped to the refusal branch, because `relaunch` is called twice in this loop — the other is
# the dead-page recovery that was already there, and it comes first. Comparing against whichever
# call happened to be earliest in the file would be asking a different question and answering it
# wrong: the claim is about the order INSIDE this branch.
_branch = None
for node in ast.walk(_tree):
    if isinstance(node, ast.If):
        test = ast.dump(node.test)
        if "_the_gate_refused_our_login" in test:
            _branch = node
_in_branch = {}
for sub in ast.walk(_branch) if _branch else []:
    if isinstance(sub, ast.Call):
        nm = getattr(sub.func, "id", None) or getattr(sub.func, "attr", None)
        if nm and nm not in _in_branch:
            _in_branch[nm] = sub.lineno
chk("  and inside that branch it waits first and reopens second",
    0 < _in_branch.get("_wait_for_a_new_login", 0) < _in_branch.get("relaunch", 0), _in_branch)


print("\n5) THE REOPEN PICKS UP THE NEW LOGIN")
# A context keeps the credentials it was created with for life, so the reopen is the only moment
# a replacement can take effect. If it reused the value captured when the run started, the whole
# path above would end by reopening the browser with the password that was just refused.
_relaunch = None
for node in ast.walk(_tree):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_relaunch_run_browser":
        _relaunch = node
_body = ast.get_source_segment(_src, _relaunch) if _relaunch else ""
chk("the reopen can rebind the run's login at all",
    any(isinstance(n, ast.Nonlocal) and "http_credentials" in n.names for n in ast.walk(_relaunch)),
    "without `nonlocal http_credentials` the new value is a local nobody reads")
chk("  and it re-reads it before opening the browser",
    0 < _body.index("get_http_credentials") < _body.index("open_a_browser_for("))
chk("  and an unreadable file is IGNORED rather than opening with no login at all",
    "if _fresh and _fresh != http_credentials" in _body)


print("\n6) THE ONE SHARED WAIT — WHERE A RUN ACTUALLY SITS")
# THE MISS THIS SECTION EXISTS FOR. The first version of this fix put the check in the run's two
# per-model paths and missed the STARTUP wait, which is the one a run sits in: the engine prints
# "Browser opened. Please log in ..." and calls straight into this. So the reported failure
# survived the fix on a live machine, and the owner said so. All seven callers come through here.


class _WaitPage(_Page):
    def __init__(self, status=None):
        super().__init__(status)
        self.slept = 0

    async def wait_for_timeout(self, ms):
        self.slept += 1


def _drive_wait(refused, reopen_gives=None, new_login=True):
    """Run the shared wait with the three questions it asks stubbed to a scripted answer."""
    seen = {"redrew": 0, "reopened": 0, "parked": 0}
    signed = {"now": False}

    async def _signed(page):
        return signed["now"]

    async def _refused(page, url):
        return refused and not signed["now"]

    async def _park(page):
        seen["parked"] += 1
        return new_login

    async def _redraw():
        seen["redrew"] += 1

    async def _reopen():
        seen["reopened"] += 1
        signed["now"] = True          # the new browser gets in
        return reopen_gives

    saved = (login_overlay.already_signed_in, login_overlay.the_gate_refused_our_login,
             login_overlay.wait_for_a_new_login)
    login_overlay.already_signed_in = _signed
    login_overlay.the_gate_refused_our_login = _refused
    login_overlay.wait_for_a_new_login = _park
    try:
        got = asyncio.run(login_overlay.wait_until_signed_in(
            _WaitPage(), None, redraw=_redraw, stop_requested=lambda: False,
            deadline_s=9, reopen=(_reopen if reopen_gives is not None else None)))
        return got, seen
    finally:
        (login_overlay.already_signed_in, login_overlay.the_gate_refused_our_login,
         login_overlay.wait_for_a_new_login) = saved


got, seen = _drive_wait(refused=True, reopen_gives=None)
chk("a refused gate parks instead of redrawing the sign-in box", seen["parked"] == 1, seen)
chk("  and a caller that cannot reopen is told, not left polling", got is False, got)
chk("  and the sign-in box is never redrawn while the gate is refusing us",
    seen["redrew"] == 0, seen)

got, seen = _drive_wait(refused=True, reopen_gives=_WaitPage())
chk("a caller that CAN reopen gets a new browser", seen["reopened"] == 1, seen)
chk("  and the wait then succeeds on it", got is True, got)

got, seen = _drive_wait(refused=True, reopen_gives=_WaitPage(), new_login=False)
chk("no new login means the wait gives up rather than reopening with the refused one",
    got is False and seen["reopened"] == 0, (got, seen))

got, seen = _drive_wait(refused=False, reopen_gives=None)
chk("an ordinary signed-out page still redraws the sign-in box", seen["redrew"] >= 1, seen)
chk("  and never parks for a login that was not refused", seen["parked"] == 0, seen)

_oa_src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chk("the run's startup hands the wait a way to reopen",
    "reopen=_relaunch_run_browser)" in _oa_src)
chk("  and keeps its own page in step with the browser that now exists",
    "already_logged_in, page = await _ensure_signed_in(" in _oa_src)


print("\n7) THE LOGIN CAN BE CHANGED WHILE A RUN IS PARKED")
# The panel that holds the site login was disabled along with the row it sits in, so during a run
# it could not be opened at all — and a run is exactly when a refused login has to be replaced.
# Reported as "i have the new credential, i am asking for you to give me an opportunity, in the
# app, to let me update it". Switching environments mid-run is still refused; opening the panel
# is not, and the ADDRESS inside it carries its own guard so a live run cannot be repointed.
_btn = io.open(os.path.join(BASE, "frontend", "src", "components", "EnvironmentButton.tsx"),
               encoding="utf-8").read()
_open_btn = _btn[_btn.index("onClick={onToggleEdit}"):]
_open_btn = _open_btn[:_open_btn.index("</button>")]
chk("the control that opens the panel is not disabled with the row",
    "disabled={disabled}" not in _open_btn, _open_btn[:90])
_select = _btn[_btn.index("onClick={onSelect}"):]
_select = _select[:_select.index("</button>")]
chk("  while switching environments still is", "disabled={disabled}" in _select)

_panel = io.open(os.path.join(BASE, "frontend", "src", "components", "EnvironmentEditPanel.tsx"),
                 encoding="utf-8").read()
chk("the address cannot be saved while the environment is busy",
    "disabled={saving || !!busy}" in _panel)
# Sliced from the block that only renders for an environment behind basic auth, so this reads the
# LOGIN button rather than the address one above it — the first version of this check found the
# address button and reported the opposite of the truth.
_cred = _panel[_panel.index("{needsBasicAuth && onSaveCredentials && ("):]
_cred_btn = _cred[_cred.index("onClick={handleSaveCredentials}"):]
_cred_disabled = _cred_btn[_cred_btn.index("disabled={"):]
_cred_disabled = _cred_disabled[:_cred_disabled.index("}")]
chk("  but the login can — that is the whole point",
    "busy" not in _cred_disabled, _cred_disabled)
_sel = io.open(os.path.join(BASE, "frontend", "src", "components", "EnvironmentSelector.tsx"),
               encoding="utf-8").read()
chk("  and the panel is told when the environment is busy", "busy={disabled}" in _sel)
print("\n" + ("ALL PASS" if ok else "FAILURES ABOVE"))
sys.exit(0 if ok else 1)
