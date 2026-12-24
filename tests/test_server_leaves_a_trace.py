"""When the server breaks, somebody can find out why afterwards.

THE GAP THIS CLOSES. The server had no logging at all: forty-seven `print()` calls, `traceback`
never imported, and every failure answered the interface with `str(e)` and discarded the stack.
In a dev checkout the prints land in a console somebody might be watching. In the packaged app
the shell is a Windows GUI program and the server inherits null handles, so they go nowhere
whatsoever — a teammate whose app misbehaves overnight has literally nothing to send back.

That is not "things fail"; it is "a failure leaves no trace", which is the difference between a
bug that gets fixed and one that gets argued about.

WHAT IS PROVEN HERE, by starting a real server and making it fail on purpose:

  1. it writes a log, in the folder that survives a reinstall
  2. an ordinary message reaches that log — so the existing prints are captured without any of
     them being rewritten
  3. a REQUEST THAT THROWS is recorded with its stack, and still answers JSON rather than
     dropping the connection
  4. logging never takes down the thing it is logging

Point 4 is not paranoia. A logger that raises inside an error handler turns one failed request
into a dead server, which is a worse outcome than the silence it replaced.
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
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


sandbox = tempfile.mkdtemp(prefix="otoy_trace_")
for name in ("environments.json", "models_discovered.json", "models_discovered_dev.json",
             "ui_prefs.json"):
    src = os.path.join(BASE, name)
    if os.path.exists(src):
        shutil.copy2(src, os.path.join(sandbox, name))

# A ROUTE THAT THROWS ON PURPOSE, injected into a COPY of the server so the real one is never
# edited. This is the only honest way to ask "what happens when something breaks": waiting for a
# real bug is not a test, and asserting on source text would not prove the log is ever written.
server_src = io.open(os.path.join(BASE, "server.py"), encoding="utf-8", newline="").read()
NL = "\r\n" if "\r\n" in server_src else "\n"
anchor = ('        elif self.path.startswith("/api/status"):' + NL +
          "            self._get_status()" + NL)
assert anchor in server_src, "could not find the GET dispatch to inject into"
server_src = server_src.replace(
    anchor,
    ('        elif self.path.startswith("/api/deliberately-broken"):' + NL +
     '            raise RuntimeError("a deliberate failure, to prove it is recorded")' + NL) + anchor,
    1)
broken = os.path.join(sandbox, "server_under_test.py")
io.open(broken, "w", encoding="utf-8", newline="").write(server_src)

port = free_port()
# PYTHONPATH, because Python puts the SCRIPT's own directory on the path, not the working
# directory — and the copy lives in the sandbox while everything it imports lives in the repo.
env = dict(os.environ, OTOY_PORT=str(port), OTOY_BASE_DIR=sandbox,
           OTOY_NO_TASK_SYNC="1", PYTHONUTF8="1", PYTHONPATH=BASE)
# Run the COPY, from the repo directory so its imports resolve normally.
proc = subprocess.Popen([sys.executable, "-X", "utf8", broken, "--no-browser"],
                        cwd=BASE, env=env, stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                        errors="replace")


def get(path, timeout=10):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return None, str(e).encode()


try:
    deadline = time.time() + 45
    while time.time() < deadline:
        if get("/api/status", timeout=2)[0] is not None:
            break
        time.sleep(0.25)
    else:
        _out = ""
        if proc.poll() is not None:
            _out = (proc.stdout.read() or "")[-1200:]
        chk("the server came up", False, _out or "never answered")
        raise SystemExit(1)

    print("1) IT WRITES A LOG AT ALL")
    # FOUND, NOT ASSUMED. The persistent log folder is resolved by the SERVER, from its own
    # environment — so computing it here in the test process gave a different answer and the
    # first version of this check looked in the wrong place and reported silence that was not
    # there. Search the sandbox the server was actually pointed at.
    log_path = ""
    for _root, _dirs, _files in os.walk(sandbox):
        if "server.txt" in _files:
            log_path = os.path.join(_root, "server.txt")
            break
    chk("a server log exists", os.path.exists(log_path),
        "no server.txt anywhere under the sandbox — the server is still silent")
    body = io.open(log_path, encoding="utf-8", errors="replace").read() if os.path.exists(log_path) else ""
    chk("  it records that the server started", "server started" in body)

    print("\n2) THE MESSAGES THE SERVER ALREADY PRINTS ARE CAPTURED")
    # The forty-seven existing prints were not rewritten one at a time — stdout is tee'd — so
    # this asks whether an ordinary startup message made it to disk.
    chk("an ordinary printed message reaches the log",
        "Dashboard server running" in body,
        "stdout is not reaching the file, so the existing messages are still going nowhere")

    print("\n3) A REQUEST THAT THROWS IS RECORDED, WITH ITS STACK")
    code, answer = get("/api/deliberately-broken")
    chk("  the request still gets an answer", code == 500,
        f"status {code} — an unhandled error used to drop the connection instead")
    chk("  and the answer is JSON, not a dropped connection", answer[:1] == b"{",
        f"body starts {answer[:60]!r}")
    time.sleep(0.6)
    body = io.open(log_path, encoding="utf-8", errors="replace").read()
    chk("  the failure is in the log", "deliberate failure" in body,
        "the error was answered and forgotten — which is the whole defect")
    chk("  WITH the stack, not just the message",
        "Traceback (most recent call last)" in body,
        "`str(e)` is what the operator sees; the stack is what a fixer needs, and it was "
        "being thrown away")

    print("\n4) AND LOGGING CANNOT TAKE THE SERVER DOWN")
    # A logger that raises inside an error handler turns one failed request into a dead server.
    code, _ = get("/api/status")
    chk("the server is still serving after all that", code == 200,
        "it died while recording a failure, which is worse than the silence it replaced")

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
