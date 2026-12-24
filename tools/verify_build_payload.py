"""Verify an assembled installer payload before it is wrapped into an installer.

WHY THIS EXISTS. The check this replaces lived in build_windows.bat and asked the wrong
question in three ways:

  * It listed SIX media pools by hand. The run engine reads ELEVEN. The five it never
    looked at — frame_pairs, images_body, images_garment, images_product, images_sketch —
    could ship empty and the build would call itself a success. Each missing pool breaks a
    whole class of model at runtime, which is the exact failure the check was added to stop.
  * It asked "does this folder contain at least one file of ANY kind". A pool holding only
    its README passed. reference_images passes on the strength of its instructions file even
    with all ten angle sets empty, which is the default state of a fresh clone.
  * It only looked at the top level, so a pool whose files live in per-set subfolders
    (frame_pairs, reference_images) was judged on its loose files alone.

The pool list is now READ OUT OF THE APP'S OWN SOURCE rather than repeated here, so it
cannot fall behind a rename — and if the names in the source stop matching what this expects,
that is itself a failure rather than a silently empty check.

Usage:  python -X utf8 tools/verify_build_payload.py <payload-dir> [--source <repo-dir>]
Exit 0 = payload is good. Exit 1 = do not ship it; the reason is printed.
"""
import os
import re
import sys

# Extensions that are actual upload material. Anything else in a pool — READMEs, notes,
# stray .DS_Store — is not something the automation can hand to a form.
MEDIA_EXT = {
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif",
    ".mp4", ".mov", ".webm", ".mkv", ".avi",
    ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus",
    ".glb", ".gltf", ".obj", ".fbx", ".ply", ".stl",
}

# Scratch caches the app writes for itself. Present in a working copy, must never ship.
NOT_PAYLOAD = {"_trimmed"}

# The pools this script expects to find named in the source. A mismatch means someone
# renamed a pool (or added one) — which must fail loudly here rather than produce a check
# that quietly verifies nothing.
EXPECTED_POOLS = {
    "audio", "audio_speech", "frame_pairs", "images", "images_body", "images_face",
    "images_garment", "images_product", "images_sketch", "videos", "videos_speech",
    # Sung tracks — music WITH vocals, which is a different thing again from clean speech.
    # Minimax Music asks for one outright ("a reference song, should contain music and
    # vocals") and was handed spoken word every run, because that is all the pool held.
    "Songs",
}

# Data files the app cannot sensibly start without. models_discovered.json is the MASTER
# catalog: discover_models.py checks a model against it to decide whether an expensive
# per-model scan is needed, and run_scan_pipeline.py reads it to rebuild the requirements
# cheat sheet. Ship without it and a fresh install re-scans every model on every
# environment, and the cheat-sheet rebuild fails on every discovery run while reporting
# success — which is why that file sat frozen for months.
REQUIRED_DATA = [
    "models_discovered.json",
    "models_discovered_dev.json",
    "models_discovered_betaprod.json",
    "models_discovered_prod.json",
    "environments.json",
    "model_requirements.json",
]

failures = []
notes = []


def fail(msg):
    failures.append(msg)
    print(f"  FAIL  {msg}")


def note(msg):
    notes.append(msg)
    print(f"  note  {msg}")


def ok(msg):
    print(f"  OK    {msg}")


def pools_from_source(source_dir):
    """The media pool names the run engine actually reads, taken from its own source.

    Reads EVERY engine file, not just otoy_automation.py. The pools moved to
    oa_media_pools.py when the engine was split, and looking in one file found one pool out of
    eleven — which would have passed a build shipping almost no upload media at all, since a
    pool nobody names is a pool nobody checks. Globbing the engine's own files means the next
    move needs no edit here.
    """
    found = set()
    for name in sorted(os.listdir(source_dir)):
        if name != "otoy_automation.py" and not name.startswith("oa_"):
            continue
        if not name.endswith(".py"):
            continue
        with open(os.path.join(source_dir, name), encoding="utf-8", errors="replace") as f:
            found |= set(re.findall(r'_MEDIA_DIR,\s*"([A-Za-z0-9_]+)"', f.read()))
    return {p for p in found if p not in NOT_PAYLOAD}


def count_media(root):
    """Real upload files under `root`, at any depth."""
    n = 0
    for _dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            if os.path.splitext(fn)[1].lower() in MEDIA_EXT:
                n += 1
    return n


def main():
    args = [a for a in sys.argv[1:]]
    if not args:
        print("usage: verify_build_payload.py <payload-dir> [--source <repo-dir>]")
        return 2
    payload = os.path.abspath(args[0])
    source = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    if "--source" in args:
        source = os.path.abspath(args[args.index("--source") + 1])

    print(f"Verifying payload: {payload}")
    print(f"Pool list read from: the engine files under {source}")
    print()

    if not os.path.isdir(payload):
        fail(f"payload directory does not exist: {payload}")
        return 1

    # ---- the pool list itself -------------------------------------------------------
    try:
        pools = pools_from_source(source)
    except Exception as e:
        fail(f"could not read the pool list out of the engine files ({e}) — refusing to "
             f"verify nothing")
        return 1

    if not pools:
        fail("found no media pools named in any engine file — the pattern this reads has "
             "changed, so this check would verify nothing")
        return 1

    missing_names = EXPECTED_POOLS - pools
    extra_names = pools - EXPECTED_POOLS
    if missing_names:
        fail(f"the app no longer reads these pools: {sorted(missing_names)} — if a pool was "
             f"renamed or removed, update EXPECTED_POOLS in this file deliberately")
    if extra_names:
        fail(f"the app reads pools this check did not know about: {sorted(extra_names)} — add "
             f"them to EXPECTED_POOLS so they are verified from now on")
    if not missing_names and not extra_names:
        ok(f"{len(pools)} media pools named in the source, all accounted for")

    # ---- each pool has real material ------------------------------------------------
    print()
    for pool in sorted(pools):
        d = os.path.join(payload, "media_upload", pool)
        if not os.path.isdir(d):
            fail(f"media_upload/{pool} is missing from the payload")
            continue
        n = count_media(d)
        if n == 0:
            fail(f"media_upload/{pool} contains no usable upload files (a README alone is "
                 f"not material)")
        else:
            ok(f"media_upload/{pool}: {n} file(s)")
            if n < 4:
                note(f"media_upload/{pool} only has {n} file(s) — thin, but shipping")

    # ---- reference images: per-set, not just the top level ---------------------------
    print()
    ref = os.path.join(payload, "reference_images")
    if not os.path.isdir(ref):
        fail("reference_images is missing from the payload")
    else:
        sets = [d for d in sorted(os.listdir(ref)) if os.path.isdir(os.path.join(ref, d))]
        total = count_media(ref)
        if total == 0:
            fail("reference_images contains no images at all (its README does not count)")
        else:
            empty = [s for s in sets if count_media(os.path.join(ref, s)) == 0]
            if empty:
                fail(f"these reference_images sets are empty: {empty}")
            else:
                ok(f"reference_images: {total} image(s) across {len(sets)} set(s)")

    # ---- scratch caches must not ship ------------------------------------------------
    print()
    for junk in sorted(NOT_PAYLOAD):
        d = os.path.join(payload, "media_upload", junk)
        if os.path.isdir(d):
            fail(f"media_upload/{junk} is a working-copy scratch cache and must not ship")
    if not any(os.path.isdir(os.path.join(payload, "media_upload", j)) for j in NOT_PAYLOAD):
        ok("no scratch caches in the payload")

    # ---- required data files ---------------------------------------------------------
    print()
    for name in REQUIRED_DATA:
        p = os.path.join(payload, name)
        if not os.path.exists(p):
            fail(f"{name} is missing from the payload")
        elif os.path.getsize(p) < 2:
            fail(f"{name} is present but empty")
        else:
            ok(f"{name}: {os.path.getsize(p) // 1024} KB")

    print()
    if failures:
        print(f"PAYLOAD REJECTED — {len(failures)} problem(s). Do not ship this build.")
        return 1
    print(f"PAYLOAD OK{f' ({len(notes)} note(s))' if notes else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
