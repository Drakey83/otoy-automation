"""A file WE build has to be in a format the model will take.

Everything the automation produced with ffmpeg came out as .mp3 or .mp4 regardless of what
the slot accepted. That is invisible until a model rejects the format we normally send —
and then it is the worst kind of bug, because the rejection IS learned (see
_allowed_exts_for), the eligible set narrows to, say, wav only... and the trim wrote an
.mp3 anyway. Same rejection, every attempt, for as long as the model had attempts. The
learning existed and could not take effect on any model whose fix needed a different
container, which is precisely the case it was built for.

Two halves to it, both here:

  * A clip we TRIM to fit a duration must land in an accepted format.
  * A format the pool does not hold at all (there is not one .wav recording in it) used to
    return nothing, so the narrowing the model had just taught us guaranteed a miss. Now a
    pool file is converted — ffmpeg is already here for the trimming.

The default path is asserted UNCHANGED: a model that has rejected nothing still gets mp3
and mp4 exactly as before, so this cannot quietly re-encode the whole catalog.
"""
import io
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


sys.argv.append("--no-browser")
import otoy_automation as oa
# _TRIMMED_DIR is DEFINED in oa_media_pools and only re-exported by the engine, and the two
# functions that write trimmed files read it in THAT module. Setting oa._TRIMMED_DIR rebinds
# the engine's copy only: the writers never saw it, so every trimmed file this suite made
# went into the REAL media_upload/_trimmed — a folder that must never be written to by a
# test. Worse, the converter skips its work when the output already exists, so on the second
# run three of the checks below passed on the FIRST run's debris instead of on anything this
# suite produced. Redirect on the owner.
import oa_media_pools as _mp

print("1) the format we write follows what the slot accepts")
cases = [
    ("audio", None,             "mp3", "no constraint -> unchanged, this is the common path"),
    ("audio", {"mp3", "wav"},   "mp3", "mp3 is still preferred when it is allowed"),
    ("audio", {"wav"},          "wav", "THE BUG: wav-only used to still get an mp3"),
    ("audio", {"flac"},        "flac", ""),
    ("audio", {"m4a"},          "m4a", ""),
    ("audio", {"aiff"},         "mp3", "nothing we can encode -> fall back, never crash"),
    ("video", None,             "mp4", "no constraint -> unchanged"),
    ("video", {"webm"},        "webm", ""),
    ("video", {"mov"},          "mov", ""),
]
for mtype, allowed, want, why in cases:
    got, args = oa._writable_format(mtype, allowed)
    chk(f"{mtype} {sorted(allowed) if allowed else '(any)'} -> .{want}", got == want,
        f"got .{got}" + (f" — {why}" if why else ""))
    chk(f"  and it carries encoder settings for .{want}", bool(args) or want in ("png", "jpg"),
        f"args={args}")

print("\n2) BEHAVIOUR — a trimmed clip really comes out in the accepted format")
src_pool = os.path.join(BASE, "media_upload", "audio")
if not os.path.isdir(src_pool):
    src_pool = os.path.join(BASE, "media_upload")
sources = []
for root, _dirs, names in os.walk(src_pool):
    sources += [os.path.join(root, n) for n in names if n.lower().endswith(".mp3")]
    if sources:
        break
chk("there is a real audio source to work from", bool(sources), src_pool)

if sources:
    tmp = tempfile.mkdtemp(prefix="otoy_fmt_")
    _real_trimmed = _mp._TRIMMED_DIR
    _real_model = oa.RUN.model_name
    _real_learned = dict(oa._LEARNED_FORMATS)
    try:
        # Never write into the real media pool — redirected on the OWNING module.
        _mp._TRIMMED_DIR = os.path.join(tmp, "_trimmed")
        pool = os.path.join(tmp, "pool")
        os.makedirs(pool)
        shutil.copy2(sources[0], os.path.join(pool, "voice_one.mp3"))
        files = ["voice_one.mp3"]

        # The redirect must be PROVEN, not assumed — this suite passed for weeks while
        # writing to the real folder, because a redirect that misses looks exactly like one
        # that works. An empty temp dir also means the converter cannot skip its work.
        _before = set(os.listdir(_real_trimmed)) if os.path.isdir(_real_trimmed) else set()
        got = oa._media_fitting_duration(pool, files, "audio", 3.0, 4.0, allowed={"wav"})
        chk("the trimmed file landed in the temp dir, not the real media pool",
            bool(got) and os.path.abspath(got).startswith(os.path.abspath(tmp)), got)
        chk("a wav-only model gets a .wav", bool(got) and got.lower().endswith(".wav"), got)
        chk("and the file is really there", bool(got) and os.path.exists(got))
        if got and os.path.exists(got):
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name",
                 "-of", "default=noprint_wrappers=1:nokey=1", got],
                capture_output=True, text=True, timeout=30)
            chk("the contents are genuinely PCM wav, not an mp3 with the wrong name",
                "pcm" in (probe.stdout or "").lower(), probe.stdout.strip())
            dur = oa._media_duration(got)
            chk("and it is inside the length the model asked for",
                dur is not None and 3.0 <= dur <= 4.0, f"{dur}s")

        got_default = oa._media_fitting_duration(pool, files, "audio", 3.0, 4.0)
        chk("with no constraint it is still an mp3 — no behaviour change",
            bool(got_default) and got_default.lower().endswith(".mp3"), got_default)

        print("\n3) BEHAVIOUR — a required format the pool does not hold is produced, not skipped")
        oa.RUN.model_name = "Format Fussy Model [T2A]"
        oa._LEARNED_FORMATS[oa.RUN.model_name] = {"audio": ["wav"]}
        picked = oa._pick_local_media(pool, oa._AUDIO_EXTS, media_type="audio")
        chk("a pick is returned even though there is no .wav in the pool", bool(picked),
            "returning nothing here is what made the learned constraint useless")
        chk("and it is the format the model demanded",
            bool(picked) and picked.lower().endswith(".wav"), picked)

        oa._LEARNED_FORMATS[oa.RUN.model_name] = {"audio": ["aiff"]}
        picked2 = oa._pick_local_media(pool, oa._AUDIO_EXTS, media_type="audio")
        chk("a format nothing can write falls back rather than failing", bool(picked2), picked2)

        print("\n3b) a format the SAFE POOL SET excludes is still honoured")
        # _VIDEO_EXTS is deliberately only mp4/mov, so a model whose own rejection named
        # webm used to intersect that to nothing, fall back, and be re-sent the very format
        # it had just refused — for every attempt it had.
        vpool = os.path.join(tmp, "vpool")
        os.makedirs(vpool)
        vsrc = None
        for root, _d, names in os.walk(os.path.join(BASE, "media_upload")):
            for n in names:
                if n.lower().endswith(".mp4"):
                    vsrc = os.path.join(root, n)
                    break
            if vsrc:
                break
        chk("there is a real video source to work from", bool(vsrc))
        if vsrc:
            shutil.copy2(vsrc, os.path.join(vpool, "clip_one.mp4"))
            oa.RUN.model_name = "Webm Only Model [V2V]"
            oa._LEARNED_FORMATS[oa.RUN.model_name] = {"video": ["webm"]}
            chk("the learned format survives an empty intersection",
                oa._allowed_exts_for(oa.RUN.model_name, "video", oa._VIDEO_EXTS) == {"webm"},
                oa._allowed_exts_for(oa.RUN.model_name, "video", oa._VIDEO_EXTS))
            vgot = oa._pick_local_media(vpool, oa._VIDEO_EXTS, media_type="video")
            chk("and a .webm is actually produced",
                bool(vgot) and vgot.lower().endswith(".webm"), vgot)
            oa._LEARNED_FORMATS.pop(oa.RUN.model_name, None)
            oa.RUN.model_name = "Format Fussy Model [T2A]"

        oa._LEARNED_FORMATS.pop(oa.RUN.model_name, None)
        plain = oa._pick_local_media(pool, oa._AUDIO_EXTS, media_type="audio")
        chk("an unconstrained model still gets the pool file untouched",
            bool(plain) and plain.lower().endswith(".mp3"), plain)
        _after = set(os.listdir(_real_trimmed)) if os.path.isdir(_real_trimmed) else set()
        chk("the real media pool is untouched by this suite", _before == _after,
            f"created in media_upload/_trimmed: {sorted(_after - _before)} — curated data "
            f"a test must never write to")
    finally:
        _mp._TRIMMED_DIR = _real_trimmed
        oa.RUN.model_name = _real_model
        oa._LEARNED_FORMATS.clear()
        oa._LEARNED_FORMATS.update(_real_learned)
        shutil.rmtree(tmp, ignore_errors=True)

print("\n4) there is only ONE place that decides an output format")
# The codec table lives with the media pools — deciding what file to send and shaping it into
# an acceptable format is one subject, and it moved as one.
src = io.open(os.path.join(BASE, "oa_media_pools.py"), encoding="utf-8").read()
body = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
chk("the codec table is the single source", body.count("_FFMPEG_WRITE = {") == 1)
chk("nothing hard-codes an mp3 encoder outside it",
    body.count("libmp3lame") == 1, "a second copy is how the two drifted in the first place")
chk("nor an h264 one outside it", body.count("libx264") == 3,
    "three: mp4, mov and mkv rows of the table itself")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
