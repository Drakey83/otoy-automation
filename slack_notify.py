"""Slack notifications for automation run reports.

Mirrors the pattern the user's head developer supplied (a JS `postMessageToSlack`
helper): POST to https://slack.com/api/chat.postMessage with a bot token in the
Authorization header, and — critically — a GUARD CLAUSE that silently does
nothing when Slack isn't configured. Same idea here: a teammate who hasn't
entered their credentials still gets a fully working scheduler, it just stays
quiet on Slack instead of erroring.

PER-USER BY DESIGN (explicit user requirement): credentials live in this
machine's own slack_config.json, never in the code and never committed — the
same treatment credentials.json already gets for the dev-environment login. Each
teammate who installs the app enters their own bot token + channel ID through the
app's Slack Setup panel, so one shared build can serve everyone without anyone's
token being baked into it.

Uses urllib from the stdlib rather than `requests` so this works in the frozen/
bundled build with no extra dependency to package.
"""

import io
import json
import os
import re
import urllib.error
import urllib.request

# THE ONE OTHER IMPORT THIS LEAF MAKES, and it is a leaf too. This module counts verdicts in two
# places and used to spell the rule out twice, differently: the main run refused to count
# success_pending as a success (see the twenty-line comment below) while the edit-round section
# counted it. One predicate pair, shared with the dashboard and the scheduled runner.
from oa_verdicts import is_a_confirmed_success, is_unconfirmed
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
import environment_config as _ec
from oa_ledger import _ledger_path
import report_hosting

# Honours OTOY_BASE_DIR for the same reason server.py does: a smoke test starts a real
# server against copies of the data, and an override that only half the modules obey is
# not a sandbox — the untouched half keeps reading and writing the live files.
BASE_DIR = os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.abspath(__file__))
SLACK_CONFIG_FILE = os.path.join(BASE_DIR, "slack_config.json")

_SLACK_POST_URL = "https://slack.com/api/chat.postMessage"

# Set by a successful post, so a caller can hang its attachments under that
# message. None until one succeeds.


# The bot's display name on every message. The PERMANENT profile picture is
# uploaded once by whoever owns the Slack app (not settable from here); these
# per-message icon_url overrides are what we CAN control, and they're what makes
# a run's verdict visible in the channel list before you open the message.
_BOT_NAME = "OTOY Automation"

# Hosted in the user's existing otoy-mesh-files repo — the same GitHub-raw
# hosting the automation already relies on for its mesh/frame/face/garment
# URL-mode media, chosen because a raw.githubusercontent.com URL carries the
# real filename in its path (Google Drive links don't, and Slack — like the
# generation site — needs a direct, fetchable image URL).
_ICON_BASE = "https://raw.githubusercontent.com/Drakey83/otoy-mesh-files/main"
ICON_NEUTRAL = f"{_ICON_BASE}/slack_bot_icon_512.png"
ICON_SUCCESS = f"{_ICON_BASE}/slack_bot_icon_success_512.png"
ICON_FAILURE = f"{_ICON_BASE}/slack_bot_icon_failure_512.png"
# A run that ended before finishing its queue — Cancel, or the environment being down.
# Deliberately its own state rather than reusing either of the two above:
#   * not FAILURE, because nothing about the models failed, and dressing a dev outage in
#     the same red as a real model failure teaches the channel to distrust red;
#   * not NEUTRAL, because that icon is brand RED (#8f3232) and sits next to the failure
#     red indistinguishably in a channel list.
# Grey reads as "worth a look" without claiming anything broke. Source SVG and both PNG
# sizes are in branding/, generated the same way as its siblings.
ICON_STOPPED = f"{_ICON_BASE}/slack_bot_icon_stopped_512.png"


def clean_token(raw):
    """Pull the actual bot token out of whatever got pasted.

    Tokens are handed over in all sorts of shapes — most often as an environment-variable
    line, which is exactly what happened here: the field held
    "SLACKBOT_TOKEN2=xoxb-1169…", Slack replied `invalid_auth`, and that read as a bad
    token. Three attempts were made at issuing a "new" one before anyone noticed the
    prefix — and reinstalling a Slack app doesn't change its bot token anyway, so those
    attempts could never have helped.

    Handles: NAME=value lines, surrounding quotes, "Bearer " prefixes, and stray
    whitespace or newlines from copying. If a token-looking substring is present it wins;
    otherwise the input is returned trimmed, so a genuinely wrong value still reaches
    Slack and gets Slack's own error rather than being silently mangled.
    """
    t = (raw or "").strip().strip('"').strip("'").strip()
    if t.lower().startswith("bearer "):
        t = t[7:].strip()
    m = re.search(r'xox[abposr]-[A-Za-z0-9-]+', t)
    if m:
        return m.group(0)
    if "=" in t:                       # NAME=value with an unrecognised value
        return t.split("=", 1)[1].strip().strip('"').strip("'")
    return t


def load_slack_config():
    """{'bot_token': str, 'channel_id': str} — empty dict when nothing is saved."""
    try:
        if os.path.exists(SLACK_CONFIG_FILE):
            with open(SLACK_CONFIG_FILE, encoding="utf-8") as f:
                cfg = json.load(f)
            if isinstance(cfg, dict):
                return cfg
    except Exception:
        pass
    return {}


def save_slack_config(bot_token, channel_id):
    """Persist this machine's own Slack credentials. Written with a private-ish
    file mode so a shared machine doesn't hand the token to other accounts.

    AN EMPTY TOKEN NEVER OVERWRITES A SAVED ONE. Changing only the channel used to erase
    the token, silently and permanently:

      * the setup panel opens with the token field BLANK on purpose — the server never
        sends the token back, so it cannot be pre-filled (SlackSetupModal.tsx)
      * Save is enabled when only the channel has changed (`slack.configured &&
        channel !== slack.channel_id`), which is a legitimate thing to want
      * it then posts whatever is in the token field, i.e. nothing, and this function
        wrote {"bot_token": "", …} over a working token

    Slack then stopped posting with nothing on screen connecting cause to effect. Keeping
    the stored token when the incoming one is blank makes "change just the channel" mean
    what it looks like it means. Clearing the token deliberately would need an explicit
    disconnect action, which does not exist — so there is nothing this refuses to do.
    """
    _incoming = clean_token(bot_token)
    if not _incoming:
        _existing = (load_slack_config() or {}).get("bot_token") or ""
        if _existing:
            _incoming = _existing
    cfg = {"bot_token": _incoming,
           # Channel IDs get pasted from links too ("…/archives/C09ABCDEF").
           "channel_id": _clean_channel(channel_id)}
    _ec.atomic_write_json(SLACK_CONFIG_FILE, cfg)                 # its own alias of environment_config
    try:
        os.chmod(SLACK_CONFIG_FILE, 0o600)
    except OSError:
        pass          # best-effort; Windows ACLs don't map cleanly to POSIX modes
    return cfg


def _clean_channel(raw):
    """The channel or member ID out of whatever was pasted — bare, from a Slack link,
    or with a leading #. Slack answers channel_not_found for anything malformed, which
    looks identical to a channel the bot can't see, so it's worth getting right here."""
    t = (raw or "").strip().strip('"').strip("'").strip()
    m = re.search(r'\b([CDGU][A-Z0-9]{6,})\b', t)
    return m.group(1) if m else t.lstrip("#").strip()


def is_configured():
    cfg = load_slack_config()
    return bool(cfg.get("bot_token") and cfg.get("channel_id"))


def post_message(text, status=None, timeout=15):
    """Post `text` to the channel saved on this machine. Returns (ok, detail).

    status: 'success' | 'failure' | None — selects the per-message icon so the
    run's verdict is readable straight from the channel list.

    Never raises: a Slack outage, a bad token, or no config at all must never
    take down a run that otherwise succeeded — the report is a courtesy, not
    part of the automation's job. Mirrors the try/catch in the reference JS.
    """
    cfg = load_slack_config()
    return post_message_with(cfg.get("bot_token"), cfg.get("channel_id"),
                             text, status=status, timeout=timeout)


def post_message_with(token, channel, text, status=None, timeout=15):
    """Same as post_message but with the credentials passed in explicitly —
    lets the Slack Setup panel's "Send Test Message" verify a token the user has
    typed but NOT yet saved, so a wrong value is caught before it's committed to
    disk. post_message() is the normal entry point."""
    # A kill switch for anything that isn't a real run. Every Slack post in the app funnels
    # through here, so this is the one place that can guarantee it.
    #
    # Needed because a verification script rehearsing the scheduled-run flow posted
    # "Scheduled run had nothing to run" into the team's real channel — twice — before
    # anyone noticed. Test harnesses talk to the same slack_config.json the app does, so
    # "it's only a dry run" is no protection at all; the switch has to be here.
    if os.environ.get("OTOY_NO_SLACK"):
        return False, "Slack posting is disabled (OTOY_NO_SLACK)"

    # A HARD BLOCK THAT SURVIVES RESTARTS AND APPLIES TO EVERY PROCESS.
    #
    # An env var only covers the process that was launched with it, which is no use when
    # the thing you want to stop is a run whose own launcher has already gone, or a
    # catch-up path in some other process. This file is checked at the one point every
    # post funnels through, so while it exists nothing reaches the channel — the app, a
    # scheduled runner, a retry, or a script. Delete it to allow posting again.
    _here = os.path.dirname(os.path.abspath(__file__))
    _dirs = [_here]
    try:
        _dirs.append(_ec.CONFIG_DIR)
    except Exception:
        pass
    for _d in _dirs:
        try:
            if _d and os.path.exists(os.path.join(_d, "slack_blocked.flag")):
                return False, "Slack posting is blocked (slack_blocked.flag)"
        except Exception:
            pass

    if not token or not channel or not isinstance(text, str):
        return False, "Slack is not configured on this machine"

    # The custom name + pass/fail icon need the chat:write.customize permission, which
    # a minimally-scoped app won't have (measured on the user's own app: it was granted
    # only chat:write and chat:write.public). Rather than let a cosmetic override sink
    # the whole report, send them and RETRY WITHOUT them if Slack objects — a report
    # under the default bot name beats no report.
    base = {
        "channel": channel,
        "text": text,
        # Let Slack render *bold* / _italic_ in the report body.
        "mrkdwn": True,
    }
    payload = dict(base)
    payload["username"] = _BOT_NAME
    payload["icon_url"] = {"success": ICON_SUCCESS,
                           "failure": ICON_FAILURE,
                           "stopped": ICON_STOPPED}.get(status, ICON_NEUTRAL)
    def _send(body_payload):
        req = urllib.request.Request(
            _SLACK_POST_URL,
            data=json.dumps(body_payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=utf-8",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    try:
        body = _send(payload)
        # Slack refuses the name/icon override without chat:write.customize. Those are
        # decoration; the report is the point — so drop them and send again.
        if not body.get("ok") and body.get("error") in _CUSTOMIZE_REFUSALS:
            body = _send(base)
            if body.get("ok"):
                return True, ("sent (using the default bot name and icon — add the "
                              "chat:write.customize permission for the custom ones)")
    except urllib.error.HTTPError as e:
        return False, f"Slack returned HTTP {e.code}"
    except Exception as e:
        return False, f"Could not reach Slack: {e}"

    if body.get("ok"):
        # THE MESSAGE'S ID, kept for whoever wants to attach something under it. Recorded on
        # the function instead of widening the return: every caller in the app unpacks
        # (ok, detail), and changing that shape for one caller's benefit is how a small feature
        # becomes an edit in six places.
        post_message_with.last_ts = body.get("ts")
        post_message_with.last_channel = channel
        return True, "sent"
    # Slack reports its real problems in `error` (invalid_auth, channel_not_found,
    # not_in_channel…) with HTTP 200, so this is the branch that actually catches
    # a mistyped token or a bot that was never invited to the channel.
    msg = _friendly_slack_error(body.get("error", "unknown_error"))
    if body.get("error") == "channel_not_found":
        who = _whoami(token)
        if who:
            msg += f" (this token belongs to the “{who}” workspace)"
    return False, msg


# Errors Slack returns when the name/icon override isn't permitted for this token.
_CUSTOMIZE_REFUSALS = {
    "not_allowed_token_type", "missing_scope", "invalid_arguments",
    "no_permission", "cannot_customize",
}


def _whoami(token):
    """The workspace a token belongs to, or None. Used only to enrich an error — a
    channel ID copied from the wrong workspace looks exactly like a typo otherwise."""
    try:
        req = urllib.request.Request(
            "https://slack.com/api/auth.test",
            data=b"",
            headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return (json.loads(r.read().decode()) or {}).get("team")
    except Exception:
        return None


def _friendly_slack_error(code):
    """Turn Slack's machine codes into something a non-developer can act on —
    the Slack Setup panel shows this text verbatim."""
    return {
        "invalid_auth": "That bot token was rejected — double-check you copied all of it.",
        "not_authed": "No bot token was sent — try saving your token again.",
        "account_inactive": "That bot token belongs to a deactivated app.",
        # By far the most common first-time failure, and the wording matters because
        # the token being VALID makes it look like a channel-ID typo when usually it
        # isn't: Slack says "not found" for any channel the bot cannot see, which
        # includes a perfectly correct ID for a channel the bot was never invited to.
        "channel_not_found": ("The bot can't see that channel. Usually it just hasn't been "
                              "added to it — open the channel in Slack and invite the bot. "
                              "Otherwise the ID may be from a different Slack workspace "
                              "than the token, or mistyped."),
        "not_in_channel": "The bot isn't in that channel yet — invite it, then try again.",
        "is_archived": "That channel is archived.",
        "msg_too_long": "The message was too long for Slack.",
        "rate_limited": "Slack is rate-limiting us right now — try again in a moment.",
    }.get(code, f"Slack rejected the message ({code}).")


def read_run_summary(run_log_path=None):
    """(results, credits_spent, edit_results, edit_credits, edit_total) out of run_log.json,
    ready for build_run_report(). Lives here rather than in a caller so the runner and the
    automation itself can't drift on how a finished run is turned into a report.

    edit_total IS PART OF THIS TUPLE for a reason. It was read by hand in one caller and
    forgotten in the other, so a SCHEDULED edit round that died after 2 of 9 reported "all 2
    re-ran cleanly" — the exact false green the manual path had just been fixed to avoid.
    Returning it here means neither caller can omit it: a five-value unpack fails loudly
    rather than silently reporting a clean sweep.

    Returns empties rather than raising if the log is missing or unreadable — a reporting
    problem must never be mistaken for a run problem.
    """
    path = run_log_path or os.path.join(BASE_DIR, "run_log.json")
    # FOUR values on every path. These early exits returned two while every caller
    # unpacks the full set, so a missing or corrupt run log would have raised instead of
    # degrading quietly — the exact opposite of this function's contract.
    if not os.path.exists(path):
        return {}, None, {}, None, 0
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {}, None, {}, None, 0
    credits = None
    start, end = data.get("credit_balance_start"), data.get("credit_balance")
    if isinstance(start, (int, float)) and isinstance(end, (int, float)):
        credits = int(round(start - end))
    # The edit round's OWN spend, measured from the balance as it began (Phase 1's
    # ending balance) — reported separately so the second half of the job is not a
    # duration with no cost next to a main run that shows both.
    edit_credits = None
    e_start = data.get("edit_credit_start")
    if isinstance(e_start, (int, float)) and isinstance(end, (int, float)):
        _spent = int(round(e_start - end))
        if _spent > 0:
            edit_credits = _spent
    # How many models the edit round SET OUT to verify, written before it starts any of them.
    # Returned here rather than re-read by each caller — see the docstring.
    try:
        edit_total = int(data.get("edit_total") or 0)
    except (TypeError, ValueError):
        edit_total = 0
    # The edit half too, so a caller cannot report one half without the other.
    # THE EVENT HISTORY, kept where the results are read so a caller cannot forget it.
    #
    # Returned on the SIDE rather than as a sixth tuple member: two callers unpack this by
    # position and a suite asserts the arity, and "four values on every path" is a lesson this
    # function already learned the hard way. A module-level note is ugly; a changed arity is a
    # crash in a scheduled run nobody is watching.
    read_run_summary.last_history = data.get("log") or []
    # AND WHEN THE RUN BEGAN, on the side for exactly the same reason. The double-submit
    # section reads the forensic ledger, which spans weeks — without a start time a report
    # would carry every duplicate since 3 August and read as though this run caused them all.
    read_run_summary.last_started = data.get("start_time") or None
    return (data.get("results") or {}, credits,
            data.get("edit_results") or {}, edit_credits, edit_total)


# THE EDIT-ROUND HALF OF THE REPORT.
#
# Phase 2 re-runs each confirmed success with randomised settings, so its results are a
# SECOND set with their own successes and failures — and reporting them mixed in with the
# first would double every count. They get their own section, and it only appears when an
# edit round actually happened.
def _append_edit_round_section(lines, head_emoji, edit_results, edit_credits,
                               _planned_edit, unfinished, max_failures_listed, _has_edit):
    if _has_edit:
        e_failed, e_ok, e_unconfirmed = [], 0, 0
        for name, info in edit_results.items():
            st = (info or {}).get("status")
            if st == "failed":
                e_failed.append((name, (info or {}).get("error") or "no error text reported"))
            elif is_a_confirmed_success(info):
                e_ok += 1
            elif is_unconfirmed(info):
                # THE SAME THREE COUNTS AS THE MAIN RUN. This branch counted success_pending as
                # e_ok, so an edit round whose one model was never confirmed finished reported
                # "All N re-ran cleanly" — while the main-run code sixty lines below refuses to,
                # at length, for the third time. One predicate decides now (oa_verdicts).
                e_unconfirmed += 1
        # The larger of "how many it meant to do" and "how many it has results for". Using
        # only the results made a round that died after 2 of 9 report "all 2 re-ran cleanly".
        e_total = max(len(edit_results), _planned_edit)
        e_unfinished = e_total - e_ok - len(e_failed) - e_unconfirmed

        # THE EDIT ROUND GETS THE SAME FIGURES AS THE MAIN RUN.
        #
        # It previously got one bare line ("all 5 re-ran cleanly") next to a main run with
        # a duration and a credit count, which reads as a footnote rather than the second
        # half of the job it actually is — and it spends real credits of its own. Its own
        # results carry a per-model `duration`, so its elapsed time is real rather than
        # inferred. Credits are only stated when they were actually recorded; a spend
        # figure is not worth guessing at.
        e_secs = 0.0
        for info in edit_results.values():
            try:
                e_secs += float((info or {}).get("duration") or 0)
            except (TypeError, ValueError):
                pass
        e_tail = []
        if e_secs >= 1:
            e_tail.append(f"{int(e_secs // 60)}m" if e_secs >= 60 else f"{int(e_secs)}s")
        # Measured from the account balance as the edit round began, not summed from the
        # per-model results — those carry no credit figure, which is why this half showed
        # a duration and no cost at all next to a main run that showed both.
        e_credits = edit_credits or 0
        if e_credits:
            e_tail.append(f"{e_credits:,} credits")

        lines.append("")
        # An unconfirmed model is named in every branch, the way the main run names it — and
        # "All N re-ran cleanly" is only said when every one of the N was confirmed finished.
        e_unc = f" · ❓ {e_unconfirmed} unconfirmed" if e_unconfirmed else ""
        if e_unfinished:
            e_summary = (f"stopped after {e_ok + len(e_failed) + e_unconfirmed} of {e_total}"
                         + (f" · ✅ {e_ok} succeeded" if e_ok else "")
                         + (f" · ❌ {len(e_failed)} failed" if e_failed else "")
                         + e_unc
                         + f" · ⏸️ {e_unfinished} didn't finish")
        elif e_failed:
            e_summary = (f"❌ *{len(e_failed)} failed* · ✅ {e_ok} succeeded{e_unc} "
                         f"({e_total} total)")
        elif e_unconfirmed:
            e_summary = (f"✅ {e_ok} succeeded · ❓ *{e_unconfirmed} unconfirmed* "
                         f"({e_total} total) — started, never confirmed finished")
        else:
            e_summary = f"✅ *All {e_total} re-ran cleanly*"
        lines.append("\U0001F501 *Edit verification* — " + " · ".join([e_summary] + e_tail))
        for name, err in e_failed[:max_failures_listed]:
            one_line = " ".join(str(err).split())
            if len(one_line) > 300:
                one_line = one_line[:297] + "…"
            lines.append(f"• *{name}* (edit) — {one_line}")
        # An edit failure is a real failure and must colour the whole report, or a green tick
        # would sit above a list of things that broke.
        if e_failed or e_unfinished:
            status_override = "failure" if e_failed else "stopped"
        else:
            status_override = None
        # THE HEADING TOO. A verification round that stopped short means the JOB stopped
        # short, and the heading is the first thing anyone reads — "Automation Run Complete"
        # sitting above a line that says "stopped after 0 of 9" is the same false green this
        # function exists to prevent. Only the stopped case: a run that finished everything
        # and had failures is still complete, which is what the main-run branch already says.
        if e_unfinished and not unfinished:
            lines[0] = f"{head_emoji} *Automation Run Stopped Early*"
    else:
        status_override = None
    # `lines` is appended to IN PLACE — it is the report being built. This is the one thing the
    # caller needs back: whether the edit round changes the run's overall verdict.
    return status_override



def what_the_site_said(history, results=None):
    """Every distinct rejection a run met, and whether we got past it.

    WHY THIS EXISTS. A 157-model run reported "156 succeeded, 1 failed", and its own event log
    held TEN failures. Nine were retried or healed into successes and vanished from the report —
    and five of those nine were the site's own words:

        "something went wrong on our end"                     ×3 models
        "We're experiencing technical difficulties"
        "trouble processing your request… high demand"
        two content-policy refusals
        one job that SUCCEEDED and served a preview URL that 404s

    A summary that averages those away is the opposite of what this app is for. The team is
    given a number that says everything is fine, on a run that met the same site error three
    times.

    Reads the run log's own event history rather than any new bookkeeping, so it cannot drift
    from what the dashboard shows.

    OUR OWN NOTES ARE STRIPPED before grouping. A failure can carry an appended "· we <what a
    repair tried>" explaining what the app attempted, which is useful on a card and would
    otherwise split one site message into several groups.

    Returns a list of dicts, worst first:
        {"message": str, "models": [name…], "recovered": int, "still_failing": int}
    """
    results = results or {}
    groups = {}
    for e in (history or []):
        if not isinstance(e, dict):
            continue
        if e.get("status") not in ("failed", "no_output"):
            continue
        msg = " ".join((e.get("error") or "").split())
        if not msg:
            continue
        # Drop the app's own appended notes, and any leading "Server rejected generation:"
        # style preamble that says nothing about which message this is.
        msg = msg.split(" · we ")[0].strip()
        key = msg[:120].lower()
        g = groups.setdefault(key, {"message": msg, "models": [], "no_output": False})
        if e.get("status") == "no_output":
            g["no_output"] = True
        if e.get("model") not in g["models"]:
            g["models"].append(e.get("model"))
    out = []
    for g in groups.values():
        still = sum(1 for m in g["models"]
                    if (results.get(m) or {}).get("status") in ("failed", "success_pending"))
        out.append({"message": g["message"], "models": g["models"],
                    "no_output": g["no_output"],
                    "recovered": len(g["models"]) - still, "still_failing": still})
    # WORST FIRST, and "worst" is not simply "most". A job the site called a SUCCESS while
    # serving nothing is the clearest kind of site bug there is, and it sorted last because it
    # was technically recovered — the run that prompted all this hid it behind eight ordinary
    # retries. It ranks above them now.
    out.sort(key=lambda g: (-g["still_failing"], -int(g["no_output"]), -len(g["models"])))
    return out


def _append_what_the_site_said(lines, history, results, max_listed=8):
    """Add the "what the site said" section, or nothing at all when there is nothing to say.

    Kept separate from build_run_report for the same reason the edit-round section is: that
    function is already long, and a section that must never be able to break a report is
    easier to reason about on its own.
    """
    said = what_the_site_said(history, results)
    if not said:
        return
    models = len({m for g in said for m in g["models"]})
    lines.append("")
    lines.append(f"🌐 *What the site said* — {len(said)} distinct message(s) "
                 f"across {models} model(s)")
    # RECOVERED ONES ARE LISTED TOO, and that is the entire point. They are exactly what the
    # old summary threw away, and a site error the app worked around is still a site error.
    for g in said[:max_listed]:
        who = ", ".join(sorted(n for n in g["models"] if n)[:3])
        if len(g["models"]) > 3:
            who += f" +{len(g['models']) - 3} more"
        if g["no_output"]:
            state = "the site called it a success and produced nothing"
        elif g["still_failing"] and g["recovered"]:
            state = f"{g['still_failing']} still failing, {g['recovered']} recovered"
        elif g["still_failing"]:
            state = "still failing"
        else:
            state = "recovered on retry"
        lines.append(f"   • {who} — _{state}_")
        lines.append(f"     “{g['message'][:180]}”")
    if len(said) > max_listed:
        lines.append(f"   …and {len(said) - max_listed} more message(s)")


def models_that_changed(costs, results, min_extra_seconds=45, times_slower=3.0):
    """Models whose own behaviour moved sharply this run, worst first.

    THE ONE KIND OF SITE REGRESSION NOTHING ELSE CAN SEE. A model that used to take thirty
    seconds and now takes nine hundred still reports as a clean success — the run has no memory,
    so there is nothing to compare against. Every other check in this app asks "did this run
    work"; this one asks "does this run look like the ones before it".

    Reads the per-model history kept in model_costs.json. A model with no history is simply
    skipped: a first measurement is not a change.

    TWO CONDITIONS, BOTH REQUIRED, because either alone produces noise nobody reads. A three-fold
    jump on a two-second model is a second and a half and means nothing; forty-five seconds more
    on a ten-minute model is inside its ordinary variation. Something has to be both a large
    multiple AND a large absolute difference before it is worth anybody's attention.

    Compared against the MEDIAN of the past runs rather than the mean or the last one: a single
    slow run — the site having a bad minute — would drag a mean and would be the whole of a
    "vs last time" comparison, and neither is a regression.

    Returns [{"name", "now", "before", "ratio", "credits_before", "credits_now"}].
    """
    out = []
    for name, info in (results or {}).items():
        if (info or {}).get("status") != "success":
            continue
        now = (info or {}).get("duration")
        if not now:
            continue
        rec = (costs or {}).get(name) or {}
        past = [h.get("duration") for h in (rec.get("history") or [])
                if isinstance(h, dict) and h.get("duration")]
        # The current run's own measurement is in there too by the time this reads it; drop the
        # last one so a model is never compared against itself.
        past = past[:-1] if len(past) > 1 else past
        if len(past) < 2:
            continue                      # not enough of a baseline to call anything a change
        past = sorted(past)
        median = past[len(past) // 2]
        if not median:
            continue
        if now < median * times_slower or now - median < min_extra_seconds:
            continue
        hist = [h for h in (rec.get("history") or []) if isinstance(h, dict)]
        out.append({
            "name": name,
            "now": now,
            "before": median,
            "ratio": now / median,
            "credits_before": (hist[0].get("estimated") if hist else None),
            "credits_now": rec.get("estimated"),
        })
    out.sort(key=lambda g: -g["ratio"])
    return out


def submissions_the_site_duplicated(since_iso=None, path=None):
    """Every submission that turned into TWO jobs, split by whose doing it was.

    THE APP IS THE ONLY THING THAT CAN SEE THIS, and until now it told nobody. The detector
    has been writing DOUBLE_SUBMIT to the forensic ledger since 3 August and printing a line
    to a console nobody reads — 56 of them across 39 models by 20 August, and not one reached
    the run report, the cards, or the team. A defect that only exists in a log file that has
    to be asked for is a defect nobody is working on.

    SPLIT BY PRESSES, because the two halves are different bugs with different owners and
    reporting them together would be blaming the site for our own mistakes:

      presses <= 1   we pressed Create ONCE and the site created two jobs. 25 of the 56, the
                     gaps clustered around two seconds. That is the site duplicating a
                     submission, and it is the half worth taking to the web team.
      presses >= 2   we pressed more than once. Ours, and it belongs in the report as ours.

    Read from the ledger rather than counted during the run, because the ledger is the record
    that already exists and a second counter would be a second thing to keep in step.
    Returns (theirs, ours), each a list of dicts, newest last.
    """
    try:
        p = path or _ledger_path()
        if not p or not os.path.exists(p):
            return [], []
        theirs, ours = [], []
        with open(p, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line or "DOUBLE_SUBMIT" not in line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("event") != "DOUBLE_SUBMIT":
                    continue
                if since_iso and str(r.get("t") or "") < str(since_iso):
                    continue
                row = {"model": r.get("model") or "?",
                       "gap": r.get("gap_seconds"),
                       "presses": r.get("presses_recorded"),
                       "jobs": r.get("job_ids") or []}
                try:
                    n = int(row["presses"])
                except (TypeError, ValueError):
                    n = 1
                (ours if n >= 2 else theirs).append(row)
        return theirs, ours
    except Exception:
        return [], []


def _append_double_submits(lines, since_iso, max_listed=6):
    """Add the "generated twice" section, or nothing when there is nothing to say."""
    theirs, ours = submissions_the_site_duplicated(since_iso)
    if not theirs and not ours:
        return
    lines.append("")
    lines.append("\U0001F46F *Generated twice* — %d submission(s)"
                 % (len(theirs) + len(ours)))
    if theirs:
        lines.append("   _One press of Create, two jobs on the site — worth a look from the "
                     "web team:_")
        for d in theirs[:max_listed]:
            gap = ("%.1fs apart" % d["gap"]) if isinstance(d["gap"], (int, float)) else "?"
            lines.append("   • *%s* — %s" % (d["model"], gap))
        if len(theirs) > max_listed:
            lines.append("   …and %d more" % (len(theirs) - max_listed))
    if ours:
        lines.append("   _Pressed more than once by the app — ours to fix:_")
        for d in ours[:max_listed]:
            lines.append("   • *%s* — %s presses" % (d["model"], d["presses"]))
        if len(ours) > max_listed:
            lines.append("   …and %d more" % (len(ours) - max_listed))


def _append_models_that_changed(lines, costs, results, max_listed=6):
    """Add the "slower than it used to be" section, or nothing when there is nothing to say."""
    changed = models_that_changed(costs, results)
    if not changed:
        return
    lines.append("")
    lines.append(f"\U000023F1\uFE0F *Slower than it used to be* — {len(changed)} model(s)")
    for g in changed[:max_listed]:
        extra = ""
        if g["credits_now"] and g["credits_before"] and g["credits_now"] != g["credits_before"]:
            extra = f", credits {g['credits_before']:,} → {g['credits_now']:,}"
        lines.append(f"   • *{g['name']}* — {g['before']:.0f}s → {g['now']:.0f}s "
                     f"({g['ratio']:.1f}× its usual{extra})")
    if len(changed) > max_listed:
        lines.append(f"   …and {len(changed) - max_listed} more")


def build_run_report(results, *, env_label=None, schedule_label=None,
                     duration=None, credits_spent=None, max_failures_listed=15,
                     edit_results=None, edit_credits=None, edit_total=None, note=None,
                     history=None, costs=None, started_iso=None, files_note=None,
                     digest=None):
    """Format a finished run's results into the Slack message body.

    ALWAYS produces a report, even for a fully clean run (explicit user
    decision: a silent channel must never be mistakable for "the scheduled run
    never happened"). Returns (text, status) where status drives the icon.

    `results` is run_log.json's own {model_name: {status, error, ...}} dict, so
    this reads the same data the dashboard shows — no separate bookkeeping.
    """
    results = results or {}
    failed, succeeded, unconfirmed = [], 0, 0
    for name, info in results.items():
        status = (info or {}).get("status")
        if status == "failed":
            failed.append((name, (info or {}).get("error") or "no error text reported"))
        elif is_a_confirmed_success(info):
            succeeded += 1
        elif is_unconfirmed(info):
            # NOT A SUCCESS, AND THIS IS THE THIRD TIME THIS FILE HAS LEARNED THE LESSON.
            # (The fourth time it was the edit-round section above, which had its own copy of
            # this rule and got it wrong — hence one predicate pair in oa_verdicts, used here,
            # there, in the dashboard's summary and in the scheduled runner's calendar stamp.)
            #
            # `success_pending` means the site confirmed the job STARTED generating and never
            # confirmed it finished. The watcher re-checks for an hour and then gives up,
            # leaving the status exactly as it is — so this value reaching a report means "we
            # asked for sixty minutes and never got an answer".
            #
            # It was counted as succeeded, with a comment saying only "a rare 60-min give-up
            # straggler" would land here. Rare is not never, and rare is exactly when a false
            # green tick does its damage: the team is told a model works on the one occasion
            # nobody could establish that it does.
            #
            # It is NOT folded into `unfinished` either, which would be a different lie in the
            # other direction: unfinished means the run stopped before reaching the model, and
            # it drives the "Stopped Early" heading. A completed run with one unresolved
            # straggler did not stop early. Three outcomes, three counts.
            unconfirmed += 1
    total = len(results)
    # Models the run never reached a verdict on: still queued when it stopped, or in
    # flight at the moment it was killed. They are NOT failures — and emphatically not
    # successes.
    #
    # Treating "nothing failed" as "everything passed" produced a genuinely damaging
    # message: a run stopped a minute in, because the environment was down, reported
    # "All 67 models succeeded · 1m · 0 credits" to the team. Not one model had run —
    # the log held one 'running' and sixty-six 'waiting' — but since none had reached
    # 'failed', the clean-sweep branch claimed them all. The team was told everything
    # was fine at the exact moment it was not.
    unfinished = total - succeeded - len(failed) - unconfirmed

    head_emoji = "\U0001F537"            # 🔷 brand marker on every report
    # A run that never reached the end of its queue did not "complete", and the heading
    # is the part people read first.
    lines = [f"{head_emoji} *Automation Run "
             + ("Stopped Early*" if unfinished else "Complete*")]

    where = []
    if env_label:
        where.append(f"Environment: *{env_label}*")
    if schedule_label:
        where.append(f'"{schedule_label}"')
    if where:
        lines.append(" · ".join(where))

    tail = []
    if duration:
        tail.append(str(duration))
    if credits_spent is not None:
        tail.append(f"{credits_spent:,} credits")

    if unfinished:
        # Lead with what did NOT happen. Whatever did run is still reported, but it can
        # never be the headline of a run that stopped short.
        parts = [f"⚠️ *Stopped after {succeeded + len(failed)} of {total}*"]
        if succeeded:
            parts.append(f"✅ {succeeded} succeeded")
        if failed:
            parts.append(f"❌ {len(failed)} failed")
        # "didn't finish" rather than "never ran": a model that was in flight when the
        # run stopped DID start, it just produced no result. Both cases are covered by
        # the honest phrasing, and neither is a success.
        parts.append(f"⏸️ {unfinished} didn't finish")
        if unconfirmed:
            parts.append(f"❔ {unconfirmed} unconfirmed")
        summary = " · ".join(parts)
    elif failed:
        summary = f"❌ *{len(failed)} failed* · ✅ {succeeded} succeeded ({total} total)"
        if unconfirmed:
            summary += f" · ❔ {unconfirmed} unconfirmed"
    elif unconfirmed:
        # A clean sweep is a claim about every model, so it cannot be made while any of them
        # is unresolved. The successes are still reported; they are just not the whole story.
        summary = (f"✅ {succeeded} succeeded · ❔ *{unconfirmed} unconfirmed* "
                   f"({total} total)")
    else:
        summary = f"✅ *All {total} models succeeded*" if total else "No models were run"


    # TITLE THE MAIN RUN TOO.
    #
    # The edit round announced itself ("Edit verification — …") while the main run's
    # numbers just floated under the heading with nothing naming them. With both halves
    # present that reads as one summary plus an afterthought, so each half now gets the
    # same shape: a marker, a name, then its own figures.
    # edit_total is how many models the round SET OUT to verify, recorded before it starts
    # any of them. A round that dies early — no browser, a crash — has no results at all, so
    # keying off edit_results alone made the report show the main run's clean sweep and never
    # mention that a second half had been attempted and failed. That reads as "all good".
    _planned_edit = int(edit_total or 0)
    _has_edit = bool(edit_results) or _planned_edit > 0
    _main_title = "▶️ *Main run* — " if _has_edit else ""
    lines.append(_main_title + " · ".join([summary] + tail))

    # THE EDIT ROUND, when there was one.
    #
    # With Edit Verification on, every confirmed success is resubmitted through its Edit form
    # after the main run — a second half of the same job, spending roughly as much again. The
    # report covered only the first half, so the channel read "All 5 models succeeded" with no
    # sign that a second round existed at all. Reported exactly that way.
    #
    # Read from run_log.json's own edit_results, so this says what the dashboard shows. Absent
    # for a run without Edit Verification, in which case nothing is added.
    edit_results = edit_results or {}
    status_override = _append_edit_round_section(lines, head_emoji, edit_results, edit_credits, _planned_edit, unfinished, max_failures_listed, _has_edit)

    if failed:
        lines.append("")
        lines.append("*Failures:*")
        for name, err in failed[:max_failures_listed]:
            # Keep each failure to one readable line — the full text is always
            # in the app's own run log; this is the at-a-glance version.
            one_line = " ".join(str(err).split())
            if len(one_line) > 300:
                one_line = one_line[:297] + "…"
            lines.append(f"• *{name}* — {one_line}")
        if len(failed) > max_failures_listed:
            lines.append(f"…and {len(failed) - max_failures_listed} more (see the app's run log).")


    # A caller-supplied explanation for something the numbers cannot show on their own —
    # currently: Edit Verification was switched on, but nothing was confirmed successful, so
    # there was nothing to verify and no second round ran. Without it the channel sees a
    # report with no edit section and has no way to tell that apart from the feature simply
    # being off.
    # AND WHERE TO GET THE REST. Asked for alongside the trimming: a message saying to download
    # the log and failure files for more information. Both are attached to this message when the
    # bot is allowed to upload them, and named as being in the app when it is not — so the line
    # is written from what actually happened rather than from what was hoped for.
    # THE RUN, IN PLAIN ENGLISH — one paragraph a teammate can read without the tables.
    # Passed in rather than built here (this function stays file-access-free); the engine
    # writes it, Claude polishes it when connected, and the template stands in when not.
    if digest:
        lines.append("")
        lines.append("_%s_" % str(digest).strip()[:900])

    lines.append("")
    lines.append("_Full run log and failure report: %s_"
                 % (files_note or "in the app, under the run log (LOG and FAILURES)."))

    # THE MESSAGE STOPS HERE, and the three sections that used to follow do not go to Slack
    # any more. Asked for directly, after reading one: keep it to the summary and the failures,
    # with a pointer to the files for anything deeper.
    #
    # They were: what the site said in its own words, anything markedly slower than its own
    # history, and anything that generated twice. All three still exist and are still written —
    # the first two are in the report file attached below, and the double-submit detector still
    # records every case in the forensic ledger. What changed is who reads them: they are
    # questions about the APP, and the channel is where the team hears about the SITE.
    #
    # _append_what_the_site_said, _append_models_that_changed and _append_double_submits are
    # deliberately left in place. They are exercised by their own suites and are the obvious
    # thing to reach for if a future report wants any of them back; deleting them to satisfy a
    # dead-code check would be throwing away working parts for tidiness.

    if note:
        lines.append("")
        lines.append(f"_{note}_")

    # Three distinct verdicts, because the icon is the fastest thing anyone reads in a
    # channel list. A real model failure is red; a run that stopped short is grey; only a
    # run that finished everything gets the green tick.
    #
    # Failures win over unfinished: if models genuinely failed AND the run then stopped,
    # the failures are the more important thing to surface, and they are listed in the
    # body either way.
    if failed:
        status = "failure"
    elif unfinished:
        status = "stopped"
    else:
        status = "success"
    # An edit-round failure outranks a clean main run: a green tick sitting above a list of
    # things that broke in the second half would be exactly the dishonesty this avoids.
    if status == "success" and status_override:
        status = status_override
    return "\n".join(lines), status


# ── THE FILES, CARRIED BY SLACK ITSELF ────────────────────────────────────────────────────────
#
# ASKED FOR IN THESE WORDS: "Summary and failures with a message to download the log failure
# files for more information, can we auto upload these somewhere and make them downloadable?"
#
# Slack hosts them. That is the whole answer to "somewhere": no bucket, no expiring link, no
# service to keep alive, and the file lands as an attachment inside the same message the team is
# already reading. The two files are exactly what the app's own LOG and FAILURES buttons produce,
# so nobody has to learn a third format.
#
# THE UPLOAD IS THREE CALLS, and they are Slack's current ones. files.upload is deprecated and
# scheduled for removal, so this uses the replacement: ask for a URL, PUT the bytes at it, then
# tell Slack it is complete and which channel to share it into.
#
# IT NEEDS ONE SCOPE THIS APP DOES NOT HAVE YET. Measured against the real token: chat:write,
# chat:write.customize and chat:write.public are granted, files:write is not. So this is written
# to DEGRADE rather than fail — no scope means the message still goes, with a line saying where
# the files are. Adding files:write in the Slack app's settings and reinstalling to the
# workspace is the only step; the existing bot token keeps working, which is worth knowing
# because a reinstall looks like it should change it.
_SLACK_UPLOAD_URL_ENDPOINT = "https://slack.com/api/files.getUploadURLExternal"
_SLACK_UPLOAD_COMPLETE = "https://slack.com/api/files.completeUploadExternal"


def _slack_api(url, token, form=None, timeout=20):
    """One Slack API call, returning the parsed reply or {} — never raising."""
    import urllib.parse
    try:
        data = urllib.parse.urlencode(form or {}).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/x-www-form-urlencoded; charset=utf-8"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return {}


def upload_files(paths, comment=None, thread_ts=None, timeout=30):
    """Put these files in the channel. Returns (uploaded_names, why_not).

    why_not is a short sentence when nothing could be uploaded — 'missing_scope' when the token
    is not allowed to, which is the case worth telling somebody about because it is one setting
    away from working.

    Never raises and never blocks a report: the message is what matters, the attachment is a
    convenience on top of it.
    """
    cfg = load_slack_config()
    token, channel = cfg.get("bot_token"), cfg.get("channel_id")
    if not (token and channel):
        return [], "Slack is not set up on this machine"
    if os.environ.get("OTOY_NO_SLACK"):
        return [], "Slack posting is disabled (OTOY_NO_SLACK)"
    real = [p for p in (paths or []) if p and os.path.exists(p) and os.path.getsize(p) > 0]
    if not real:
        return [], "there were no files to send"

    done, ids = [], []
    for path in real:
        name = os.path.basename(path)
        try:
            size = os.path.getsize(path)
            got = _slack_api(_SLACK_UPLOAD_URL_ENDPOINT, token,
                             {"filename": name, "length": str(size)}, timeout=timeout)
            if not got.get("ok"):
                err = str(got.get("error") or "no answer")
                # THE ONE ERROR WORTH NAMING SEPARATELY, because it is a setting rather than a
                # fault: the token simply is not allowed to upload yet.
                if "scope" in err or "not_allowed" in err:
                    return [], "missing_scope"
                return done, "Slack refused the upload (%s)" % err
            put = urllib.request.Request(got["upload_url"], data=io.open(path, "rb").read(),
                                         method="POST")
            with urllib.request.urlopen(put, timeout=timeout):
                pass
            ids.append({"id": got["file_id"], "title": name})
            done.append(name)
        except Exception as e:
            return done, "could not send %s (%s)" % (name, type(e).__name__)

    if not ids:
        return [], "nothing was accepted"
    form = {"files": json.dumps(ids), "channel_id": channel}
    if comment:
        form["initial_comment"] = comment
    if thread_ts:
        form["thread_ts"] = thread_ts
    fin = _slack_api(_SLACK_UPLOAD_COMPLETE, token, form, timeout=timeout)
    if not fin.get("ok"):
        return [], "Slack would not finish the upload (%s)" % (fin.get("error") or "no answer")
    return done, ""


def links_for_report_files(paths, stamp=None):
    """([(name, url)], why_not) — the download links the message should carry, or why none.

    THE FEATURE THAT WAS ACTUALLY ASKED FOR, several times, and finally in these words: "i want
    to auto upload it somewhere that can be downloaded from a hyperlink that is placed in the
    Slack message." Hosting lives in report_hosting (the owner's own GitHub, the same place
    every other file this project hosts already lives); this is just the call, kept here so
    both report paths — the button and the schedule — go through one door.
    """
    try:
        if not report_hosting.is_configured():
            return [], "no hosting is set up"
        return report_hosting.upload_for_links(paths, stamp=stamp)
    except Exception as e:
        return [], "the upload failed (%s)" % type(e).__name__


def files_note_from_links(links):
    """The pointer line, written as real Slack hyperlinks. None when there are none to write."""
    if not links:
        return None
    return "download " + "  ·  ".join("<%s|%s>" % (url, name) for name, url in links)


def send_report_with_files(text, status, paths, timeout=30):
    """Post the report and attach the run's own two files under it. Returns (ok, detail).

    ONE MESSAGE, and the attachments hang in its thread rather than arriving as a second post —
    a channel reading the summary has the files right there, and a channel that scrolls past it
    is not shown the same run twice.

    THE POST COMES FIRST, DELIBERATELY. It is the part that matters: a report with no attachment
    is a report, and an attachment with no report is noise. So an upload that cannot happen —
    the permission is not granted, Slack is having a bad day — costs the attachment and nothing
    else, and the message already says where the files are either way.
    """
    ok, detail = post_message(text, status=status, timeout=timeout)
    if not ok:
        return ok, detail
    sent, why = upload_files(paths, thread_ts=getattr(post_message_with, "last_ts", None),
                             timeout=timeout)
    if sent:
        return ok, "%s, with %s attached" % (detail, " and ".join(sent))
    if why == "missing_scope":
        # NAMED, because it is one setting away from working and nothing else will say so. The
        # existing bot token keeps working through the reinstall this needs, which is worth
        # knowing: a reinstall looks like it should replace it.
        return ok, (detail + " — the files were not attached: this bot cannot upload yet. Add "
                    "the files:write permission to the Slack app and reinstall it to the "
                    "workspace; the token stays the same.")
    return ok, "%s (no files attached: %s)" % (detail, why or "nothing to send")


def files_are_attachable():
    """Whether this machine's bot may upload files — asked once, then remembered.

    Used only to word the report's pointer line correctly before the message is built. Cheap
    (one auth.test) and never fatal: unknown counts as no, so the line says the files are in the
    app and an upload that turns out to work simply adds them as well.
    """
    if getattr(files_are_attachable, "_answer", None) is not None:
        return files_are_attachable._answer
    answer = False
    try:
        token = (load_slack_config() or {}).get("bot_token")
        if token:
            req = urllib.request.Request("https://slack.com/api/auth.test",
                                         headers={"Authorization": "Bearer " + token})
            with urllib.request.urlopen(req, timeout=10) as r:
                scopes = r.headers.get("X-OAuth-Scopes") or ""
            answer = "files:write" in scopes.split(",")
    except Exception:
        answer = False
    files_are_attachable._answer = answer
    return answer
