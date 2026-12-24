"""Put the run's two report files somewhere a Slack message can LINK to.

ASKED FOR, in the end, in these words: "I know I dont have permission to upload it directly to
Slack, thats why i want to auto upload it somewhere that can be downloaded from a hyperlink that
is placed in the Slack message. I already explained this like 5 times." The Slack-native
attachment path (files:write) is a different feature and stays as a fallback; THIS is the one
that was actually asked for.

WHERE IS GITHUB, and it is the same answer this project already gave once. Every hosted media
file the automation pastes into a URL field lives in the owner's own public GitHub repo
(github.com/Drakey83/otoy-mesh-files — see oa_media_pools for why Drive links could never work).
A raw.githubusercontent.com link is stable, carries the real filename in its path, downloads on
click from inside Slack, and needs no service kept alive. The reports go to their own repo so
run logs never mix into the media files the automation depends on.

WHAT IT NEEDS, once: a GitHub token pasted into the app, exactly like the Slack token — stored
in a gitignored file on THIS machine, never bundled, never committed, and write-only (no route
returns it). The token wants the "Contents: read and write" permission on the reports repo (a
fine-grained token scoped to one repo is ideal; a classic token with `repo` also works).

THE REPO IS CREATED IF IT IS MISSING, public, because that is what makes the links clickable
without a login. What goes up is exactly what the app's own LOG and FAILURES buttons produce —
the same text the team already reads in Slack, one click deeper.

Degrades to nothing, loudly labelled: not configured means the caller keeps its pointer line,
and a failed upload never breaks the report that matters.
"""

import base64
import json
import os
import re
import urllib.request
import environment_config as _env_cfg

BASE_DIR = os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "report_hosting.json")

# Overridable so a suite can stand up a fake GitHub on localhost and prove the whole flow
# without a network or a real token — a stubbed urlopen has covered for a real failure in this
# project twice, so the tests drive a real HTTP server instead.
API_BASE = "https://api.github.com"
RAW_BASE = "https://raw.githubusercontent.com"

_DEFAULT_REPO = "otoy-run-reports"


def load_config():
    """{'github_token': str, 'repo': 'owner/name'} — empty dict when nothing is saved."""
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, encoding="utf-8") as f:
                cfg = json.load(f)
            if isinstance(cfg, dict):
                return cfg
    except Exception:
        pass
    return {}


def save_config(github_token, repo=None):
    """Persist this machine's hosting credentials, the way the Slack ones are persisted.

    AN EMPTY TOKEN NEVER OVERWRITES A SAVED ONE — same reasoning, same incident class, as
    save_slack_config: the interface never gets the token back, so a form saved with the field
    blank must mean "keep what I gave you", not "forget it".
    """
    tok = _clean_token(github_token)
    if not tok:
        tok = (load_config() or {}).get("github_token") or ""
    cfg = {"github_token": tok,
           "repo": _clean_repo(repo) or (load_config() or {}).get("repo") or ""}
    _env_cfg.atomic_write_json(CONFIG_FILE, cfg)
    try:
        os.chmod(CONFIG_FILE, 0o600)
    except OSError:
        pass
    return cfg


def _clean_token(raw):
    """The token itself, out of whatever was pasted around it.

    The Slack token arrived once as `NAME=xoxb-…` — a whole line copied from a notes file — and
    cost a debugging session. GitHub tokens have their own shapes (ghp_…, github_pat_…), so the
    same tidy-up is done here before anything is stored.
    """
    t = (raw or "").strip().strip('"').strip("'")
    m = re.search(r"(?:github_pat_[A-Za-z0-9_]+|ghp_[A-Za-z0-9]+|gho_[A-Za-z0-9]+)", t)
    if m:
        return m.group(0)
    if "=" in t:
        return t.split("=", 1)[1].strip().strip('"').strip("'")
    return t


def _clean_repo(raw):
    """'owner/name', out of a pasted URL or a bare pair. '' when unusable."""
    t = (raw or "").strip().rstrip("/")
    m = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?$", t)
    if m:
        return m.group(1)
    if re.fullmatch(r"[\w.-]+/[\w.-]+", t):
        return t
    return ""


def is_configured():
    cfg = load_config()
    return bool(cfg.get("github_token"))


def _api(method, path, token, body=None, timeout=30):
    """One GitHub API call. Returns (status, parsed json or {}). Never raises."""
    try:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(API_BASE + path, data=data, method=method, headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "User-Agent": "otoy-automation-report-hosting",
            "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")
        except Exception:
            return e.code, {}
    except Exception:
        return 0, {}


def _whoami(token):
    """The token's own account name, or ''. This is how 'owner' is learned without asking."""
    status, got = _api("GET", "/user", token)
    return (got.get("login") or "") if status == 200 else ""


def _ensure_repo(token, repo):
    """Make sure owner/name exists and is public. Returns the 'owner/name' it settled on, or ''.

    PUBLIC ON PURPOSE: a raw link from a private repo answers 404 to anyone without a token,
    which is every teammate clicking it in Slack — so a private repo here would produce links
    that look right and open nothing.
    """
    status, _ = _api("GET", "/repos/" + repo, token)
    if status == 200:
        return repo
    owner, _, name = repo.partition("/")
    status, got = _api("POST", "/user/repos", token, {
        "name": name, "private": False, "auto_init": True,
        "description": "OTOY Automation run reports — the LOG and FAILURES files each Slack "
                       "report links to."})
    if status in (200, 201):
        return (got.get("full_name") or repo)
    # 422 usually means it exists under a different case or was just created — trust the name.
    return repo if status == 422 else ""


def upload_for_links(paths, stamp=None, timeout=30):
    """Upload these files and return ([(filename, download_url)], why_not).

    why_not is a short plain sentence when nothing could be uploaded. The URL returned is the
    raw content link — in Slack it downloads/opens on click, no login, no expiry.

    Each run's files go under their own run-stamp folder, so reports never overwrite each
    other and the repo reads as a history.
    """
    cfg = load_config()
    token = cfg.get("github_token") or ""
    if not token:
        return [], "no hosting is set up on this machine"
    real = [p for p in (paths or []) if p and os.path.exists(p) and os.path.getsize(p) > 0]
    if not real:
        return [], "there were no files to upload"

    repo = _clean_repo(cfg.get("repo"))
    if not repo:
        owner = _whoami(token)
        if not owner:
            return [], ("the GitHub token was refused — it may have expired, or be missing "
                        "its Contents permission")
        repo = owner + "/" + _DEFAULT_REPO
    repo = _ensure_repo(token, repo)
    if not repo:
        return [], "the reports repo could not be found or created with this token"

    folder = re.sub(r"[^0-9A-Za-z_-]+", "-", str(stamp or "latest")).strip("-")[:40] or "latest"
    out = []
    for path in real:
        name = os.path.basename(path)
        dest = "runs/%s/%s" % (folder, name)
        with open(path, "rb") as f:
            content = base64.b64encode(f.read()).decode("ascii")
        # OVERWRITING IS A WRITE TO SOMETHING THAT EXISTS, and GitHub will not do one blind.
        # Its Contents API refuses a PUT over an existing path with 'Invalid request. "sha"
        # wasn't supplied.' — so the FIRST upload of a name worked and every repeat failed,
        # and the whole report fell back to "in the app, under the run log" with no links in
        # it. Any second attempt at the same run hit this: a retry after a flaky post, a run
        # whose report is rebuilt, or two files that land in the same folder twice.
        #
        # Asking for the existing sha costs one GET and only when there IS something there.
        body = {"message": "run report %s — %s" % (folder, name), "content": content}
        _s, _cur = _api("GET", "/repos/%s/contents/%s" % (repo, dest), token, timeout=timeout)
        if _s == 200 and isinstance(_cur, dict) and _cur.get("sha"):
            body["sha"] = _cur["sha"]
        status, got = _api("PUT", "/repos/%s/contents/%s" % (repo, dest), token, body,
                           timeout=timeout)
        if status in (200, 201):
            out.append((name, "%s/%s/main/%s" % (RAW_BASE, repo, dest)))
        else:
            why = (got.get("message") or "HTTP %s" % status)
            return out, "GitHub refused %s (%s)" % (name, why)
    return out, ""
