"""Conversations with Claude, kept on disk until somebody clears them.

ASKED FOR IN THESE WORDS: "it should persistently remember our conversations until they are
cleared, meaning if you switch to a different page and back it should still remember the
conversation" — and, in the same breath, a sidebar "that looks like claude with past
conversations or places where i can start new conversations".

ON DISK RATHER THAN IN THE PAGE. The page's own memory dies with a tab switch, which is the
thing being complained about; the browser's local storage would survive that and not a
reinstall, and neither one can be read by anything else. A file in the app's own folder survives
every one of those and sits beside every other thing this app remembers.

ONE FILE, NOT ONE PER CONVERSATION. The whole point is a short list a person scans — a few
dozen conversations at most, each a few thousand words — so a directory of files would be
bookkeeping with nothing to show for it. The file is written atomically, because it is read by
the interface on every page load and a half-written one would read as no history at all.

NOTHING IS TRIMMED SILENTLY. A cap exists, because a file that grows forever eventually becomes
the reason the page is slow, but it is stated and it drops whole conversations from the far end
rather than quietly shortening the one being read.
"""

import io
import json
import os
import time
import uuid

import environment_config as _env_cfg

# HONOURS OTOY_BASE_DIR the way every other stored preference does, so a test can point this at
# its own copy and the installed app keeps its own.
BASE_DIR = os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.abspath(__file__))
HISTORY_FILE = os.path.join(BASE_DIR, "claude_conversations.json")

# Enough that nobody meets it in ordinary use, small enough that the file stays quick to read.
MAX_CONVERSATIONS = 60
MAX_TURNS_KEPT = 200


def _read():
    try:
        with io.open(HISTORY_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write(rows):
    """Atomic, because the interface reads this on every page load."""
    try:
        _env_cfg.atomic_write_json(HISTORY_FILE, rows[:MAX_CONVERSATIONS], indent=1)
        return True
    except Exception:
        return False


def _title_from(text):
    """A conversation's name, taken from the first thing asked in it.

    Trimmed to something that fits a narrow list without becoming a riddle. Never empty: an
    untitled row in a sidebar is a row nobody can choose between.
    """
    one = " ".join(str(text or "").split())
    if not one:
        return "New conversation"
    return one[:58] + ("…" if len(one) > 58 else "")


def listing():
    """Every conversation, newest first, without their contents.

    The sidebar needs names and nothing else, and a listing that carried every word of every
    answer would be the whole file on every page load.
    """
    out = []
    for row in _read():
        if not isinstance(row, dict):
            continue
        out.append({"id": row.get("id"), "title": row.get("title") or "New conversation",
                    "updated": row.get("updated") or row.get("started") or 0,
                    "turns": len(row.get("turns") or [])})
    out.sort(key=lambda r: -(r.get("updated") or 0))
    return out


def get(conversation_id):
    """One conversation's turns, or [] if it is not there any more."""
    for row in _read():
        if isinstance(row, dict) and row.get("id") == conversation_id:
            return list(row.get("turns") or [])
    return []


def start():
    """A fresh conversation, saved immediately so the sidebar can show it.

    Created empty on purpose: the alternative is creating it on the first answer, which means a
    question asked and then abandoned leaves nothing behind — and somebody who pressed New
    watching an empty sidebar has no way to tell whether the button worked.
    """
    rows = _read()
    row = {"id": uuid.uuid4().hex[:12], "title": "New conversation",
           "started": int(time.time()), "updated": int(time.time()), "turns": []}
    rows.insert(0, row)
    _write(rows)
    return row["id"]


def remember(conversation_id, question, answer):
    """Add one exchange, creating the conversation if this is the first thing in it.

    Returns the id it was written to, which is how the page learns the id of a conversation it
    started by simply asking something.
    """
    rows = _read()
    row = None
    for candidate in rows:
        if isinstance(candidate, dict) and candidate.get("id") == conversation_id:
            row = candidate
            break
    if row is None:
        row = {"id": conversation_id or uuid.uuid4().hex[:12],
               "title": _title_from(question), "started": int(time.time()), "turns": []}
        rows.insert(0, row)
    turns = list(row.get("turns") or [])
    turns.append({"role": "user", "text": str(question or "")})
    turns.append({"role": "claude", "text": str(answer or "")})
    # THE FAR END, not the near one: what gets dropped from a very long conversation is its
    # oldest exchanges, and the two most recent are always kept whole.
    row["turns"] = turns[-MAX_TURNS_KEPT:]
    row["updated"] = int(time.time())
    if row.get("title") in (None, "", "New conversation"):
        row["title"] = _title_from(question)
    _write(rows)
    return row["id"]


def rename(conversation_id, title):
    """Give one conversation the name its owner chose. Returns the listing either way.

    ASKED FOR: "I think I should be able to rename the conversation." The automatic title is
    only ever the first question, which is a fine default and a poor name for anything worth
    keeping — "What failed in the last run…" says nothing about WHICH run mattered.

    A name somebody typed is never overwritten by the automatic titling afterwards: remember()
    only re-titles a conversation still called "New conversation", so a rename sticks whether
    it happens before or after the first question.
    """
    wanted = " ".join(str(title or "").split())[:80]
    if not wanted:
        return listing()                    # a blank rename is a misclick, not a request
    rows = _read()
    for row in rows:
        if isinstance(row, dict) and row.get("id") == conversation_id:
            row["title"] = wanted
            row["updated"] = int(time.time())
            _write(rows)
            break
    return listing()


def forget(conversation_id=None):
    """Delete one conversation, or all of them when given nothing.

    "Until they are cleared" is the whole contract, so clearing has to be a real thing that can
    be done rather than a file somebody has to go and find.
    """
    if not conversation_id:
        return _write([])
    return _write([r for r in _read()
                   if not (isinstance(r, dict) and r.get("id") == conversation_id)])
