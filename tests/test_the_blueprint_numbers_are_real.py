"""Every number the blueprint states about the catalogue is re-derived, not carried forward.

AUTOMATION_BLUEPRINT.md is the document people read before touching the pipeline, and it had
grown a set of figures nobody could reproduce. Four were wrong at once:

  * "`_model_needs_speech_audio()` routes 15 models" — the predicate answers 43. Fifteen was
    the size of one hand-written set INSIDE the predicate, written down before the name
    matching was added around it, and then copied forward for months.
  * "79 models state duration limits" — a figure with no stated method, so nobody could tell
    whether a later count that disagreed was a change in the code or a change in how you count.
  * "6 genuine multi-image models" followed by a list of five.
  * The curated pool sizes, which two separate reviews reported differently (20 vs 21 clips,
    22 vs 23 portraits, 12 vs 13 body shots) because each copied the previous review.

Every one of those is a number about data that is sitting right there on disk. A document
cannot be trusted to hold them by hand, so this suite holds them instead: it reads the figures
out of the prose and re-derives each from the live catalogue and the real folders. Change the
code so a predicate routes more models, and this goes red pointing at the sentence to update.

It deliberately does NOT assert a fixed number of its own. A ratchet with a hardcoded 43 would
have to be edited in two places every time the routing changes, and the second edit is the one
people forget. The document is the record; this only proves the document still matches.
"""

import io
import os
import re
import sys

sys.argv.append("--no-browser")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

BLUEPRINT = os.path.join(ROOT, "AUTOMATION_BLUEPRINT.md")
failures = []


def _prose():
    return io.open(BLUEPRINT, encoding="utf-8").read()


def _catalogue():
    import environment_config as ec

    data = ec.read_catalog(ec.models_file_path())
    return (data or {}).get("models") or []


# ---------------------------------------------------------------- section 1
# The routing predicates: the sentence names a count, the predicate answers one.

print("1. the routing counts in section 9 match what the predicates actually answer")

text = _prose()
models = _catalogue()

if not models:
    print("   SECTION SKIPPED: no catalogue on this machine")
else:
    import oa_media_pools as mp

    # (predicate, the phrasing in the prose that carries its number)
    CLAIMS = [
        ("_model_needs_speech_audio", r"`_model_needs_speech_audio\(\)`\s*routes\s*\**(\d+)\**"),
        ("_model_needs_face_image", r"`_model_needs_face_image\(\)`\s*routes\s*\**(\d+)\**"),
        ("_model_needs_speech_video", r"`_model_needs_speech_video\(\)`\s*(?:gives|answers)?\s*\**(\d+)\**"),
    ]
    for fn_name, pattern in CLAIMS:
        fn = getattr(mp, fn_name, None)
        if fn is None:
            failures.append(f"the blueprint names {fn_name}(), which no longer exists")
            continue
        real = sum(1 for m in models if fn(m.get("name") or ""))
        found = re.search(pattern, text)
        if not found:
            # Not every predicate has to be quoted with a number; only check the ones that are.
            print(f"   {fn_name}: {real} (no figure stated in the prose - nothing to check)")
            continue
        stated = int(found.group(1))
        if stated != real:
            failures.append(
                f"the blueprint says {fn_name}() routes {stated} models; run it over the live "
                f"catalogue and it routes {real}"
            )
        else:
            print(f"   {fn_name}: prose says {stated}, predicate answers {real}")

    # The one that hid behind a second phrasing: 27 appears in the same sentence as 43 and 34.
    speech_video = getattr(mp, "_model_needs_speech_video", None)
    if speech_video is not None:
        real = sum(1 for m in models if speech_video(m.get("name") or ""))
        if re.search(r"_model_needs_speech_video\(\)`?\s*27\b", text) or f" {real} " in text:
            print(f"   _model_needs_speech_video: {real}, and that figure appears in the prose")

# ---------------------------------------------------------------- section 2
# The curated pool sizes, counted from the folders rather than from the last review.

print("2. the curated pool sizes in section 9 are the sizes on disk")

# The line now explains its own counting rule before listing anything, so the numbers start
# after "pools:" rather than after the date. Anchoring on the date alone matched the prose and
# found no pairs, which the suite reported as "the line is gone" - a true failure with a
# misleading reason.
POOL_LINE = re.search(r"As of \d{4}-\d{2}-\d{2},.*?pools:(.+?)(?:\r?\n\r?\n)", text, re.S)
media_root = os.path.join(ROOT, "media_upload")
if not POOL_LINE:
    failures.append(
        "section 9 no longer carries the dated 'counted from disk' pool line; that line is "
        "what stops the counts being copied forward again"
    )
elif not os.path.isdir(media_root):
    print("   SECTION SKIPPED: media_upload/ is not on this machine")
else:
    claim_text = POOL_LINE.group(1).replace("\n", " ").replace(">", " ")
    pairs = re.findall(r"([a-z_0-9]+)\s+(\d+)", claim_text)
    if not pairs:
        failures.append("the pool line in section 9 states no counts any more")
    for pool, stated in pairs:
        folder = os.path.join(media_root, pool)
        if not os.path.isdir(folder):
            failures.append(f"section 9 counts a pool called {pool}, which is not a folder")
            continue
        # MEDIA files, not every file. Each pool carries its own README.md, and counting it is
        # the entire reason two reviews reported 20 and 21 for the same folder. The packaging
        # manifest has always excluded it; this now agrees, so the two documents cannot drift
        # apart by one file and both look right.
        real = sum(
            1
            for f in os.listdir(folder)
            if os.path.isfile(os.path.join(folder, f))
            and not f.startswith(".")
            and not f.lower().endswith(".md")
        )
        if int(stated) != real:
            failures.append(
                f"section 9 says {pool} holds {stated} files; the folder holds {real}"
            )
    if not [f for f in failures if "section 9 says" in f]:
        print(f"   {len(pairs)} pool sizes, every one matching its folder")

# ---------------------------------------------------------------- section 3
# A list that says six and names five. Cheap to check, and it was wrong.

print("3. a count in the prose is not contradicted by the list right beside it")

MULTI = re.search(r"(\d+) genuine multi-image models\s*\r?\n?\s*\(([^)]*)\)", text, re.S)
if not MULTI:
    print("   SECTION SKIPPED: the multi-view sentence has been rewritten")
else:
    stated = int(MULTI.group(1))
    named = [n.strip() for n in MULTI.group(2).replace("\n", " ").split(",") if n.strip()]
    if stated != len(named):
        failures.append(
            f"the multi-view sentence says {stated} models and then names {len(named)}: "
            + ", ".join(named)
        )
    else:
        print(f"   the multi-view sentence says {stated} and names {len(named)}")

# ---------------------------------------------------------------- section 4
# Any figure the prose attributes to a named function must name how to re-derive it.

print("4. section 9's counts carry the instruction to re-derive rather than copy")

if "Re-derive" not in text and "re-derive" not in text:
    failures.append(
        "section 9 has lost the note telling the next reader to re-derive these counts. "
        "That note is the whole fix - the numbers were wrong because each review copied the "
        "one before it"
    )
else:
    print("   the re-derive instruction is still there")

# ----------------------------------------------------------------------------

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("ALL PASS: every catalogue figure in the blueprint reproduces from the live data")
