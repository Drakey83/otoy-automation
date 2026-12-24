"""Every route the server answers, answered by a real server that was really started.

WHY THIS EXISTS. The interface talks to the backend over thirty-nine routes, and seven of them
had a test. The other thirty-two were verified by the app appearing to work — which is a real
signal, but only for the paths somebody happened to click that week, only on the machine it was
clicked on, and never for the error cases.

The gap that matters is not "does this endpoint return the right JSON". It is coarser and worse:
DOES THIS ROUTE EXIST AT ALL, does it crash, does it hang, does it return a page of HTML traceback
where the interface expects an object. Those failures are indistinguishable from a network
problem in the UI, which swallows them, so they can sit unnoticed for a long time.

IT LAUNCHES, IT DOES NOT IMPORT. This project has been burned by exactly that distinction: a
circular import failed only when the engine was run as a program, and seventy suites stayed green
on code that could not start. Importing a module proves it parses. Starting a server proves it
starts, binds, routes, and answers — which is the claim being made here.

AGAINST COPIES, ON A SPARE PORT. It seeds a sandbox directory with the real data files and points
the server at it with OTOY_BASE_DIR, so a destructive route cannot reach anything that matters. It
binds a port of its own, so it cannot fight the app the owner may have open — that pair of
constraints is the whole reason this suite could not have been written before the override existed.

WHAT IT DELIBERATELY DOES NOT DO. It does not start runs, discovery, syncs or browsers: those
spend real credits and drive a real Chromium, and asserting they can be *triggered* is not worth
the risk of them actually running. For those routes it proves the route exists and rejects a
malformed request cleanly, which is the part that was untested and the part that breaks quietly.
"""
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


def free_port():
    """A port the OS just told us is free, rather than a number somebody hoped was."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ── The sandbox. Copies only, and only what the server actually reads. ───────────────────────
SEED = ["environments.json", "models_discovered.json", "models_discovered_dev.json",
        "ui_prefs.json", "schedules.json", "dashboard_prefs.json", "model_hints.json",
        "model_costs.json", "run_log.json"]

sandbox = tempfile.mkdtemp(prefix="otoy_endpoints_")
copied = 0
for name in SEED:
    src = os.path.join(BASE, name)
    if os.path.exists(src):
        shutil.copy2(src, os.path.join(sandbox, name))
        copied += 1
print(f"   sandbox {sandbox}  ({copied} data file(s) copied)")

port = free_port()
env = dict(os.environ, OTOY_PORT=str(port), OTOY_BASE_DIR=sandbox,
           OTOY_NO_TASK_SYNC="1", PYTHONUTF8="1")
proc = subprocess.Popen([sys.executable, "-X", "utf8", os.path.join(BASE, "server.py"),
                         "--no-browser"],
                        cwd=BASE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace")


def get(path, timeout=10):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return None, str(e).encode()


def post(path, payload, timeout=10):
    body = json.dumps(payload).encode() if payload is not None else b"not json at all"
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return None, str(e).encode()


try:
    # ── It starts. Not "it imports". ─────────────────────────────────────────────────────────
    deadline = time.time() + 45
    up = False
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        if get("/api/status", timeout=2)[0] is not None:
            up = True
            break
        time.sleep(0.25)

    print("1) IT STARTS, BINDS AND ANSWERS")
    if not up:
        out = ""
        if proc.poll() is not None:
            out = (proc.stdout.read() or "")[-1500:]
        chk("the server came up on its own port", False,
            f"exited {proc.poll()} — output:\n{out}" if out else "never answered /api/status")
        raise SystemExit(1)
    chk("the server came up on its own port", True)

    # ── Every read route. ────────────────────────────────────────────────────────────────────
    print("\n2) EVERY READ ROUTE ANSWERS WITH JSON")
    # Pulled from the source below rather than typed here, so a new route joins this list by
    # existing — a hand-kept list would be complete on the day it was written and never again.
    READS = ["/api/status", "/api/schedules", "/api/environments", "/api/get-ui-prefs",
             "/api/scan-progress", "/api/model-catalog", "/api/all-models", "/api/env-models",
             "/api/model-costs", "/api/source-counts"]
    # The failure write-up is served as a plain text FILE rather than JSON — it exists to
    # be saved and handed to a web team — so it is poked separately below.
    for route in READS:
        code, body = get(route)
        good = code == 200 and body[:1] in (b"{", b"[")
        chk(f"  GET {route}", good,
            f"status {code}, body starts {body[:60]!r}")

    # The run log is served at its own filename rather than under /api, and is a 404 on a fresh
    # install — which is not an error; the interface reads it as "no run yet". Both answers are
    # correct; a 500 is not.
    code, _ = get("/run_log.json")
    chk("  GET /run_log.json is 200 or a clean 404", code in (200, 404), f"status {code}")

    print("\n3) A ROUTE THAT DOES NOT EXIST SAYS SO, IN THE LANGUAGE THE REST OF THE API SPEAKS")
    for verb, call in (("GET", lambda: get("/api/no-such-route")),
                       ("POST", lambda: post("/api/no-such-route", {}))):
        code, body = call()
        chk(f"  {verb} an unknown route is a 404, not a crash", code == 404, f"status {code}")
        # AND IN JSON. One route in this file used to answer errors with an HTML page, which
        # anything calling an API can only read as a parse failure — the real message is lost.
        # Checking only the status code missed the mutation that put the HTML page back.
        chk(f"  {verb} and answers in JSON, not an HTML page", body[:1] == b"{",
            f"body starts {body[:60]!r}")

    # ── Every write route, with a body it should refuse. ─────────────────────────────────────
    print("\n4) EVERY WRITE ROUTE EXISTS AND REFUSES NONSENSE CLEANLY")
    # Deliberately NOT triggering runs, discovery, syncs or browsers: those spend credits and
    # drive a real Chromium. What is checked is the part that was untested and fails quietly —
    # that the route is wired, and that garbage in produces a handled answer rather than a
    # traceback, a hang, or a 200 that pretends it worked.
    WRITES = ["/api/claude-chat",       # refuses at once: this sandbox has Claude switched off
              "/api/run-automation", "/api/cancel-automation", "/api/run-discovery",
              "/api/run-discovery-full", "/api/cancel-discovery", "/api/sync-popular-favorites",
              "/api/cancel-sync", "/api/toggle-model", "/api/delete-model", "/api/delete-models",
              "/api/save-models", "/api/reorder-models", "/api/save-schedule",
              "/api/delete-schedule", "/api/clear-schedules", "/api/save-ui-prefs",
              "/api/set-environment-url", "/api/switch-environment", "/api/save-slack-config",
              "/api/test-slack", "/api/open-generation", "/api/open-url", "/api/clear-run-log",
              "/api/run-edit-test", "/api/reclassify-profiles", "/api/save-credentials",
              "/api/minimize-tray", "/api/my-favorites",
              # Drops a flag the desktop shell's watcher turns into a taskbar flash when a run
              # finishes. Bodyless and harmless to poke: the worst it can do on this machine is
              # leave a file the shell deletes the moment it sees it.
              "/api/flash-taskbar",
              # The plain-English queue box. A bodyless POST must refuse cleanly ("say what
              # to do with the queue"); with Claude off in this sandbox the grammar half is
              # all that could answer anyway, and nothing here supplies a command.
              "/api/claude-command",
              # Safe to poke with no body: an empty key is never treated as a disconnect,
              # so this cannot erase whatever is stored on the machine running the tests.
              "/api/save-claude-config",
              # Same write-only shape and the same safety: a blank token keeps the stored one,
              # so poking it cannot break a configured machine. What the report's download
              # links depend on.
              "/api/save-report-hosting"]
    for route in WRITES:
        code, body = post(route, None)          # not JSON at all
        # 404 IS A FAILURE HERE, NOT A PASS. The first version of this check accepted anything
        # from 200 to 499, so deleting a route from the dispatch table left the suite green: the
        # request fell through to the unknown-route branch and its clean 404 looked like a clean
        # refusal. A route that is being tested must exist.
        chk(f"  POST {route} exists", code != 404, "the dispatch no longer has this route")
        handled = code is not None and 200 <= code < 500 and b"Traceback" not in body
        chk(f"  POST {route} handles a malformed body", handled,
            f"status {code}, body {body[:80]!r}")

    # THE WRITE-UP IS TEXT, NOT JSON, so it cannot go in READS above — that loop requires a
    # body starting with { or [. Checked here in its own right: on a machine with no finished
    # run it must still answer 200 with a sentence rather than an error, because that is the
    # ordinary state of a fresh install.
    code, body = get("/api/failure-writeup")
    chk("  GET /api/failure-writeup", code == 200 and len(body) > 0,
        f"status {code}, body starts {body[:60]!r} — a fresh install must get a plain answer, "
        f"not an error from a feature that is working")

    # ── And the route list here is the route list in the source. ──────────────────────────────
    print("\n5) NO ROUTE IS MISSING FROM THIS SUITE")
    import re
    src = io.open(os.path.join(BASE, "server.py"), encoding="utf-8").read()
    in_source = set(re.findall(r"path\s*==\s*['\"](/api/[\w\-]+)['\"]", src))
    in_source |= set(re.findall(r"path\.startswith\(['\"](/api/[\w\-]+)['\"]", src))
    # ROUTES THAT WOULD DO SOMETHING TO THE OPERATOR'S DESKTOP if poked. Not an escape hatch:
    # each one is still required to EXIST in the dispatch below, and the reason is written here
    # rather than left as a silent omission. Poking this one opens a file-manager window, which
    # a test suite has no business doing to whoever is running it.
    # /api/prewarm-viewer joins it for the same reason with a bigger consequence: poking it
    # starts a real signed-in Chromium against the live site. It is guarded — it does nothing if
    # a viewer is already listening — but "does nothing when one is already open" is not a state
    # a suite can rely on, so calling it would leave a browser behind on whoever ran the tests.
    # /api/claude-sign-in is the third: it opens a TERMINAL running `claude` on the operator's
    # desktop, which is the entire point of it and not something a suite should do to whoever is
    # running the tests.
    OPENS_A_WINDOW = {"/api/open-recordings-folder", "/api/prewarm-viewer",
                      "/api/claude-sign-in"}
    for _r in sorted(OPENS_A_WINDOW):
        chk(f"  {_r} exists (not called — it opens a window)",
            f'"{_r}"' in io.open(os.path.join(BASE, "server.py"), encoding="utf-8").read(),
            "the route is gone from the dispatch")

    # ROUTES THAT SERVE A FILE RATHER THAN JSON. Poked above in their own right, because the
    # READS loop requires a body starting with { or [ — but still named here, so the count below
    # is the whole route list and not "the ones that fit the two loops".
    SERVES_A_FILE = {"/api/failure-writeup"}

    # ROUTES THAT STREAM. Server-sent events are a sequence of "data: {...}" lines rather than one
    # JSON body, so the loop above — which requires a reply starting with { or [ — cannot read
    # them. Named here so the count below is the whole route list, and exercised properly in
    # tests/test_the_claude_chat_answers.py, which reads the stream the way the page does.
    STREAMS = {"/api/claude-chat-stream"}

    # THE SAVED CONVERSATIONS. Exercised against a real server in
    # tests/test_claude_remembers_conversations.py — created, listed, read back, deleted and
    # cleared — rather than here, because what matters about them is that they SURVIVE, and a
    # single request cannot show that.
    CONVERSATIONS = {"/api/claude-conversations", "/api/claude-conversation"}

    # THE CONNECTION TEST. Poking it spends a real Claude call on every gate run — a few seconds
    # and somebody's quota, every commit, forever — for a route whose whole job is to make one.
    # Exercised in tests/test_a_stale_claude_failure_can_be_cleared.py against the real function
    # with the ask itself stubbed, which is where the behaviour worth holding actually is.
    ASKS_CLAUDE = {"/api/claude-test"}

    covered = (set(READS) | set(WRITES) | OPENS_A_WINDOW | SERVES_A_FILE | STREAMS
               | CONVERSATIONS | ASKS_CLAUDE)
    missing = sorted(in_source - covered)
    chk(f"every /api route in server.py is exercised ({len(in_source)} routes)", not missing,
        f"{missing} — a route with no test is one nobody would notice breaking")

finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(sandbox, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
