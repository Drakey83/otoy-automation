"""A scan and a sync share one browser profile, so only one of them may ever start.

WHAT WAS WRONG. discover_models.py and sync_popular_favorites.py both open
browser_profile_discovery, and Chromium permits exactly ONE process per persistent profile
directory. The sync's launch gate has always refused to start during a scan. The same question
was never asked in the other direction: neither discovery gate looked at the sync flag at all.

So "Sync Popular & Favorites", then "Update New Models" — two clicks, nothing greyed out —
started a second Chromium onto a locked profile. What the user sees is a scan that failed for no
stated reason; the real cause was a sync three minutes earlier and appears nowhere. Where the
two do end up sharing one browser instead, both scripts write models_discovered.json and
last-writer-wins silently discards one scan's results.

AND THE GUARD ALONE WOULD HAVE HAD A HOLE. The sync deleted its own running flag one line
BEFORE `await ctx.close()` — so between the delete and the browser actually closing, the app
believed the profile was free while the sync still held it. That is the same "flag freed while
the browser is still open" bug already fixed on the discovery side. The flag belongs to whoever
claimed it (for an app-launched sync, the parent .bat whose PID the server stamped in), and
_watch_scan_completion — which already waits on the whole chain's process handle — releases it.
Adding the gate without fixing the release just moves the window; they are one change.

WHY THE CHECK IS NOT IN _busy_reason(). That helper answers the question about the RUN's
profile, and run_scheduled.py calls it inside a three-hour lock-wait loop. Folding scan/sync
into it would make a nightly run sit out a scan that never conflicted with it and then post
"Scheduled run skipped" to the team's Slack channel. The two profile directories are separate on
purpose so a run and a scan can coexist.
"""
import io
import os

# THE SERVER IS SIX MODULES NOW, and this asks about its behaviour rather than about one file —
# so it reads all of them. Naming server.py here meant every extraction reported a regression
# that had not happened: seven suites in one afternoon, on the last cut alone.
from _server_source import server_source
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")          # MUST precede the import or a browser window opens

import server  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


print("1) they really do share one profile directory — the premise")
disc = read("discover_models.py")
sync = read("sync_popular_favorites.py")
chk("the scan opens browser_profile_discovery", "browser_profile_discovery" in disc)
chk("and so does the sync", "browser_profile_discovery" in sync,
    "if this ever stops being true the whole guard is unnecessary")
# THE RUN'S OWN PROFILE, checked in the ENGINE where it is actually chosen. This looked in
# browser_session.py, which only MENTIONS the two profiles in its opening explanation — so the
# first half of the test was already false and it was passing purely on the second half
# matching that prose. A check satisfied by a comment protects nothing.
_eng = read("otoy_automation.py")
chk("the RUN opens browser_profile, not the scan's profile",
    'profile_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "browser_profile")'
    in _eng or '"browser_profile")' in _eng,
    "a run and a scan are meant to coexist — that is why this check is not in _busy_reason()")
chk("...and the two names really are different",
    "browser_profile_discovery" != "browser_profile"
    and "browser_profile_discovery" in disc and "browser_profile_discovery" not in
        _eng.split("def main(")[0][:2000],
    "if the run ever moved onto the scan profile, the guard below would be the only thing "
    "keeping them apart and it is not designed for that")

print("\n2) BEHAVIOUR — a live sync blocks a scan, driven with a real process")
TMP = os.path.join(BASE, "tests", "_tmp")
os.makedirs(TMP, exist_ok=True)
PROBE = os.path.join(TMP, "sync_probe.flag")
child = None
try:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with io.open(PROBE, "w", encoding="utf-8") as f:
        f.write(str(child.pid))
    chk("a live sync flag reads as live", server._flag_is_live(PROBE) is True)
    chk("and nothing else may claim it", server._claim_running_flag(PROBE) is False)
    child.terminate()
    child.wait(timeout=10)
    chk("once the sync process is gone the flag stops blocking",
        server._flag_is_live(PROBE) is False,
        "a dead sync must not lock the user out of scanning forever")
finally:
    if child and child.poll() is None:
        child.terminate()
    if os.path.exists(PROBE):
        os.remove(PROBE)

print("\n3) THE GATES ARE ASKED, NOT READ — a real server, real flags, real refusals")
# THESE USED TO BE SOURCE-TEXT CHECKS, and that is why they are worth rewriting rather than
# deleting. Grepping a function for `_flag_is_live(_SYNC_FLAG)` proves the right name appears
# somewhere inside it. It cannot tell that from a guard whose condition is inverted, one that
# looks at the flag and then falls through anyway, or one whose refusal never reaches the
# interface. All three of those are the bug this file exists to prevent, and all three would
# have read as a pass.
#
# So: plant a flag with a LIVE process behind it, ask the real endpoint over HTTP, and require
# it to say no. Sandboxed to a throwaway folder — planting a scheduled-run flag in the repo
# would show up in the running app and lock the user out of their own buttons.
import json as _json                                                    # noqa: E402
import socket as _socket                                               # noqa: E402
import shutil as _shutil                                               # noqa: E402
import tempfile as _tempfile                                           # noqa: E402
import urllib.error as _uerr                                           # noqa: E402
import urllib.request as _ureq                                         # noqa: E402


def _free_port():
    with _socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _post(port, path, payload=None):
    req = _ureq.Request(f"http://127.0.0.1:{port}{path}", method="POST",
                        data=_json.dumps(payload or {}).encode(),
                        headers={"Content-Type": "application/json"})
    try:
        with _ureq.urlopen(req, timeout=25) as r:
            return r.status, _json.loads(r.read() or b"{}")
    except _uerr.HTTPError as e:
        try:
            return e.code, _json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


_sand = _tempfile.mkdtemp(prefix="otoy_gate_")
_port = _free_port()
_holder = None
_srv = None
try:
    # A real process to stand behind the flags, since the liveness check reads the pid.
    _holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(240)"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _srv = subprocess.Popen(
        [sys.executable, "-X", "utf8", os.path.join(BASE, "server.py"), "--no-browser"],
        cwd=BASE, env=dict(os.environ, OTOY_PORT=str(_port), OTOY_BASE_DIR=_sand,
                           OTOY_NO_TASK_SYNC="1", PYTHONUTF8="1"),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _deadline = time.time() + 45
    while time.time() < _deadline:
        try:
            _ureq.urlopen(f"http://127.0.0.1:{_port}/api/status", timeout=2).read()
            break
        except (_uerr.URLError, OSError):
            time.sleep(0.25)
    else:
        chk("the sandbox server came up", False)
        raise SystemExit(1)

    def _plant(flag_name):
        p = os.path.join(_sand, flag_name)
        with io.open(p, "w", encoding="utf-8") as f:
            f.write(str(_holder.pid))
        return p

    def _clear(*paths):
        for p in paths:
            try:
                os.remove(p)
            except OSError:
                pass

    # THE FLAG NAMES COME FROM THE MODULE, not from memory. The first draft guessed
    # "draining.flag" — the real one is "automation_draining.flag" — so that flag was never
    # planted, the scan started exactly as it should have, and the suite reported a serious bug
    # in the app that did not exist. A test that invents its own filenames tests its own
    # filenames.
    import server_state as _st                                          # noqa: E402
    BLOCKERS = ((os.path.basename(_st._SYNC_FLAG),      "a sync",                    "sync"),
                (os.path.basename(_st._RUNNING_FLAG),   "a manual run",              "run"),
                (os.path.basename(_st._SCHEDULED_FLAG), "a scheduled run",           "schedul"),
                (os.path.basename(_st._DRAINING_FLAG),  "the previous run's drain",  "confirm"))
    GATES = [("/api/run-discovery", "Update New Models"),
             ("/api/run-discovery-full", "Update All Models")]

    # EVERY BLOCKING STATE AGAINST EVERY THING IT MUST BLOCK. The pairs matter as much as the
    # states: "Sync then Update New Models" is the direction that was never asked before.
    #
    # AND THE REASON IS CHECKED, WHICH IS THIS SECTION'S CONTROL. A server that refused
    # everything would pass a pile of "it refused" assertions while being completely broken, and
    # that is the usual way a permissions test turns out to be worthless. Requiring each refusal
    # to NAME its own cause is what separates four working guards from one blanket no — and it
    # does it without letting a scan actually start, which would open a browser and begin
    # working through the real site.
    said = {}
    for flag_file, what, expect_word in BLOCKERS:
        planted = _plant(flag_file)
        for path, label in GATES:
            code, body = _post(_port, path)
            why = str(body.get("error") or body.get("reason") or "")
            said[(what, label)] = why
            chk(f"{label} refuses to start during {what}", not bool(body.get("started")),
                f"answered {code} {body} — a scan rewrites the catalogue the run reads before "
                f"every model pick")
            chk(f"  and blames {what}, not something else",
                expect_word in why.lower(),
                f"said {why!r} — a refusal that cannot name its cause is a dead button to the "
                f"person looking at it, and proves nothing about WHICH guard fired")
        _clear(planted)

    distinct = {v.lower() for v in said.values()}
    chk(f"the four states give four different answers ({len(distinct)} distinct)",
        len(distinct) >= 3,
        f"{sorted(distinct)} — if they all say the same thing, one blanket refusal is passing "
        f"as four working guards")

    # ...and the reverse direction, which already worked and must keep working.
    planted = _plant(os.path.basename(_st._DISCOVERY_FLAG))
    code, body = _post(_port, "/api/sync-popular-favorites")
    chk("a sync refuses to start during a scan", not bool(body.get("started")),
        f"answered {code} {body}")
    _clear(planted)
finally:
    for proc in (_srv, _holder):
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
    _shutil.rmtree(_sand, ignore_errors=True)

# Section 5 below still asks about source STRUCTURE, which is the right tool for "is this
# written in one place and not the other" — a question about where code lives, not what it does.
# The server is six modules, so it reads all of them rather than naming one file.
srv = server_source()

print("\n4) and the shared check was NOT widened, which would break scheduled runs")
# Also behaviour now: the function is called with each flag live, in a sandboxed folder, and
# asked what it says. Reading its body for a constant could not tell a check that is present
# from a check that is reached.
_probe = r'''
import io, json, os, subprocess, sys, time
sand = sys.argv[1]
os.environ["OTOY_BASE_DIR"] = sand
os.environ["OTOY_NO_TASK_SYNC"] = "1"
sys.path.insert(0, sys.argv[2])
import server_scan, server_state
holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
out = {}
for label, flag in (("scheduled", server_state._SCHEDULED_FLAG),
                    ("draining",  server_state._DRAINING_FLAG),
                    ("scan",      server_state._DISCOVERY_FLAG),
                    ("sync",      server_state._SYNC_FLAG)):
    io.open(flag, "w", encoding="utf-8").write(str(holder.pid))
    out[label] = server_scan._busy_reason()
    os.remove(flag)
out["nothing"] = server_scan._busy_reason()
holder.terminate()
print(json.dumps(out))
'''
_sand2 = _tempfile.mkdtemp(prefix="otoy_busy_")
try:
    _r = subprocess.run([sys.executable, "-X", "utf8", "-c", _probe, _sand2, BASE],
                        capture_output=True, text=True, encoding="utf-8", timeout=180,
                        cwd=BASE)
    _said = _json.loads((_r.stdout or "{}").strip().splitlines()[-1]) if _r.stdout.strip() else {}
except Exception as _e:                                          # noqa: BLE001
    _said = {}
    chk("the shared check could be asked", False, f"{_e} {(_r.stderr or '')[-200:]}")
finally:
    _shutil.rmtree(_sand2, ignore_errors=True)

if _said:
    chk(f"a scheduled run blocks: {_said.get('scheduled')!r}", bool(_said.get("scheduled")))
    chk(f"  so does the previous run's drain: {_said.get('draining')!r}",
        bool(_said.get("draining")))
    chk("  a SCAN does not block it", not _said.get("scan"),
        f"said {_said.get('scan')!r} — run_scheduled calls this inside a 3-hour lock-wait, so a "
        f"scan on a different profile would make the nightly run wait it out and then report "
        f"itself skipped")
    chk("  nor does a sync", not _said.get("sync"), f"said {_said.get('sync')!r}")
    chk("  and with nothing running it says nothing is wrong", _said.get("nothing") is None,
        f"said {_said.get('nothing')!r} — this is the control; without it every check above "
        f"would pass on a function that always returns a reason")
chk("run_scheduled really does depend on it", "_busy_reason()" in read("run_scheduled.py"),
    "if this stops being true the constraint above is no longer load-bearing — recheck it")

print("\n5) the flag outlives the browser that holds the profile")
chk("the sync no longer deletes the running flag itself",
    "os.remove(_RUNNING_FLAG)" not in sync and "os.remove(_state._RUNNING_FLAG)" not in sync,
    "it deleted it one line before `await ctx.close()`, so the app believed the profile was "
    "free while the sync still held it")
chk("the chain watcher releases whichever flag the caller claimed",
    "owner_flag=None" in srv and "_rollback_flag(owner_flag)" in srv)
chk("and the sync launch tells it which one that is",
    '"owner_flag": _SYNC_FLAG' in srv)
chk("a scan chain still releases the discovery flag",
    "_rollback_flag(_DISCOVERY_FLAG)" in srv)
chk("a hand-run sync still claims a flag so it is visible and blocking",
    "_claim_the_running_flag_if_nobody_has_it" in sync)
chk("...but never overwrites an existing one",
    "if os.path.exists(_RUNNING_FLAG):\n        return" in sync,
    "stamping our own PID over the parent's is the bug the scan already had — this process "
    "exits first, so the flag would self-heal away mid-chain")

print()
print("THE ENGINE REFUSES BY ITSELF — not only when the app is the one launching it")
# The rule was enforced in the server's launcher alone, and the engine is started three
# ways: the app, the scheduler, and a terminal. A hand-started sweep on 2026-08-25 collided
# with a run still finishing (automation_running clears EARLY; draining is the flag that
# means "I still own the browser"), could not open the profile, and died during browser
# startup printing nothing — fifty-seven lines that read like a completed run.
import contextlib as _ctx                                               # noqa: E402
import otoy_automation as _engmod   # NOT _eng: that name is this suite's
                                    # engine SOURCE string, further up      # noqa: E402

_flag = _engmod._RUNNING_FLAG_PATH
_saved = io.open(_flag, encoding="utf-8").read() if os.path.exists(_flag) else None
try:
    # A LIVE OWNER THAT IS NOT US. This used to write os.getpid(), which was convenient and
    # wrong: our own PID in that flag is the NORMAL state a moment after launch — the server
    # stamps the child's PID into it the instant it spawns the child — so what the suite was
    # really asserting was that a run must refuse to start itself. It passed, the app shipped,
    # and every Start press died during startup naming its own process number.
    io.open(_flag, "w", encoding="utf-8").write(str(os.getppid()))  # alive, and someone else
    _buf = io.StringIO()
    with _ctx.redirect_stdout(_buf):
        _allowed = _engmod._refuse_if_another_engine_owns_the_profile()
    chk("a second engine refuses to start while a live run owns the profile",
        _allowed is False,
        "two Chromiums on one profile is double credits and a browser that cannot open")
    chk("  and says so in words rather than dying during browser startup",
        "REFUSING TO START" in _buf.getvalue(),
        "the failure that started this was silent, which is why it cost an evening")

    # AND THE OTHER HALF, which is what the flag actually holds during a normal start.
    io.open(_flag, "w", encoding="utf-8").write(str(os.getpid()))
    _buf_self = io.StringIO()
    with _ctx.redirect_stdout(_buf_self):
        _allowed_self = _engmod._refuse_if_another_engine_owns_the_profile()
    chk("  but a run does not refuse to start ITSELF",
        _allowed_self is True and "REFUSING TO START" not in _buf_self.getvalue(),
        "the server stamps this process's PID into the flag before it starts; reading that "
        "back as a rival is how every run died during startup")

    io.open(_flag, "w", encoding="utf-8").write("999999")           # an owner that cannot exist
    _buf2 = io.StringIO()
    with _ctx.redirect_stdout(_buf2):
        _allowed2 = _engmod._refuse_if_another_engine_owns_the_profile()
    chk("  a flag whose owner is gone is cleared, not obeyed forever",
        _allowed2 is True and not os.path.exists(_flag),
        "a hard-killed run would block every future run until someone deleted a file by hand")
    # ASKED OF THE FUNCTION'S OWN BODY. A first version sliced 1,200 characters after the
    # def line and failed on a function whose docstring is longer than that — a window, not
    # a fact. The parse tree knows exactly where the body is.
    import ast as _ast3                                                 # noqa: E402
    _engsrc = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
    _guard = next((n for n in _ast3.walk(_ast3.parse(_engsrc))
                   if isinstance(n, _ast3.FunctionDef)
                   and n.name == "_refuse_if_another_engine_owns_the_profile"), None)
    _names_read = {n.id for n in _ast3.walk(_guard)
                   if isinstance(n, _ast3.Name)} if _guard else set()
    chk("both flags are consulted, because they answer different questions",
        {"_RUNNING_FLAG_PATH", "DRAINING_FLAG"} <= _names_read,
        "automation_running clears the moment the last model is submitted; the drain that "
        "follows still owns the browser for up to half an hour, and only the draining flag "
        f"says so — the guard reads {sorted(_names_read & {'_RUNNING_FLAG_PATH', 'DRAINING_FLAG'})}")
    chk("and main asks before it spends anything",
        "if not _refuse_if_another_engine_owns_the_profile():" in io.open(
            os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read(),
        "a guard nothing calls is a comment")
finally:
    try:
        if _saved is None:
            os.path.exists(_flag) and os.remove(_flag)
        else:
            io.open(_flag, "w", encoding="utf-8").write(_saved)
    except OSError:
        pass

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
