"""
Overnight Training Orchestrator
================================
Unattended, multi-hour job:
  1. Deep-scan ALL models (auto_trainer.py) — DOM inspection only, no
     generation, no credit spend. Refreshes settings metadata + reclassifies
     profiles from any newly-detected patterns.
  2. Backs up the current active queue, sets every model active, and runs
     the real production automation (otoy_automation.py) across the entire
     catalog once — this is the actual "does it pass" validation, using the
     existing retry/timeout-escalation/diagnosis machinery already built
     into that script. Real credits are spent here (one generation attempt
     per model, plus retries on failure).
  3. Restores the original active queue exactly as it was.
  4. Reads run_log.json + model_hints.json + this run's own console capture
     to build a categorized report — anything that looks like a genuine
     missing-profile / form-mapping gap (not just timing/credits) is written
     up as a QUESTION rather than guessed at, since inventing new per-model
     form-filling code unsupervised risks misfiring against a real account.

No input required once launched. Safe to interrupt (Ctrl+C / kill) — each
stage checkpoints before the next starts, and the active-queue restore runs
in a finally block.
"""
import json, os, subprocess, sys, time, traceback

import environment_config as _env_cfg

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Portable: reuse whatever interpreter launched this script (it needs the same
# environment/site-packages the subprocess scripts do), never a hardcoded path.
PY = sys.executable

DISCOVERED   = os.path.join(BASE_DIR, "models_discovered.json")
REQUIREMENTS = os.path.join(BASE_DIR, "model_requirements.json")
HINTS_FILE   = os.path.join(BASE_DIR, "model_hints.json")
RUN_LOG      = os.path.join(BASE_DIR, "run_log.json")
BACKUP_FILE  = os.path.join(BASE_DIR, "overnight_active_backup.json")
# Logs live under the artifacts root (gitignored), named once in environment_config; only
# the human-facing report stays at the project root where it's easy to find.
LOGS_DIR     = os.path.join(_env_cfg.ARTIFACTS_DIR, "logs")
os.makedirs(LOGS_DIR, exist_ok=True)
LOG_FILE     = os.path.join(LOGS_DIR, "overnight_training_log.txt")
SCAN_LOG     = os.path.join(LOGS_DIR, "overnight_scan_log.txt")
RUN_CONSOLE  = os.path.join(LOGS_DIR, "overnight_run_console.txt")
REPORT_FILE  = os.path.join(BASE_DIR, "overnight_training_report.md")

_log_fh = None


def log(msg):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    if _log_fh:
        _log_fh.write(line + "\n")
        _log_fh.flush()


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def atomic_write(path, data):
    _env_cfg.atomic_write_json(path, data)            # the one writer (E14)


def backup_active():
    data = load_json(DISCOVERED)
    active_names = [m["name"] for m in data["models"] if m.get("active")]
    atomic_write(BACKUP_FILE, {"active": active_names})
    log(f"Backed up {len(active_names)} currently-active models -> {BACKUP_FILE}")
    return active_names


def restore_active():
    if not os.path.exists(BACKUP_FILE):
        log("No backup file found — skipping active-queue restore.")
        return
    backup = load_json(BACKUP_FILE)
    active_set = set(backup["active"])
    data = load_json(DISCOVERED)
    for m in data["models"]:
        m["active"] = m["name"] in active_set
    atomic_write(DISCOVERED, data)
    log(f"Restored original active queue ({len(active_set)} models).")


def set_all_active():
    data = load_json(DISCOVERED)
    for m in data["models"]:
        m["active"] = True
    atomic_write(DISCOVERED, data)
    log(f"Set all {len(data['models'])} models active for the full-catalog validation pass.")


def set_only_active(names):
    wanted = set(names)
    data = load_json(DISCOVERED)
    for m in data["models"]:
        m["active"] = m["name"] in wanted
    atomic_write(DISCOVERED, data)
    log(f"Set only {len(wanted)} models active (scoped re-validation of prior failures).")


def run_deep_scan():
    log("=" * 60)
    log("STAGE 1: Deep-scan ALL models (auto_trainer.py) — no generation, no credit spend")
    log("=" * 60)
    with open(SCAN_LOG, "w", encoding="utf-8") as out:
        proc = subprocess.run(
            [PY, "-X", "utf8", os.path.join(BASE_DIR, "auto_trainer.py")],
            cwd=BASE_DIR, stdout=out, stderr=subprocess.STDOUT,
        )
    log(f"Deep-scan finished with exit code {proc.returncode} — full log: {SCAN_LOG}")
    return proc.returncode


def run_full_validation(only_names=None):
    log("=" * 60)
    log("STAGE 2: Validation run (otoy_automation.py) — real generations")
    log("=" * 60)
    if only_names:
        set_only_active(only_names)
    else:
        set_all_active()
    with open(RUN_CONSOLE, "w", encoding="utf-8") as out:
        proc = subprocess.run(
            [PY, "-X", "utf8", os.path.join(BASE_DIR, "otoy_automation.py")],
            cwd=BASE_DIR, stdout=out, stderr=subprocess.STDOUT,
        )
    log(f"Validation run finished with exit code {proc.returncode} — full console: {RUN_CONSOLE}")
    return proc.returncode


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------

CODE_GAP_MARKERS = (
    "invalid form configuration", "missing value for field",
    "validation failed for field", "server rejected generation",
)
CREDIT_MARKERS = ("insufficient credits", "purchase credits", "credits required")


def classify(error):
    e = (error or "").lower()
    if any(m in e for m in CREDIT_MARKERS):
        return "credits"
    if any(m in e for m in CODE_GAP_MARKERS):
        return "form_gap"
    if "timed out" in e or "timeout" in e:
        return "timeout"
    if "could not click create" in e:
        return "click_timing"
    return "other"


def build_report():
    log("Building final report...")
    lines = []
    lines.append("# Overnight Training Report")
    lines.append("")
    lines.append(f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    scanned_ok = os.path.exists(SCAN_LOG)
    lines.append("## Stage 1 — Deep scan")
    lines.append(f"Full log: `{os.path.basename(SCAN_LOG)}`" if scanned_ok else "Did not run.")
    lines.append("")

    lines.append("## Stage 2 — Full-catalog validation")
    if not os.path.exists(RUN_LOG):
        lines.append("run_log.json not found — validation run may not have completed.")
        lines.append("")
        return "\n".join(lines)

    run_data = load_json(RUN_LOG)
    results = run_data.get("results", {})
    total = len(results)
    succeeded = [n for n, r in results.items() if r.get("status") == "success"]
    failed = {n: r for n, r in results.items() if r.get("status") == "failed"}

    lines.append(f"- Total attempted: **{total}**")
    lines.append(f"- Succeeded: **{len(succeeded)}**")
    lines.append(f"- Failed: **{len(failed)}**")
    lines.append("")

    buckets = {}
    for name, r in failed.items():
        cat = classify(r.get("error"))
        buckets.setdefault(cat, []).append((name, r.get("error")))

    LABELS = {
        "form_gap":    "### Needs a decision — likely missing/incorrect form handling",
        "credits":     "### Credits issue",
        "timeout":     "### Timed out (already auto-escalates next run via model_hints.json)",
        "click_timing": "### Create-button timing (already escalated 5s->12s this session; may self-resolve)",
        "other":       "### Other / unclassified",
    }
    ORDER = ["form_gap", "credits", "timeout", "click_timing", "other"]

    models_data = load_json(DISCOVERED)["models"]
    by_name = {m["name"]: m for m in models_data}

    lines.append("## Questions / items for your review")
    lines.append("")
    any_gap = False
    for cat in ORDER:
        items = buckets.get(cat, [])
        if not items:
            continue
        lines.append(LABELS[cat])
        lines.append("")
        for name, err in items:
            profile = (by_name.get(name) or {}).get("profile", "?")
            mtype = (by_name.get(name) or {}).get("type", "?")
            lines.append(f"- **{name}** (type `{mtype}`, profile `{profile}`)")
            lines.append(f"  - Error: {err}")
            if cat == "form_gap":
                any_gap = True
        lines.append("")

    if any_gap:
        lines.append(
            "> The `form_gap` models above submitted the form but the server rejected it "
            "for a missing/invalid field. These likely need a **dedicated profile function** "
            "written for them (same pattern as `profile_csm_1b`) — I didn't attempt to write "
            "and deploy new per-model form-filling logic unsupervised, since a wrong guess "
            "could misfire against the real account. Settings metadata for each was refreshed "
            "in Stage 1, so the real field labels/options are in `models_discovered.json` "
            "for whoever writes the profile."
        )
        lines.append("")

    return "\n".join(lines)


def main():
    global _log_fh
    _log_fh = open(LOG_FILE, "a", encoding="utf-8")
    skip_scan = "--skip-scan" in sys.argv
    only_names = None
    if "--only" in sys.argv:
        only_path = sys.argv[sys.argv.index("--only") + 1]
        only_names = load_json(only_path)
        log(f"Scoped re-validation: {len(only_names)} models from {only_path}")
    log(f"Overnight training started.{' (skip-scan)' if skip_scan else ''}")
    try:
        backup_active()
        if not skip_scan:
            run_deep_scan()
        else:
            log("Skipping Stage 1 deep-scan — reusing already-reclassified models_discovered.json.")
        run_full_validation(only_names=only_names)
    except Exception:
        log("EXCEPTION during training run:")
        log(traceback.format_exc())
    finally:
        try:
            restore_active()
        except Exception:
            log("EXCEPTION during active-queue restore:")
            log(traceback.format_exc())
        try:
            report = build_report()
            with open(REPORT_FILE, "w", encoding="utf-8") as f:
                f.write(report)
            log(f"Report written -> {REPORT_FILE}")
        except Exception:
            log("EXCEPTION during report build:")
            log(traceback.format_exc())
    log("Overnight training finished.")
    _log_fh.close()


if __name__ == "__main__":
    main()
