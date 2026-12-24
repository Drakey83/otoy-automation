"""One bad ask must not sit in the sidebar for days telling somebody to fix the wrong thing.

THE DEFECT, reported with a screenshot of the sidebar bubble:

    "Check sign-in — Claude Code is installed here but could not answer last time (the claude
     command did not answer within 180s). Open a terminal, run `claude`, and sign in — then the
     next run will use it. Click to open Claude setup."

Three separate things were wrong with that, and the middle one is the reason it went unnoticed:

  1. THE ADVICE CONTRADICTED THE EVIDENCE IT PRINTED. The recorded reason says the command ran
     out of time. The app then told them to go and sign in, which had nothing to do with it —
     they were signed in, and the same command answered in four seconds when run by hand. The
     ask had simply been bigger than the clock: a run with ~100 failures to write up.
  2. NOTHING COULD RE-ASK. Whether the route works was discovered only when a RUN finished, so
     the failure stayed on screen until the next full run — days. A person looking at a warning
     has one obvious question, "is that still true", and the interface had no way to answer it.
  3. THE SETUP WINDOW SAID THE OPPOSITE, flatly: "This machine already has Claude Code installed
     and signed in". One of the two was always wrong.

WHAT IS HELD HERE. That the reason chooses the advice, that a success clears a recorded failure,
and that a big prompt is allowed longer than a small one. The ask itself is stubbed — this is
about the wiring around it, and a suite that spent a real Claude call on every commit would be
switched off inside a week.
"""
import io
import json
import os
import sys
import tempfile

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


import claude_help as ch          # noqa: E402


print("1) THE RECORDED REASON CHOOSES THE ADVICE")
timed_out = ch._why_the_cli_failed("the claude command did not answer within 180s")
chk("a timeout does not tell anybody to sign in",
    "sign in" not in timed_out.lower(),
    timed_out)
chk("  it says the sign-in is not the problem",
    "nothing is wrong with the sign-in" in timed_out.lower(), timed_out)
chk("  and points at the button that would settle it",
    "test connection" in timed_out.lower(), timed_out)

refused = ch._why_the_cli_failed("the claude command exited with code 1")
chk("a command that exited DOES tell them to sign in",
    "sign in" in refused.lower(), refused)

gone = ch._why_the_cli_failed("the claude command is not on this machine's PATH")
chk("a missing command says it is missing, not that they are signed out",
    "no longer where it was" in gone and "sign in" not in gone.lower(), gone)

unknown = ch._why_the_cli_failed(None)
chk("and an unrecognised reason guesses at nothing",
    "sign in" not in unknown.lower() and "test connection" in unknown.lower(), unknown)


print("\n2) A BIG ASK IS ALLOWED LONGER THAN A SMALL ONE")
small = ch._long_enough_for("x" * 400)
big = ch._long_enough_for("x" * 60000)
chk("a short prompt keeps the ordinary wait", small == ch._TIMEOUT_S, str(small))
chk("a hundred-failure write-up gets more than that", big > small, f"{big} vs {small}")
chk("  and it is bounded, so a wedged process cannot sit forever",
    ch._long_enough_for("x" * 50_000_000) <= ch._TIMEOUT_CEILING_S)
# NEVER SHORTER THAN ASKED. One caller passes timeout=60 for a queue command deliberately; a
# scaling rule that ignored the floor would silently stretch it.
chk("and it never shortens what a caller asked for",
    ch._long_enough_for("x", floor=60) == 60)


print("\n3) A SUCCESSFUL TEST CLEARS A RECORDED FAILURE")
# Against the REAL recorder, on a temporary file — the point is that the thing the sidebar reads
# actually changes, not that a function returned True.
tmp = tempfile.mkdtemp()
real_file, real_ask = ch.CLAUDE_LAST_FILE, ch.ask
try:
    ch.CLAUDE_LAST_FILE = os.path.join(tmp, "claude_last.json")
    with io.open(ch.CLAUDE_LAST_FILE, "w", encoding="utf-8") as f:
        json.dump({"outcome": "failed", "route": "cli",
                   "why": "the claude command did not answer within 180s"}, f)
    chk("the sidebar starts out reporting a failure", ch.last_outcome() == "failed")

    asked = {}

    def _stub(prompt, timeout=None, purpose=""):
        asked["prompt"] = prompt
        asked["purpose"] = purpose
        ch._record_outcome("cli", True, None)
        return "OK"

    ch.ask = _stub
    result = ch.test_connection()
    chk("the test reports success", result.get("ok") is True, str(result))
    chk("  it asked something small rather than a write-up",
        len(asked.get("prompt", "")) < 200, str(asked.get("prompt"))[:80])
    chk("  and labelled the ask, so the run heartbeat can account for it",
        bool(asked.get("purpose")), str(asked.get("purpose")))
    chk("the recorded failure is GONE from the file the sidebar reads",
        ch.last_outcome() == "ok" and ch.last_why() is None,
        f"{ch.last_outcome()} / {ch.last_why()}")

    # AND THE OTHER DIRECTION: a test that fails must leave the CURRENT reason, not the old one.
    def _stub_fail(prompt, timeout=None, purpose=""):
        ch._record_outcome("cli", False, "the claude command exited with code 1")
        return None

    ch.ask = _stub_fail
    result = ch.test_connection()
    chk("a failing test says so", result.get("ok") is False, str(result))
    chk("  and replaces the old reason with the current one",
        ch.last_why() == "the claude command exited with code 1", str(ch.last_why()))
finally:
    ch.CLAUDE_LAST_FILE, ch.ask = real_file, real_ask


print("\n4) THE ROUTES EXIST FOR THE BUTTONS TO CALL")
# The buttons are the whole point of the change; a route quietly renamed leaves two dead ones.
src = io.open(os.path.join(BASE, "server.py"), encoding="utf-8").read()
for route, handler in (("/api/claude-test", "_claude_test"),
                       ("/api/claude-sign-in", "_claude_sign_in")):
    chk(f"{route} is dispatched", f'path == "{route}"' in src)
    chk(f"  to {handler}, which exists", f"def {handler}(self)" in src)

ui = io.open(os.path.join(BASE, "frontend", "src", "components", "ClaudeRow.tsx"),
             encoding="utf-8").read()
chk("the interface calls the test route", "'/api/claude-test'" in ui)
chk("the interface calls the sign-in route", "'/api/claude-sign-in'" in ui)
# THE CONTRADICTION THAT STARTED THIS. The setup window asserted "installed and signed in" no
# matter what the status said. It must read the status instead.
# THE SENTENCE, NOT THE WORDS. The first version of this looked for "installed and signed in"
# anywhere in the file and failed against the module's own header comment, which describes the
# happy path in exactly those words. What must not come back is the ASSERTION the window used to
# print, and the status line that replaced it must be what the window shows instead.
chk("the setup window no longer asserts a sign-in it cannot know about",
    "already has Claude Code installed and signed in" not in ui,
    "the window contradicts the row beside it again")
chk("  it prints the status line when that status is a failure",
    "failed" in ui and "claude.detail" in ui,
    "the window has no way to say what actually went wrong")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
