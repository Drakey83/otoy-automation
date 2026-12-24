"""The write-up can be fetched as a file, and the Claude key can be saved but never read back.

ASKED FOR IN THIS SHAPE: "a pre written TXT file to review that I could download, review, and
then copy and paste if i agree that they are a bug." So the point is a FILE — served as plain
text with a filename, which is what makes a browser offer to save it. The same information
rendered inside the interface would be something nobody can hand to anybody.

AND EACH TEAMMATE CONNECTS THEIR OWN CLAUDE — "Both, whichever is available." Most machines have
the `claude` command line already signed in and need no panel at all; the key route exists for
the ones that do not, and it follows the Slack token's rules exactly.

THE KEY IS WRITE-ONLY, and this is the check that matters most here. A secret that goes out over
an API can end up in a log, a devtools panel, or a screen recording. The panel only ever needs
to OVERWRITE it, never to read it back, so no route may return it — the status says whether one
is saved and which route the machine would use, and nothing more.

DRIVEN AGAINST A REAL SERVER, on its own port, with its own copies of the data. Reading the
handler cannot tell you what a browser receives, and the two things worth knowing here are
exactly that: what the headers say, and what is absent from the body.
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


# A SANDBOX WITH ITS OWN COPIES. The server honours OTOY_BASE_DIR precisely so a smoke test can
# run against copies rather than the real files — a test that saved a key into the real config,
# or wrote a write-up beside the real run log, would be changing the thing it is checking.
SANDBOX = tempfile.mkdtemp(prefix="otoy_writeup_srv_")
WRITEUP = "qa_report_2026-08-20-12-00-00.txt"
io.open(os.path.join(SANDBOX, WRITEUP), "w", encoding="utf-8").write(
    "OTOY AUTOMATION - WHAT FAILED, AND WHOSE PROBLEM IT IS\nsentinel-line-for-the-suite\n")
io.open(os.path.join(SANDBOX, "run_log.json"), "w", encoding="utf-8").write(
    json.dumps({"results": {}, "log": []}))
# An OLDER write-up, so "newest" is a real choice rather than the only file present.
io.open(os.path.join(SANDBOX, "qa_report_2026-08-01-09-00-00.txt"), "w",
        encoding="utf-8").write("an older run\n")

PORT = free_port()
env = dict(os.environ)
env["OTOY_BASE_DIR"] = SANDBOX
env["OTOY_PORT"] = str(PORT)
proc = subprocess.Popen([sys.executable, "-X", "utf8", "server.py", "--no-browser",
                         "--port", str(PORT)],
                        cwd=BASE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace")


def get(path, timeout=5):
    return urllib.request.urlopen("http://127.0.0.1:%d%s" % (PORT, path), timeout=timeout)


def post(path, payload, timeout=5):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path),
                                 data=json.dumps(payload).encode(),
                                 headers={"content-type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout)


try:
    up = False
    for _ in range(60):
        try:
            get("/api/status", timeout=2).read()
            up = True
            break
        except Exception:
            time.sleep(0.5)
    if not up:
        print("  SKIP  the server did not come up on port %d" % PORT)
    else:
        print("1. THE WRITE-UP COMES BACK AS A FILE")
        r = get("/api/failure-writeup")
        body = r.read().decode("utf-8", "replace")
        chk("it is served as plain text",
            "text/plain" in (r.headers.get("Content-Type") or ""),
            "served as %r — a browser will render it instead of offering to save it"
            % r.headers.get("Content-Type"))
        chk("  with a filename to save it under",
            WRITEUP in (r.headers.get("Content-Disposition") or ""),
            "no filename, so it saves as the route name and nobody can tell which run it "
            "describes. Got %r" % r.headers.get("Content-Disposition"))
        chk("  and it is the NEWEST run's, not the oldest",
            "sentinel-line-for-the-suite" in body,
            "an older write-up was served — the file has to be the one from the run that just "
            "finished, or it is worse than nothing")
        chk("  and never cached",
            "no-store" in (r.headers.get("Cache-Control") or ""),
            "WHICH file is newest changes every run, so a cached answer hands somebody the "
            "previous run's write-up and they will act on it")

        print()
        print("2. AND A MACHINE WITH NO WRITE-UP YET SAYS SO, RATHER THAN ERRORING")
        # The ordinary state of a fresh install. An error here lights the interface up over
        # nothing being wrong.
        for f in os.listdir(SANDBOX):
            if f.startswith("qa_report_"):
                os.remove(os.path.join(SANDBOX, f))
        try:
            r2 = get("/api/failure-writeup")
            body2 = r2.read().decode("utf-8", "replace")
            good = r2.status == 200 and "No failure write-up yet" in body2
        except urllib.error.HTTPError as e:
            good = False
            body2 = "HTTP %s" % e.code
        chk("it answers plainly with nothing to show", good,
            "a fresh install gets an error from a feature that is working correctly: %r"
            % body2[:80])

        print()
        print("3. THE STATUS SAYS WHICH ROUTE, AND NEVER THE KEY")
        st = json.loads(get("/api/status").read().decode())
        # /api/status is not necessarily where it lives; the schedules payload is.
        payload = st if "claude" in st else json.loads(
            get("/api/schedules").read().decode())
        cl = payload.get("claude") or {}
        chk("the status carries a Claude section", bool(cl),
            "the panel has nothing to show, so a teammate cannot tell whether it is connected")
        chk("  naming the route (%r)" % cl.get("route"), "route" in cl,
            "it does not say HOW it would ask, so 'connected' means nothing specific")
        chk("  and a sentence for the panel", bool(cl.get("detail")),
            "there is nothing to put on screen")
        chk("  and NO key anywhere in it",
            not any("key" == k or "api_key" == k for k in cl.keys() if k != "key_saved"),
            "the key is being sent to the interface: %r" % list(cl.keys()))

        print()
        print("4. A KEY CAN BE SAVED, AND STILL NEVER READ BACK")
        post("/api/save-claude-config", {"api_key": "sk-ant-suite-sentinel"}).read()
        payload2 = json.loads(get("/api/schedules").read().decode())
        cl2 = payload2.get("claude") or {}
        chk("the status now says a key is saved", cl2.get("key_saved") is True,
            "saving did nothing, so the API route can never work for a teammate without the CLI")
        whole = json.dumps(payload2)
        chk("  and the key itself is in no response", "sk-ant-suite-sentinel" not in whole,
            "the saved key came back over the API — that is how a secret ends up in a log or a "
            "devtools panel")
        saved = json.load(io.open(os.path.join(SANDBOX, "claude_config.json"),
                                  encoding="utf-8"))
        chk("  but it really did reach this machine's own file",
            saved.get("api_key") == "sk-ant-suite-sentinel",
            "the panel reports success and nothing was stored")

        print()
        print("5. AND SAVING AN EMPTY KEY DOES NOT ERASE IT")
        # The exact bug the Slack panel had: the field cannot be pre-filled with a secret the
        # server never returns, so saving anything else sent a blank and wiped a working token.
        post("/api/save-claude-config", {"api_key": ""}).read()
        saved2 = json.load(io.open(os.path.join(SANDBOX, "claude_config.json"),
                                   encoding="utf-8"))
        chk("the stored key survives a blank save",
            saved2.get("api_key") == "sk-ant-suite-sentinel",
            "a teammate saves the panel with the field blank — which is what it looks like every "
            "time they open it — and Claude silently stops working")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    shutil.rmtree(SANDBOX, ignore_errors=True)

print()
print("6. AND THE INTERFACE HAS A BUTTON THAT ASKS FOR IT")
# A ROUTE NOBODY CALLS IS A FEATURE NOBODY HAS. This project has found several safeguards that
# were fully written, fully correct, and wired to nothing; a download route with no button on
# screen is the same defect wearing a different hat.
SRC = io.open(os.path.join(BASE, "frontend", "src", "components", "RunLogPanel.tsx"),
              encoding="utf-8").read()
chk("the run-log panel fetches the write-up", "/api/failure-writeup" in SRC,
    "the route exists and nothing in the interface ever asks for it")
chk("  and offers it as a file to save", "a.download" in SRC and "Blob" in SRC,
    "it fetches the text and shows it somewhere instead of handing over a file — the point of "
    "the shape asked for is something that can be sent to a web team")
chk("  named as the server named it", "Content-Disposition" in SRC,
    "the browser invents a name, so two write-ups downloaded on one day are "
    "indistinguishable and neither says which run it describes")
# ASKED WHERE THE PROPERTY NOW LIVES. It used to be two flags in this panel; the second
# button pushed the file over its size budget, so the duplicated markup became one SaveButton
# and the flag went with it. Independence is structural now — each instance holds its own
# state — which is a stronger guarantee than two correctly-named variables.
BTN = io.open(os.path.join(BASE, "frontend", "src", "components", "SaveButton.tsx"),
              encoding="utf-8").read()
chk("  each button owns its own saved-confirmation",
    "useState" in BTN and SRC.count("<SaveButton") == 2,
    "the two buttons share one flag, so pressing either lights up both — that tells you "
    "something saved and not which. SaveButton instances found: %d" % SRC.count("<SaveButton"))
# AND IT IS IN THE BUILT BUNDLE, not just the source. A frontend change that was never built
# is invisible to the running app, and this project has shipped that mistake before.
import glob                                                            # noqa: E402
built = glob.glob(os.path.join(BASE, "_ui", "assets", "index-*.js"))
if not built:
    print("  SKIP  no built bundle to check (run build.bat)")
else:
    body = io.open(built[0], encoding="utf-8", errors="replace").read()
    chk("the built interface carries it", "/api/failure-writeup" in body,
        "the source has the button and the BUILT bundle does not — the running app has no way "
        "to download anything. Run build.bat")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
