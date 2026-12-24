"""A live run's flag must survive an app restart.

Server startup used to delete automation_running.flag / discovery_running.flag /
sync_running.flag unconditionally, calling them "stale". A SCHEDULED run started while the app
was closed is still alive and still holding its flag, so wiping it let the user press Start Run
and put a second automation on the same browser profile — two processes driving one signed-in
Chrome session. Startup now asks _flag_is_live, which only removes a flag whose PID is gone.
"""
import os, sys, time as _t

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')          # MUST precede the import or a browser window opens
import server                            # noqa: E402

TMP = os.path.join(BASE, "tests", "_tmp")
os.makedirs(TMP, exist_ok=True)
FLAG = os.path.join(TMP, "liveness_probe.flag")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False

def write(text):
    with open(FLAG, "w", encoding="utf-8") as f:
        f.write(text)

try:
    # 1. A flag owned by a process that really is alive (this one) must be kept.
    write(str(os.getpid()))
    live = server._flag_is_live(FLAG)
    chk("a flag owned by a live process reports running", live is True, live)
    chk("...and is NOT deleted", os.path.exists(FLAG), "the flag was removed")

    # 2. A flag left behind by a crashed run must still be cleaned up.
    dead = 4294967294          # can't be a real PID
    write(str(dead))
    live = server._flag_is_live(FLAG)
    chk("a flag owned by a dead process reports not running", live is False, live)
    chk("...and IS deleted", not os.path.exists(FLAG), "the stale flag survived")

    # 2b. A PID THAT REALLY RAN AND HAS EXITED — not the same test as 2, and the difference
    #     hid a bug that disabled this entire self-healing layer.
    #
    #     Case 2 uses a PID that never existed, so OpenProcess fails and the answer is easy.
    #     A process that DID exist is different: Windows keeps its process object until the
    #     last handle closes, and this server holds a handle for every child it launches. So
    #     OpenProcess kept succeeding for an exited child, _pid_is_alive kept answering
    #     "alive", and a crashed or force-killed run held its flag indefinitely — the
    #     interface stuck on "running", Cancel apparently broken, nothing else startable.
    #     Restarting the app dropped the handle and cleared it, which is exactly why it looked
    #     like something a restart fixes rather than a bug.
    #
    #     Every check above passed throughout. This is the one that catches it.
    import subprocess as _sp
    _gone = _sp.Popen([sys.executable, "-c", "pass"], stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
    _gone.wait(timeout=15)
    chk("a process that ran and exited is not reported as alive",
        server._pid_is_alive(_gone.pid) is False,
        "OpenProcess succeeds on an exited process while any handle to it is open — the "
        "question has to be GetExitCodeProcess, not 'can I open it'")
    write(str(_gone.pid))
    chk("so its flag reports not running", server._flag_is_live(FLAG) is False)
    chk("...and IS deleted", not os.path.exists(FLAG),
        "this is the flag that jammed the app until it was restarted")
    chk("and a still-running child IS reported as alive",
        server._pid_is_alive(os.getpid()) is True,
        "the fix must not free a flag whose process is still working")

    # 3. An unreadable flag must NOT be read as "dead" — that is what let a claim overwrite a
    #    live run. Fresh garbage is assumed still-owned; old garbage still clears itself.
    write("not-a-pid")
    live = server._flag_is_live(FLAG)
    chk("a freshly-written unreadable flag is assumed still owned", live is True, live)
    chk("...and is kept", os.path.exists(FLAG), "it was deleted on an unreadable read")
    old = _t.time() - server._STALE_FLAG_GRACE_S - 30
    os.utime(FLAG, (old, old))
    live = server._flag_is_live(FLAG)
    chk("but an OLD unreadable flag clears itself", live is False, live)
    chk("...and is deleted", not os.path.exists(FLAG), "a corrupt flag would jam the app")

    # 4. Startup must go through that check rather than unlink the flags outright.
    with open(os.path.join(BASE, "server.py"), encoding="utf-8") as f:
        src = f.read()
    start = src.index("def run():")
    # Bound the window by the sweep loop itself, not by a character count. A fixed 1400-char
    # slice silently stopped covering the loop the moment a comment was added above it, and
    # every check below went red for a reason that had nothing to do with the code.
    loop = src.index("for flag in (", start)
    sweep = src[start:src.index("\n\n", loop)]
    chk("startup asks whether the flag is live", "_flag_is_live(path)" in sweep)
    chk("startup no longer removes flags unconditionally",
        "os.remove(path)" not in sweep, "an unconditional delete is still there")

    # 5. EVERY ownership marker is swept, not just most of them.
    #
    # main_browser_open.flag was missing from the list. A run that is force-killed never
    # reaches its atexit handler, so the marker survives with a dead PID behind it — and the
    # next edit-test round then waits a full three minutes for a browser that closed long ago.
    # Found for real after a killed run left one sitting there.
    #
    # This checks the whole set by name, so the next marker added to the app has to be added
    # here too rather than being quietly forgotten in the same way.
    for flag in ("automation_running.flag", "automation_draining.flag", "scheduled_run.flag",
                 "discovery_running.flag", "sync_running.flag", "main_browser_open.flag"):
        chk(f"startup sweeps {flag}", f'"{flag}"' in sweep,
            "a marker nobody clears outlives the process that wrote it")
finally:
    if os.path.exists(FLAG):
        os.remove(FLAG)

print()
print("A CHAINED SCAN'S FLAG MUST OUTLIVE THE FIRST SCRIPT IN THE CHAIN")
# A scan is usually THREE processes, not one: the app writes a .bat that runs discover_models,
# then auto_trainer --resume, then run_scan_pipeline --requirements-only. It claims
# discovery_running.flag ONCE for the whole chain and stamps the `cmd /c bat` PID into it.
#
# discover_models used to stamp its OWN pid over that and then delete the flag ~50 lines before
# it closed its own browser. So from the moment that first script exited, the flag's owner was
# dead and _flag_is_live swept it away — while the trainer was still running, still holding
# browser_profile_discovery, and still writing the catalog. _busy_reason() answered None, so the
# interface would start a second discovery, or a Popular & Favorites sync, which opens that same
# profile. Chromium permits exactly one process per profile directory, and the flag's stated
# purpose is to stop "two concurrent discovery processes from starting and corrupting
# models_discovered.json".
#
# Driven with a REAL second process standing in for the rest of the chain.
import subprocess  # noqa: E402

# THE SERVER IS SIX MODULES NOW, and this asks about its behaviour rather than about one
# file — so it reads all of them. Naming server.py meant every extraction reported a
# regression that had not happened: seven suites in one afternoon, on the last cut alone.
from _server_source import server_source

CHAIN_FLAG = os.path.join(TMP, "chain_probe.flag")
_child = None
try:
    # A live child, playing the part of the `cmd /c bat` that owns the whole chain.
    _child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(CHAIN_FLAG, "w", encoding="utf-8") as f:
        f.write(str(_child.pid))       # what _stamp_flag_pid writes

    chk("while the chain's owner is alive the flag is live",
        server._flag_is_live(CHAIN_FLAG) is True)
    chk("so a second scan cannot claim it",
        server._claim_running_flag(CHAIN_FLAG) is False,
        "this is the check that stops two processes reaching one browser profile")

    # The first script in the chain finishing must not release it.
    src_dm = open(os.path.join(BASE, "discover_models.py"), encoding="utf-8",
                  errors="replace").read()
    chk("discover_models does not delete the flag",
        "os.remove(_RUNNING_FLAG)" not in src_dm,
        "deleting it here frees the profile while two more scripts still need it")
    chk("and does not stamp its own pid over the chain owner's",
        "if not os.path.exists(_RUNNING_FLAG):" in src_dm,
        "its pid dies first, so the flag self-heals away mid-chain")
    chk("a hand-run scan still claims it, so the interface knows",
        "_rf.write(str(os.getpid()))" in src_dm,
        "running the script directly must still show up as a scan in progress")

    # The parent releases it when the WHOLE chain exits — it already waits on that handle.
    src_sv = server_source()
    _watch = src_sv[src_sv.index("def _watch_scan_completion"):]
    _watch = _watch[:_watch.index("\ndef ", 10)]
    chk("the chain watcher waits on the whole chain", "proc.wait()" in _watch)
    chk("and releases the flag after that", "_rollback_flag(_DISCOVERY_FLAG)" in _watch,
        "nobody else can know when the last script in the chain has finished")
    chk("via _rollback_flag, which will not steal a flag some other live process owns",
        "os.remove(_DISCOVERY_FLAG)" not in _watch)

    # And once the chain really is gone, the flag stops blocking anything.
    _child.terminate()
    _child.wait(timeout=10)
    chk("once the chain exits the flag is no longer live",
        server._flag_is_live(CHAIN_FLAG) is False,
        "a dead owner must not keep refusing new scans")
    chk("and it self-heals off disk", not os.path.exists(CHAIN_FLAG))

    # The sync gate asked the plain question, so a force-killed scan blocked it forever.
    _sync = src_sv[src_sv.index("def _run_sync"):]
    _sync = _sync[:_sync.index("_claim_running_flag")]
    chk("the sync gate uses the self-healing check, not os.path.exists",
        "_flag_is_live(discovery_flag)" in _sync and "os.path.exists(discovery_flag)" not in _sync,
        "os.path.exists cannot tell a killed scan from a running one, and this call site "
        "had no way to clear it")
finally:
    if _child and _child.poll() is None:
        _child.terminate()
    if os.path.exists(CHAIN_FLAG):
        os.remove(CHAIN_FLAG)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
