"""
Extract frames from the most recent WebM recording in run_videos/,
then save them as numbered JPEGs in run_frames/ for analysis.
Extracts one frame every 15 seconds.
"""
import subprocess, sys
from pathlib import Path

BASE   = Path(__file__).parent
VIDEO_DIR  = BASE / "run_videos"
FRAME_DIR  = BASE / "run_frames"
FRAME_DIR.mkdir(exist_ok=True)

def find_latest_video():
    vids = sorted(VIDEO_DIR.glob("*.webm"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not vids:
        print("No WebM files found in run_videos/")
        sys.exit(1)
    return vids[0]

def extract_frames(video_path, interval_secs=15):
    # Clear old frames
    for f in FRAME_DIR.glob("frame_*.jpg"):
        f.unlink()

    cmd = [
        "ffmpeg", "-y",
        "-i", str(video_path),
        "-vf", f"fps=1/{interval_secs}",
        "-q:v", "2",
        str(FRAME_DIR / "frame_%04d.jpg"),
    ]
    print(f"Extracting frames from: {video_path.name}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        # Try with Python/OpenCV fallback if ffmpeg not on PATH
        print("ffmpeg failed, trying OpenCV...")
        try:
            import cv2
            cap = cv2.VideoCapture(str(video_path))
            fps = cap.get(cv2.CAP_PROP_FPS) or 30
            step = int(fps * interval_secs)
            frame_n = 0
            saved = 0
            while True:
                ret, frame = cap.read()
                if not ret:
                    break
                if frame_n % step == 0:
                    saved += 1
                    out = FRAME_DIR / f"frame_{saved:04d}.jpg"
                    cv2.imwrite(str(out), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                frame_n += 1
            cap.release()
            print(f"Extracted {saved} frames via OpenCV")
            return saved
        except ImportError:
            print("OpenCV not available either — install ffmpeg or opencv-python")
            sys.exit(1)

    frames = sorted(FRAME_DIR.glob("frame_*.jpg"))
    print(f"Extracted {len(frames)} frames (1 per {interval_secs}s)")
    return len(frames)

if __name__ == "__main__":
    vid = find_latest_video()
    n = extract_frames(vid)
    frames = sorted(FRAME_DIR.glob("frame_*.jpg"))
    print("\nFrames saved to run_frames/:")
    for f in frames:
        print(f"  {f.name}  ({f.stat().st_size // 1024} KB)")
    print(f"\nTotal: {n} frames ready for analysis")
