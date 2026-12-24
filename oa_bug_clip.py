"""A short clip of the moment a bug happened, small enough to attach to a ticket.

ASKED FOR: "if you could leave a link to a short video of the screen cap of the bug failing, I
dont want the video to be more then 1 min long and it needs to be under 10 megabytes."

WHY THIS IS NOT JUST A FILE PATH. The run already records video — but as ONE continuous file per
browser session. The overnight run of 20 August produced a single 875MB webm, three hours and
seven minutes long. Handing a web team that, with "the bug is somewhere in here", is worse than
handing them nothing: they will not watch it, and the ticket will read as padded.

So a clip is CUT from it: the sixty seconds ending at the moment the model failed, re-encoded to
sit under ten megabytes.

WHERE THE MOMENT COMES FROM. The recording starts when the browser context opens, which is the
run's own start time, and every failure carries a timestamp in the run log. The offset is the
difference. Nothing is guessed and nothing is searched for.

MP4, NOT WEBM, and that is about the person receiving it: a webm will not open in Windows' own
player or preview in most ticket systems, and a clip nobody can play is the same as no clip.

BOUNDED AND SILENT. Cutting costs a few seconds of ffmpeg per bug, runs after the run has
finished, and every failure — no ffmpeg, no video, an unreadable source, a clip that will not
come out small enough — returns None. A report must never be broken by the thing illustrating it.
"""

import os
import re
import subprocess
from datetime import datetime, timedelta

from oa_tools import find_tool

# The two limits, both stated rather than chosen: "not more then 1 min long" and "under 10
# megabytes". Nine is the target rather than ten, because a target hit exactly is a target
# missed half the time — muxing overhead lands on the wrong side of it often enough to matter.
MAX_SECONDS = 60
TARGET_MB = 9

# 720p at sixty seconds inside nine megabytes is about 1.1 Mbps of video. Comfortable for a
# screen recording, which is mostly still: text stays sharp and the motion that matters (a form
# filling in, an error appearing) is slow.
_VIDEO_KBPS = 1100


def _ffmpeg():
    return find_tool("ffmpeg")            # the one shared locator (E12)


# HOW CLOSE TWO RECORDINGS HAVE TO FINISH to count as "the same run". Every page in a browser
# context stops recording when the context closes, so a run's recordings all land within a few
# seconds of each other.
_SAME_RUN_S = 300


def newest_recording(video_dir):
    """The recording of the run's MAIN page, or None.

    BY TIME AND THEN BY LENGTH, and the second half is the fix. A run records every page it
    opens, not one: the automation page, the watcher's hidden page, the tab the mesh renders are
    read from. They all stop when the browser context closes, so they share a modified time to
    the second — and picking "the most recently modified" was then a coin toss between them.
    Measured on the 21 August run: two files, both stamped 18:51, one 292 MB and one 8 MB. The
    8 MB one is a helper tab that was open for a few minutes and shows nothing anyone wants.

    The main page is the one open for the whole run, so among the recordings that finished
    together it is the longest — and file size is a fair stand-in for length at a fixed bitrate,
    without paying for an ffprobe on each.

    Playwright names these by a page hash, so the name carries no ordering at all and nothing
    here can use it.
    """
    try:
        files = [os.path.join(video_dir, f) for f in os.listdir(video_dir)
                 if f.lower().endswith((".webm", ".mp4"))]
        # An empty file is not a recording. Size is not how the run is chosen — that is the
        # modified time below — but a zero-length file would win on length within it.
        files = [f for f in files if os.path.getsize(f) > 4096]
        if not files:
            return None
        latest = max(os.path.getmtime(f) for f in files)
        same_run = [f for f in files if latest - os.path.getmtime(f) <= _SAME_RUN_S]
        return max(same_run, key=os.path.getsize)
    except Exception:
        return None


def gap_seconds(started_at, failed_at):
    """Seconds between two of the run log's "HH:MM:SS" stamps, or a huge number if unreadable.

    USED TO CHOOSE WHICH ATTEMPT TO FILM. A short gap means the settings being filled and the
    refusal are close enough together to sit in one continuous clip — which is the difference
    between a clip that shows the bug and one that shows the app moving on to something else.
    Unreadable counts as "far apart", so a bad stamp can never win the choice.
    """
    def _hms(v):
        m = re.match(r"^(\d{1,2}):(\d{2}):(\d{2})$", str(v or "").strip())
        return None if not m else sum(int(x) * f for x, f in zip(m.groups(), (3600, 60, 1)))
    a, b = _hms(started_at), _hms(failed_at)
    if a is None or b is None:
        return 10 ** 9
    if b < a:                       # crossed midnight
        b += 24 * 3600
    return b - a


def _seconds_into(run_started_iso, failed_at):
    """How far into the recording the failure was, or None if it cannot be worked out.

    failed_at is the run log's own "HH:MM:SS" for that model, which carries no date — so it is
    placed on the run's start date, and rolled forward a day if that would put it BEFORE the
    start. An overnight run crossing midnight is the ordinary case here, not an edge one.
    """
    try:
        start = datetime.fromisoformat(str(run_started_iso))
    except Exception:
        return None
    m = re.match(r"^(\d{1,2}):(\d{2}):(\d{2})$", str(failed_at or "").strip())
    if not m:
        return None
    h, mi, s = (int(x) for x in m.groups())
    when = start.replace(hour=h, minute=mi, second=s, microsecond=0)
    if when < start:
        when += timedelta(days=1)
    secs = (when - start).total_seconds()
    return secs if secs >= 0 else None


# HOW THE MINUTE IS SPENT, and this shape was specified: "the eddited version should include the
# selection part of the automation where all of the setting are selected and then can cutout all
# of the generating/waiting part and just skipp straight to the error code popping up saying that
# it failed."
#
# So two pieces, joined, with the wait between them removed:
#
#   the FILL   from the moment the model's work began — the model being picked, the prompt typed,
#              the settings chosen, the file uploaded. This is the part that shows what was
#              actually submitted, and it is the part a web team needs to judge the ticket.
#   the ERROR  the seconds ending at the failure, where the refusal appears on screen.
#
# The first draft took only the last sixty seconds before the failure, which for a model that sat
# generating for two minutes was sixty seconds of a spinner. Correct to the letter of the earlier
# instruction and useless.
_FILL_SECONDS = 40
_ERROR_SECONDS = 20

# HOW LONG THE CLIP KEEPS ROLLING AFTER THE FAILURE, and three seconds is measured rather than
# picked. Frames were pulled either side of a real failure — OmniPart, 18:09:25 — to see how long
# its refusal is actually on screen:
#
#   at the failure   the row is there in red, with the site's whole message under it
#   two seconds on   another job's row has arrived above it and pushed it off the bottom
#
# So a generous tail does not help here, it LOSES the evidence: the history list keeps growing
# while eight or ten other models are in flight, and the failing row slides off in about two
# seconds. Three keeps the moment and stops before the list scrolls past it.
#
# (The tail was never what was wrong with these clips. What was wrong is above — the attempt and
# the recording were both chosen badly.)
_AFTER_SECONDS = 3


def _extract(exe, src, begin, length, out, kbps):
    """One segment, re-encoded. True if it landed."""
    cmd = [exe, "-y", "-v", "error",
           # -ss BEFORE -i so ffmpeg seeks instead of decoding from the start. On a three-hour
           # source that is the difference between a second and several minutes.
           "-ss", "%.2f" % begin, "-i", src, "-t", "%.2f" % length,
           "-an",
           "-c:v", "libx264", "-preset", "veryfast",
           "-b:v", "%dk" % kbps, "-maxrate", "%dk" % (kbps * 2),
           "-bufsize", "%dk" % (kbps * 4),
           "-pix_fmt", "yuv420p", "-r", "12",
           # A CONSTANT FRAME RATE, and it is not cosmetic. Playwright's webm is variable-rate;
           # concatenating two variable-rate pieces with the stream copy below produces a file
           # whose second half plays at the wrong speed or not at all.
           "-vsync", "cfr",
           "-movflags", "+faststart", out]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 1024
    except Exception:
        return False


def _join(exe, parts, out):
    """Stitch segments without re-encoding them. True if it landed."""
    listing = out + ".txt"
    try:
        with open(listing, "w", encoding="utf-8") as fh:
            for p in parts:
                # The concat demuxer wants forward slashes and quoted paths.
                fh.write("file '%s'\n" % p.replace("\\", "/"))
        r = subprocess.run([exe, "-y", "-v", "error", "-f", "concat", "-safe", "0",
                            "-i", listing, "-c", "copy", "-movflags", "+faststart", out],
                           capture_output=True, text=True, timeout=180,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0 and os.path.exists(out)
    except Exception:
        return False
    finally:
        try:
            os.remove(listing)
        except OSError:
            pass


def clip_for(video_path, run_started_iso, started_at, failed_at, out_dir, label):
    """The fill, then the error, with the wait cut out. Returns a path, or None. Never raises.

    started_at / failed_at are the run log's own "HH:MM:SS" for this model going RUNNING and
    going FAILED. Without the first one there is no way to know where the fill was, so this
    falls back to the minute ending at the failure — worse, but better than nothing.
    """
    exe = _ffmpeg()
    if not exe or not video_path or not os.path.exists(video_path):
        return None
    fail_at = _seconds_into(run_started_iso, failed_at)
    if fail_at is None:
        return None
    fill_at = _seconds_into(run_started_iso, started_at)

    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", str(label or "bug")).strip("-")[:60] or "bug"
    out = os.path.join(out_dir, "clip_%s.mp4" % safe)
    tmp_a = out + ".fill.mp4"
    tmp_b = out + ".error.mp4"
    try:
        os.makedirs(out_dir, exist_ok=True)
        # SHORT ENOUGH TO NOT NEED CUTTING. If the whole model took less than a minute there is
        # no wait worth removing, and one continuous piece is easier to watch than a jump cut.
        if fill_at is not None and 0 <= fail_at - fill_at <= MAX_SECONDS:
            if _extract(exe, video_path, fill_at,
                        min(MAX_SECONDS, fail_at - fill_at + _AFTER_SECONDS), out, _VIDEO_KBPS):
                return _within_size(out)
            return None
        if fill_at is None:
            # No start time recorded: the minute around the failure is all there is to go on,
            # and it ENDS after it rather than on it — see _AFTER_SECONDS.
            if _extract(exe, video_path, max(0.0, fail_at - MAX_SECONDS + _AFTER_SECONDS),
                        MAX_SECONDS, out, _VIDEO_KBPS):
                return _within_size(out)
            return None
        ok_a = _extract(exe, video_path, fill_at, _FILL_SECONDS, tmp_a, _VIDEO_KBPS)
        ok_b = _extract(exe, video_path,
                        max(fill_at, fail_at - _ERROR_SECONDS + _AFTER_SECONDS),
                        _ERROR_SECONDS, tmp_b, _VIDEO_KBPS)
        if ok_a and ok_b and _join(exe, [tmp_a, tmp_b], out):
            return _within_size(out)
        # ONE HALF IS STILL WORTH HAVING. The error is the more useful of the two on its own.
        for part, keep in ((tmp_b, ok_b), (tmp_a, ok_a)):
            if keep:
                try:
                    os.replace(part, out)
                    return _within_size(out)
                except OSError:
                    pass
        return None
    except Exception:
        return None
    finally:
        for p in (tmp_a, tmp_b):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass


def _within_size(path):
    """The path if it is under the promised size, else None — after one attempt to shrink it.

    THE LIMIT IS A PROMISE, so it is measured rather than assumed: a busy minute can overshoot a
    bitrate target. If a second pass at half the rate still misses, the clip is dropped, because
    a ticket carrying an attachment the ticket system refuses is worse than one carrying none.
    """
    try:
        if os.path.getsize(path) <= TARGET_MB * 1024 * 1024:
            return path
        exe = _ffmpeg()
        smaller = path + ".small.mp4"
        if exe and _extract(exe, path, 0, MAX_SECONDS, smaller, _VIDEO_KBPS // 2):
            if os.path.getsize(smaller) <= TARGET_MB * 1024 * 1024:
                os.replace(smaller, path)
                return path
            os.remove(smaller)
        os.remove(path)
        return None
    except Exception:
        return None
