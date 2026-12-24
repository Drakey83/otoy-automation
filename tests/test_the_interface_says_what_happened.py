"""The interface says what happened, and retries fairly — the six small truths of 2026-09-11 (§C).

Each of these was a place where the interface asserted something it had not checked, or gave
up on something it had not tried: a thumbnail whose retries were spent by a different picture;
a save button that said Saved over a download that never happened; a Claude page describing a
connection nothing had verified; a count line dividing by the wrong list; a scan bar and a
refusal that a screen reader never heard; and eighty video decoders mounting at once the moment
a card was dragged. Rows C16–C21 in OPEN_DEFECTS.md carry the before/after. Read from the source,
the way every interface suite here does; the built bundle is the same source through the same
compiler.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "frontend", "src")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


def read(rel):
    return io.open(os.path.join(SRC, *rel.split("/")), encoding="utf-8").read()


def code(text):
    """Comments removed, so a check cannot match its own explanation."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"^\s*//.*$", "", text, flags=re.M)


card = code(read("components/QueueCard.tsx"))
dash = code(read("pages/Dashboard.tsx"))
addp = code(read("components/AddModelsPanel.tsx"))
app = code(read("App.tsx"))
switches = code(read("hooks/useClaudeSwitches.ts"))
sched = code(read("components/ScheduleFormModal.tsx"))
runlog = code(read("components/RunLogPanel.tsx"))
savebtn = code(read("components/SaveButton.tsx"))
scanbar = code(read("components/ScanProgressBar.tsx"))

print("1) A THUMBNAIL'S RETRIES BELONG TO THE PICTURE THAT FAILED (C16)")
# One counter served the local still and the remote fallback. The local's three failures were
# the remote's too, so the remote was recorded dead on its first error - in the GPU-restart
# case that motivated retrying at all.
chk("the retry state names the source it counts for",
    "useState<{ src: string | null; n: number }>" in card,
    "a bare number cannot tell one picture's failures from another's")
chk("  and both the retry and the URL ask for THAT source's count",
    card.count("retriesFor(src)") >= 2 and "const retriesFor = " in card,
    "one of them reading the shared count is the old bug by half")
chk("  the remote still carries the retry too",
    "withRetry(resultThumb)" in card,
    "bumping a counter the remote's URL never read refetched nothing")
chk("  and a pending retry dies with the card",
    "useEffect(() => () => window.clearTimeout(retryTimer.current), [])" in card,
    "cards unmount as the grid scrolls; a timer into a gone card is a wasted wake-up")
chk("the command box's answer keeps its own eight seconds",
    "cmdTimer.current = window.setTimeout(() => setCmdSaid(null), 8000)" in addp
    and addp.count("window.clearTimeout(cmdTimer.current)") == 2,
    "two commands inside eight seconds: the first's timer cleared the second's answer")

print("\n2) A DRAG DOES NOT MOUNT EVERY DECODER AT ONCE (C17)")
# The pre-warmed local-clip <video> was gated by windowing alone. Windowing must stop during a
# drag (a native drag cancels when its element leaves the DOM), so a drag mid-run mounted every
# card and every one of ~80 decoders - the documented Out-of-Memory shape.
chk("the pre-warmed video needs the card to be warm",
    re.search(r"isVideoModel && !!localClip && warm && \(", card) is not None,
    "gated on windowing alone, a drag mounts them all")
chk("  and the queue withdraws warmth for the length of a drag",
    "warm={windowing}" in dash and re.search(r"const\s+windowing\s*=\s*!\s*dragging", dash) is not None,
    "the prop exists and nothing passes it")
chk("  the card defaults to warm, so the catalogue and any other caller are unchanged",
    "warm = true" in card, "an undefined prop must not switch every decoder off")

print("\n3) THE CLAUDE PAGE SHOWS THE SERVER'S STATUS, NOT A SENTENCE WRITTEN HERE (C18)")
chk("no fixed connection sentence is handed to the page",
    "is connected on this machine" not in app,
    "the page asserted a connection nothing checked while the sidebar showed the real one")
chk("  the page's status is the switches hook's copy of the server's",
    "...claudeSwitches.claude" in app, "the same object the sidebar row shows")
chk("  which the hook keeps whole from /api/schedules",
    "setClaude(d.claude)" in switches and re.search(r"return \{[^}]*\bclaude\b[^}]*\}", switches) is not None,
    "one boolean of it is not the status")

print("\n4) THE COUNT LINE DIVIDES BY THE LIST IT FILTERS (C19)")
i = sched.index("Showing <span")
line = sched[i:sched.index("\n", sched.index("\n", i) + 1)]
chk("the denominator is the chosen environment's list",
    "{(envModels ?? models).length}" in line, line.strip()[:120])
chk("  and the app's own list is not the denominator anywhere on that line",
    "{models.length}" not in line, "Production chosen from Beta-Prod read 'Showing 1031 of 1103'")

print("\n5) A SAVE THAT FAILED SAYS SO (C20)")
fn = runlog[runlog.index("const downloadWriteup"):]
fn = fn[:fn.index("const downloadLog")]
chk("the write-up download refuses a server error",
    "if (!r.ok) throw" in fn, "fetch resolves on a 500, so the error page was saved as the .txt")
chk("  and swallows nothing", "catch" not in fn,
    "a caught failure reached the button as a success")
chk("the save button has a failed face",
    "shown === 'failed'" in savebtn and "text-warn" in savebtn and ">\n          Failed\n" in savebtn.replace("\r", ""),
    "it said Saved whatever happened")
chk("  shown for exactly as long as Saved is",
    "setTimeout(() => setShown('idle'), 1800)" in savebtn, "a permanent red button is a different mistake")

print("\n6) THE LONG WAITS ARE SAID OUT LOUD (C21)")
chk("the scan bar is a progress bar to a screen reader, in both shapes",
    scanbar.count('role="progressbar"') == 2 and scanbar.count("aria-valuenow=") == 2,
    "the run's status line already speaks; the scan was the other long wait")
chk("  a refused sync is an alert",
    "role={scanRefused ? 'alert' : undefined}" in sched,
    "the refusal was drawn in red and never announced")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
