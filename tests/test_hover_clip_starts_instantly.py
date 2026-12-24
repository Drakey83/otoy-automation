"""The hover clip is small enough to start playing at once.

THIS BUG CAME BACK, which is the whole reason the file exists. Reported the first time as "the
video files take a few seconds to start playing in the queue card, this used to start instantly",
fixed by keeping a local copy beside the still instead of streaming a signed remote url — and
reported again, in the same words, after a real run.

THE SECOND TIME IT WAS NOT THE DOWNLOAD. Measured against that run's own cache: the whole 9 MB
comes off localhost in 12-76 ms, so the file was already arriving practically instantly. The
delay was the DECODER. The clip is made with a stream copy — cheap, no re-encode, just the first
six seconds of the original packets rewrapped — and the originals are 2560x1440 at 13 Mbit/s. So
hovering a 196-pixel card asked the browser to stand up a 1440p decoder and chew through a
13 Mbit stream before it could show one frame.

The size ceiling that decided whether to keep the copy was 12 MB, generous enough that a
full-resolution copy always fit, so the scale-to-512 fallback underneath it never ran once.

WHAT IS ASSERTED, and why it is the size and not the timing. Decode latency cannot be measured
without a browser and would be a flaky number if it could. What can be measured exactly is the
thing that causes it: the pixels and the bytes the browser is handed for a card 196 pixels wide.
A clip that is small and small-resolution starts at once; that is the property, and it holds on
any machine.

THE CHEAP PATH IS STILL THERE and is checked too — a result that is ALREADY small is copied
without re-encoding, which is what kept this affordable during a run in the first place. A fix
that re-encoded everything would be a different regression.
"""
import asyncio
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


if not shutil.which("ffmpeg"):
    print("SUITE SKIPPED — ffmpeg is not on PATH — the hover clip cannot be built without it")
    sys.exit(0)

import oa_dashboard as D                                              # noqa: E402


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height", "-of", "csv=p=0", path],
                       capture_output=True, text=True, timeout=60)
    try:
        w, h = (int(x) for x in r.stdout.strip().split(",")[:2])
        return w, h
    except ValueError:
        return 0, 0


def make_source(folder, size, bitrate, seconds=8):
    p = os.path.join(folder, f"src_{size}_{bitrate}.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"testsrc2=size={size}:rate=30", "-t", str(seconds),
                    "-c:v", "libx264", "-preset", "veryfast", "-b:v", bitrate,
                    "-pix_fmt", "yuv420p", p], capture_output=True, timeout=600)
    return p


tmp = tempfile.mkdtemp(prefix="otoy_clip_")
try:
    print("1) A BIG RESULT IS SCALED DOWN, NOT COPIED WHOLE")
    # The shape a real video result has, and the exact one that was 9 MB in the reported run.
    big = make_source(tmp, "2560x1440", "13M")
    out = os.path.join(tmp, "big_clip.mp4")
    made = asyncio.run(D.remux_preview_clip(big, out, 180))
    chk(f"a clip was produced from a {os.path.getsize(big) / 1024 / 1024:.1f} MB 1440p source",
        made and os.path.exists(out))
    if made:
        kb = os.path.getsize(out) / 1024
        w, h = probe(out)
        chk(f"  it is {kb:.0f} KB, not megabytes", kb <= 1200,
            "the browser has to read all of this before the first frame; at 9 MB and 1440p "
            "that is the second of delay people report")
        chk(f"  and {w}x{h}, sized for a card rather than for a monitor", 0 < w <= 512,
            f"{w}x{h} — a 196-pixel card does not need a 1440p decoder stood up for it")

    print("\n2) A SMALL RESULT IS STILL COPIED, NOT RE-ENCODED")
    # The cheap path is why this is affordable during a run at all. Re-encoding everything would
    # be a different regression, so the fix must not have quietly become "always re-encode".
    small = make_source(tmp, "480x270", "300k")
    out2 = os.path.join(tmp, "small_clip.mp4")
    made2 = asyncio.run(D.remux_preview_clip(small, out2, 180))
    chk("a small source also produces a clip", made2 and os.path.exists(out2))
    if made2:
        w2, h2 = probe(out2)
        chk(f"  it kept its own {w2}x{h2} rather than being re-encoded", (w2, h2) == (480, 270),
            f"got {w2}x{h2} — a copy costs nothing and a re-encode costs a second per result")

    print("\n3) THE CEILING THAT DECIDES IS TIGHT ENOUGH TO MATTER")
    # The regression was entirely this number: at 12 MB a full-resolution copy always fit, so the
    # scale-down beneath it never ran. Read from the module so it cannot drift back on its own.
    cap = getattr(D, "_CLIP_COPY_MAX_BYTES", None)
    chk(f"a copy is only kept when it is under {(cap or 0) / 1024 / 1024:.1f} MB",
        isinstance(cap, int) and cap <= 2_000_000,
        f"{cap} — this is the number that came loose; above about 2 MB a 1440p copy fits again "
        f"and the scale-down stops happening")
    chk("  and the backstop for the re-encode is still generous",
        getattr(D, "_CLIP_MAX_BYTES", 0) >= cap,
        "the re-encode must not be judged by the copy's ceiling, or an awkward clip is dropped "
        "entirely and the card goes back to streaming the remote url")

    print("\n4) FFMPEG IS FOUND WITHOUT A CALLER HAVING TO ARRANGE IT")
    # Every check above was impossible until this was true: the path was resolved in one place
    # far from here, so calling the clip maker directly handed None to the process launcher and
    # raised a TypeError from inside asyncio that mentions neither ffmpeg nor clips. Code that
    # cannot be called on its own is code that does not get tested, which is how this shipped
    # twice.
    D._FFMPEG_PATH = None
    out3 = os.path.join(tmp, "cold.mp4")
    cold = asyncio.run(D.remux_preview_clip(small, out3, 180))
    chk("the clip maker works from a cold start", cold and os.path.exists(out3),
        "it should look ffmpeg up itself rather than trusting somebody else to have done it")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
