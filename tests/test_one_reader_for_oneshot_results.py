"""A result that is DELETED as it is served can have exactly one reader.

/api/status hands back discovery_result.json and sync_result.json and removes them in the same
breath, under a lock, so a concurrent poll cannot get the same one twice. That is the right
design for "announce this once" — and it means two pollers are a coin toss for who gets it.

REPORTED BY THE AUDIT, confirmed: SyncButton ran its own 2-second poll of /api/status while the
app's shared poll was already running. About half the time the shared poll won the race, so
SyncButton saw sync_running false with sync_result null and never fired the completion popup —
while the result was already destroyed and could not be recovered. Nothing errored. The sync
just seemed to finish silently, sometimes.

The rule this pins: ONE component fetches /api/status, and everything else takes what it needs
from that. It is asserted for the whole frontend rather than for SyncButton alone, because the
next component to want a result will reach for the endpoint the same way.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def code_only(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith("//"))


FRONT = os.path.join(BASE, "frontend", "src")
files = []
for root, _d, names in os.walk(FRONT):
    for n in names:
        if n.endswith((".ts", ".tsx")):
            files.append(os.path.join(root, n))

print("1) exactly one place fetches the destructive endpoint")
fetchers = []
for f in files:
    body = code_only(io.open(f, encoding="utf-8", errors="replace").read())
    if re.search(r"fetch\(\s*['\"`]/api/status", body):
        fetchers.append(os.path.relpath(f, BASE).replace("\\", "/"))
chk("only one file fetches /api/status", len(fetchers) == 1,
    f"{fetchers} — every extra reader is a coin toss for a one-shot result")
chk("and it is the shared poll hook",
    fetchers and fetchers[0].endswith("hooks/useRunStatus.ts"), fetchers)

print("\n2) the sync button no longer polls for its own result")
sb = code_only(io.open(os.path.join(FRONT, "components", "SyncButton.tsx"),
                       encoding="utf-8", errors="replace").read())
chk("SyncButton does not fetch /api/status", "/api/status" not in sb)
chk("it still starts the sync", "/api/sync-popular-favorites" in sb)
chk("and it no longer takes a done-callback to fire from its own poll",
    "onSyncDone" not in sb,
    "an unused callback is an invitation to wire it back up the way that broke it")

print("\n3) a REFUSAL is not read as a start")
# The endpoint answers HTTP 200 with {started:false, reason} when something else holds the
# browser. Treating that as success left the button spinning against a sync that never began.
chk("the response body is inspected, not just the status code",
    "started === false" in sb, "HTTP 200 does not mean the job started")
chk("and the refusal reason is shown", "reason" in sb)

print("\n4) the shared poll now delivers the sync result")
app = code_only(io.open(os.path.join(FRONT, "App.tsx"), encoding="utf-8",
                        errors="replace").read())
i = app.index("status?.sync_result")
block = app[max(0, i - 400):i + 900]
chk("App reacts to sync_result", "if (!status?.sync_result) return" in app)
chk("it opens the completion popup", "setSyncModal(status.sync_result)" in app)
chk("and reloads the models, which the button used to do",
    re.search(r"setSyncModal\(status\.sync_result\)\s*\n\s*reload\(\)", app) is not None,
    "the popup without the reload leaves the new Popular/Favorited flags off screen")
chk("the environment-switch path still takes precedence",
    "scanProgress.kind === 'env_switch'" in block,
    "a switch collects the result for its own combined popup instead")

print("\n5) the reason is recorded next to the code")
raw = io.open(os.path.join(FRONT, "components", "SyncButton.tsx"),
              encoding="utf-8", errors="replace").read()
chk("SyncButton says why it does not poll", "DESTRUCTIVE" in raw or "destructive" in raw)
chk("App says why it owns the result", "one-shot" in
    io.open(os.path.join(FRONT, "App.tsx"), encoding="utf-8", errors="replace").read())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
