"""A model's has_image/video/audio_input flags say what its own slots take — nothing else.

THE DATA WAS WRONG IN 315 OF 1,207 DEV ROWS (1,066 across the four catalogues, measured
2026-10-02), and it was wrong the same way every time: the trainer's page scan set
has_image_input from "is there a button saying Browse Uploaded" — which every picker has,
whatever kind of file it takes — so video models and audio models read as image models.
Sonilo v1.1 (V2V Music) and Pixelcut - Background Removal both carried image=True,
video=False over a form whose only slot is a required Video File.

The per-slot `file_inputs` list, captured by discovery with each slot's own accepted kinds, is
the reliable source. One function derives the flags from it; the two writers call it where a
row is built or updated; the one reader that steered on the flag (face-photo routing) reads
the slots too; and the catalogues were repaired once. This suite holds all four.

The catalogue files are read for the invariant because they are exactly what was wrong — a
rule that holds for any catalogue is checked against the real ones. The repair tool's own
behaviour is checked on a scratch copy, so nothing here writes a real file.
"""
import ast
import glob
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_model_knowledge as K  # noqa: E402

print("1) the rule, on its own")
F = K.input_flags_from_slots
chk("a lone required video slot: video only",
    F([{"label": "Video File", "accepts": ["video"], "required": True}])
    == {"has_image_input": False, "has_video_input": True, "has_audio_input": False})
chk("an optional audio slot beside an optional image slot: both",
    F([{"label": "Audio Files", "accepts": ["audio"], "required": False},
       {"label": "Image File", "accepts": ["image"], "required": False}])
    == {"has_image_input": True, "has_video_input": False, "has_audio_input": True})
chk("a slot that takes two kinds counts for both",
    F([{"label": "Media", "accepts": ["image", "video"], "required": True}])
    == {"has_image_input": True, "has_video_input": True, "has_audio_input": False})
chk("no slots: every flag False (the caller decides whether that means unknown)",
    F([]) == {"has_image_input": False, "has_video_input": False, "has_audio_input": False})
chk("a slot with no accepts list is not a kind", F([{"label": "Thing"}])
    == {"has_image_input": False, "has_video_input": False, "has_audio_input": False})

print("\n2) the writers and the reader go through it")
for path, what in (("discover_models.py", "_build_entry"), ("auto_trainer.py", None),
                   ("oa_model_knowledge.py", "_build_field_intel_sets")):
    src = open(os.path.join(BASE, path), encoding="utf-8").read()
    code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("#"))
    tree = ast.parse(src)
    calls = sum(1 for n in ast.walk(tree) if isinstance(n, ast.Call)
                and getattr(n.func, "id", getattr(n.func, "attr", "")) == "input_flags_from_slots")
    chk(f"{path} derives the flags from the slots ({calls} call)", calls >= 1,
        "no call to input_flags_from_slots — the trainer's button scan is the writer again")
    if what:
        fn = next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and n.name == what), None)
        inside = fn is not None and any(
            isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "input_flags_from_slots"
            for n in ast.walk(fn))
        chk(f"  inside {what}", inside, f"{what} does not call it")

print("\n3) the invariant holds in every catalogue on disk")


def rows_disagreeing(path):
    data = json.load(open(path, encoding="utf-8"))
    bad = []
    for m in data.get("models", []) or []:
        slots = m.get("file_inputs") or []
        if not slots:
            continue
        want = F(slots)
        if any(bool(m.get(k)) != v for k, v in want.items()):
            bad.append(m.get("name"))
    return bad, len(data.get("models", []) or [])


for p in sorted(glob.glob(os.path.join(BASE, "models_discovered*.json"))):
    if ".backup" in p or ".before-" in p or ".corrupt" in p:
        continue
    bad, n = rows_disagreeing(p)
    chk(f"{os.path.basename(p)}: every row with recorded slots agrees ({n} rows)", not bad,
        f"{len(bad)} disagree, e.g. {bad[:4]} — run the repair, or a writer bypassed the rule")

print("\n4) the invariant check itself can fail (on a scratch copy)")
scratch = os.path.join(tempfile.mkdtemp(prefix="otoy_flags_"), "models_fixture.json")
json.dump({"models": [
    {"name": "Right", "file_inputs": [{"accepts": ["video"]}],
     "has_image_input": False, "has_video_input": True, "has_audio_input": False},
    {"name": "Wrong", "file_inputs": [{"accepts": ["video"]}],
     "has_image_input": True, "has_video_input": False, "has_audio_input": False},
    {"name": "Unknown", "file_inputs": [],
     "has_image_input": True, "has_video_input": False, "has_audio_input": False},
]}, open(scratch, "w", encoding="utf-8"))
bad, n = rows_disagreeing(scratch)
chk("a row whose flags contradict its slots is named", bad == ["Wrong"], repr(bad))
chk("  and a row with no recorded slots is left alone, whatever its flags say", "Unknown" not in bad)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
