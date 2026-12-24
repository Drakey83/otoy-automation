"""A viewer that cannot show a result must refuse the click, not swallow it.

WHAT WAS HAPPENING, measured on the running app rather than reasoned about:

    POST /api/open-generation  ->  HTTP 200 {"opened": true, "how": "existing window"}  in 0.03s
    and NEITHER viewer log recorded a single line.

Clicking a card did nothing, and the app reported success. A viewer process from the previous
afternoon still held the viewer's port; its event loop had stopped consuming targets, but the
thread that accepts them had not, so it answered "ok" to every click for eighteen hours. "ok"
meant "queued", nothing checked that anything was still there to take it off the queue, and the
app's whole basis for saying a card opened is that one word.

THREE THINGS HAD TO BECOME TRUE, and all three are checked here against a real socket:

  1. a viewer that cannot show anything answers something OTHER than "ok"
  2. and then gets out of the way, because the replacement needs its port
  3. and a viewer that CAN show something still takes the target, or every click starts a new
     browser and the one-window promise is gone

WHY THE SOCKET RATHER THAN THE SOURCE. The bug was a true statement about the code — the listener
does queue the target and does answer ok — and a false one about the process. Only talking to it
can tell the two apart. So this starts a real listener in a real process, on a port of its own,
and asks it.
"""

import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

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


PORT = free_port()

# A STAND-IN PROCESS THAT USES THE REAL LISTENER. It imports the viewer's own _Listener and
# _CAN_SHOW — not a copy of them — binds the port, and never starts a browser. That is exactly
# the state the wedged process was in: accepting, with nothing able to show a result.
HARNESS = r'''
import asyncio, json, os, socket, sys, threading
sys.path.insert(0, %(base)r)
sys.argv.append("--no-browser")
import open_generation as V

V.VIEWER_PORT = %(port)d
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.bind(("127.0.0.1", %(port)d))
sock.listen(8)


async def main():
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()
    V._Listener(sock, loop, queue).start()
    if %(can_show)s:
        V._CAN_SHOW.set()
    print("ready", flush=True)
    # The loop stays alive and consuming, which is what a healthy viewer does between clicks.
    while True:
        await asyncio.sleep(0.2)

asyncio.run(main())
'''


def start_harness(can_show):
    src = os.path.join(tempfile.mkdtemp(prefix="viewer_probe_"), "probe.py")
    io.open(src, "w", encoding="utf-8").write(
        HARNESS % {"base": BASE, "port": PORT, "can_show": "True" if can_show else "False"})
    p = subprocess.Popen([sys.executable, "-X", "utf8", src],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    # Wait for it to say it is listening rather than sleeping a guessed amount.
    for _ in range(80):
        line = p.stdout.readline()
        if "ready" in line:
            return p
        if p.poll() is not None:
            print("     harness died: " + (line or "")[:200])
            return p
    return p


def ask(target, timeout=3.0):
    """What does the listener answer? The raw bytes, so 'ok' cannot be assumed."""
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=timeout) as s:
            s.sendall((json.dumps(target) + "\n").encode("utf-8"))
            s.shutdown(socket.SHUT_WR)
            return s.recv(64).strip()
    except OSError as e:
        return b"<no answer: %s>" % str(e).encode("utf-8", "replace")


def port_is_held(timeout=0.4):
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=timeout):
            return True
    except OSError:
        return False


TARGET = {"url": "https://dev.example.com/history?search=Something", "gid": None}

print("1) A VIEWER WITH NOTHING TO SHOW IT WITH")
proc = start_harness(can_show=False)
try:
    # THE REAL QUESTION FIRST. A bare connect-and-close is itself a contact — it arrives as an
    # empty target — so probing the port before asking would trigger the exit below and this
    # would read "no answer" instead of the refusal it is here to check. The harness printing
    # "ready" is the proof it came up.
    answer = ask(TARGET)
    chk("  it does not say 'ok' (%s)" % answer.decode("utf-8", "replace"), answer != b"ok",
        "this one word is the app's entire basis for reporting a card opened — the click is "
        "swallowed and the card does nothing")
    # AND THE APP AGREES IT WAS REFUSED. The reply only matters through the function the server
    # actually calls, so that is what is asked, rather than re-deciding here what 'ok' means.
    import open_generation as V
    _real_port = V.VIEWER_PORT
    V.VIEWER_PORT = PORT
    try:
        took_it = V.hand_to_viewer(TARGET)
    finally:
        V.VIEWER_PORT = _real_port
    chk("  and the app treats it as refused", took_it is False,
        "the server then reports 'opened: existing window' and starts nothing")
    # AND IT LEAVES, because the replacement viewer needs this port.
    gone = False
    for _ in range(30):
        if proc.poll() is not None and not port_is_held():
            gone = True
            break
        time.sleep(0.2)
    chk("  and it gets out of the way (exit %s, port free %s)"
        % (proc.poll(), not port_is_held()), gone,
        "it keeps the port, so every viewer started after it hands its target straight back to "
        "the process that cannot show anything — which is the loop this was stuck in")
finally:
    if proc.poll() is None:
        proc.kill()

print()
print("2) AND A VIEWER THAT CAN STILL SHOW ONE TAKES IT")
proc = start_harness(can_show=True)
try:
    chk("it is listening", port_is_held())
    answer = ask(TARGET)
    chk("  it takes the target (%s)" % answer.decode("utf-8", "replace"), answer == b"ok",
        "a healthy viewer refusing means every click starts another browser and the one-window "
        "promise is gone")
    chk("  and stays up for the next click", proc.poll() is None and port_is_held(),
        "it exited on a target it could show")
    chk("  and a target with no address is still refused", ask({"url": ""}) == b"no")
finally:
    if proc.poll() is None:
        proc.kill()

print()
print("3) AND THE REPLACEMENT WAITS FOR THE ONE THAT IS LEAVING")
# Quitting takes a moment. A replacement started in the same instant used to find the port still
# held and give up, so the click was lost anyway — the refusal above only helps if somebody can
# then take the port.
src = io.open(os.path.join(BASE, "open_generation.py"), encoding="utf-8").read()
import ast  # noqa: E402

fn = next((n for n in ast.walk(ast.parse(src))
           if isinstance(n, ast.AsyncFunctionDef) and n.name == "main"), None)
body = ast.unparse(fn) if fn else ""
chk("the bind is retried rather than attempted once",
    body.count("sock.bind") == 1 and "for _try in range(" in body,
    "one attempt at the port means the handover has to be perfectly timed to work")
chk("  and a live viewer is still handed the target instead of waited for",
    "hand_to_viewer(first_target)" in body,
    "it waits out the retries while a perfectly good window sits there")
chk("  and the flag is cleared however the loop ends", src.count("_CAN_SHOW.clear()") >= 2,
    "cleared in one exit path only, so the other leaves a process answering 'ok' with no window")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
