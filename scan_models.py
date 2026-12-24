#!/usr/bin/env python3
"""
Smart scan of ALL models in models_discovered.json on dev.example.com.

For each model:
  - Selects it via the model picker
  - Clears all populated file fields (so Browse buttons + Required markers are visible)
  - Waits reliably for the sidebar to fully render
  - Extracts ONLY sidebar elements (not gallery/nav)
  - Detects file inputs via input[type="file"] (reliable) + Browse buttons
  - Captures section labels, Required markers, sliders, button groups, toggles

Usage:
  python scan_models.py                  # scan all, resume from checkpoint
  python scan_models.py --rescan-uploaded  # re-scan only upload-type models (clears their checkpoint entry)
  python scan_models.py --rescan-all     # clear all checkpoints and scan from scratch

Saves to model_scan_results.json with checkpointing (safe to interrupt/resume).
"""

import browser_session as _bsess
import asyncio
import json
import environment_config as _env_cfg
import sys
from datetime import datetime
from pathlib import Path

from playwright.async_api import async_playwright
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
from login_overlay import wait_until_signed_in

# ─── Paths ───────────────────────────────────────────────────────────────────

BASE_DIR    = Path(__file__).parent
MODELS_FILE = BASE_DIR / "models_discovered.json"
OUTPUT_FILE = BASE_DIR / "model_scan_results.json"
LOG_FILE    = BASE_DIR / "model_scan.log"
PROFILE_DIR = BASE_DIR / "browser_profile"
CREDS_FILE  = BASE_DIR / "credentials.json"
# DEV, DELIBERATELY, whatever environment is active — see the identical note in auto_trainer.
# Dev has every model as soon as it is released and is the source of truth for the catalog;
# Production only carries models already tested and judged working. This scanner writes the
# master field/requirements reference, so it must read the environment that has everything.
# Confirmed by the project owner on 2026-08-12 after an audit flagged it as a possible defect.
BASE_URL    = "https://dev.example.com"

MODEL_BTN   = ('button[aria-label*="Selected model"], '
               'button[aria-label*="Click to change"]')

# Model types that have file upload slots
UPLOAD_TYPES = {"I2I", "I2V", "V2V", "A2A", "I23D"}

# ─── Logging ─────────────────────────────────────────────────────────────────

_log_fh = None

def log(msg):
    ts = datetime.now().strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    if _log_fh:
        _log_fh.write(line + "\n")
        _log_fh.flush()

# ─── Checkpoint ───────────────────────────────────────────────────────────────

def load_results():
    if OUTPUT_FILE.exists():
        try:
            return json.loads(OUTPUT_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

def save_results(results):
    # ATOMIC. This is the CHECKPOINT for a scan that takes hours and is saved after every
    # model, so it is written hundreds of times per run — and Path.write_text truncates the
    # real file first, meaning at any of those moments a Cancel, a closed app, or a sleeping
    # machine leaves it empty. load_results() swallows the parse error and returns {}, so the
    # damage presents as "the scan started over from nothing" rather than as a corrupt file.
    #
    # It also hid from the atomic-write guard, which looked for open(..., 'w') and never saw
    # a pathlib write. The guard checks both shapes now.
    _env_cfg.atomic_write_json(OUTPUT_FILE, results)

# ─── Model selection ──────────────────────────────────────────────────────────

from oa_slot_boundary import with_slot_stop
from oa_navigation import select_model_for_a_scan as select_model


# ─── Clear file fields ────────────────────────────────────────────────────────

CLEAR_JS = with_slot_stop("""() => {
    VIS_DECL
    const rs = document.querySelector('input[placeholder*="Search prompts"]');
    let resultsPanel = null;
    if (rs) {
        let p = rs.parentElement;
        for (let i = 0; i < 12 && p && p !== document.body; i++) {
            const r = p.getBoundingClientRect();
            if (r.height > 400 && r.width < window.innerWidth * 0.75) { resultsPanel = p; break; }
            p = p.parentElement;
        }
    }
    const EXCL = 'nav,header,[role="navigation"],[role="dialog"],[role="combobox"]';
    const excluded = el => !!(el.closest(EXCL) || (resultsPanel && resultsPanel.contains(el)));

    const isClearBtn = b => {
        if (!vis(b) || excluded(b)) return false;
        const lbl = (b.getAttribute('aria-label') || '').toLowerCase();
        if (/\\b(help|info|navigation|menu|credits|signed|grid|list|add)\\b/.test(lbl)) return false;
        const r = b.getBoundingClientRect();
        if (r.x > window.innerWidth * 0.45) return false;
        if (r.x < 0) return false;
        const cls = (typeof b.className === 'string' ? b.className : '').toLowerCase();
        if (/\\b(remove|delete|dismiss)\\b/.test(lbl + ' ' + cls)) return true;
        const t = (b.textContent || '').trim();
        return (t === '' || t === '×' || t === '✕' || t === 'X' || t.length <= 2) &&
               !!b.querySelector('svg');
    };

    const clearBtns = Array.from(document.querySelectorAll('button')).filter(isClearBtn);
    if (!clearBtns.length) return null;
    const r = clearBtns[0].getBoundingClientRect();
    return {x: r.left + r.width/2, y: r.top + r.height/2};
}""")

async def clear_file_fields(page, max_rounds=12):
    """Clear all populated file fields. Returns count of fields cleared."""
    total = 0
    last_coord = None
    for _ in range(max_rounds):
        try:
            coord = await page.evaluate(CLEAR_JS)
            if not coord:
                break
            key = (round(coord['x']), round(coord['y']))
            if key == last_coord:
                break
            last_coord = key
            await page.mouse.click(coord['x'], coord['y'])
            await page.wait_for_timeout(300)
            total += 1
        except Exception:
            break
    return total

# ─── Sidebar wait ─────────────────────────────────────────────────────────────

async def wait_for_sidebar(page, model_name, timeout_ms=4000):
    """Poll until the sidebar reflects the selected model."""
    polls = timeout_ms // 150
    for _ in range(polls):
        ready = await page.evaluate(f"""() => {{
            const name = {repr(model_name)};
            const cbs = Array.from(document.querySelectorAll(
                '[aria-label*="Selected model"],[aria-label*="Click to change"]'));
            if (cbs.some(cb => (cb.getAttribute('aria-label') || '').includes(name))) return 'combobox';
            if (document.querySelector('input[type="file"]')) return 'file-input';
            if (document.querySelector('textarea')) return 'textarea';
            return null;
        }}""")
        if ready:
            return ready
        await page.wait_for_timeout(150)
    return "timeout"

async def wait_for_browse_buttons(page, timeout_ms=3000):
    """After clearing, wait until Browse buttons appear (empty upload slots rendered)."""
    polls = timeout_ms // 200
    for _ in range(polls):
        count = await page.evaluate(with_slot_stop("""() =>
            Array.from(document.querySelectorAll('button'))
                .filter(b => VISIBLE(b) && b.textContent.includes('Browse Uploaded Files'))
                .length
        """))
        if count > 0:
            return count
        await page.wait_for_timeout(200)
    return 0

# ─── Field extraction ─────────────────────────────────────────────────────────

SCAN_JS = with_slot_stop("""() => {
    VIS_DECL
    const short = (s, n) => (s || '').trim().slice(0, n);

    // ── Find the sidebar ──────────────────────────────────────────────────
    const modelCb = document.querySelector(
        'button[aria-label*="Selected model"], button[aria-label*="Click to change"]');
    let sidebar = null;
    if (modelCb) {
        let p = modelCb.parentElement;
        for (let i = 0; i < 15 && p && p !== document.body; i++) {
            const r = p.getBoundingClientRect();
            if (r.width > 0 && r.width < window.innerWidth * 0.65 && r.height > 300) {
                sidebar = p;
                break;
            }
            p = p.parentElement;
        }
    }
    const root = sidebar || document.body;

    // ── File inputs with full context ──────────────────────────────────────
    const fileInputs = Array.from(document.querySelectorAll('input[type="file"]'))
        .map((inp, idx) => {
            const acc = inp.getAttribute('accept') || '';
            const accepts = [];
            if (/image|jpg|jpeg|png|webp|gif/i.test(acc)) accepts.push('image');
            if (/video|mp4|webm|mov|avi/i.test(acc)) accepts.push('video');
            if (/audio|mp3|wav|flac|m4a|ogg|aiff/i.test(acc)) accepts.push('audio');

            let label = '', required = false;
            let p = inp.parentElement;
            for (let i = 0; i < 20 && p && p !== document.body; i++) {
                const children = Array.from(p.querySelectorAll('*'))
                    .filter(el => el.children.length === 0);

                if (!required && children.some(el => el.textContent.trim() === 'Required'))
                    required = true;

                if (!label) {
                    const lbl = children.find(el => {
                        const t = el.textContent.trim();
                        return /^(image files?|video files?|audio files?|reference image|input image|source image|upload image|input video)/i.test(t)
                            && t.length < 60;
                    });
                    if (lbl) label = lbl.textContent.trim();
                }
                if (label && required) break;
                p = p.parentElement;
            }
            return {idx, label, required, accepts, accept_attr: acc.slice(0, 120)};
        });

    // ── Browse buttons (visible ONLY when slot is empty / field cleared) ──
    const browseBtns = Array.from(document.querySelectorAll('button'))
        .filter(b => vis(b) && b.textContent.includes('Browse Uploaded Files'))
        .map((b, idx) => {
            let label = '', required = false;
            let p = b.parentElement;
            for (let i = 0; i < 20 && p && p !== document.body; i++) {
                const children = Array.from(p.querySelectorAll('*'))
                    .filter(el => el.children.length === 0);
                if (!required && children.some(el => el.textContent.trim() === 'Required'))
                    required = true;
                if (!label) {
                    const lbl = children.find(el => {
                        const t = el.textContent.trim();
                        return /^(image files?|video files?|audio files?|reference image|input image|source image|upload image|input video)/i.test(t)
                            && t.length < 60;
                    });
                    if (lbl) label = lbl.textContent.trim();
                }
                if (label && required) break;
                p = p.parentElement;
            }
            const fi = document.querySelectorAll('input[type="file"]')[idx];
            const acc = fi ? fi.getAttribute('accept') || '' : '';
            const accepts = [];
            if (/image|jpg|jpeg|png|webp|gif/i.test(acc)) accepts.push('image');
            if (/video|mp4|webm|mov|avi/i.test(acc)) accepts.push('video');
            if (/audio|mp3|wav|flac|m4a|ogg|aiff/i.test(acc)) accepts.push('audio');
            return {idx, label, required, accepts};
        });

    // ── Text prompts ──────────────────────────────────────────────────────
    const prompts = Array.from(document.querySelectorAll(
        'textarea, [contenteditable="true"]')).filter(vis).map(el => ({
        placeholder: short(el.getAttribute('placeholder') || '', 120),
        ariaLabel: short(el.getAttribute('aria-label') || '', 80)
    }));

    // ── Sidebar buttons (real setting options only) ──────────────────────
    const SKIP_TEXT = new Set([
        'Close','Browse Uploaded Files','Use selected file','Cancel',
        'Create','Generate','Upload','Load more','Reset',
        'Uploaded Files','Generated Media','OK','Clear All',
        'Image','Video','3D','Audio','All Generations','All Statuses',
        'Newest First','Oldest First','More actions','Sample','Clear',
        'Enhance'
    ]);
    const sidebarBtns = Array.from(root.querySelectorAll('button'))
        .filter(b => {
            if (!vis(b)) return false;
            const t = b.textContent.trim();
            if (SKIP_TEXT.has(t)) return false;
            if (t.length === 0 || t.length > 80) return false;
            if (b.getAttribute('role') === 'combobox') return false;
            if (b.closest('[role="dialog"]')) return false;
            if (b.closest('nav') || b.closest('header')) return false;
            if (/^\\d+[kKmM]?$/.test(t)) return false;
            if (/^\\d+\\+$/.test(t)) return false;
            return true;
        })
        .map(b => ({
            text: b.textContent.trim().slice(0, 60),
            ariaLabel: short(b.getAttribute('aria-label') || '', 60),
            ariaPressed: b.getAttribute('aria-pressed'),
            selected: b.getAttribute('aria-pressed') === 'true' ||
                      b.getAttribute('aria-selected') === 'true'
        }));

    // ── Sliders ───────────────────────────────────────────────────────────
    const sliders = Array.from(root.querySelectorAll('input[type="range"],[role="slider"]'))
        .filter(vis).map(el => ({
            label: short(el.getAttribute('aria-label') || '', 80),
            min: el.getAttribute('aria-valuemin') || el.getAttribute('min') || '0',
            max: el.getAttribute('aria-valuemax') || el.getAttribute('max') || '1',
            step: el.getAttribute('step') || '1',
            current: el.getAttribute('aria-valuenow') || el.value || '0'
        }));

    // ── Toggles ───────────────────────────────────────────────────────────
    const toggles = Array.from(root.querySelectorAll('[role="switch"],input[type="checkbox"]'))
        .filter(vis)
        .filter(el => !el.closest('[role="dialog"]'))
        .map(el => ({
            label: short(el.getAttribute('aria-label') || '', 60),
            checked: el.getAttribute('aria-checked') === 'true' || el.checked || false
        }));

    // ── Number inputs ─────────────────────────────────────────────────────
    const numbers = Array.from(root.querySelectorAll('input[type="number"]'))
        .filter(vis).map(el => ({
            label: short(el.getAttribute('aria-label') || el.getAttribute('placeholder') || '', 60),
            min: el.getAttribute('min') || '',
            max: el.getAttribute('max') || '',
            value: el.value || ''
        }));

    // ── Comboboxes / selects ──────────────────────────────────────────────
    const combos = Array.from(root.querySelectorAll('select,[role="combobox"]'))
        .filter(vis)
        .filter(el => {
            const lbl = el.getAttribute('aria-label') || '';
            return !lbl.includes('Selected model') && !lbl.includes('Filter:') &&
                !el.closest('[role="dialog"]');
        })
        .map(el => ({
            label: short(el.getAttribute('aria-label') || '', 80),
            value: short(el.value || el.textContent || '', 60)
        }));

    // ── Required section labels ────────────────────────────────────────────
    const requiredSections = Array.from(document.querySelectorAll('*'))
        .filter(el => el.children.length === 0 && el.textContent.trim() === 'Required')
        .map(el => {
            let p = el.parentElement;
            for (let i = 0; i < 12 && p && p !== document.body; i++) {
                const texts = Array.from(p.querySelectorAll('*'))
                    .filter(ch => ch.children.length === 0);
                const lbl = texts.find(ch => {
                    const t = ch.textContent.trim();
                    return /^(image files?|video files?|audio files?|reference|prompt|text|voice|inputs?)/i.test(t)
                        && t.length < 60 && t !== 'Required';
                });
                if (lbl) return lbl.textContent.trim();
                p = p.parentElement;
            }
            return 'unknown';
        });

    return {
        sidebarFound: !!sidebar,
        fileInputs,
        browseButtons: browseBtns,
        hasTextPrompt: prompts.length > 0,
        prompts,
        sidebarButtons: sidebarBtns,
        sliders,
        toggles,
        numberInputs: numbers,
        comboboxes: combos,
        requiredSections
    };
}""")


async def extract_fields(page):
    try:
        return await page.evaluate(SCAN_JS)
    except Exception as e:
        return {"error": str(e)}

# ─── Main ─────────────────────────────────────────────────────────────────────

def _which_models_still_need_scanning(all_models):
    """The checkpoint, after the --rescan flags have had their say.

    Returns (results, already_done). Lifted out of main so the sign-in and refusal path
    added below did not push main past the project's own length budget — the budget is
    there to be met, not raised.
    """
    results = load_results()
    if "--rescan-all" in sys.argv:
        log("--rescan-all: clearing all checkpoint entries")
        results = {}
    elif "--rescan-uploaded" in sys.argv:
        cleared_count = 0
        names_to_clear = {m["name"] for m in all_models
                          if m.get("type", "T2I") in UPLOAD_TYPES}
        for name, entry in list(results.items()):
            if name in names_to_clear or (entry.get("fileInputs") and len(entry["fileInputs"]) > 0):
                del results[name]
                cleared_count += 1
        log(f"--rescan-uploaded: cleared {cleared_count} entries for re-scan")
        save_results(results)
    already_done = set(results.keys())
    log(f"Already scanned: {len(already_done)} — resuming from checkpoint")
    return results, already_done


def _dev_basic_auth():
    """The dev HTTP Basic Auth login, or None. Never raises — a missing or malformed
    credentials file just means no Basic Auth, which is correct for every other site."""
    if not CREDS_FILE.exists():
        return None
    try:
        c = json.loads(CREDS_FILE.read_text(encoding="utf-8"))
        u = c.get("basic_auth_username", "")
        if u and u != "YOUR_USERNAME_HERE":
            return {"username": u, "password": c.get("basic_auth_password", "")}
    except Exception:
        pass
    return None


async def main():
    global _log_fh

    _log_fh = open(LOG_FILE, "a", encoding="utf-8")

    data = json.loads(MODELS_FILE.read_text(encoding="utf-8"))
    all_models = data.get("models", [])
    log(f"Total models: {len(all_models)}")

    results, already_done = _which_models_still_need_scanning(all_models)
    http_creds = _dev_basic_auth()

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            no_viewport=True,
            http_credentials=http_creds,
            args=_bsess.launch_args(),
            slow_mo=0,
        )
        page = await context.new_page()
        for pg in list(context.pages):
            if pg != page:
                try:
                    await pg.close()
                except Exception:
                    pass

        log("Navigating to dev.example.com...")
        try:
            await page.goto(f"{BASE_URL}/text-to-image", wait_until="domcontentloaded", timeout=30000)
        except Exception as e:
            log(f"Nav warning: {e}")
        await page.wait_for_timeout(3000)

        # THIS USED TO ANNOUNCE "Logged in" WHETHER OR NOT IT WAS.
        #
        # It polled 60 times and then logged "Logged in — starting scan!" unconditionally,
        # outside the loop, with the result discarded. So a sign-in that never happened read
        # exactly like one that did, and the scan went on to walk the whole catalog against a
        # signed-out page — writing the result into model_scan_results.json, which is what
        # model_requirements.json is built from. Recording nothing would be better than that;
        # recording it as fact is the part that costs something later.
        #
        # The shared wait also gives this a Stop it never had: a scan's Cancel writes
        # stop_discovery.flag, and this script runs as the last link in the discovery chain.
        _stop_scan = BASE_DIR / "stop_discovery.flag"
        if not await wait_until_signed_in(
                page, context, why="the requirements scan",
                stop_requested=lambda: _stop_scan.exists(),
                deadline_s=180):
            log("NOT signed in — refusing to scan. A scan of a signed-out page would record "
                "every model as having no fields, and that result feeds model_requirements.json.")
            await context.close()
            return
        log("Logged in — starting scan!")

        url_groups: dict[str, list] = {}
        for m in all_models:
            url_groups.setdefault(m.get("url_path", "/text-to-image"), []).append(m)

        current_url = ""
        scanned = skipped = errors = 0

        for url_path, group_models in url_groups.items():
            target_url = f"{BASE_URL}{url_path}"
            if current_url != target_url:
                log(f"\n── {url_path} ({len(group_models)} models) ──")
                try:
                    await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(2000)
                    try:
                        await page.wait_for_selector(MODEL_BTN, state="visible", timeout=10000)
                    except Exception:
                        await page.wait_for_timeout(1500)
                    current_url = target_url
                except Exception as e:
                    log(f"  NAV ERROR: {e}")
                    continue

            for model in group_models:
                name = model["name"]

                if name in already_done:
                    skipped += 1
                    continue

                n = scanned + skipped + errors + 1
                log(f"  [{n}/{len(all_models)}] {name}")
                model_type = model.get("type", "T2I")

                # THE SITE'S NAME, not ours. The shared picker matches the model's name
                # EXACTLY, and our catalog name can carry a "[I2I]"-style suffix the website
                # never renders — 160 of 1147 entries differ. Passing the internal name here
                # meant the option could never match and the post-click check could never
                # verify, so every one of those 160 was recorded as "not found in picker"
                # and checkpointed, skipping it until a full rescan. The sibling scanner was
                # given the site name in the same change; this one was missed.
                site_name = model.get("platform_name") or name
                try:
                    ok = await select_model(page, site_name)
                    if not ok:
                        log("    SKIP: not found in picker")
                        results[name] = {
                            "name": name, "url_path": url_path,
                            "profile": model.get("profile",""),
                            "type": model_type,
                            "active": model.get("active", True),
                            "scanned_at": datetime.now().isoformat(),
                            "scan_status": "not_found_in_picker",
                        }
                        save_results(results)
                        errors += 1
                        continue
                except Exception as e:
                    log(f"    ERROR selecting: {e}")
                    results[name] = {
                        "name": name, "url_path": url_path,
                        "profile": model.get("profile",""),
                        "type": model_type,
                        "active": model.get("active", True),
                        "scanned_at": datetime.now().isoformat(),
                        "scan_status": f"error: {str(e)[:100]}",
                    }
                    save_results(results)
                    errors += 1
                    continue

                # site_name here too: this reads the selector button's own label.
                signal = await wait_for_sidebar(page, site_name, timeout_ms=4000)
                await page.wait_for_timeout(300)

                # Clear file fields — essential for I2I/V2V/A2A to see Browse + Required
                cleared = await clear_file_fields(page)
                if cleared > 0:
                    log(f"    Cleared {cleared} file field(s)")
                    browse_count = await wait_for_browse_buttons(page, timeout_ms=2500)
                    if browse_count == 0:
                        await page.wait_for_timeout(600)

                await page.wait_for_timeout(300)

                fields = await extract_fields(page)

                # Retry once for upload-type models if no file inputs found
                if model_type in UPLOAD_TYPES and not fields.get("fileInputs"):
                    await page.wait_for_timeout(800)
                    fields = await extract_fields(page)

                entry = {
                    "name": name,
                    "url_path": url_path,
                    "profile": model.get("profile", ""),
                    "type": model_type,
                    "active": model.get("active", True),
                    "scanned_at": datetime.now().isoformat(),
                    "scan_status": "ok",
                    "sidebar_signal": signal,
                    "cleared_fields": cleared,
                    **fields,
                }

                n_fi = len(entry.get("fileInputs", []))
                n_browse = len(entry.get("browseButtons", []))
                req_sections = entry.get("requiredSections", [])
                n_sl = len(entry.get("sliders", []))
                n_btn = len(entry.get("sidebarButtons", []))
                fi_labels = []
                for fi in entry.get("fileInputs", []):
                    lbl = fi.get("label") or (fi.get("accepts",["?"])[0] if fi.get("accepts") else "?")
                    fi_labels.append(lbl)
                log(f"    FileInputs={n_fi}{(' '+str(fi_labels)) if fi_labels else ''} Browse={n_browse} Required={req_sections} Sliders={n_sl} Buttons={n_btn} [{signal}]")

                results[name] = entry
                save_results(results)
                scanned += 1

        log("\n" + "="*60)
        log(f"SCAN COMPLETE  Scanned={scanned}  Skipped={skipped}  Errors={errors}")
        log(f"Output: {OUTPUT_FILE}")
        log("="*60)
        await context.close()

    if _log_fh:
        _log_fh.close()


if __name__ == "__main__":
    asyncio.run(main())
