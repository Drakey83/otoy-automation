"""Nothing slow runs inside the window that records a result's link.

WHAT THIS COST, measured rather than reasoned about. A run before the change: 0 of 67 confirmed
models lost their result link. A run after it: 10 of 92, so eleven percent of successful
generations ended up with no picture, no hover clip and no link to open — while the model itself
had worked perfectly.

THE MECHANISM. When a job is confirmed, a small background task looks up its generation record and
records the link. Caching the picture was added INSIDE that task — and caching means
`page.request.get(url, timeout=120000)`, a download of up to two minutes, on the WATCHER's own
connection, which the queue poll and every other job's lookup share. Six to eight models are in
flight at once. One large download spent that whole window for everybody else.

THE WINDOW HAS SINCE BEEN WIDENED — six tries three seconds apart became twelve that back off,
about 159 seconds — because eighteen seconds missed pictures that were already there. That does
not soften this rule by one bit. The connection is still shared, so a download awaited here still
stalls every other lookup; a longer window simply means a longer stall.

It reads as a site problem: the models succeed, the cards go green, and some of them simply have no
picture. Nothing in the log says a download in one task starved another.

SO THE RULE IS ABOUT THE PATH, NOT THE FUNCTION. Caching a preview is worth doing at generation
time — that is what makes a hover instant — but it must not be awaited by the code whose whole job
is to be quick. It is scheduled, and bounded to one at a time, because eight downloads started
together on one connection is the same jam by a different route.
"""

import ast
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "oa_watcher.py")
failures = []
body = io.open(SRC, encoding="utf-8").read()
tree = ast.parse(body)


def _fn_named(name):
    for n in ast.walk(tree):
        if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name == name:
            return n
    return None


print("1. THE LOOKUP DOES NOT AWAIT THE CACHING")
grab = _fn_named("find_and_record_the_picture")
if grab is None:
    failures.append(
        "find_and_record_the_picture is gone or renamed. It is the lookup this whole suite is "
        "about; this cannot check what it does not recognise"
    )
else:
    src = ast.get_source_segment(body, grab) or ""
    # THE AWAIT IS THE DEFECT, not the call. Scheduling it here is exactly right.
    awaited_cache = re.search(r"await\s+_cache_thumbnail_local\s*\(", src)
    if awaited_cache:
        failures.append(
            "the lookup awaits _cache_thumbnail_local again. That download runs with a 120-second "
            "timeout on the watcher's own connection, which every other job's lookup and the "
            "queue poll share — so one large file stalls the lot"
        )
    else:
        print("   it does not await the preview cache")

    if "_schedule_preview_cache(" not in src:
        failures.append(
            "the lookup no longer schedules a preview at all. That puts the still and the hover "
            "clip back in the end-of-run sweep, so nothing has a local copy while the run is on"
        )
    else:
        print("   and it still schedules one, so previews are ready during the run")

print("2. THE SCHEDULED WORK IS BOUNDED")
sched = _fn_named("_schedule_preview_cache")
if sched is None:
    failures.append("_schedule_preview_cache is gone — there is nothing doing the work off-path")
else:
    src = ast.get_source_segment(body, sched) or ""
    if "_PREVIEW_SLOT" not in src:
        failures.append(
            "the preview work is no longer bounded. Eight models finish within moments of each "
            "other, so eight unbounded downloads start on one connection — the same starvation "
            "arriving by a different route"
        )
    else:
        print("   one at a time, through the semaphore")
    if "create_task" not in src:
        failures.append(
            "the preview work is not scheduled any more, so whoever calls this waits for it — "
            "which is the whole defect"
        )
    else:
        print("   and started as its own task rather than awaited")

print("3. THE LOOKUP IS STILL BOUNDED, and by a schedule rather than a fixed sleep")
# THE WINDOW WAS WIDENED ON PURPOSE, so this section no longer asks for it to be SMALL.
#
# It used to be six tries three seconds apart — eighteen seconds — and that was the argument
# for guarding the path so fiercely. Eighteen seconds turned out to be too few: pictures that
# existed were missed, and the report came in with the generation open on the site. It is now
# twelve tries that back off, about 159 seconds in total.
#
# The rule this suite exists for is UNCHANGED, and widening the window does not soften it: the
# lookup shares one connection with the queue poll and every other job's lookup, so a download
# awaited here still stalls all of them. A longer window makes the stall longer, not shorter.
#
# What is checked now is that the window is still a bounded schedule and not an open loop — a
# lookup that never gives up holds its slot for the whole run.
if grab is not None:
    src = ast.get_source_segment(body, grab) or ""
    waits = re.search(r"_waits\s*=\s*\(([^)]*)\)", src)
    if waits:
        vals = [float(x) for x in waits.group(1).replace(" ", "").split(",") if x]
        budget = sum(vals)
        print(f"   {len(vals)} tries, backing off {vals[0]:g}s to {vals[-1]:g}s"
              f" — about {budget:.0f}s to find a record")
        if budget > 600:
            failures.append(
                f"the lookup can run for {budget:.0f}s. It holds one of the watcher's slots the "
                f"whole time, and a lookup outliving the run is a slot nothing else can use")
        if not re.search(r"for\s+\w+\s+in\s+range\(len\(_waits\)\)", src):
            failures.append(
                "the retry loop no longer walks the schedule, so the bound above is not the "
                "bound that runs")
    else:
        print("   SECTION SKIPPED: the retry shape has changed and cannot be read")

print("4. AND NOTHING ELSE SLOW SNEAKS ONTO THAT PATH")
# The general form. Any await of a known-slow operation inside the lookup is the same bug wearing a
# different name — a mesh capture, a full download, an ffmpeg pass.
if grab is not None:
    src = ast.get_source_segment(body, grab) or ""
    SLOW = ["_cache_thumbnail_local", "page.request.get", "_ffmpeg", "grab_representative_frame",
            "_backfill_all_result_urls"]
    found = [s for s in SLOW if re.search(r"await\s+[\w.]*" + re.escape(s), src)]
    # capture_mesh_thumbnail_now is deliberately excluded and deliberately awaited: a mesh has no
    # picture at all until it is read off the history page, so the card would otherwise show the
    # photo that went IN for the rest of the run. It is bounded by its own lock and one page.
    if found:
        failures.append(
            f"the lookup awaits {found} — slow work is back on the path that every other job's "
            f"lookup and the queue poll share one connection with"
        )
    else:
        print("   no download, ffmpeg pass or sweep is awaited there")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("ALL PASS: recording a result's link cannot be starved by caching its picture")
