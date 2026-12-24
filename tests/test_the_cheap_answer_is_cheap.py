"""The 304 fast path does no file I/O, and the run-log panel counts once per log.

TWO PLACES WHERE THE CHEAP PATH WAS NOT CHEAP.

A 304 exists to be cheaper than sending the body. This one built its ETag out of the active
environment, and reading that opened and JSON-parsed ui_prefs.json — so every conditional
request did file I/O that the full response also does. The interface polls several endpoints
continuously, so it ran constantly. Measured: 272ms per 5,000 reads against 62ms cached, 77%
cheaper.

CACHED ON THE FILE'S MTIME, not on a timer, and that is what keeps an environment switch
instant: the switch rewrites the file, so the very next read sees a different mtime and
re-parses. Nothing can be stale for longer than it takes to write. The suite proves that
directly by writing a switch and reading it back, because a cache that is fast and wrong here
would run a whole verification phase against a paid account.

And RunLogPanel counted its summary numbers with six separate passes over every result — up to
1,147 — on every render, including every frame of dragging the Rows slider.
"""
import io
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import environment_config as ec                                          # noqa: E402

print("1) READING THE ACTIVE ENVIRONMENT DOES NOT REPARSE A FILE EVERY TIME")
ec.get_active_environment_key()      # prime


def cold(n):
    t = time.perf_counter()
    for _ in range(n):
        try:
            del ec.get_active_environment_key._memo
        except AttributeError:
            pass
        ec.get_active_environment_key()
    return (time.perf_counter() - t) * 1000


t0 = time.perf_counter()
for _ in range(3000):
    ec.get_active_environment_key()
warm = (time.perf_counter() - t0) * 1000
uncached = cold(3000)
chk(f"the cached read is materially cheaper ({warm:.0f}ms vs {uncached:.0f}ms)",
    warm < uncached * 0.6,
    "if these are the same, the memo is not being consulted and the 304 path still does I/O")


print("\n2) AND IT IS NEVER STALE — a switch is seen at once")
# The failure this must not have. ui_prefs.json is shared mutable state, and a stale answer here
# once ran a whole edit-verification phase on Beta-Prod — a paid account — for a schedule that
# said Development. A cache that is fast and wrong is worse than the parse it replaced.
prefs_path = ec.UI_PREFS_FILE
had = os.path.exists(prefs_path)
original = io.open(prefs_path, encoding="utf-8").read() if had else None
try:
    start = ec.get_active_environment_key()
    other = next(k for k in ec.ENVIRONMENT_KEYS if k != start)
    data = json.loads(original) if original else {}
    data["activeEnvironment"] = other
    io.open(prefs_path, "w", encoding="utf-8").write(json.dumps(data))
    chk(f"a switch to {other} is seen immediately", ec.get_active_environment_key() == other,
        f"read {ec.get_active_environment_key()!r} — a stale answer here runs against the "
        f"wrong account")
    data["activeEnvironment"] = start
    io.open(prefs_path, "w", encoding="utf-8").write(json.dumps(data))
    chk(f"  and switching back to {start} is too", ec.get_active_environment_key() == start)
    # ONCE IS NOT A TEST OF A CACHE. The two writes above landed in the same clock tick often
    # enough for this suite to fail intermittently in the commit gate and pass every time it
    # was run on its own — which reads as a flaky test and was not one. Windows updates a
    # file's timestamp on the system tick, about 15ms, so a memo keyed on mtime alone cannot
    # tell two writes inside one tick apart and hands back the value from before the second.
    # Measured against the old rule: 29 stale answers in 80 switches. About which account a
    # run spends credits on.
    #
    # Hammered, because the failure needs speed to appear and a single switch is not fast.
    stale = 0
    for _ in range(40):
        for target in (other, start):
            data["activeEnvironment"] = target
            io.open(prefs_path, "w", encoding="utf-8").write(json.dumps(data))
            if ec.get_active_environment_key() != target:
                stale += 1
    chk("80 switches back-to-back and not one stale answer (%d)" % stale, stale == 0,
        "a memo that cannot tell two writes in one clock tick apart runs against the wrong "
        "account, which is the thing this whole file exists to prevent")
finally:
    if original is not None:
        io.open(prefs_path, "w", encoding="utf-8").write(original)
    elif os.path.exists(prefs_path):
        os.remove(prefs_path)

chk("the environment this suite leaves behind is the one it found",
    ec.get_active_environment_key() == start, ec.get_active_environment_key())

# An explicit override must still win outright — a scheduled run's child process is told its
# environment this way precisely because the file cannot be trusted between processes.
os.environ["OTOY_ACTIVE_ENV"] = "betaprod"
try:
    chk("an explicit override still beats the file and the cache",
        ec.get_active_environment_key() == "betaprod", ec.get_active_environment_key())
finally:
    del os.environ["OTOY_ACTIVE_ENV"]


print("\n2b) A FILE NOBODY HAS TOUCHED IS NOT PARSED AGAIN (B31, 2026-09-10)")
# The ceiling above collapses reads INSIDE half a second. Every poller in the interface is two
# seconds or more apart, so before today the stamp never got to answer: each poll re-parsed the
# file, about once a second for the life of the app. The ceiling exists for one case - two writes
# inside a clock tick, same size - and that case needs a FRESH file; a file written more than a
# second ago is identified completely by its (mtime, size) stamp.
import shutil                                                            # noqa: E402
import tempfile                                                          # noqa: E402
_tmp = tempfile.mkdtemp(prefix="otoy_settled_")
_sandbox_prefs = os.path.join(_tmp, "ui_prefs.json")
io.open(_sandbox_prefs, "w", encoding="utf-8").write(json.dumps({"activeEnvironment": "dev"}))
_real_prefs_file = ec.UI_PREFS_FILE
ec.UI_PREFS_FILE = _sandbox_prefs
ec.get_active_environment_key._memo = None
_parses = [0]
_real_load = ec.json.load


def _counting_load(fp, *a, **k):
    _parses[0] += 1
    return _real_load(fp, *a, **k)


ec.json.load = _counting_load
try:
    ec.get_active_environment_key()                       # prime
    _st = os.stat(_sandbox_prefs)
    os.utime(_sandbox_prefs, ns=(_st.st_atime_ns, _st.st_mtime_ns - 3_000_000_000))   # written 3 s ago
    ec.get_active_environment_key()                       # the stamp moved; one honest re-parse
    _parses[0] = 0
    # SPACED PAST THE CEILING, as the interface's polls are (>= 2 s apart): back-to-back reads all
    # fall inside the half-second window and would pass with or without the settled-file rule.
    for _ in range(3):
        time.sleep(0.6)
        ec.get_active_environment_key()
    chk("three reads of a settled file, 0.6 s apart, parse it zero times", _parses[0] == 0,
        f"{_parses[0]} parses - the half-second ceiling is being applied to a file nothing has touched")
    # AND THE FRESH-FILE GUARD SURVIVES: two writes of the SAME size stamped with the SAME mtime, both
    # 'now' - the one case the ceiling is for. The memo must not hand back the first value.
    # SAME BYTE LENGTH on purpose: a value of a different length moves the size half of the stamp,
    # and then the stamp - not the guard - is what notices the rewrite. The keys must be REAL ones
    # (an unknown key falls back to dev by design) and no two real keys share a length, so the two
    # files are padded to the same size.
    _a = json.dumps({"activeEnvironment": "dev", "pad": "x"})
    _b = json.dumps({"activeEnvironment": "prod", "pad": ""})
    assert len(_a.encode()) == len(_b.encode()), (len(_a), len(_b))
    _now_ns = time.time_ns()
    io.open(_sandbox_prefs, "w", encoding="utf-8").write(_a)
    os.utime(_sandbox_prefs, ns=(_now_ns, _now_ns))
    ec.get_active_environment_key._memo = None
    chk("  a fresh file reads as written", ec.get_active_environment_key() == "dev")
    time.sleep(0.6)                                       # past the ceiling, still a fresh file
    io.open(_sandbox_prefs, "w", encoding="utf-8").write(_b)
    os.utime(_sandbox_prefs, ns=(_now_ns, _now_ns))       # same stamp: same size, same tick
    chk("  and a same-size, same-tick rewrite of a FRESH file is still seen",
        ec.get_active_environment_key() == "prod",
        "the ceiling no longer applies to fresh files - this is the stale answer it exists to prevent")
finally:
    ec.json.load = _real_load
    ec.UI_PREFS_FILE = _real_prefs_file
    ec.get_active_environment_key._memo = None
    shutil.rmtree(_tmp, ignore_errors=True)


print("\n3) THE RUN LOG IS COUNTED ONCE PER LOG, NOT ONCE PER RENDER")
panel = io.open(os.path.join(BASE, "frontend", "src", "components", "RunLogPanel.tsx"),
                encoding="utf-8").read()
code = "\n".join(ln for ln in panel.splitlines() if not ln.strip().startswith("//"))
chk("the summary numbers are memoised", "const counts = useMemo(" in code,
    "six passes over up to 1,147 results, on every render including every frame of a drag")
chk("  and keyed on the log itself", "}, [log])" in code,
    "the log is replaced wholesale by its poll, so this recomputes exactly when the numbers "
    "could have moved")
chk("  and the unmemoised passes are gone",
    "mainResults.filter(" not in code and "editResults.filter(" not in code,
    "leaving one behind is most of the cost still being paid")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
