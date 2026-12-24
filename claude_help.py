"""Asking Claude, when this machine has a way to.

WHAT THIS IS FOR. The failure write-up (qa_report.py) sorts every failure by whose problem it is
using plain rules, and that half needs nothing from anybody. Two things a rule cannot do are
left over, and they are the two the owner asked for: judging a message nothing recognises, and
writing the site's failures up in prose a person can hand to the web team.

TWO WAYS IN, BOTH THE TEAMMATE'S OWN, chosen by the owner: "Both, whichever is available."

  1. THE CLAUDE ALREADY ON THE MACHINE. If the `claude` command line is installed and signed
     in, this asks it. The app never sees a credential — the sign-in is Claude's own, already
     done, and nothing about it passes through here.
  2. AN ANTHROPIC KEY, per machine, stored exactly the way slack_notify stores a Slack token:
     in this machine's own file, never committed, never bundled, written with a private-ish
     mode. For a teammate who has no CLI or would rather do it that way.

AND A CLAUDE EMAIL AND PASSWORD ARE NEVER ASKED FOR, because they would not work. A Claude
account login cannot be used to make requests on somebody's behalf; the two routes above are
what a person can actually connect with. Any panel that collected an email and password would
be collecting something it cannot use.

WHAT IS SENT, and it is worth being exact because this leaves the machine. Model names, the
error text the SITE produced, how long each took, how many attempts, and our own step at the
time. That is it. No credentials, no file contents, no account details, no email address. The
write-up is built from the run's own records and so is the question.

SILENT WHEN NOT CONFIGURED, the same guard clause slack_notify has and for the same reason: a
teammate who has connected nothing still gets a fully working app and a fully written file. It
is just the deterministic version.
"""

import json
import os
import shutil
import subprocess
import time as _time

import environment_config as _env_cfg

BASE_DIR = os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.abspath(__file__))
CLAUDE_CONFIG_FILE = os.path.join(BASE_DIR, "claude_config.json")
# WHAT HAPPENED LAST TIME WE ACTUALLY ASKED. Not a cache — a record, so the interface can
# report what is KNOWN rather than what is assumed. See last_outcome().
CLAUDE_LAST_FILE = os.path.join(BASE_DIR, "claude_last.json")

# The model to ask for. Not the newest for its own sake: this job is reading a few dozen error
# messages and writing plain prose about them, which does not need the most capable model, and
# a run's write-up should not be the most expensive thing in the app.
_API_MODEL = "claude-sonnet-5"
_API_URL = "https://api.anthropic.com/v1/messages"
_API_VERSION = "2023-06-01"

# HOW LONG TO WAIT. Generous, because this runs AFTER the run has finished and nothing is
# waiting on it — but bounded, because a wedged call must not leave a finished run looking
# unfinished. The deterministic file is already written by the time this is asked.
_TIMEOUT_S = 180


def load_config():
    """{'api_key': str} — empty dict when nothing is saved. Never raises."""
    try:
        if os.path.exists(CLAUDE_CONFIG_FILE):
            with open(CLAUDE_CONFIG_FILE, encoding="utf-8") as f:
                cfg = json.load(f)
            if isinstance(cfg, dict):
                return cfg
    except Exception:
        pass
    return {}


def clean_key(raw):
    """The key out of whatever was pasted.

    Same treatment clean_token gives a Slack token, and for the same reason: the Slack one was
    pasted as "SLACKBOT_TOKEN2=xoxb-…", answered invalid_auth, and three new tokens were issued
    before anybody noticed the prefix. A key arrives as a NAME=value line, in quotes, with a
    stray newline from copying. Mangling it silently is worse than passing it through.
    """
    t = (raw or "").strip().strip('"').strip("'").strip()
    if t.lower().startswith("bearer "):
        t = t[7:].strip()
    if "=" in t and not t.startswith("sk-"):
        t = t.split("=", 1)[1].strip().strip('"').strip("'")
    return t


def save_config(api_key):
    """Persist this machine's own key. An EMPTY key never overwrites a saved one.

    That last rule is not caution, it is a bug slack_notify already had: the setup panel cannot
    pre-fill a secret it never receives back, so saving with the field blank wrote an empty
    string over a working token and posting silently stopped. Clearing deliberately would need
    an explicit disconnect, which is a different action.
    """
    incoming = clean_key(api_key)
    if not incoming:
        incoming = (load_config() or {}).get("api_key") or ""
    cfg = {"api_key": incoming}
    _env_cfg.atomic_write_json(CLAUDE_CONFIG_FILE, cfg)
    try:
        os.chmod(CLAUDE_CONFIG_FILE, 0o600)
    except OSError:
        pass                       # best-effort; Windows ACLs do not map cleanly to POSIX modes
    return {"configured": bool(incoming)}


def last_outcome():
    """What happened the last time this machine really asked Claude: 'ok', 'failed', or None.

    WHY THE INDICATOR NEEDS THIS. how_it_would_ask() reports that the `claude` command line
    EXISTS. Existing is not the same as being signed in, and the difference matters most to the
    person this feature was built for: somebody installs the app, installs Claude Code, never
    signs in, and gets a green "Connected" light from something that cannot answer. A status
    that can be wrong in the reassuring direction is worse than no status.

    Not solved by probing, deliberately. The only way to know the CLI can answer is to ask it,
    which costs seconds and a token — far too much for a status the interface polls. So the
    answer comes from the last real ask, which the end of every run performs anyway.
    """
    try:
        if os.path.exists(CLAUDE_LAST_FILE):
            with open(CLAUDE_LAST_FILE, encoding="utf-8") as f:
                v = json.load(f)
            if isinstance(v, dict):
                out = v.get("outcome")
                return out if out in ("ok", "failed") else None
    except Exception:
        pass
    return None


def _record_outcome(route, ok, why=None):
    """Remember how the last real ask went. Best-effort and silent.

    `why` is the new half (2026-08-23): a failed ask used to leave only the word 'failed',
    which made a rejected key, a signed-out CLI, a timeout and an offline machine all read
    identically — the person fixing it had nothing to go on. The reason travels with the
    outcome now, and describe() repeats it."""
    try:
        _env_cfg.atomic_write_json(CLAUDE_LAST_FILE,
                                   {"outcome": "ok" if ok else "failed", "route": route,
                                    "why": (str(why)[:200] if why else None)}, indent=None)
    except Exception:
        pass


def last_why():
    """The recorded reason the last real ask failed, or None. Never raises."""
    try:
        if os.path.exists(CLAUDE_LAST_FILE):
            with open(CLAUDE_LAST_FILE, encoding="utf-8") as f:
                v = json.load(f)
            if isinstance(v, dict) and v.get("outcome") == "failed":
                return v.get("why") or None
    except Exception:
        pass
    return None


def cli_path():
    """Where the Claude command line is, or None. Cheap enough to ask every time."""
    try:
        return shutil.which("claude")
    except Exception:
        return None


def how_it_would_ask():
    """'cli' | 'api' | None — which route this machine has, without asking anything.

    THE CLI IS PREFERRED, deliberately. It uses the Claude the teammate already pays for, the
    app never handles a credential, and there is no per-use bill. The key is the fallback for a
    machine without it.
    """
    if cli_path():
        return "cli"
    if (load_config() or {}).get("api_key"):
        return "api"
    return None


def is_available():
    return how_it_would_ask() is not None


# WHAT A ONE-SHOT QUESTION DOES NOT NEED, and it is most of the wait. Reported as "it took a very
# long time to answer" — so it was measured, on the same question, before anything was changed:
#
#     as it asked before                          first words 13.7s, done at 18.4s
#     without MCP servers and session files       first words  7.0s, done at 10.6s
#     and with a faster model                     first words  3.4s, done at  5.6s
#
# Skipping the MCP servers and the session file is free: nothing in the app's prompt uses a tool,
# and a question with no follow-up has no session worth persisting. It halves the wait and cannot
# change the answer.
#
# `--bare` LOOKS LIKE THE BIGGEST WIN AND IS NOT ONE: it returns in 0.8 seconds with "Not logged
# in · Please run /login". Skipping the setup skips the sign-in with it.
_FAST_FLAGS = ["--strict-mcp-config", "--no-session-persistence"]

# THE CHAT USES THE FAST MODEL AND DOES NOT SIT THINKING, AND THE WRITE-UP DOES NEITHER OF
# THOSE THINGS — three decisions, all the owner's, none a default.
#
# The model was left alone for a long time on the grounds that trading answer quality for speed
# is not a choice to make on somebody's behalf. Then it was made on ours: "work on making claude
# respond faster in the app." Measured on this machine before wiring anything (same question,
# same day): the default model answered in 8.6s, the fast one in 4.1s — the model is half the
# wait.
#
# THE OTHER HALF WAS INVISIBLE THINKING, found only because "Claude is still taking a VERY long
# time" came back after the model change. Event-by-event timing of a real chat question on this
# machine: 23 thinking deltas from 1.6s to 10.1s, then every text delta AT 10.1s — the whole
# wait was extended reasoning the page cannot show, because thinking is not text. This machine
# has always-on thinking enabled globally, and the chat inherited it. With it off for the chat
# (a per-invocation settings override, touching nothing global): thinking 0, FIRST WORDS AT
# 1.3s, and the answer visibly writes itself to 5.4s instead of bursting at the end.
#
# The split: a person sitting at the chat page feels every second, and a conversational answer
# about a run does not need extended reasoning. The end-of-run failure write-up has nobody
# waiting on it and is the one place a deeper reading earns its keep — it stays on the default
# model with whatever thinking the machine is set to. One list, so the choice is written in
# exactly one place.
_CHAT_MODEL_FLAGS = ["--model", "haiku",
                     "--settings", '{"alwaysThinkingEnabled": false}']


# THE USER'S STOP OUTRANKS EVERY ASK. The run's Stop button writes this file, and until
# 2026-08-24 no ask ever looked: the post-run chain (write-up, digest, learning, saved
# questions, prompt refresh) could hold a stopping run hostage for minutes of sequential
# 180-second subprocesses — "it was stuck for like 5-8 minutes". Same file oa_cancel
# reads, resolved the same way (beside the module, OTOY_BASE_DIR honoured).
_STOP_FLAG_FILE = os.path.join(BASE_DIR, "stop_automation.flag")


def _user_pressed_stop():
    try:
        return os.path.exists(_STOP_FLAG_FILE)
    except Exception:
        return False


def _ask_via_cli(prompt, timeout=_TIMEOUT_S):
    """(answer_or_None, why_it_failed_or_None). Killed mid-flight if Stop is pressed."""
    exe = cli_path()
    if not exe:
        return None, "the claude command is not on this machine's PATH"
    try:
        # --print is Claude Code's non-interactive mode: one prompt in, the answer on stdout,
        # no session. The prompt goes in on STDIN rather than as an argument — it contains
        # newlines, quotes and the site's own punctuation, and a Windows command line mangles
        # all three. Popen + a polling wait rather than subprocess.run, so a Stop pressed
        # while Claude is thinking kills the child in half a second instead of being served
        # after the full answer.
        proc = subprocess.Popen(
            [exe, "--print"] + _FAST_FLAGS,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
            # No console window for a helper process, the same reason no_console.py exists.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            proc.stdin.write(prompt)
            proc.stdin.close()
        except Exception:
            pass
        waited = 0.0
        while proc.poll() is None:
            if waited >= timeout:
                proc.kill()
                return None, f"the claude command did not answer within {timeout}s"
            if _user_pressed_stop():
                proc.kill()
                return None, "the run was stopped — the ask was abandoned"
            _time.sleep(0.5)
            waited += 0.5
        out = (proc.stdout.read() or "").strip()
        if out:
            return out, None
        err = (proc.stderr.read() or "").strip()[:160]
        if proc.returncode:
            return None, f"the claude command exited with code {proc.returncode}" + (
                f" — {err}" if err else " (usually: not signed in — run `claude` once)")
        return None, "the claude command answered with nothing" + (f" — {err}" if err else "")
    except Exception as e:
        return None, f"the claude command could not be started ({type(e).__name__})"


def _ask_via_api(prompt, timeout=_TIMEOUT_S):
    """(answer_or_None, why_it_failed_or_None). One retry on the failures worth retrying."""
    key = (load_config() or {}).get("api_key")
    if not key:
        return None, "no Anthropic key is saved here"
    import urllib.error
    import urllib.request
    why = None
    for attempt in (1, 2):
        try:
            body = json.dumps({
                "model": _API_MODEL,
                # 8000, up from 4000: a run with many distinct site failures asks for grouped
                # QA tickets, and the old cap truncated the answer mid-ticket with no signal.
                "max_tokens": 8000,
                "messages": [{"role": "user", "content": prompt}],
            }).encode("utf-8")
            req = urllib.request.Request(
                _API_URL, data=body,
                headers={"content-type": "application/json",
                         "x-api-key": key,
                         "anthropic-version": _API_VERSION})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            parts = [b.get("text", "") for b in (data.get("content") or [])
                     if isinstance(b, dict)]
            out = "".join(parts).strip()
            if out:
                return out, None
            why = "the API answered with an empty message"
            return None, why
        except urllib.error.HTTPError as e:
            code = getattr(e, "code", 0)
            if code in (401, 403):
                return None, f"the saved key was rejected ({code}) — check it is current"
            why = f"the API answered {code}"
            if not (code == 429 or code >= 500):
                return None, why           # a 4xx that retrying cannot change
        except Exception as e:
            why = f"the API could not be reached ({type(e).__name__})"
        if attempt == 1:
            _time.sleep(2)                 # one brief retry for 429 / 5xx / network blips
    return None, why


# HOW LONG A BIG ASK GETS, and why the flat limit was not enough.
#
# The 1,135-model run ended with ~100 failures to write up. That prompt is tens of thousands of
# characters and the answer is a QA ticket per website bug, so it ran past the flat 180s, was
# killed, and the sidebar then reported "could not answer last time" — which it went on saying
# for days, next to advice to sign in. Nothing was wrong with the sign-in; the ask was simply
# bigger than the clock.
#
# LENGTH IS THE MEASURE, not a failure count passed down from the caller. Three separate places
# ask Claude and only one of them knows what a "failure" is, so a count would have to be plumbed
# through all of them and would still be wrong for the write-up, whose size depends on how much
# each failure had to say. The prompt is the thing actually being worked through, and it is
# right here.
#
# Nothing waits on any of this: the run has finished and the app's own write-up is already on
# disk by the time it is asked. The ceiling exists so a wedged process cannot sit forever.
_SECONDS_PER_1K_CHARS = 6
_TIMEOUT_CEILING_S = 600


def _long_enough_for(prompt, floor=_TIMEOUT_S):
    """Seconds to allow for this prompt — never less than the caller asked for."""
    try:
        scaled = len(prompt or "") / 1000.0 * _SECONDS_PER_1K_CHARS
        return int(max(floor, min(scaled, _TIMEOUT_CEILING_S)))
    except Exception:
        return floor


def ask(prompt, timeout=_TIMEOUT_S, purpose=""):
    """Claude's answer as text, or None if this machine has no way to ask.

    NEVER RAISES, and the reason is the same one that governs the Slack report and the write-up
    itself: this is a diagnostic. A diagnostic that can break the thing it describes is worse
    than no diagnostic. Every failure — not configured, offline, a bad key, a wedged process —
    comes back as None, and the caller already has the deterministic answer in hand.

    `purpose` is a short label ('write-up', 'learning', 'digest', 'self-heal', …) for the
    heartbeat: the end of a run states what was asked and what answered, so "Claude: on" can
    never quietly mean "Claude: broken" — that exact silence once cost weeks (the learner's
    Claude half was off from a refactor until somebody noticed by hand).
    """
    if _user_pressed_stop():
        # A stopping run must stop — not sit through minutes of post-run asks. Not a
        # transport failure, so nothing is recorded against the route's health.
        _note_ask(purpose, answered=False, route=None,
                  why="the run was stopped — nothing was asked")
        return None
    route = how_it_would_ask()
    if route is None:
        _note_ask(purpose, answered=False, route=None)
        return None
    timeout = _long_enough_for(prompt, timeout)
    answer, why = (_ask_via_cli(prompt, timeout) if route == "cli"
                   else _ask_via_api(prompt, timeout))
    # RECORDED HERE because this is the only place that finds out. The interface cannot afford
    # to ask, so it reads what this wrote — see last_outcome(). An ask abandoned because the
    # USER stopped the run says nothing about the route's health, so it is not recorded as a
    # failure (the sidebar would wrongly show "could not answer last time").
    if not (why and "stopped" in why):
        _record_outcome(route, bool(answer), why)
    _note_ask(purpose, answered=bool(answer), route=route, why=why)
    return answer


# ─────────────────────────────────────────────────────────────────────────────────────────────
# THE HEARTBEAT — what this process actually asked, and what actually answered.
_ASK_STATS = {"asked": 0, "answered": 0, "route": None, "purposes": [], "last_why": None}


def _note_ask(purpose, answered, route, why=None):
    try:
        _ASK_STATS["asked"] += 1
        if answered:
            _ASK_STATS["answered"] += 1
        _ASK_STATS["route"] = route or _ASK_STATS["route"]
        if purpose:
            _ASK_STATS["purposes"].append(purpose + ("" if answered else " (no answer)"))
        if why and not answered:
            _ASK_STATS["last_why"] = why
    except Exception:
        pass


def heartbeat_line():
    """One sentence for the end of a run: what was asked, what answered, or why not.

    The health line the owner asked for by name: '"Claude: on" can never quietly mean
    "Claude: broken"'. Never raises; always returns a sentence."""
    try:
        if not is_switched_on():
            return "CLAUDE THIS RUN: off by the switch — nothing was asked."
        if _ASK_STATS["asked"] == 0:
            if not is_available():
                return "CLAUDE THIS RUN: not connected on this machine — nothing could be asked."
            return "CLAUDE THIS RUN: connected, but nothing needed asking."
        what = ", ".join(_ASK_STATS["purposes"][:8]) or "unlabelled"
        via = {"cli": "the claude command", "api": "the Anthropic key"}.get(
            _ASK_STATS["route"], "no route")
        line = (f"CLAUDE THIS RUN: asked {_ASK_STATS['asked']} ({what}) — "
                f"{_ASK_STATS['answered']} answered via {via}.")
        if _ASK_STATS["answered"] < _ASK_STATS["asked"] and _ASK_STATS["last_why"]:
            line += f" The rest: {_ASK_STATS['last_why']}."
        return line
    except Exception:
        return "CLAUDE THIS RUN: the heartbeat itself failed to compose."


# ─────────────────────────────────────────────────────────────────────────────────────────────
# THE QUESTION QUEUE — a mistake made while Claude was unreachable still becomes a lesson.
#
# ASKED FOR DIRECTLY (2026-08-23): "generations errors should be opportunities to learn/heal in
# real time and not make the same mistakes twice no matter if it on the local version of the app
# or the installer version that is connected to Claude." When something wants Claude and no
# route answers, the QUESTION is written here instead of being dropped; the next run that can
# ask drains a few of them first. Storage only — the asking and applying live with the learner
# (oa_selflearn.answer_queued_questions), so this module keeps importing nothing of the engine.
CLAUDE_QUEUE_FILE = os.path.join(BASE_DIR, "claude_pending_questions.json")
_QUEUE_CAP = 40
_QUEUE_MAX_AGE_S = 14 * 24 * 3600


def _load_queue():
    try:
        with open(CLAUDE_QUEUE_FILE, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, list) else []
    except Exception:
        return []


def _save_queue(items):
    try:
        _env_cfg.atomic_write_json(CLAUDE_QUEUE_FILE, items[-_QUEUE_CAP:], indent=1)
    except Exception:
        pass


def queue_question(kind, payload):
    """Save a question for the next run that can ask. Deduplicates; never raises."""
    try:
        items = _load_queue()
        now = _time.time()
        items = [q for q in items if now - (q.get("at") or 0) < _QUEUE_MAX_AGE_S]
        key = json.dumps(payload, sort_keys=True, default=str)[:400]
        if any(q.get("kind") == kind and q.get("key") == key for q in items):
            return
        items.append({"kind": kind, "key": key, "payload": payload, "at": now})
        _save_queue(items)
        print(f"  [claude-queue] saved a '{kind}' question for the next run that can ask "
              f"({len(items)} waiting)")
    except Exception:
        pass


def pending_questions(kind=None):
    """The queued questions, freshest last, aged and capped. Never raises."""
    try:
        now = _time.time()
        items = [q for q in _load_queue() if now - (q.get("at") or 0) < _QUEUE_MAX_AGE_S]
        return [q for q in items if kind is None or q.get("kind") == kind]
    except Exception:
        return []


def parse_one_json_object(text):
    """The one JSON object out of a possibly-fenced answer, or None. Never raises.

    Shared by every consumer that asks for '{...}' back (the in-run healer, the queued-question
    drain): one tolerant reader instead of a drifted copy per caller."""
    t = str(text or "").strip()
    if "```" in t:
        parts = t.split("```")
        t = max(parts, key=lambda p: p.count("{")).strip()
        if t.startswith("json"):
            t = t[4:].strip()
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        v = json.loads(t[a:b + 1])
        return v if isinstance(v, dict) else None
    except Exception:
        return None


def resolve_question(kind, key):
    """Remove one answered (or hopeless) question from the queue. Never raises."""
    try:
        items = [q for q in _load_queue()
                 if not (q.get("kind") == kind and q.get("key") == key)]
        _save_queue(items)
    except Exception:
        pass


def choices_line(options, limit=12):
    """Render a field's choices for a prompt — safely, whatever shape they arrive in.

    THE 'I | n' BUG, live in a run's own log on 2026-08-25: this was written inline as
    " | ".join(f["options"]), and a scan that reports a field's options as a STRING rather
    than a list makes join iterate its CHARACTERS — "In" becomes "I | n". Claude was then
    asked about a form whose choices read as single letters, and answered, sensibly, that
    the message was garbled. Two modules built this line by hand; this is the one place now.

    Returns "" when there is nothing to show, so the caller can append it unconditionally.
    """
    if not options:
        return ""
    if isinstance(options, str):
        return "  choices: " + options[:200]
    try:
        return "  choices: " + " | ".join(str(o) for o in list(options)[:limit])
    except TypeError:
        return "  choices: " + str(options)[:200]


def test_connection():
    """Ask Claude one trivial question NOW and record what happened. Never raises.

    THE STALE FAILURE IS THE POINT. Whether the route works was only ever discovered by a run
    finishing, and a single bad ask then sat in the sidebar until the next run — days, in the
    case this was written for, giving wrong advice the whole time. A person looking at a red
    light has no way to ask "is that still true?", which is the obvious question and the one
    thing the interface could not do.

    It goes through ask(), so the answer is recorded exactly like a real one: a success clears
    the failure everywhere that reads it, and a fresh failure replaces the old reason with the
    current one. A short timeout because somebody is watching this one — unlike a write-up,
    which happens after a run with nobody waiting.
    """
    try:
        answer = ask("Reply with exactly: OK", timeout=45, purpose="connection test")
        if answer:
            return {"ok": True, "detail": describe()}
        return {"ok": False, "detail": describe(), "why": last_why()}
    except Exception as e:
        return {"ok": False, "detail": describe(), "why": f"the test could not run ({type(e).__name__})"}


def open_sign_in():
    """Open a terminal already running `claude`, so signing in is one click. Never raises.

    THERE IS NO SIGN-IN PAGE TO OPEN, which is the whole difficulty and the reason the old advice
    ("open a terminal, run `claude`, and sign in") was a set of instructions rather than a button.
    Claude Code authenticates through its own command line, which then opens the browser itself.
    So the nearest thing to a sign-in button is a terminal with the command already typed.

    IT RUNS `claude` AND NOTHING ELSE. Not `claude /login`, not a script — a bare interactive
    session, which prompts for sign-in when it needs one and otherwise just opens. A fixed
    command with no part taken from the request, the same rule the recordings folder follows.
    """
    exe = cli_path()
    if not exe:
        return {"opened": False, "why": "the claude command is not on this machine"}
    try:
        if os.name == "nt":
            # `start` gives it its own visible console — the app's own subprocesses are created
            # with CREATE_NO_WINDOW, and a sign-in nobody can see is no use at all.
            subprocess.Popen(f'start "Claude sign-in" cmd /k "{exe}"', shell=True)
        else:
            subprocess.Popen(["x-terminal-emulator", "-e", exe])
        return {"opened": True}
    except Exception as e:
        return {"opened": False, "why": f"a terminal could not be opened ({type(e).__name__})"}


def _why_the_cli_failed(why):
    """The sentence for a command line that is installed and did not answer last time.

    IT USED TO SAY "SIGN IN" WHATEVER HAPPENED, and that is the bug this exists to fix. Reported
    with a screenshot of the sidebar reading:

        "Check sign-in — Claude Code is installed here but could not answer last time (the
         claude command did not answer within 180s). Open a terminal, run `claude`, and sign in"

    The owner was signed in. The ask had simply taken longer than the clock allowed on a run with
    a hundred failures to write up — so the app printed the true reason and then, in the same
    breath, told them to go and fix something that was not broken. Being confidently wrong about
    the cause is worse than saying nothing: it sent them to a terminal, where a fresh Claude
    session asked which connector they wanted to authenticate.

    So the advice is chosen from the recorded reason, and where the reason does not identify a
    cause this says so rather than guessing at the most likely one.
    """
    head = "Claude Code is installed here but could not answer last time"
    if why and "did not answer within" in why:
        return (head + " — it ran out of time, which usually means it was asked about a very "
                       "large run. Nothing is wrong with the sign-in. Press Test connection to "
                       "check it now; a big run is allowed longer than it used to be.")
    if why and ("not signed in" in why or "exited with code" in why):
        return (head + f" ({why}). Press Sign in to open a terminal running `claude`, sign in "
                       f"there, then press Test connection.")
    if why and "not on this machine's PATH" in why:
        return (head + " — the `claude` command is no longer where it was. Reinstall Claude "
                       "Code, or paste an Anthropic key instead.")
    return (head + (f" ({why})" if why else "")
            + ". Press Test connection to find out whether it still cannot.")


def describe():
    """A sentence for the interface about what this machine can do. Never raises.

    IT DISTINGUISHES FOUND FROM WORKING, which the first version did not. Finding the `claude`
    command line only proves it is installed — somebody who never signed in to it would have got
    a reassuring green light from something that cannot answer, and a status that is wrong in the
    reassuring direction is worse than no status. So a route that has never been used says so,
    and one that failed last time says that instead of pretending.
    """
    route = how_it_would_ask()
    last = last_outcome()
    if route == "cli":
        if last == "failed":
            return _why_the_cli_failed(last_why())
        if last == "ok":
            return ("Using the Claude on this machine — nothing extra to pay for, and the app "
                    "stores no credential.")
        return ("Claude Code found on this machine. Nothing to pay for and no credential stored; "
                "the first run will confirm it can answer.")
    if route == "api":
        if last == "failed":
            return ("The key saved here could not be used last time. Check it is a current "
                    "Anthropic key with credit on the account.")
        return "Using this machine's own Anthropic key."
    return ("Not connected. The failure write-up is still produced from the app's own rules; "
            "connecting Claude adds the written-up prose and a verdict on anything the rules "
            "could not settle.")


# ─────────────────────────────────────────────────────────────────────────────────────────────
# IS THIS MACHINE ALLOWED TO ASK
#
# ASKED FOR DIRECTLY: "i also want there to be an on and off button for clause because some
# people might not want to spend their credits on every automated run."
#
# ONE SWITCH, claude_enabled. On means: the chat page answers, and a finished run asks Claude
# once about its failures. Off means nothing anywhere asks Claude anything. It was two switches
# for a while — a separate claude_on_runs gating the run — and that split is what told somebody
# with Claude visibly ON that it was not connected: "these should both toggle on and off
# together!" The interface still writes claude_on_runs, equal to the switch, so an engine from
# before the collapse reads the same answer; nothing here consults it any more.
#
# IT DEFAULTS TO OFF, and that is the important half. Until this existed, a machine with Claude
# Code installed had every run ask it — nobody opted in, and the first anyone would know was the
# usage. A new default of "on" would repeat that.
#
# READ FRESH EVERY TIME, from the same ui_prefs.json the interface writes. A run is its own
# process started long after the switch was flipped, and a value cached at import would answer
# for whatever was true when the app opened.
# THE SAME FILE THE INTERFACE WRITES, in every arrangement — which means honouring
# OTOY_BASE_DIR the way server_state does. Beside this module is right for the installed app,
# where everything sits in one folder, and wrong for anything that redirects the app's data: a
# check that pointed a server at its own copy of the preferences was told the switch was off
# while that copy plainly said on. Reading a different file from the one being written is the
# kind of wrong that looks like the switch not working.
_PREFS_FILE = os.path.join(
    os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.abspath(__file__)),
    "ui_prefs.json")


def _pref(name):
    try:
        with open(_PREFS_FILE, encoding="utf-8") as fh:
            return bool((json.load(fh) or {}).get(name) is True)
    except Exception:
        # No file, unreadable, half-written: the answer is no. A switch that fails ON is a
        # switch that spends somebody's credits by accident.
        return False


def is_switched_on():
    """May the app use Claude on this machine at all?"""
    return _pref("claude_enabled")


def may_a_run_ask():
    """May an unattended run ask? Yes whenever Claude is on — there is ONE switch.

    IT USED TO NEED A SECOND ONE, claude_on_runs, and that is the design that produced a report
    telling somebody with Claude visibly ON that "Claude is not connected on this machine". They
    had flipped the switch the interface offered; the run then consulted a second value they had
    never been shown. Reported twice, the second time with arrows drawn at both controls: "these
    should both toggle on and off together!" So they are one switch now — the interface writes
    the two keys as one and this reads the one that IS the switch. The credit-safety property
    that mattered is kept whole: everything still defaults to OFF, and off means nothing
    anywhere asks Claude anything.
    """
    return _pref("claude_enabled")


# ─────────────────────────────────────────────────────────────────────────────────────────────
# THE SAME ANSWER, ARRIVING AS IT IS WRITTEN
#
# REPORTED, and the report was about the wait rather than the answer: "it took a very long time to
# answer, thats why i thought that" — the owner had assumed the app could not be talked to while a
# question was in flight, because nothing happened on screen for half a minute.
#
# MEASURED BEFORE CHOOSING A REMEDY, which changed what the remedy was:
#
#     starting the tool                  2.4s, and the same on a second run
#     a real answer, default model      10.5s total for 761 characters
#     the same answer, a fast model      6.4s
#     plain --print                     every character arrives at 11.9s, all at once
#     --output-format stream-json       first chunk at 0.6s, then every 1.5s to the end
#
# So the cost is writing the answer, not starting the tool, and shortening the question would not
# have helped. What was wrong was that a page showed nothing at all until the last word existed.
# Streaming does not make it finish sooner; it makes the first words appear in under a second,
# which is the whole of what was being complained about.
#
# THE PLAIN CALL STAYS. The end-of-run report has nobody watching it and wants the whole text in
# one piece, so ask() is untouched. This is additive.
def ask_streaming(prompt, on_text, timeout=_TIMEOUT_S):
    """Ask, calling on_text(piece) as each piece arrives. Returns the full answer, or None.

    FALLS BACK TO THE PLAIN CALL on anything unexpected — a format that has changed, a tool that
    does not know the flag, nothing parseable. A streamed answer is a nicety; an answer is not.

    THE FINAL `result` IS THE AUTHORITY. The assistant messages are what arrive early and are
    what gets shown, but the tool also states the whole answer once at the end; if the two ever
    disagree, the complete one wins and the caller is told to replace what it showed.
    """
    exe = cli_path()
    if not exe or how_it_would_ask() != "cli":
        # No command line here: the key route has no streaming form, so this is one answer at the
        # end either way.
        whole = ask(prompt, timeout)
        if whole:
            on_text(whole)
        return whole
    shown = []
    final = None
    try:
        proc = subprocess.Popen(
            [exe, "--print", "--output-format", "stream-json", "--verbose",
             # THE DELTAS ARE THE POINT. Without this the only text is one complete message at
             # the end — measured at 10.7s of a 10.8s answer, which is no better than waiting.
             "--include-partial-messages"] + _FAST_FLAGS + _CHAT_MODEL_FLAGS,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        proc.stdin.write(prompt)
        proc.stdin.close()
        deadline = _time.time() + timeout
        for line in proc.stdout:
            if _time.time() > deadline:
                proc.kill()
                break
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            kind = msg.get("type")
            if kind == "stream_event":
                # A piece of the answer as it is written. This is what arrives early.
                ev = msg.get("event") or {}
                if ev.get("type") == "content_block_delta":
                    piece = str((ev.get("delta") or {}).get("text") or "")
                    if piece:
                        shown.append(piece)
                        on_text(piece)
            elif kind == "result":
                got = msg.get("result")
                if isinstance(got, str) and got.strip():
                    final = got.strip()
        proc.wait(timeout=10)
    except Exception:
        pass
    whole = final or ("".join(shown).strip() or None)
    if not whole:
        # Nothing usable came back: take the plain route rather than reporting a failure the
        # ordinary call would not have had.
        whole = ask(prompt, timeout)
        if whole:
            on_text(whole)
            return whole
    _record_outcome("cli", bool(whole))
    return whole
