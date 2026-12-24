"""Conversations with Claude survive a page switch, a restart, and are cleared on request.

ASKED FOR IN THESE WORDS: "it should persistently remember our conversations until they are
cleared, meaning if you switch to a different page and back it should still remember the
conversation" — with, in the same breath, a sidebar "that looks like claude with past
conversations or places where i can start new conversations".

DRIVEN AGAINST A REAL SERVER, on its own port, with its own folder. What is being checked is that
something SURVIVES, and the only honest way to show that is to write through one request and read
it back through another — a source check cannot tell a stored conversation from a variable.

AND THE SECOND SERVER IS THE POINT of section 3. A page switch is easy to survive; the claim is
"persistently", so the file is read back by a process that never saw the writes.

NOTHING HERE ASKS CLAUDE ANYTHING. The exchanges are written straight into the store, which is
what the chat route does with an answer once it has one — so this costs nothing to run and cannot
be slow.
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


# ITS OWN FOLDER. The real store holds the owner's own conversations; a suite that wrote there
# would be putting test rows in their sidebar.
BOX = tempfile.mkdtemp(prefix="otoy_convos_")
io.open(os.path.join(BOX, "ui_prefs.json"), "w", encoding="utf-8").write(
    json.dumps({"claude_enabled": True}))
io.open(os.path.join(BOX, "run_log.json"), "w", encoding="utf-8").write(json.dumps({"results": {}}))


def serve():
    port = free_port()
    env = dict(os.environ, OTOY_BASE_DIR=BOX, OTOY_PORT=str(port), OTOY_NO_SLACK="1")
    proc = subprocess.Popen([sys.executable, "-X", "utf8", "server.py", "--no-browser",
                             "--port", str(port)], cwd=BASE, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.4).close()
            break
        except OSError:
            time.sleep(0.25)
    return proc, port


def post(port, path, body):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))


def get(port, path):
    return json.loads(urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=15)
                      .read().decode("utf-8"))


proc, port = serve()
try:
    print("1) A CONVERSATION CAN BE STARTED AND IS LISTED")
    chk("nothing is saved to begin with", get(port, "/api/claude-conversations")
        .get("conversations") == [])
    first = post(port, "/api/claude-conversation", {"action": "new"}).get("id")
    chk("starting one gives it an id", bool(first), repr(first))
    rows = get(port, "/api/claude-conversations").get("conversations") or []
    chk("  and it appears in the list at once", len(rows) == 1,
        "somebody who pressed New and sees an empty sidebar cannot tell whether it worked")
    chk("  with a name a person can choose between",
        (rows[0].get("title") or "") != "", rows[0])

    print()
    print("2) AN EXCHANGE IS REMEMBERED WHERE THE ANSWER IS PRODUCED")
    # THE SERVER WRITES IT, not the page — the page is the thing that gets navigated away from
    # mid-answer, which is the case being fixed.
    import claude_history
    claude_history.HISTORY_FILE = os.path.join(BOX, "claude_conversations.json")
    claude_history.remember(first, "what category should i run next?",
                            "Image to image holds 321 models and none were tried.")
    turns = get(port, "/api/claude-conversations?id=%s" % first).get("turns") or []
    chk("both halves come back", len(turns) == 2, turns)
    chk("  in order, question first",
        turns and turns[0].get("role") == "user" and turns[1].get("role") == "claude", turns)
    chk("  with the words intact", "321 models" in (turns[1].get("text") or ""), turns[1])
    rows = get(port, "/api/claude-conversations").get("conversations") or []
    chk("  and the list is named after what was asked",
        "category" in (rows[0].get("title") or "").lower(), rows[0])

    print()
    print("3) AND IT SURVIVES THE APP BEING RESTARTED")
    # THE CLAIM IS "PERSISTENTLY". A second server is a process that never saw the writes, so
    # anything it can read came off the disk.
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
    proc, port = serve()
    turns = get(port, "/api/claude-conversations?id=%s" % first).get("turns") or []
    chk("a fresh server still has the conversation", len(turns) == 2,
        "kept in memory, so closing the app loses the thread")
    rows = get(port, "/api/claude-conversations").get("conversations") or []
    chk("  and still lists it", len(rows) == 1, rows)

    print()
    print("4) A SECOND CONVERSATION IS SEPARATE")
    second = post(port, "/api/claude-conversation", {"action": "new"}).get("id")
    claude_history.remember(second, "anything else?", "a different answer")
    chk("two are listed", len(get(port, "/api/claude-conversations")
                              .get("conversations") or []) == 2)
    chk("  and neither carries the other's words",
        "321 models" not in json.dumps(get(port, "/api/claude-conversations?id=%s" % second)),
        "one conversation is leaking into another, which makes the sidebar useless")

    print()
    print("5) A CONVERSATION CAN BE GIVEN A NAME, AND THE NAME STICKS")
    # ASKED FOR: "I think I should be able to rename the conversation." The automatic title is
    # the first question, which is a fine default and a poor name for anything worth keeping.
    named = post(port, "/api/claude-conversation",
                 {"action": "rename", "id": first, "title": "  Tuesday's 3D run   check  "})
    row = [r for r in (named.get("conversations") or []) if r.get("id") == first]
    chk("the new name comes back in the listing",
        row and row[0].get("title") == "Tuesday's 3D run check", row)
    chk("  tidied, not verbatim — pasted whitespace is not part of a name",
        all("  " not in (r.get("title") or "") for r in row), row)
    claude_history.remember(first, "another question", "another answer")
    row = [r for r in (get(port, "/api/claude-conversations").get("conversations") or [])
           if r.get("id") == first]
    chk("  and the next answer does not rename it back",
        row and row[0].get("title") == "Tuesday's 3D run check",
        "the automatic titling overwrote a name somebody typed")
    blank = post(port, "/api/claude-conversation", {"action": "rename", "id": first, "title": " "})
    row = [r for r in (blank.get("conversations") or []) if r.get("id") == first]
    chk("  a blank rename changes nothing — a misclick is not a request",
        row and row[0].get("title") == "Tuesday's 3D run check", row)

    print()
    print("6) AND THEY ARE CLEARED WHEN ASKED — the whole of 'until they are cleared'")
    left = post(port, "/api/claude-conversation",
                {"action": "delete", "id": second}).get("conversations")
    chk("deleting one leaves the other", len(left or []) == 1, left)
    chk("  and it is the right one", (left or [{}])[0].get("id") == first, left)
    chk("clearing removes everything",
        post(port, "/api/claude-conversation", {"action": "clear"}).get("conversations") == [])
    chk("  and a fresh read agrees",
        get(port, "/api/claude-conversations").get("conversations") == [],
        "cleared in the reply and not on disk, so it all comes back on the next page load")

    print()
    print("7) THE PAGE ASKS FOR WHAT IT NEEDS")
    page = io.open(os.path.join(BASE, "frontend", "src", "pages", "ClaudePage.tsx"),
                   encoding="utf-8").read()
    # The list's controls live in their own component — the page crossed the large-file
    # ratchet the day renaming was added, and the sidebar was the piece that was a job of its
    # own. The page is checked for MOUNTING it; the component for the controls themselves.
    aside = io.open(os.path.join(BASE, "frontend", "src", "components", "ConversationList.tsx"),
                    encoding="utf-8").read()
    hook = io.open(os.path.join(BASE, "frontend", "src", "hooks", "useClaudeConversations.ts"),
                   encoding="utf-8").read()
    chk("the page mounts the conversation list", "<ConversationList" in page,
        "the component can be perfect and unused")
    chk("  which has a New conversation control", "New conversation" in aside)
    chk("  a list of past ones", "Conversations" in aside and "convos.list.map" in aside)
    chk("  a way to clear them", "Clear all conversations" in aside)
    chk("  and a way to rename one", "convos.rename" in aside and "Rename" in aside,
        "the name is the first question forever, which is a poor name for anything worth keeping")
    chk("  and it reopens whatever was open", "void load(convos.openId)" in page,
        "switching away and back shows an empty box, which is the thing being fixed")
    chk("which conversation is open outlives the page",
        "let lastOpened" in hook,
        "held in React state only, so a tab switch forgets which one you were reading")
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
    import shutil
    shutil.rmtree(BOX, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
