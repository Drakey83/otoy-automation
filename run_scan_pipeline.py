#!/usr/bin/env python3
"""
Full scan pipeline — runs without user interaction:

  Phase 1: Wait for any currently-running scan to finish
  Phase 2: Re-scan all upload-type models (I2I/I2V/V2V/A2A/I23D) with file-clearing
           so Browse buttons + Required markers are correctly captured
  Phase 3: Build model_requirements.json — the smart list of every model's
           settings, required fields, and UI options

Run this instead of scan_models.py when you want the full pipeline unattended.
"""

import subprocess
import sys
import time
import json
from pathlib import Path

import environment_config as _env_cfg

BASE_DIR    = Path(__file__).parent
LOG_FILE    = BASE_DIR / "model_scan.log"
OUTPUT_FILE = BASE_DIR / "model_scan_results.json"
MODELS_FILE = BASE_DIR / "models_discovered.json"
REQ_FILE    = BASE_DIR / "model_requirements.json"

PYTHON = sys.executable



# Text the scan picks up that is never a real button: placeholder rows, and the fallback
# sentences a browser renders inside a <video> tag it cannot play. Module level because
# they are constants — they were being rebuilt on every loop iteration and captured by a
# closure defined inside it, which is legal here only by accident of them never varying.
BUTTON_GARBAGE = {
    "", "Item #1", "Item #2", "Item #3", "Item #4",
}
BUTTON_GARBAGE_PATTERNS = [
    "does not support", "browser", "video tag",
]

def tail_log(n=3):
    try:
        lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
        return "\n".join(lines[-n:])
    except Exception:
        return ""


def first_scan_complete():
    """Returns True if model_scan_results.json has all 917+ models."""
    try:
        results = json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))
        data = json.loads(MODELS_FILE.read_text(encoding="utf-8"))
        total = len(data.get("models", []))
        done = len(results)
        return done >= total * 0.99  # 99% threshold (some may be skipped)
    except Exception:
        return False


def wait_for_first_scan(check_interval=5):
    print("Phase 1 — Waiting for first-pass scan to complete...")
    dots = 0
    while not first_scan_complete():
        try:
            results = json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))
            done = len(results)
        except Exception:
            done = 0
        print(f"  [{time.strftime('%H:%M:%S')}] {done}/917 scanned so far...", flush=True)
        time.sleep(check_interval)
        dots += 1
        if dots > 600:  # 50 minutes max wait
            print("  TIMEOUT: first scan taking too long, proceeding anyway")
            break
    print("  First-pass scan complete!")


def run_second_pass():
    print("\nPhase 2 — Re-scanning upload models with file clearing (Browse + Required)...")
    result = subprocess.run(
        [PYTHON, str(BASE_DIR / "scan_models.py"), "--rescan-uploaded"],
        cwd=str(BASE_DIR)
    )
    if result.returncode != 0:
        print(f"  WARNING: second-pass scan exited with code {result.returncode}")
    else:
        print("  Second-pass scan complete!")


def _adapt_discovered(m):
    """Map a models_discovered.json entry (the button-driven Update All/New
    catalog) into the flat scan shape build_requirements() was written for
    (fileInputs / sidebarButtons / sliders / …). This lets the proven build logic
    below run UNCHANGED against the new catalog instead of the old scan_models.py
    output (model_scan_results.json), which the button flow never produces."""
    settings = m.get("settings", []) or []
    sidebar, sliders, toggles, numbers = [], [], [], []
    for s in settings:
        st = s.get("type")
        if st in ("button_group", "combobox", "select", "toggle_group", "radio_group"):
            for opt in s.get("options", []) or []:
                if opt:
                    sidebar.append({"text": opt})
        elif st == "slider":
            sliders.append({"label": s.get("label", ""), "min": s.get("min", 0),
                            "max": s.get("max", 1), "step": s.get("step", 1),
                            "current": s.get("current", s.get("default", 0))})
        elif st == "toggle":
            toggles.append({"label": s.get("label", ""), "checked": bool(s.get("checked", False))})
        elif st == "number":
            numbers.append({"label": s.get("label", ""), "min": s.get("min", ""), "max": s.get("max", "")})

    # Upload slots: prefer the full captured list; fall back to required_fields'
    # file controls, then the has_* capability flags, so upload models always get
    # at least one slot rather than being left with none.
    file_inputs = list(m.get("file_inputs", []) or [])
    if not file_inputs:
        for rf in m.get("required_fields", []) or []:
            if rf.get("control") == "file":
                lbl = (rf.get("label", "") or "").lower()
                acc = (["image"] if "image" in lbl else
                       ["video"] if "video" in lbl else
                       ["audio"] if ("audio" in lbl or "speech" in lbl or "voice" in lbl) else [])
                file_inputs.append({"label": rf.get("label", ""), "required": True,
                                    "accepts": acc, "accept_attr": ""})
    if not file_inputs:
        for flag, media in (("has_image_input", "image"), ("has_video_input", "video"),
                            ("has_audio_input", "audio")):
            if m.get(flag):
                file_inputs.append({"label": "", "required": False, "accepts": [media], "accept_attr": ""})

    return {
        "type": m.get("type", "T2I"),
        "url_path": m.get("url_path", ""),
        "profile": m.get("profile", ""),
        "active": m.get("active", False),
        "hasTextPrompt": m.get("has_prompt", False),
        "fileInputs": file_inputs,
        "browseButtons": [],
        "requiredSections": [],
        "sidebarButtons": sidebar,
        "sliders": sliders,
        "toggles": toggles,
        "numberInputs": numbers,
        "scan_status": "ok",
        "scanned_at": m.get("discovered_at", ""),
    }


def _load_catalog_for_requirements():
    """The model catalog to rebuild the cheat sheet from, and where it came from.

    THE MASTER FILE IS NOT ALWAYS THERE. models_discovered.json is deliberately absent from
    version control, and until now it was also absent from the installer — so on every
    installed copy this step raised, printed one line, and returned as though it had
    succeeded. Unconditional, invisible, and the reason the cheat sheet stayed frozen for
    months on any machine that had not run a full scan itself.

    The per-environment catalogs hold the same per-model profile data and DO ship, so they
    are a genuine fallback rather than a guess. Only when nothing at all can be read is
    there really nothing to do — and that is worth saying loudly.

    Returns (models, source_name) with models empty if nothing was readable.
    """
    candidates = [MODELS_FILE] + [
        BASE_DIR / f"models_discovered_{env}.json" for env in ("dev", "betaprod", "prod")
    ]
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        models = data.get("models") or []
        if models:
            return models, path.name
    return [], None


def build_requirements():
    print("\nPhase 3 — Building model_requirements.json...")
    models, source = _load_catalog_for_requirements()
    if not models:
        # LOUD, because silence here is what hid this for months. Every catalog unreadable
        # means the install is already broken, so there is no case where quietly carrying on
        # is the kind thing to do.
        print("  ERROR: no model catalog could be read — tried models_discovered.json and all "
              "three per-environment catalogs. The cheat sheet has NOT been rebuilt.")
        return
    if source != MODELS_FILE.name:
        print(f"  note: {MODELS_FILE.name} was unusable — built from {source} instead.")
    else:
        print(f"  reading {source}: {len(models)} model(s)")

    # Load the existing cheat sheet and MERGE onto it: overwrite only the models
    # present in this fresh catalog, so a model that failed to scan this pass keeps
    # whatever entry it already had (never wiped), and manually-fixed slots are
    # preserved below.
    existing_req = {}
    if REQ_FILE.exists():
        try:
            existing_req = json.loads(REQ_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    requirements = dict(existing_req) if isinstance(existing_req, dict) else {}

    for model_info in models:
        name = model_info.get("name")
        if not name:
            continue
        # Feed the proven build logic the same flat shape it was written for.
        scan = _adapt_discovered(model_info)
        model_type = scan.get("type") or model_info.get("type", "T2I")

        # File upload slots
        file_slots = []
        for fi in scan.get("fileInputs", []):
            slot = {
                "label": fi.get("label") or _infer_label(fi, model_type),
                "required": fi.get("required", False),
                "accepts": fi.get("accepts", ["image"]),
                "accept_attr": fi.get("accept_attr", ""),
            }
            file_slots.append(slot)

        # If browseButtons gives better required info (field was cleared), merge it
        browse_btns = scan.get("browseButtons", [])
        for i, bb in enumerate(browse_btns):
            if i < len(file_slots):
                if bb.get("required"):
                    file_slots[i]["required"] = True
                if bb.get("label") and not file_slots[i].get("label"):
                    file_slots[i]["label"] = bb["label"]

        # Required sections (from the red "Required" label)
        required_sections = scan.get("requiredSections", [])
        # Mark file slots required if their section label matches
        for slot in file_slots:
            lbl = (slot.get("label") or "").lower()
            for rs in required_sections:
                if rs and lbl and (lbl in rs.lower() or rs.lower() in lbl):
                    slot["required"] = True

        # Merge scan buttons + discovered settings — filter garbage text
        def _clean_btn(text):
            t = (text or "").strip()
            if t in BUTTON_GARBAGE:
                return None
            for pat in BUTTON_GARBAGE_PATTERNS:
                if pat.lower() in t.lower():
                    return None
            return t

        sidebar_buttons = [
            _clean_btn(b["text"]) for b in scan.get("sidebarButtons", [])
            if b.get("text") and _clean_btn(b["text"])
        ]

        # Slider label cleanup — "Slider thumb 1" is useless; look in discovered_settings for real labels
        discovered_settings = model_info.get("settings", [])
        disc_sliders = [s for s in discovered_settings if s.get("type") == "slider"]
        raw_sliders = scan.get("sliders", [])
        sliders = []
        for i, s in enumerate(raw_sliders):
            lbl = s.get("label", "")
            # If label is generic, try to find it from discovered settings
            if not lbl or "Slider thumb" in lbl or lbl == "0" or lbl == "1":
                if i < len(disc_sliders):
                    lbl = disc_sliders[i].get("label", "") or lbl
            sliders.append({**s, "label": lbl})

        toggles = scan.get("toggles", [])
        number_inputs = scan.get("numberInputs", [])

        requirements[name] = {
            "name": name,
            "type": model_type,
            "url_path": scan.get("url_path", model_info.get("url_path", "")),
            "profile": scan.get("profile", model_info.get("profile", "")),
            "active": scan.get("active", model_info.get("active", False)),
            "has_text_prompt": scan.get("hasTextPrompt", model_type in ("T2I", "T2V", "T2A", "I2I", "I2V")),

            # File upload requirements
            "file_slots": file_slots,
            "file_slot_count": len(file_slots),
            "required_sections": required_sections,

            # UI controls found in sidebar
            "sidebar_buttons": sidebar_buttons,
            "sliders": [
                {
                    "label": s.get("label", ""),
                    "min": _to_float(s.get("min", 0)),
                    "max": _to_float(s.get("max", 1)),
                    "step": _to_float(s.get("step", 1)),
                    "default": _to_float(s.get("current", 0)),
                }
                for s in sliders
            ],
            "toggles": [{"label": t.get("label", ""), "default": t.get("checked", False)} for t in toggles],
            "number_inputs": [
                {"label": n.get("label", ""), "min": n.get("min", ""), "max": n.get("max", "")}
                for n in number_inputs
            ],

            # Deep scan settings from auto_trainer (button groups, comboboxes, etc.)
            "discovered_settings": discovered_settings,

            # Scan metadata
            "scan_status": scan.get("scan_status", "ok"),
            "scanned_at": scan.get("scanned_at", ""),
        }

        # Preserve manually-fixed file_slots — scanner misses audio/special inputs
        old = existing_req.get(name, {})
        if old.get("manually_fixed"):
            requirements[name]["file_slots"]      = old["file_slots"]
            requirements[name]["file_slot_count"] = old["file_slot_count"]
            requirements[name]["manually_fixed"]  = True

    # WRITE-THEN-RENAME, like every other save in this project. This was a plain truncating
    # write of a 3.8 MB file — the cheat-sheet the run engine reads to know what every model
    # needs. Anything that interrupts it (Cancel, the app closing, the machine sleeping) left it
    # half-written, and every reader swallows a parse error and degrades to an empty sheet, so
    # the damage would have presented as "the app has forgotten what models need" rather than as
    # a corrupt file. There is no backup.
    _env_cfg.atomic_write_json(REQ_FILE, requirements)
    print(f"  Wrote {len(requirements)} models to {REQ_FILE.name}")

    # Print summary stats
    has_uploads = sum(1 for r in requirements.values() if r["file_slot_count"] > 0)
    has_required = sum(1 for r in requirements.values()
                      if any(s.get("required") for s in r.get("file_slots", [])))
    has_prompt = sum(1 for r in requirements.values() if r["has_text_prompt"])
    has_sliders = sum(1 for r in requirements.values() if r["sliders"])
    has_buttons = sum(1 for r in requirements.values() if r["sidebar_buttons"])

    print(f"\n  Summary of {len(requirements)} models:")
    print(f"    With text prompt:      {has_prompt}")
    print(f"    With file upload:      {has_uploads}")
    print(f"    With required uploads: {has_required}")
    print(f"    With sliders:          {has_sliders}")
    print(f"    With sidebar buttons:  {has_buttons}")
    print("\n  model_requirements.json ready!")


def _infer_label(fi, model_type):
    accepts = fi.get("accepts", [])
    if "image" in accepts:
        return "Image Files"
    if "video" in accepts:
        return "Video Files"
    if "audio" in accepts:
        return "Audio Files"
    if model_type in ("I2I", "I2V", "I23D"):
        return "Image Files"
    if model_type in ("V2V",):
        return "Video Files"
    if model_type in ("A2A",):
        return "Audio Files"
    return ""


def _to_float(val):
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-wait", action="store_true", help="Skip waiting for first scan")
    parser.add_argument("--skip-rescan", action="store_true", help="Skip second-pass rescan")
    parser.add_argument("--requirements-only", action="store_true", help="Only build model_requirements.json")
    args = parser.parse_args()

    if args.requirements_only:
        build_requirements()
    else:
        if not args.skip_wait:
            wait_for_first_scan()
        if not args.skip_rescan:
            run_second_pass()
        build_requirements()

    print("\nDone!")
