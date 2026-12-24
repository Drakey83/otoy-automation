"""Everything works, and nothing nags, on a machine with no Claude at all.

ASKED FOR IN AS MANY WORDS: "i still want this to work as well and as seamlessly as possible even
if the user has no claude subscription or API."

So this is the suite that holds that promise. It is not "does it avoid crashing" — it is that the
app is WHOLE without Claude:

  the report            still has both lists and a written ticket for every website bug, produced
                        by the app's own rules. Claude's section is additive and its absence is
                        stated plainly, not left as a gap
  the run               still asks nothing, spends nothing, and says nothing about Claude
  the interface         has no Claude page at all, and the sidebar row says "Not connected"
                        with a way to connect rather than an error
  the chat route        answers with one sentence saying why, instead of failing

A MACHINE WITH NOTHING CONNECTED IS THE ORDINARY CASE, not an error case: most teammates will
never install anything, and the app was built for them first. Every check here runs with the
command line and the key both taken away.
"""

import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import claude_help                                                     # noqa: E402
import qa_report as QA                                                 # noqa: E402

# A RUN'S WORTH OF FAILURES, one of each kind, so the report has something real to do.
RESULTS = {
    "Kling Video - AI Avatar v2 [Pro]": {
        "status": "failed", "duration": 13.6,
        "error": "We're unable to process this audio. Please upload as an MP3 or WAV file."},
    "LTX 2 (Fast) [I2V]": {
        "status": "failed", "duration": 4.1,
        "error": "We're experiencing a temporary technical hiccup. Please try again in a few "
                 "moments. We apologize for any inconvenience!"},
    "Luma Dream Machine - Ray 2 [I2V]": {
        "status": "failed", "duration": 9.0,
        "error": "The image you uploaded is too large. Please resize it to be no more than "
                 "1920x1920 pixels and try again."},
    "Wan v2.5 [T2V]": {"status": "success", "duration": 31.2},
}

print("1) THE REPORT IS WHOLE WITHOUT IT")
# ask=None is a machine with nothing connected — which is what the engine passes when there is
# no route, and now also when the switch is off.
text = QA.build_qa_report(RESULTS, env_label="dev", started_iso="2026-08-21T09:00:00", ask=None)
chk("both lists are there", "THE APP'S FAULT" in text and "THE WEBSITE'S FAULT" in text)
chk("  and a website bug is still written up as a ticket",
    "TITLE:" in text and "EXPECTED:" in text and "ACTUAL:" in text,
    "the tickets are produced by the app's rules; without them a machine with no Claude gets a "
    "list and no report")
chk("  with the dev build number still asked for", "DEV BUILD NUMBER" in text)
chk("  and every failure accounted for",
    all(n.split(" [")[0][:18] in text for n in RESULTS if RESULTS[n]["status"] == "failed"),
    "a failure vanished from the report on a machine with no Claude")
chk("  Claude's absence is stated, not left blank",
    "not connected" in text.lower() or "no way to ask" in text.lower(),
    "the section is simply missing, so a reader cannot tell whether it had nothing to say or "
    "was never asked")
chk("  and nothing pretends Claude spoke",
    "WHAT CLAUDE MADE OF IT" in text,
    "the heading is gone entirely, which reads as though the report has fewer parts than it does")

print()
print("2) NOTHING ASKS, AND NOTHING SPENDS")
# THE SWITCHES, on a machine where they were never touched.
_real_prefs = claude_help._PREFS_FILE
sandbox = tempfile.mkdtemp(prefix="otoy_noclaude_")
claude_help._PREFS_FILE = os.path.join(sandbox, "ui_prefs.json")   # deliberately absent
try:
    chk("Claude is off until somebody turns it on", claude_help.is_switched_on() is False)
    chk("  and a run does not ask", claude_help.may_a_run_ask() is False)
finally:
    claude_help._PREFS_FILE = _real_prefs

# AND WITH NO ROUTE AT ALL: no command line, no key.
_real_cli, _real_cfg = claude_help.cli_path, claude_help.load_config
claude_help.cli_path = lambda: None
claude_help.load_config = lambda: {}
try:
    chk("with nothing installed, there is no route", claude_help.how_it_would_ask() is None)
    chk("  and asking returns nothing rather than raising", claude_help.ask("anything") is None)
    said = claude_help.describe()
    chk("  and it says how to connect (%r)" % said[:44], bool(said) and "claude" in said.lower(),
        "an empty or alarming sentence, where a teammate needs to be told this is optional")
    chk("  without calling it an error",
        not any(w in said.lower() for w in ("error", "failed", "problem", "missing")),
        "a machine with nothing connected is the ordinary case, not a fault: %r" % said)
    # The streaming path has the same promise: it must not raise, and it must not stream.
    pieces = []
    got = claude_help.ask_streaming("anything", pieces.append)
    chk("  and the streaming path is quiet too", got is None and not pieces)
finally:
    claude_help.cli_path, claude_help.load_config = _real_cli, _real_cfg

print()
print("3) THE INTERFACE HIDES IT RATHER THAN BREAKING")
src = io.open(os.path.join(BASE, "frontend", "src", "App.tsx"), encoding="utf-8").read()
chk("the Claude page needs BOTH a connection and the switch",
    "claudeSwitches.available && claudeSwitches.enabled" in src,
    "the tab shows on a machine with nothing connected, leading to a page that can only refuse")
row = io.open(os.path.join(BASE, "frontend", "src", "components", "ClaudeRow.tsx"),
              encoding="utf-8").read()
chk("  the sidebar row offers a way to connect when there is none",
    "Not connected" in row and "Key" in row,
    "a machine with nothing connected has no way in from the interface")
chk("  and shows no switch there is nothing to switch",
    "claude.available ?" in row,
    "an Off/On pair for something that cannot run either way")

print()
print("4) AND THE CHAT ROUTE ANSWERS WITH A SENTENCE, NOT A FAILURE")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


PORT = free_port()
box = tempfile.mkdtemp(prefix="otoy_noclaude_srv_")
# Claude switched ON but nothing installed: the one combination where a broken answer would show.
io.open(os.path.join(box, "ui_prefs.json"), "w", encoding="utf-8").write(
    json.dumps({"claude_enabled": True}))
io.open(os.path.join(box, "run_log.json"), "w", encoding="utf-8").write(
    json.dumps({"results": {}}))
env = dict(os.environ, OTOY_BASE_DIR=box, OTOY_PORT=str(PORT), PATH="")   # no claude on PATH
proc = subprocess.Popen([sys.executable, "-X", "utf8", "server.py", "--no-browser",
                         "--port", str(PORT)], cwd=BASE, env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=0.4):
                break
        except OSError:
            time.sleep(0.25)
    req = urllib.request.Request("http://127.0.0.1:%d/api/claude-chat" % PORT,
                                 data=json.dumps({"message": "hello"}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    got = json.loads(urllib.request.urlopen(req, timeout=30).read().decode())
    chk("it answers rather than erroring", isinstance(got, dict))
    chk("  with a plain sentence saying why (%r)" % (got.get("refused") or "")[:44],
        bool(got.get("refused")) and not got.get("answer"),
        "a machine with nothing connected gets an empty box and no explanation")
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
    import shutil
    shutil.rmtree(box, ignore_errors=True)
    shutil.rmtree(sandbox, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
