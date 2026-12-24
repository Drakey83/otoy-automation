"""The Claude page's chat route answers, refuses honestly, and never runs without permission.

ASKED FOR: "can we intergrade claude into the app more? like a chat bar that shows up that you can
have claude directly interact with the app … maybe make it a 3rd page that we can go to (thats
hidden if claude isnt connected)" — and, in the same breath, the part that matters most here: "i
also want there to be an on and off button for clause because some people might not want to spend
their credits on every automated run."

SO THE SWITCH IS THE SUBJECT OF THIS SUITE, not the chat. Until it existed, a machine with Claude
Code installed had EVERY finished run ask Claude to read its failures. Nobody opted in, and the
first anyone would know was their usage. Both switches now start off:

    claude_enabled    may this machine use Claude at all — off hides the whole page
    claude_on_runs    written by the interface as a mirror of claude_enabled — kept for
                      engines from before the two switches were collapsed into one

DRIVEN AGAINST A REAL SERVER on its own port, with its own copy of the preferences, because the
thing being checked is what a browser gets back. A source check cannot tell a refusal from an
answer, and this route's whole job is to be one or the other.

AND IT DOES NOT ASK CLAUDE ANYTHING. Every case here is one the route must settle by itself — no
question is sent, so the suite costs nothing to run and cannot be slow. That the real thing
answers was confirmed separately, once, by hand: 35 seconds and a sound answer about two Kling
models that failed with one message.
"""

import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ITS OWN COPY OF THE PREFERENCES. A suite that flipped the real switch would be changing the
# owner's own setting — and worse, could leave Claude armed for their next run.
SANDBOX = tempfile.mkdtemp(prefix="otoy_claude_chat_")
PREFS = os.path.join(SANDBOX, "ui_prefs.json")


def set_switches(enabled, on_runs=False):
    io.open(PREFS, "w", encoding="utf-8").write(
        json.dumps({"claude_enabled": enabled, "claude_on_runs": on_runs}))


set_switches(False)
io.open(os.path.join(SANDBOX, "run_log.json"), "w", encoding="utf-8").write(
    json.dumps({"phase": "complete", "results": {
        "Some Model": {"status": "failed", "error": "We could not process your file."}}}))

PORT = free_port()
env = dict(os.environ, OTOY_BASE_DIR=SANDBOX, OTOY_PORT=str(PORT))
proc = subprocess.Popen([sys.executable, "-X", "utf8", "server.py", "--no-browser",
                         "--port", str(PORT)],
                        cwd=BASE, env=env, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL)


def post(path, body, timeout=20):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path),
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"http_error": e.code, "body": e.read().decode("utf-8", "replace")[:200]}


def get(path, timeout=10):
    return json.loads(urllib.request.urlopen(
        "http://127.0.0.1:%d%s" % (PORT, path), timeout=timeout).read().decode("utf-8"))


try:
    for _ in range(80):
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=0.4):
                break
        except OSError:
            time.sleep(0.25)

    print("1) THE SWITCH IS THE GATE")
    got = post("/api/claude-chat", {"message": "anything at all"})
    chk("with Claude switched off, nothing is asked", not got.get("answer"),
        "a question went to Claude on a machine where nobody turned it on: %s" % json.dumps(got))
    chk("  and it says which switch is off",
        "switched off" in (got.get("refused") or "").lower(),
        "a chat box that silently does nothing is worse than one that says why — got %r"
        % (got.get("refused"),))

    print()
    print("2) AND THE STATE REACHES THE INTERFACE, which is how the page hides itself")
    st = (get("/api/schedules") or {}).get("claude") or {}
    chk("the status reports both switches", "enabled" in st and "on_runs" in st,
        "the page cannot hide itself without these: %s" % json.dumps(st))
    chk("  and both read off, which is how they start",
        st.get("enabled") is False and st.get("on_runs") is False,
        "a switch that defaults to ON spends somebody's credits before they have chosen to")

    print()
    print("3) THE PREFERENCES IT READS ARE THE ONES THE INTERFACE WRITES")
    # THE BUG THIS PINS. The switch reader resolved its file beside its own module and ignored
    # OTOY_BASE_DIR, so a server pointed at its own copy of the preferences was told the switch
    # was off while that copy plainly said on. Reading a different file from the one being
    # written looks exactly like the switch not working.
    set_switches(True)
    st = (get("/api/schedules") or {}).get("claude") or {}
    chk("turning it on in the file turns it on in the status", st.get("enabled") is True,
        "the reader is looking at a different file from the writer")
    # AND WITHOUT ASKING CLAUDE ANYTHING: an empty question is settled here, so this stays fast
    # and free while still proving the gate opened.
    got = post("/api/claude-chat", {"message": "   "})
    chk("  and an empty question is refused without asking anybody",
        not got.get("answer") and "no question" in (got.get("refused") or "").lower(),
        "an empty box costs a real question: %s" % json.dumps(got))

    print()
    print("4) AND THE STREAMING ROUTE ANSWERS THE SAME WAY")
    # THE PAGE READS A STREAM, so this reads one too — a sequence of "data: {...}" lines rather
    # than a JSON body. With Claude switched off it must refuse in that shape rather than hanging
    # or erroring, which is the only case that can be checked without asking Claude anything.
    set_switches(False)
    req = urllib.request.Request("http://127.0.0.1:%d/api/claude-chat-stream" % PORT,
                                 data=json.dumps({"message": "anything"}).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            kind = r.headers.get("Content-Type") or ""
            lines = [ln.decode("utf-8", "replace").strip() for ln in r]
    except Exception as e:
        kind, lines = "error: %s" % e, []
    chk("it answers as a stream (%s)" % kind, "event-stream" in kind,
        "the page reads this with a stream reader; anything else and it falls back for no reason")
    said = " ".join(lines)
    chk("  and refuses in the stream rather than hanging",
        "refused" in said and "switched off" in said,
        "got %r" % said[:120])

    print()
    print("5) THERE IS ONE SWITCH, AND THE RUN OBEYS IT")
    # IT WAS TWO, and the second is what told somebody with Claude visibly ON that it was "not
    # connected on this machine": the sidebar button set one value, the run consulted another.
    # Reported with arrows drawn at both controls: "these should both toggle on and off
    # together!" So a run asks exactly when Claude is on — including when the old second key is
    # still False on disk, which is precisely the state that machine was in.
    import claude_help
    _real = claude_help._PREFS_FILE
    claude_help._PREFS_FILE = PREFS
    try:
        set_switches(True, on_runs=False)
        chk("Claude on — a run asks, even with the OLD second key still False on disk",
            claude_help.may_a_run_ask() is True,
            "the exact state of the machine that was told Claude was not connected: the switch "
            "they could see was on, and a key they could not see said no")
        set_switches(False, on_runs=True)
        chk("  Claude off — a run does not ask, whatever stale keys say",
            claude_help.may_a_run_ask() is False,
            "off must mean nothing anywhere asks Claude anything")
        os.remove(PREFS)
        chk("  and no preferences file at all means no", claude_help.may_a_run_ask() is False
            and claude_help.is_switched_on() is False,
            "a switch that fails ON is a switch that spends somebody's credits by accident")
    finally:
        claude_help._PREFS_FILE = _real

    print()
    print("6) AND THE ENGINE HONOURS IT")
    src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
    i = src.index("def _claude_asker(")
    # AS FAR AS THE NEXT TOP-LEVEL DEFINITION, not a fixed number of characters — a fixed window
    # ended inside the function's own comments once it grew, and a correctly wired function read
    # as an unwired one.
    j = src.index("\ndef ", i)
    body = src[i:j]
    chk("the run's asker checks the switch before anything else",
        "may_a_run_ask()" in body,
        "the write-up asks Claude regardless of the switch, which is what this was all for")
    chk("  and checks it before asking whether Claude is even available",
        body.index("may_a_run_ask()") < body.index("is_available()") if
        "is_available()" in body else False,
        "it decides Claude is usable first and only then asks permission — the order does not "
        "change the outcome today, and it is the wrong way round to leave written")
    chk("  and a refusal names WHICH situation it is in",
        body.count("return None,") >= 2 and "switch" in body.lower(),
        "one bare None for several different situations is what printed \"Claude is not "
        "connected\" at somebody who had just turned it on")
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
    import shutil
    shutil.rmtree(SANDBOX, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
