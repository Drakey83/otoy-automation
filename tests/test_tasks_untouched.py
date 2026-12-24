"""Running the tests must never touch Windows' real scheduled tasks.

This is not hypothetical and it is not a small bug. Both copies of this app - the repo
one and the installed one - share a single Task Scheduler folder while keeping SEPARATE
schedule lists, so a server started against one list PRUNES every task belonging to the
other. A routine test run deleted a schedule the user had created in the installed app
minutes earlier. It happened twice before the cause was found, and both times it looked
like the scheduler was simply broken: the run never fired and left no log, because there
was no longer a task to fire it.

Asking each suite to isolate its own schedules file was the first attempt and was not
enough - three suites start a server without doing so, and any new suite would have to
remember. run_all.py now sets OTOY_NO_TASK_SYNC for every child, and this pins that the
server honours it.

Reads the real task list, never writes to it.
"""
import os, subprocess, sys, tempfile, textwrap

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def real_tasks():
    """Task names currently registered under the app's folder, read-only."""
    if os.name != "nt":
        return []
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-ScheduledTask -TaskPath '\\OTOY Automation\\' -ErrorAction SilentlyContinue"
         " | ForEach-Object { $_.TaskName }"],
        capture_output=True, text=True, timeout=60, creationflags=0x08000000)
    return sorted(x.strip() for x in (r.stdout or "").splitlines() if x.strip())


before = real_tasks()
print(f"  tasks registered before: {len(before)}")

# Start a server the way a careless suite would — pointed at the REAL schedules file,
# with no isolation at all — but with the switch the runner sets. It must not sync.
probe = textwrap.dedent("""
    import os, sys, threading, time
    sys.argv.append('--no-browser')
    import server
    server.PORT = 8819
    threading.Thread(target=server.run, daemon=True).start()
    time.sleep(9.0)
""")
with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
    f.write(probe)
    probe_path = f.name

env = dict(os.environ)
env["OTOY_NO_TASK_SYNC"] = "1"          # exactly what run_all.py sets
try:
    # -u matters: the sync runs on a DAEMON thread, so anything it printed sat in a
    # buffer that was discarded when the process exited, and this check kept reporting
    # nothing even though the guard was working.
    subprocess.run([sys.executable, "-X", "utf8", "-u", probe_path],
                   cwd=BASE, capture_output=True, text=True, timeout=120, env=env)
finally:
    os.unlink(probe_path)

after = real_tasks()
chk("no real scheduled task was removed",
    set(before) <= set(after), sorted(set(before) - set(after)))
chk("no real scheduled task was added",
    set(after) <= set(before), sorted(set(after) - set(before)))
print(f"  tasks registered after:  {len(after)}")

# The deeper guarantee, independent of any environment switch: a sync must not delete a
# task simply because it is not in the list it was handed. That is what let one copy of
# the app destroy the other's schedules, and it is the behaviour the user asked to be
# impossible — a schedule goes away only when they delete it, use Clear All, or
# uninstall.
import schedule_tasks  # noqa: E402
res = schedule_tasks.sync([])           # an EMPTY list: previously "remove everything"
survivors = real_tasks()
chk("syncing an empty list removes nothing",
    set(before) <= set(survivors), sorted(set(before) - set(survivors)))
chk("and it reports removing nothing", not res.get("removed"), res.get("removed"))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
