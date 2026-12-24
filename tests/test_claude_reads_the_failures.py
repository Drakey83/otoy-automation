"""Claude adds a reading of the failures, and can never take one away.

ASKED FOR: help "verify large runs and maybe even automatically write up QA bugs for me for
issues that are actually website based", with each teammate connecting their own Claude — "Both,
whichever is available."

TWO ROUTES, BOTH THE TEAMMATE'S OWN. The `claude` command line already installed and signed in
on the machine (nothing for the app to store, nothing extra to pay for), or this machine's own
Anthropic key, stored the way slack_notify stores a Slack token. A Claude email and password are
never asked for anywhere, because they would not work — an account login cannot be used to make
requests on somebody's behalf, so a panel collecting one would be collecting something unusable.

APPENDED, NEVER SUBSTITUTED, and that is the whole safety argument of this feature. The four
sections above Claude's are produced by rules and account for every failure. If an answer were
used to REPLACE them, a tidy summary that quietly dropped a third of the failures would read as
complete — the exact thing the write-up exists to prevent. Additive means no answer, however
wrong, however short, however truncated, can lose anything. So the checks below are mostly about
what an answer CANNOT do.

AND NO TEST EVER MAKES A REAL CALL. The asker is passed in, not imported, so every case here
hands over a fake: one that returns nothing, one that returns rubbish, one that throws, one
that returns something enormous. A suite that spent real tokens would either be skipped or
resented, and neither of those checks anything.
"""

import io
import os
import sys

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
import qa_report as QA                                                 # noqa: E402

RESULTS = {
    "Kling A": {"status": "failed", "duration": 43,
                "error": "We're sorry, something went wrong on our end."},
    "Kling B": {"status": "failed", "duration": 45,
                "error": "We're sorry, something went wrong on our end."},
    "Ours One": {"status": "failed", "duration": 6,
                 "error": "The audio you provided is too short. Please use 5 seconds."},
    "Odd One": {"status": "failed", "duration": 9,
                "error": "Zylophonic decoupling exceeded the flange tolerance."},
    "Fine": {"status": "success", "duration": 10},
}


def sections_of(text):
    """Which parts of the file are present.

    The names changed when the file was restructured into two lists on request. What is being
    guarded has not: Claude's answer is APPENDED, so every part the rules wrote must survive it.
    The two lists are unconditional; the other two appear only when they hold something, so they
    are not counted here — the arithmetic line in the header is what covers those, and its own
    suite checks it adds up.
    """
    return [h for h in ("THE APP'S FAULT", "THE WEBSITE'S FAULT",
                        "THE WEBSITE'S BUGS, WRITTEN UP", "WHAT CLAUDE MADE OF IT")
            if h in text]


print("1. WITH NOTHING CONNECTED, THE FILE IS WHOLE AND SAYS SO")
plain = QA.build_qa_report(RESULTS, env_label="dev", ask=None)
chk("all four parts are present (%d)" % len(sections_of(plain)),
    len(sections_of(plain)) == 4,
    "a machine with no Claude gets a file missing sections, which reads as a broken report "
    "rather than an unconnected one")
chk("  and Claude's section explains itself", "not connected" in plain,
    "the section is empty with no explanation, so a teammate cannot tell 'nothing to add' from "
    "'this feature is broken'")
chk("  and the rules' own verdicts are all there",
    "Kling A" in plain and "Ours One" in plain and "Odd One" in plain,
    "failures vanish when Claude is absent — the deterministic half must stand alone")

print()
print("2. AN ANSWER IS ADDED, AND NOTHING IS TAKEN AWAY")
sent = {}


def fake(prompt):
    sent["prompt"] = prompt
    return "PART 1 — VERDICTS\nOdd One :: SITE :: it reads as a backend fault.\n"


withclaude = QA.build_qa_report(RESULTS, env_label="dev", ask=fake)
chk("Claude was asked", bool(sent.get("prompt")), "the asker was never called")
chk("  its answer is in the file", "it reads as a backend fault" in withclaude,
    "the answer was fetched and dropped")
chk("  every part the rules wrote is still there (%d)" % len(sections_of(withclaude)),
    len(sections_of(withclaude)) == 4, "a section was replaced rather than appended to")
for name in ("Kling A", "Kling B", "Ours One", "Odd One"):
    chk("  %s is still named" % name, name in withclaude,
        "a failure disappeared once Claude answered, which is the one thing this must never do")

print()
print("3. AND A USELESS ANSWER CANNOT DAMAGE THE FILE")
# THE POINT OF APPENDING. Each of these is a plausible real-world answer, and none of them may
# cost the reader a single failure.


def empty(_p):
    return ""


def blank(_p):
    return "   \n\n  "


def boom(_p):
    raise RuntimeError("the CLI was not signed in")


def enormous(_p):
    return "x" * 200000


def none_at_all(_p):
    return None


for label, f in (("an empty answer", empty), ("only whitespace", blank),
                 ("a thrown error", boom), ("a huge answer", enormous),
                 ("None", none_at_all)):
    out = QA.build_qa_report(RESULTS, env_label="dev", ask=f)
    good = (len(sections_of(out)) == 4
            and all(n in out for n in ("Kling A", "Kling B", "Ours One", "Odd One")))
    chk("%-18s leaves the report whole" % label, good,
        "the report lost a section or a failure — %d sections found" % len(sections_of(out)))

print()
print("4. WHAT LEAVES THE MACHINE IS ONLY WHAT THE RUN RECORDED")
# This is the one part of the app that sends anything anywhere other than Slack, so it is
# worth checking rather than asserting in a comment.
prompt = sent.get("prompt") or ""
chk("the prompt carries the failures", "Odd One" in prompt and "Kling A" in prompt,
    "it asks about nothing, so the answer cannot be about this run")
for forbidden, why in (
        ("api_key", "a credential"),
        ("sk-ant", "an Anthropic key"),
        ("xoxb-", "a Slack token"),
        ("@otoy.com", "somebody's email address"),
        ("password", "a password"),
        ("C:\\Users", "a path from this machine"),
        ("credentials", "the credentials file")):
    chk("  and no %s" % why, forbidden.lower() not in prompt.lower(),
        "%r is in the text being sent off the machine" % forbidden)
# ASKED OF THE LINE THAT DEFINES THE ANSWER'S SHAPE, not of the prompt as a whole. The first
# version searched the whole text, and the phrase appears twice — once in the form and once in
# the sentence explaining it — so cutting the third option OUT OF THE FORM still passed. The
# form is the part that decides what answers are available.
_form = [ln for ln in prompt.splitlines() if "::" in ln and "model name" in ln]
chk("the reply format offers three verdicts, not two", bool(_form)
    and all(w in _form[0] for w in ("SITE", "APP", "UNCLEAR")),
    "the form is %r. With no way to say 'the message does not say', a guess is the only "
    "available answer — and a wrong bug filed against the web team costs their trust, which is "
    "the one thing this feature cannot afford" % (_form[0] if _form else None))
chk("  and it is told so in words as well", "genuinely does not say" in prompt,
    "the form allows the third answer but nothing encourages it, so it will be rare")

print()
print("5. THE CONNECTOR ITSELF")
chk("it reports which route this machine has", CH.how_it_would_ask() in (None, "cli", "api"),
    "it returned something no caller can act on")
chk("  and prefers the machine's own Claude when both exist",
    'if cli_path()' in io.open(os.path.join(BASE, "claude_help.py"), encoding="utf-8").read(),
    "it would bill a teammate per use while a free route sat there unused")
chk("  and describe() always says something", bool(CH.describe()),
    "the panel has nothing to show")

# AN EMPTY KEY MUST NOT ERASE A SAVED ONE — the exact bug slack_notify already had, where the
# panel cannot pre-fill a secret it never receives back, so saving with the field blank wrote
# an empty string over a working token and everything silently stopped.
import tempfile                                                        # noqa: E402
sandbox = tempfile.mkdtemp(prefix="otoy_claude_cfg_")
real = CH.CLAUDE_CONFIG_FILE
CH.CLAUDE_CONFIG_FILE = os.path.join(sandbox, "claude_config.json")
try:
    CH.save_config("sk-ant-pretend-key")
    chk("a key is saved", (CH.load_config() or {}).get("api_key") == "sk-ant-pretend-key",
        "the key did not persist, so the API route can never work")
    CH.save_config("")
    chk("  and a blank save does not erase it",
        (CH.load_config() or {}).get("api_key") == "sk-ant-pretend-key",
        "changing anything else in the panel wipes the key and Claude silently stops — this is "
        "the bug the Slack panel already had")
    CH.save_config("ANTHROPIC_API_KEY=sk-ant-pasted-as-a-line")
    chk("  and a NAME=value paste is unwrapped",
        (CH.load_config() or {}).get("api_key") == "sk-ant-pasted-as-a-line",
        "a key pasted as an environment-variable line is stored verbatim and rejected — three "
        "Slack tokens were reissued before anybody spotted that exact prefix")
finally:
    CH.CLAUDE_CONFIG_FILE = real
    import shutil                                                      # noqa: E402
    shutil.rmtree(sandbox, ignore_errors=True)

print()
print("6. AND THE KEY NEVER LEAVES THIS MACHINE")
IGN = io.open(os.path.join(BASE, ".gitignore"), encoding="utf-8").read()
chk("the config file is never committed", "claude_config.json" in IGN,
    "a teammate's key can be committed to the repository")
BUILD = io.open(os.path.join(BASE, "build_windows.bat"), encoding="utf-8").read()
chk("  and never bundled into the installer", "claude_config.json" not in BUILD,
    "one person's key would ship to everybody who installs the app")
chk("  and claude_help IS bundled", "claude_help.py" in BUILD,
    "the module is imported by the engine and missing from the build, so an installed copy "
    "would never be able to ask")

print()
print("7. AND NO SUITE ANYWHERE MAKES A REAL CALL")
# CAUGHT BY THE CLOCK, not by reading: the write-up suite went from under a second to
# twenty-five, because the engine's writer found the `claude` command line on this machine and
# asked it for real. A suite that spends tokens and needs the network gets skipped or resented,
# and it was checking nothing about Claude anyway.
#
# Asked of every suite rather than the one that did it, because the next one to import the
# engine and reach a finish path would do the same thing silently.
import glob                                                            # noqa: E402
offenders = []
for f in sorted(glob.glob(os.path.join(BASE, "tests", "test_*.py"))):
    body = io.open(f, encoding="utf-8", errors="replace").read()
    if os.path.basename(f) == os.path.basename(__file__):
        continue
    # A suite that reaches the engine's writer must neutralise the asker first.
    if "_write_the_failure_writeup" in body and "_claude_asker" not in body:
        offenders.append(os.path.basename(f))
    # AND NOTHING MAY REACH THE REAL CONNECTOR — which is not the same as never naming it.
    #
    # The rule was a flat ban on calling ask(), and it caught a suite whose whole subject is what
    # happens on a machine with NO Claude: it takes both routes away first, so the call it makes
    # cannot leave the machine, costs nothing, and is the one thing a teammate's app would
    # actually do. Banning the name would have meant deleting the check that holds the promise
    # "this works without Claude".
    #
    # So what is banned is the ability to reach out: a suite may call ask() only if it has
    # removed both routes — the command line and the saved key — in the same file. One that has
    # not is still named here.
    if "claude_help" in body and "claude_help.ask(" in body:
        _neutered = ("cli_path = lambda" in body or "cli_path=lambda" in body)
        _keyless = ("load_config = lambda" in body or "load_config=lambda" in body)
        if not (_neutered and _keyless):
            offenders.append(os.path.basename(f))
chk("no suite calls Claude for real (%d checked)"
    % len(glob.glob(os.path.join(BASE, "tests", "test_*.py"))), not offenders,
    "%s reach the real connector — every one of those runs costs tokens, needs the network, "
    "and tests nothing that a fake would not test better" % (offenders,))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
