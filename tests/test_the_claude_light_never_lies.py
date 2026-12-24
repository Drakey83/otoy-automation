"""The Claude indicator reports what is KNOWN, not what is assumed.

ASKED, and it is the question that exposed this: "so how does all this Claude functionality work
for people who are just installing the installer". Walking through a fresh install found a status
that could be wrong in the reassuring direction.

FINDING THE COMMAND LINE IS NOT THE SAME AS BEING SIGNED IN TO IT. The row said "Connected"
whenever `claude` was on PATH — so somebody who installs the app, installs Claude Code, and never
signs in gets a green light from something that cannot answer a single question. They would then
wonder why the write-up's Claude section is empty, with the interface insisting it is connected.

A status that is wrong in the reassuring direction is worse than no status at all, because it
sends somebody looking in the wrong place.

NOT SOLVED BY PROBING, deliberately. The only way to know the command line can answer is to ask
it, which costs seconds and a token — far too much for something the interface polls every few
seconds. So the answer comes from the last REAL ask, which the end of every run performs anyway,
and the interface reports that.

FOUR STATES, AND THE FOURTH IS WHY THIS EXISTS:

    Not connected   no route at all. The write-up is still written from the app's own rules.
    Found           the command line is here and has not been used yet. Honest: it has not
                    been proven, and the next run will prove it.
    Connected       it has actually answered.
    Check sign-in   it is here and FAILED last time — the one that tells somebody what to do.
"""

import io
import json
import os
import re
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import claude_help as CH                                               # noqa: E402

# SANDBOXED. This writes the "how did the last ask go" record, and doing that in the real folder
# would change what the running app's own indicator says.
SANDBOX = tempfile.mkdtemp(prefix="otoy_claude_light_")
_real_last, _real_cfg = CH.CLAUDE_LAST_FILE, CH.CLAUDE_CONFIG_FILE
CH.CLAUDE_LAST_FILE = os.path.join(SANDBOX, "claude_last.json")
CH.CLAUDE_CONFIG_FILE = os.path.join(SANDBOX, "claude_config.json")

try:
    print("1. NEVER ASKED IS NOT THE SAME AS WORKING")
    chk("with no record, the outcome is unknown", CH.last_outcome() is None,
        "it claims to know how the last ask went before one has happened")
    # The wording must not promise it works. Checked on the CLI branch, which is the one a
    # fresh install hits: the command line is commonly present because people install Claude
    # Code for themselves, and being present proves nothing.
    if CH.cli_path():
        said = CH.describe()
        chk("  and the sentence does not claim it is working (%r)" % said[:44],
            "found" in said.lower() and "using the claude" not in said.lower(),
            "it says the app is USING Claude before anything has ever asked it — which is the "
            "reassuring lie a teammate would act on")
    else:
        print("     (no command line on this machine, so the CLI wording is not checked here)")

    print()
    print("2. A REAL ASK IS REMEMBERED, BOTH WAYS")
    CH._record_outcome("cli", True)
    chk("a success is recorded", CH.last_outcome() == "ok",
        "the outcome of a real ask is thrown away, so the indicator can never improve on a guess")
    said_ok = CH.describe()
    CH._record_outcome("cli", False)
    chk("  and so is a failure", CH.last_outcome() == "failed",
        "a failed ask leaves the previous success in place, so a broken sign-in still reads green")
    said_bad = CH.describe()
    chk("  and the two say different things", said_ok != said_bad,
        "the sentence is the same whether it worked or not, so it carries no information")
    # A NEXT STEP, whichever one fits the cause. This listed only "sign in" and "check it",
    # which was right when signing in was the only thing anybody could do about it — and it is
    # what made the app tell somebody to sign in after an ask had simply run out of time. There
    # are buttons now, so the honest next step depends on what actually failed, and the rule is
    # that the sentence names ONE of them rather than that it names a particular one.
    _next_steps = ("sign in", "check it", "test connection", "reinstall")
    chk("  and the failure one says what to DO",
        any(s in said_bad.lower() for s in _next_steps),
        "it reports a failure without a next step: %r" % said_bad)

    print()
    print("3. AND ask() IS WHAT RECORDS IT — NOT SOMETHING THAT HAS TO BE REMEMBERED")
    # A record only kept by whoever remembers to call it is a record that goes stale. The one
    # function that finds out is the one that writes it down.
    src = io.open(os.path.join(BASE, "claude_help.py"), encoding="utf-8").read()
    body = src[src.index("def ask(prompt"):]
    body = body[:body.index("\ndef ")] if "\ndef " in body else body
    chk("ask() records the outcome itself", "_record_outcome(" in body,
        "the outcome is written by callers, so any caller that forgets leaves the indicator "
        "reporting a stale answer forever")

    print()
    print("4. AND NOTHING ABOUT THIS CAN BREAK A RUN")
    # Same standing as every other diagnostic here.
    CH.CLAUDE_LAST_FILE = os.path.join(SANDBOX, "no", "such", "dir", "x.json")
    try:
        CH._record_outcome("cli", True)
        CH.last_outcome()
        CH.describe()
        survived = True
    except Exception as exc:
        survived = False
        print("       raised:", exc)
    chk("an unwritable record is survived silently", survived,
        "a machine where this file cannot be written would have its runs fail at the very end, "
        "after all the work was done")
finally:
    CH.CLAUDE_LAST_FILE, CH.CLAUDE_CONFIG_FILE = _real_last, _real_cfg
    import shutil                                                      # noqa: E402
    shutil.rmtree(SANDBOX, ignore_errors=True)

print()
print("5. THE INTERFACE SHOWS ALL FOUR, AND ITS AMBER IS A REAL COLOUR")
ROW = io.open(os.path.join(BASE, "frontend", "src", "components", "ClaudeRow.tsx"),
              encoding="utf-8").read()
for word in ("Not connected", "Found", "Connected", "Check sign-in"):
    chk("the row can say %r" % word, "'%s'" % word in ROW,
        "one of the four states cannot be shown, so it collapses into a neighbour and the "
        "distinction this exists for is lost")
chk("  and it reads the last outcome", "claude.last" in ROW,
    "the row still decides from the route alone, which is what made the light able to lie")
# A DOT WITH NO COLOUR IS AN INVISIBLE DOT. bg-warn had to be checked rather than assumed —
# nothing would have failed if it were misspelled, the dot would simply not be drawn.
built = [f for f in os.listdir(os.path.join(BASE, "_ui", "assets"))
         if f.startswith("index-") and f.endswith(".css")]
if not built:
    print("  SKIP  no built stylesheet to check")
else:
    css = io.open(os.path.join(BASE, "_ui", "assets", built[0]), encoding="utf-8",
                  errors="replace").read()
    for cls in sorted(set(re.findall(r"'(bg-(?:ok|warn|accent|muted))'", ROW))):
        chk("  %s is a real class in the built stylesheet" % cls,
            (".%s{" % cls) in css,
            "the dot has no background and is simply not drawn — nothing else would fail")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
