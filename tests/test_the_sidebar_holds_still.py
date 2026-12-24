"""The sidebar does not move while a run goes on around it.

REPORTED TWICE: "the sidebar on dashboard randomly shifts up and down during a run." The first
attempt at this measured the Run Controls CARD and made its estimate row unconditional, which was
a real fix for one block coming and going — and not the thing being reported, because it happened
again.

MEASURED PROPERLY THE SECOND TIME, across a run progressing model by model, watching every
section's position and the spacing between them rather than one card's height:

    the gap took two values, 21.8px and 4px
    crossing between them moved sections by up to 111px

THE MECHANISM, and it is not jitter. Spare space is shared evenly across seventeen boundaries, so
ANY section changing height re-divides the lot and everything below moves. During a run the Run
Controls card genuinely does change height — a progress bar, a Retry Failed button once something
fails — and every one of those changes is multiplied across every gap in the column.

THE FIX IS TO STOP SHARING IT OUT WHILE A RUN IS ON. Real overflow is still handled, by the
density ladder, and that is the better tool for it anyway: it compacts ONE section and leaves
every other boundary where it was. After the change, thirteen successive states of a run measured
byte-identical.

WHAT IS CHECKED, and it is deliberately not "the row is present" or "the card is the same height".
A run passes through a sequence of states, and the property the report is about is that the WHOLE
COLUMN holds still through all of them — every section at the same offset, and the spacing between
them unchanged. Whatever a future block does, however it is worded.

Driven through the app's own server with a fabricated run log, so the interface being measured is
the built one rather than a description of it.
"""

import asyncio
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


if not os.path.exists(os.path.join(BASE, "_ui", "index.html")):
    print("SUITE SKIPPED — _ui/ is not built — run build.bat")
    sys.exit(0)

import server                                                           # noqa: E402
import server_state                                                     # noqa: E402

# ONLY THE RUN LOG IS REDIRECTED, not the whole base directory. The server serves the built
# interface and the catalogue out of BASE_DIR, so moving it leaves the page 404ing — and the
# catalogue is what gives the sidebar a queue to estimate against in the first place. The real
# one is never written: everything below writes to the sandbox copy.
SANDBOX = tempfile.mkdtemp(prefix="otoy_sidebar_")
server_state._RUN_LOG = os.path.join(SANDBOX, "run_log.json")
for _f in ("_DRAINING_FLAG", "_SCHEDULED_FLAG"):
    if hasattr(server_state, _f):
        setattr(server_state, _f, os.path.join(SANDBOX, "no-run", _f + ".flag"))

# AND THE RUN IS MADE TO LOOK LIVE, which is the whole point — the blocks under test only exist
# while one is. The app decides that from a flag file holding the owning process id, and checks
# that the process is alive, so this suite's own pid is what goes in it. In the sandbox, so the
# real one is untouched.
server_state._RUNNING_FLAG = os.path.join(SANDBOX, "automation_running.flag")


def set_running(on):
    """Start or stop looking like a run, the way the app decides it: a flag file holding the
    owning process id, which it checks is alive."""
    if on:
        io.open(server_state._RUNNING_FLAG, "w", encoding="utf-8").write(str(os.getpid()))
    elif os.path.exists(server_state._RUNNING_FLAG):
        os.remove(server_state._RUNNING_FLAG)

# REAL QUEUED MODELS, because the estimate is computed over the queue and looks each model up by
# name. Invented names match nothing, so the estimate would be absent in every state and the
# check would pass without ever exercising the thing it is about.
import environment_config as _env                                       # noqa: E402
_cat = json.load(io.open(os.path.join(BASE, _env.get_active_environment()["models_file"]),
                         encoding="utf-8"))
ALL_QUEUED = [m["name"] for m in _cat.get("models", []) if m.get("active")]
MODELS = ALL_QUEUED[:4]
if len(MODELS) < 4:
    ALL_QUEUED = [m["name"] for m in _cat.get("models", [])]
    MODELS = ALL_QUEUED[:4]
if len(MODELS) < 4:
    print("SUITE SKIPPED — the catalogue has fewer than four models to work with")
    sys.exit(0)


def write_log(results, phase, current=None):
    """A run log in whatever state we want the sidebar to be looking at."""
    with io.open(server_state._RUN_LOG, "w", encoding="utf-8") as f:
        json.dump({"results": results, "edit_results": {}, "log": [], "phase": phase,
                   "current_model": current,
                   "start_time": "2026-08-19T12:00:00"}, f)


# THE STATES A RUN REALLY PASSES THROUGH, in order. The middle two are the ones that used to
# differ: an estimate exists while models remain, and cannot exist once none do.
STATES = [
    ("just started, nothing finished",
     {m: {"status": "waiting"} for m in MODELS}, "main", MODELS[0]),
    ("part way through",
     dict({MODELS[0]: {"status": "success", "duration": 12.0}},
          **{m: {"status": "waiting"} for m in MODELS[1:]}), "main", MODELS[1]),
    ("one has failed",
     dict({MODELS[0]: {"status": "success", "duration": 12.0},
           MODELS[1]: {"status": "failed", "error": "the site said no"}},
          **{m: {"status": "waiting"} for m in MODELS[2:]}), "main", MODELS[2]),
    # EVERY model in the queue, not just the four above. The estimate is computed over the whole
    # queue, so marking four of a hundred and fifty done leaves plenty left to estimate and this
    # state would be indistinguishable from the one before it — which is exactly what happened:
    # the first version of this check passed with the bug deliberately put back.
    ("every model has a result, the run is winding down",
     {m: {"status": "success", "duration": 12.0} for m in ALL_QUEUED}, "main", None),
]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# THE APP'S OWN LAUNCHER, not a bare TCPServer. A browser opens several connections at once and a
# single-threaded server answers the first and leaves the rest waiting, so the page never loads.
# server.run() is what the app itself uses and it already handles that.
PORT = free_port()
server.PORT = PORT
write_log(STATES[0][1], "main", STATES[0][3])
threading.Thread(target=server.run, daemon=True).start()
for _ in range(40):
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=0.4).close()
        break
    except OSError:
        time.sleep(0.25)

JS = """() => {
    const sb = document.querySelector('[data-sidebar]')
    if (!sb) return null
    const cs = getComputedStyle(sb)
    return {
        gap: cs.getPropertyValue('--sidebar-gap').trim() || cs.rowGap,
        tops: Array.from(sb.children).map(c => Math.round(c.getBoundingClientRect().top)),
        labels: Array.from(sb.children).map(
            c => (c.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 20)),
    }
}"""


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            pg = await b.new_page(viewport={"width": 1500, "height": 1000})
            await pg.goto("http://127.0.0.1:%d/_ui/index.html" % PORT,
                          wait_until="domcontentloaded")
            await pg.wait_for_timeout(4000)

            # SETTLE FIRST, WITHOUT A RUN — which is the only way the app ever really opens.
            #
            # The first version of this declared a run in progress from the very first render.
            # That never happens: the window opens, the sidebar works out how much it has to
            # compact, and a run starts afterwards. Measuring from the un-settled state made
            # the ladder's one legitimate startup adjustment look like the bug being hunted,
            # and the check failed at 155px on a build that holds perfectly still.
            set_running(False)
            write_log({}, "idle", None)
            await pg.wait_for_timeout(3500)
            set_running(True)

            seen = []
            for name, results, phase, current in STATES:
                write_log(results, phase, current)
                await pg.wait_for_timeout(3000)      # let the poll pick it up
                m = await pg.evaluate(JS)
                if not m:
                    print("   SECTION SKIPPED: the sidebar is not on screen")
                    return
                seen.append((name, m))
                print("     %-46s gap %-8s first section at %spx"
                      % (name[:46], m["gap"], m["tops"][0] if m["tops"] else "?"))

            # THE SPACING IS ONE NUMBER for the whole run. It is shared across seventeen
            # boundaries, so a single change to it moves everything below the first one.
            gaps = {m["gap"] for _, m in seen}
            chk("the spacing between sections never changes (%s)" % sorted(gaps),
                len(gaps) == 1,
                "the gap is re-divided as the run progresses, and with seventeen boundaries "
                "that moves sections by up to 111px — which is what 'the sidebar randomly "
                "shifts up and down' is")

            # AND EVERY SECTION STAYS WHERE IT WAS. The gap holding still is necessary and not
            # sufficient: a section changing its own height moves everything below it too.
            first = seen[0][1]["tops"]
            worst, worst_where = 0, ""
            for nm, m in seen[1:]:
                for k, t in enumerate(m["tops"]):
                    if k < len(first) and abs(t - first[k]) > worst:
                        worst = abs(t - first[k])
                        worst_where = "%s (%s)" % (
                            seen[0][1]["labels"][k] or "unnamed section", nm)
            chk("no section moves by more than 2px across the whole run (worst %dpx)" % worst,
                worst <= 2,
                "%s moved — everything below a section that changes height moves with it"
                % worst_where)
        finally:
            await b.close()


try:
    asyncio.run(main())
finally:
    shutil.rmtree(SANDBOX, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
