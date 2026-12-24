"""
Dense frame extractor using imageio + pyav (no ffmpeg/cv2 needed).

Extracts one frame every N seconds from the most recent (or a named) WebM in
run_videos/ into run_frames_dense/ as numbered JPEGs with a timestamp suffix so
each frame's position in the run is obvious when analyzing file-field behavior.

Usage:
  python extract_frames_dense.py [interval_secs] [video_name_substring]
"""
import sys
from pathlib import Path
import imageio.v3 as iio
from PIL import Image

BASE = Path(__file__).parent
VIDEO_DIR = BASE / "run_videos"
FRAME_DIR = BASE / "run_frames_dense"
FRAME_DIR.mkdir(exist_ok=True)


def find_video(name_sub=None):
    vids = sorted(VIDEO_DIR.glob("*.webm"), key=lambda p: p.stat().st_mtime, reverse=True)
    vids = [v for v in vids if v.stat().st_size > 1_000_000]  # skip empty recordings
    if name_sub:
        vids = [v for v in vids if name_sub in v.name] or vids
    if not vids:
        print("No non-empty WebM files found.")
        sys.exit(1)
    return vids[0]


def main():
    interval = float(sys.argv[1]) if len(sys.argv) > 1 else 2.5
    name_sub = sys.argv[2] if len(sys.argv) > 2 else None

    video = find_video(name_sub)
    print(f"Video: {video.name}  ({video.stat().st_size // (1024*1024)} MB)")

    # Clear old frames
    for f in FRAME_DIR.glob("frame_*.jpg"):
        f.unlink()

    meta = iio.immeta(video, plugin="pyav")
    fps = meta.get("fps", 30) or 30
    print(f"fps={fps}  interval={interval}s")

    step = max(1, int(round(fps * interval)))
    saved = 0
    idx = 0
    for i, frame in enumerate(iio.imiter(video, plugin="pyav")):
        if i % step != 0:
            continue
        idx += 1
        t = i / fps
        img = Image.fromarray(frame)
        # Downscale a bit to keep files small but readable
        if img.width > 1600:
            ratio = 1600 / img.width
            img = img.resize((1600, int(img.height * ratio)), Image.LANCZOS)
        out = FRAME_DIR / f"frame_{idx:04d}_t{int(t):04d}s.jpg"
        img.save(out, quality=82)
        saved += 1

    print(f"\nSaved {saved} frames to {FRAME_DIR}")
    frames = sorted(FRAME_DIR.glob("frame_*.jpg"))
    if frames:
        print(f"First: {frames[0].name}   Last: {frames[-1].name}")


if __name__ == "__main__":
    main()
