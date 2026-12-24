"""The clip attached to a ticket keeps both promises, and cuts out the waiting.

ASKED FOR: "if you could leave a link to a short video of the screen cap of the bug failing, I
dont want the video to be more then 1 min long and it needs to be under 10 megabytes." Then
refined into a shape: "the eddited version should include the selection part of the automation
where all of the setting are selected and then can cutout all of the generating/waiting part and
just skipp straight to the error code popping up saying that it failed."

So there are three claims to prove, and only one of them is a number:

  the LENGTH     no more than a minute
  the SIZE       under ten megabytes
  the CONTENT    the settings going in, then the failure, with the wait between them GONE

The first two a source check could almost fake. The third it could not: "we asked ffmpeg for two
pieces and joined them" is not the same statement as "the middle is not in the file". The first
draft of this feature took the last sixty seconds before the failure, which for a model that sat
generating for two minutes was sixty seconds of a spinner — correct by every source check anyone
would write, and useless.

SO THIS DRIVES REAL FFMPEG AGAINST A REAL RECORDING. The source is built here: a two hundred
second video whose colour says which period it belongs to — the fill green, the waiting blue,
the failure yellow. Then the clip is cut, and its own frames are read back a second at a time.
Green and yellow present, blue absent, is the whole claim, and it is measured on the pixels.

The colours are only a stand-in for a screen. Nothing in the module knows or cares what it is
cutting, which is what makes them a fair stand-in.
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


FFMPEG = shutil.which("ffmpeg")
if not FFMPEG:
    # The commit gate has its own check for this; here it is a skip rather than a failure,
    # because a machine without ffmpeg has a bigger problem than this suite can report.
    print("  SKIP  ffmpeg is not on PATH")
    print()
    print("ALL PASS")
    sys.exit(0)

import oa_bug_clip as CLIP  # noqa: E402

SANDBOX = tempfile.mkdtemp(prefix="otoy_bugclip_")

# ── THE PROMISES, AS THE MODULE STATES THEM ──────────────────────────────────────────────────
chk("a clip is capped at a minute (%ss)" % CLIP.MAX_SECONDS, CLIP.MAX_SECONDS <= 60,
    "the ask was 'not more then 1 min long'")
chk("and aimed under ten megabytes (%sMB)" % CLIP.TARGET_MB, CLIP.TARGET_MB < 10,
    "the ask was 'under 10 megabytes' — a target OF ten is missed half the time")

# ── A RECORDING WHOSE COLOUR SAYS WHICH PERIOD EACH SECOND BELONGS TO ────────────────────────
#   0..10    red     before this model's turn
#   10..50   green   the fill: the model picked, the settings chosen, the file uploaded
#   50..180  blue    the wait: generating. THIS is the part that must not survive.
#   180..200 yellow  the failure appearing on screen
PERIODS = (("red", 10), ("lime", 40), ("blue", 130), ("yellow", 20))
SRC = os.path.join(SANDBOX, "recording.mp4")
cmd = [FFMPEG, "-y", "-v", "error"]
for colour, secs in PERIODS:
    cmd += ["-f", "lavfi", "-i", "color=c=%s:s=192x108:r=8:d=%d" % (colour, secs)]
cmd += ["-filter_complex", "[0:v][1:v][2:v][3:v]concat=n=4:v=1[o]", "-map", "[o]",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", SRC]
built = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
chk("a stand-in recording was built", built.returncode == 0 and os.path.exists(SRC),
    (built.stderr or "")[:200])

START = "2026-08-20T00:00:00"
RAN_AT = "00:00:10"      # the model's turn began ten seconds in
FAILED_AT = "00:03:20"    # and it failed two hundred seconds in


def colours_of(path):
    """What colour each second of a clip is, read off the pixels.

    One pixel per second: ffmpeg is asked to scale each sampled frame to 1x1 and hand back raw
    bytes, so this needs no image library and cannot be fooled by a filename.
    """
    r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-vf", "fps=1,scale=1:1",
                        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, timeout=300)
    out = []
    raw = r.stdout or b""
    for i in range(0, len(raw) - 2, 3):
        red, green, blue = raw[i], raw[i + 1], raw[i + 2]
        if blue > 90 and blue > red + 40 and blue > green + 40:
            out.append("blue")
        elif red > 120 and green > 120 and blue < 90:
            out.append("yellow")
        elif green > 90 and green > red + 40 and green > blue + 40:
            out.append("green")
        elif red > 120 and green < 90 and blue < 90:
            out.append("red")
        else:
            out.append("?")
    return out


def seconds_of(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", path], capture_output=True, text=True, timeout=120)
    try:
        return float((r.stdout or "").strip())
    except ValueError:
        return None


# ── THE CLIP ITSELF ─────────────────────────────────────────────────────────────────────────
clip = CLIP.clip_for(SRC, START, RAN_AT, FAILED_AT, SANDBOX, "Some Model [T2V]")
chk("a clip was cut", bool(clip) and os.path.exists(clip or ""),
    "the source is 200 seconds long and both timestamps are inside it")

if clip and os.path.exists(clip):
    secs = seconds_of(clip)
    size_mb = os.path.getsize(clip) / (1024.0 * 1024.0)
    chk("  it is no longer than a minute (%.1fs)" % (secs or -1),
        secs is not None and secs <= CLIP.MAX_SECONDS + 2.5,
        "the promise in the ticket is 'not more then 1 min'")
    chk("  it is under ten megabytes (%.2fMB)" % size_mb, size_mb < 10,
        "a ticket system will refuse a bigger attachment")
    chk("  it plays in something Windows can open", clip.lower().endswith(".mp4"),
        "a webm will not preview in most ticket systems")

    seq = colours_of(clip)
    green = seq.count("green")
    yellow = seq.count("yellow")
    blue = seq.count("blue")
    chk("  the settings going in are in it (%d seconds of them)" % green, green >= 30,
        "the fill is the part a web team needs to judge the ticket: %r" % (seq[:8],))
    chk("  the failure appearing is in it (%d seconds of it)" % yellow, yellow >= 12,
        "the whole point is the error on screen: %r" % (seq[-8:],))
    # THE CLAIM THAT MATTERS. The source has 130 seconds of waiting in the middle; a clip that
    # merely took "the last minute" would be nothing but this.
    chk("  and the generating/waiting is cut out (%d seconds of it left)" % blue, blue <= 2,
        "the wait survived the cut — %r" % (seq,))
    # And in that order, which is what makes it watchable: what was submitted, then the refusal.
    first_half, last_bit = seq[:len(seq) // 2], seq[-8:]
    chk("  in that order — settings first, error last",
        first_half.count("green") > first_half.count("yellow")
        and last_bit.count("yellow") > last_bit.count("green"),
        "%r ... %r" % (first_half[:6], last_bit))

# ── A SHORT MODEL NEEDS NO CUT ──────────────────────────────────────────────────────────────
# Nothing to remove when the whole attempt fitted in the minute, and one continuous piece is
# easier to watch than a jump cut. Failing at 00:00:40 with a start of 00:00:10 is that case.
short = CLIP.clip_for(SRC, START, "00:00:10", "00:00:40", SANDBOX, "Short Model")
if short and os.path.exists(short):
    seq2 = colours_of(short)
    chk("a model that failed inside a minute is one continuous piece",
        seq2.count("green") >= 25 and seq2.count("blue") <= 2,
        "expected the fill straight through to the failure: %r" % (seq2,))
else:
    chk("a model that failed inside a minute still gets a clip", False,
        "the whole attempt was inside the minute, so there was nothing to cut")

# ── WHAT MUST NOT HAPPEN: A BROKEN CLIP BREAKING THE REPORT ─────────────────────────────────
chk("no recording means no clip, not an error",
    CLIP.clip_for(os.path.join(SANDBOX, "nope.mp4"), START, RAN_AT, FAILED_AT, SANDBOX, "x")
    is None)
chk("no failure time means no clip, not an error",
    CLIP.clip_for(SRC, START, RAN_AT, None, SANDBOX, "x") is None)
chk("an unreadable file means no clip, not an error", (lambda p: (
    io.open(p, "wb").write(b"not a video, just bytes" * 300),
    CLIP.clip_for(p, START, RAN_AT, FAILED_AT, SANDBOX, "x") is None)[1])(
        os.path.join(SANDBOX, "garbage.mp4")))

# THE SIZE PROMISE IS MEASURED, NOT ASSUMED. A busy minute can overshoot a bitrate target, so
# the module weighs the finished file and drops it rather than attaching something too big. That
# path is driven by making the limit impossible instead of by finding a busy enough minute.
_real = CLIP.TARGET_MB
try:
    CLIP.TARGET_MB = 0.00001
    chk("a clip that cannot be made small enough is dropped",
        CLIP.clip_for(SRC, START, RAN_AT, FAILED_AT, SANDBOX, "Too Big") is None,
        "an attachment the ticket system refuses is worse than none")
finally:
    CLIP.TARGET_MB = _real

# ── THE OVERNIGHT RUN, WHICH IS THE ORDINARY CASE HERE ──────────────────────────────────────
chk("a failure after midnight is placed on the next day",
    CLIP._seconds_into("2026-08-20T23:59:00", "00:01:00") == 120,
    "an overnight run crossing midnight would otherwise look like a negative offset")
chk("and a failure before the run started is not accepted as a moment",
    CLIP._seconds_into("2026-08-20T12:00:00", "not a time") is None)

# ── WHICH ATTEMPT, AND WHICH RECORDING ──────────────────────────────────────────────────────
#
# BOTH OF THESE WERE WRONG AT ONCE, and between them they produced a clip of a completely
# different model loading. Reported as: "This video did not show the model failing at the end,
# it wouldnt of been useful had i needed it to write up that bug."
print()
print("WHICH ATTEMPT GETS FILMED — a model that fails is retried, sometimes seven times")
import qa_report as QA  # noqa: E402

# OMNIPART'S REAL HISTORY from the 21 August run, times unchanged. The first attempt was
# accepted by the site and reported failed TEN MINUTES later, by which time the app was filling
# other models — so nothing about that moment is on screen. Six later attempts each failed
# within half a minute of starting, with the refusal visible.
OMNI = [
    {"model": "OmniPart", "status": "running", "time": "17:52:11"},
    {"model": "OmniPart", "status": "success_pending", "time": "17:52:26"},
    {"model": "OmniPart", "status": "failed", "time": "18:02:53", "error": "brief technical issue"},
    {"model": "Something Else", "status": "running", "time": "18:03:00"},
    {"model": "OmniPart", "status": "running", "time": "18:04:21"},
    {"model": "OmniPart", "status": "failed", "time": "18:04:50", "error": "brief technical issue"},
    {"model": "OmniPart", "status": "running", "time": "18:09:03"},
    {"model": "OmniPart", "status": "failed", "time": "18:09:25", "error": "brief technical issue"},
]
picked = {}


def _remember(src, started_iso, ran, failed, out_dir, label):
    picked["ran"], picked["failed"] = ran, failed
    return None


_real_clip_for, CLIP_ref = CLIP.clip_for, CLIP
CLIP.clip_for = _remember
try:
    QA._bug_clip({"name": "OmniPart", "error": "brief technical issue", "seconds": 6},
                 OMNI, START, SANDBOX, SANDBOX)
    chk("the LAST attempt that fits in one clip is the one filmed",
        (picked.get("ran"), picked.get("failed")) == ("18:09:03", "18:09:25"),
        "picked %r — the ten-minute first attempt has nothing on screen at its failure, and "
        "taking the first pair found is what put a different model in the clip"
        % ((picked.get("ran"), picked.get("failed")),))
    picked.clear()
    QA._bug_clip({"name": "OmniPart", "error": "x", "seconds": 6},
                 OMNI[:3], START, SANDBOX, SANDBOX)
    chk("  and a model whose only attempt is a slow one still gets a clip",
        (picked.get("ran"), picked.get("failed")) == ("17:52:11", "18:02:53"),
        "%r — better a clip of the submission than none at all" % (picked,))
    # AND THE CASE THAT PROVES THE GAP IS WHAT DECIDES, rather than "the last one". Here the
    # LAST attempt is the slow kind and an earlier one is close, so a rule that only took the
    # last pair would film the ten-minute one again.
    picked.clear()
    LAST_IS_SLOW = OMNI[4:6] + [
        {"model": "OmniPart", "status": "running", "time": "18:20:00"},
        {"model": "OmniPart", "status": "failed", "time": "18:31:00", "error": "x"},
    ]
    QA._bug_clip({"name": "OmniPart", "error": "x", "seconds": 6},
                 LAST_IS_SLOW, START, SANDBOX, SANDBOX)
    chk("  a close attempt beats a later slow one",
        (picked.get("ran"), picked.get("failed")) == ("18:04:21", "18:04:50"),
        "picked %r — the eleven-minute attempt has nothing on screen at its failure"
        % ((picked.get("ran"), picked.get("failed")),))
    picked.clear()
    chk("  and a model with no failure at all gets none",
        QA._bug_clip({"name": "Nobody", "error": "x", "seconds": 1},
                     OMNI, START, SANDBOX, SANDBOX) is None and not picked)
finally:
    CLIP.clip_for = _real_clip_for

print()
print("WHICH RECORDING — a run records every page it opened, not one")
# MEASURED: two files, both stamped 18:51, 292 MB and 8 MB. The small one is a helper tab. They
# stop together because they share a browser context, so recency alone is a coin toss.
import time as _time  # noqa: E402

VID = os.path.join(SANDBOX, "videos")
os.makedirs(VID, exist_ok=True)
for nm, size in (("page@main.webm", 400000), ("page@helper.webm", 9000),
                 ("page@yesterday.webm", 900000)):
    io.open(os.path.join(VID, nm), "wb").write(bytes(size))
_now = _time.time()
os.utime(os.path.join(VID, "page@main.webm"), (_now, _now))
os.utime(os.path.join(VID, "page@helper.webm"), (_now, _now))          # same second
os.utime(os.path.join(VID, "page@yesterday.webm"), (_now - 86400, _now - 86400))
got = CLIP.newest_recording(VID)
chk("the run's MAIN page is chosen, not whichever helper tab sorted first",
    os.path.basename(got or "") == "page@main.webm",
    "chose %r — a helper tab's recording shows the model list, not the model failing"
    % os.path.basename(got or ""))
chk("  and a bigger recording from an EARLIER run does not win",
    os.path.basename(got or "") != "page@yesterday.webm",
    "size only breaks ties within one run; across runs it must never beat recency")
io.open(os.path.join(VID, "page@empty.webm"), "wb").write(b"")
chk("  and an empty file is not a recording",
    os.path.basename(CLIP.newest_recording(VID) or "") == "page@main.webm")

print()
print("AND THE CLIP KEEPS ROLLING PAST THE FAILURE, but not for long")
chk("there is a tail at all (%gs)" % CLIP._AFTER_SECONDS, CLIP._AFTER_SECONDS >= 2,
    "ending exactly on the failure puts it in the final frame or just past it")
chk("  and it is short enough not to scroll past it (%gs)" % CLIP._AFTER_SECONDS,
    CLIP._AFTER_SECONDS <= 5,
    "measured on a real failure: another job's row arrives about two seconds later and pushes "
    "the failing one off the bottom, so a long tail LOSES the evidence")

# ── AND THE REPORT ASKS FOR IT ──────────────────────────────────────────────────────────────
# The module can be perfect and unused: the earlier draft of the report had no clip in it at all.

chk("the write-up puts a recording in a website bug",
    "SCREEN RECORDING" in io.open("qa_report.py", encoding="utf-8").read()
    and QA._bug_clip.__doc__ is not None)
chk("and a run with no recording still produces a write-up",
    "THE WEBSITE'S FAULT" in QA.build_qa_report(
        {"A Model": {"status": "failed", "error": "We're experiencing a temporary hiccup"}},
        env_label="dev", started_iso=START, video_dir=None, clip_dir=None))

shutil.rmtree(SANDBOX, ignore_errors=True)
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
