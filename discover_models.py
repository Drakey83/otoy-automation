"""
Discovers all models on dev.example.com and their settings.
Saves to models_discovered.json. Re-running only scans models not already in the file.

Usage: run discover.bat  OR click "Update New Models" in the catalog.
"""
import browser_session as _bsess
import asyncio, os, sys
import no_console  # noqa: F401  (import applies it; stops helper subprocesses
                   #  flashing console windows - see the module docstring)
from datetime import datetime
from profile_classifier import classify_profile, apply_multiview_upgrade
from auto_trainer import DEEP_SCAN_JS, merge_enhanced, capture_help_tooltips
import environment_config as _env_cfg
from scan_shared import collect_pinned_favorites, write_progress as _shared_write_progress
# Reuses the proven, already-verified cost-reading logic (see the credits-
# awareness epic in project_otoy_feature_backlog memory) instead of a second,
# divergent implementation. Safe: otoy_automation.py is import-guarded behind
# `if __name__ == "__main__":`, so importing it here runs no automation.
import otoy_automation as _auto
from oa_model_knowledge import input_flags_from_slots   # the one derivation of the input flags
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
from login_overlay import wait_until_signed_in
import tray_watch

# Resolved from whichever environment is CURRENTLY ACTIVE (ui_prefs.json's
# "activeEnvironment", set by the dashboard before it launches this script —
# see server.py). Defaults to dev if never touched, so the existing "Update
# New Models"/"Update All Models" buttons behave exactly as before with zero
# migration needed. See environment_config.py for the full design.
BASE_URL = _env_cfg.base_url()
OUT_FILE = _env_cfg.models_file_path()
_ACTIVE_ENV_KEY = _env_cfg.get_active_environment_key()
_IS_MASTER_ENV = _env_cfg.is_master()

# Visual "please sign in" overlay — mirrors otoy_automation.py's
# _LOGIN_OVERLAY_JS (session-expired case) exactly in styling, but worded for
# a genuinely different situation: this environment has never been signed
# into in this browser profile yet (expected the first time you switch to
# Beta-Prod/Production — see environment_config.py, each environment can have
# its own separate login). A console-only message is easy to miss since it's
# printed to a SEPARATE window from the browser the user is actually looking
# at — this makes it obvious right in the page.
_NOT_LOGGED_IN_OVERLAY_JS = """() => {
    const ID = '__otoy_not_logged_in_overlay__';
    if (document.getElementById(ID)) return;
    const el = document.createElement('div');
    el.id = ID;
    el.style.cssText = [
        'position:fixed','inset:0','z-index:2147483647',
        'background:rgba(7,7,15,0.92)','backdrop-filter:blur(8px)',
        'display:flex','align-items:center','justify-content:center',
        'font-family:system-ui,-apple-system,sans-serif',
        // Purely informational — no buttons/links of its own — so clicks
        // must pass THROUGH to the real page underneath, or the user can
        // never actually reach the site's own Sign In control to fix the
        // problem this overlay is describing. Confirmed live: without this,
        // the overlay silently blocked every click on the entire page.
        'pointer-events:none'
    ].join(';');
    el.innerHTML = `
      <div style="pointer-events:auto;background:#0d0d1a;border:1px solid rgba(245,158,11,0.4);border-radius:14px;
                  padding:36px 40px;max-width:440px;width:90%;text-align:center;
                  box-shadow:0 0 0 1px rgba(245,158,11,0.12),0 24px 64px rgba(0,0,0,0.7);">
        <div style="font-size:36px;margin-bottom:16px;">🔑</div>
        <div style="font-size:19px;font-weight:600;color:#f59e0b;margin-bottom:10px;">
          Sign-in Required
        </div>
        <div style="font-size:14px;color:#9ca3af;line-height:1.65;margin-bottom:20px;">
          This environment needs you to <strong style="color:#dde1f0;">sign in</strong> before discovery can continue.<br><br>
          <span style="font-size:12px;color:#6b7099;">
            Discovery is paused and will continue automatically once you are signed in.
          </span>
        </div>
        <button id="__otoy_not_logged_in_overlay_dismiss__" style="cursor:pointer;background:rgba(245,158,11,0.14);
                border:1px solid rgba(245,158,11,0.4);border-radius:8px;color:#f59e0b;font-weight:600;
                font-size:13px;padding:9px 18px;font-family:inherit;">OK, I'm signing in now</button>
      </div>`;
    document.body.appendChild(el);
    const dismissBtn = document.getElementById('__otoy_not_logged_in_overlay_dismiss__');
    if (dismissBtn) dismissBtn.onclick = () => el.remove();
}"""

_NOT_LOGGED_IN_OVERLAY_REMOVE_JS = """() => {
    const el = document.getElementById('__otoy_not_logged_in_overlay__');
    if (el) el.remove();
}"""

# A page that failed to load at all (Cloudflare worker exception, Chrome's
# own network-error page, a bare 5xx) has no signed-in indicator either — so
# the not-logged-in check above used to slap a "please sign in" overlay on
# top of a genuinely DEAD site, telling the user to sign in when the real
# problem was the site being down. Confirmed live against dev.example.com
# mid-outage: it showed "Sign-in Required" over a literal Cloudflare
# "Error 1101 — Worker threw exception" page, and discovery then waited on
# it forever (an indicator that will never appear on a page that can't load).
# This check runs first and gates the not-logged-in check.
# The site-down detection, the overlay and the retry loop all live in oa_navigation now.
#
# THIS FILE HELD THE STALE COPY OF THE ONE THAT MATTERS. The shared version carries a
# user-reported fix: it waits ~20s between re-checks and re-checks the CURRENT page before
# re-navigating, because dev sits behind an HTTP Basic Auth prompt and the old 3-second loop
# re-navigated the page out from under the user, wiping the half-typed sign-in box every few
# seconds ("not enough time to sign in"). The copy that lived here still had the 3-second loop
# AND still navigated before re-checking — and a catalog scan is the exact path that hits that
# prompt, since it is usually the first thing run against dev after a reinstall.
#
# _stop_requested is passed explicitly: the shared helper's loop can only be escaped by a stop
# check, and Cancel on a scan writes stop_discovery.flag, not the run's stop_automation.flag.
from oa_slot_boundary import with_slot_stop
import oa_timing as _timing
from oa_navigation import _wait_for_site_recovery


# Window positioning is oa_windows' job — see the note on the shared function for why
# having a copy here was a bug and not just duplication (a scan started while the app is in
# the tray used to drag its own hidden browser onto the screen and steal focus).
# THE SCAN NO LONGER REMEMBERS A SIZE. It used to save its window bounds on the way out and
# restore them next time, and the installed app's window_prefs.json held 515x572 on a
# 2752-wide screen — so the scan browser opened tiny in the corner, re-saved the same size,
# and did it again, run after run. The owner's specification is that it opens snapped to the
# left half; the shared positioner now does exactly that with nothing able to override it, so
# the wrapper and the saver here are both gone rather than fixed.
from oa_windows import _apply_window_position

KNOWN_PAGE_TYPES = [
    {"type": "T2I",  "url": "/text-to-image",   "label": "Text to Image"},
    {"type": "I2I",  "url": "/image-to-image",  "label": "Image to Image"},
    {"type": "T2V",  "url": "/text-to-video",   "label": "Text to Video"},
    {"type": "I2V",  "url": "/image-to-video",  "label": "Image to Video"},
    {"type": "V2V",  "url": "/video-to-video",  "label": "Video to Video"},
    {"type": "I23D", "url": "/image-to-3d",     "label": "Image to 3D"},
    {"type": "T2A",  "url": "/text-to-audio",   "label": "Text to Audio"},
    {"type": "A2A",  "url": "/audio-to-audio",  "label": "Audio to Audio"},
]

def url_to_type_code(url_path):
    """Derive a short type code from a page URL path. e.g. /text-to-audio → T2A"""
    known = {p["url"]: p["type"] for p in KNOWN_PAGE_TYPES}
    if url_path in known:
        return known[url_path]
    # Auto-generate from slug: /text-to-audio → T2A, /image-to-3d → I23D
    slug = url_path.strip("/")
    parts = slug.split("-to-")
    if len(parts) == 2:
        left  = parts[0].replace("-", "").upper()[:1]
        right = parts[1].replace("-", "").upper()[:2]
        return f"{left}2{right}"
    return slug.upper()[:4]

async def detect_page_types(page):
    """Read the site nav to find all generation page types, falling back to KNOWN_PAGE_TYPES."""
    try:
        found = await page.evaluate(f"""() => {{
            const base = {repr(BASE_URL)};
            const links = Array.from(document.querySelectorAll('a[href]'));
            const results = {{}};
            for (const a of links) {{
                let path = '';
                try {{ path = new URL(a.href, base).pathname; }} catch {{ continue; }}
                if (!path.includes('-to-')) continue;
                if (results[path]) continue;
                results[path] = (a.textContent.trim() || a.getAttribute('aria-label') || path)
                    .replace(/\\s+/g, ' ').trim();
            }}
            return Object.entries(results).map(([url, label]) => ({{url, label}}));
        }}""")
        if not found:
            return KNOWN_PAGE_TYPES
        page_types = []
        for item in found:
            url   = item["url"]
            label = item["label"] or url.strip("/").replace("-", " ").title()
            page_types.append({"type": url_to_type_code(url), "url": url, "label": label})
        # Ensure known types are always included even if not in nav
        known_urls = {p["url"] for p in page_types}
        for k in KNOWN_PAGE_TYPES:
            if k["url"] not in known_urls:
                page_types.append(k)
        print(f"  Detected {len(page_types)} page type(s): {[p['type'] for p in page_types]}")
        return page_types
    except Exception as e:
        print(f"  Nav detection failed ({e}), using defaults")
        return KNOWN_PAGE_TYPES

_STOP_FLAG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stop_discovery.flag")

def _stop_requested():
    return os.path.exists(_STOP_FLAG)

def _clear_stop_flag():
    if os.path.exists(_STOP_FLAG):
        os.remove(_STOP_FLAG)

def load_creds():
    # Only the active environment's needs_basic_auth flag matters here — dev
    # needs it, betaprod/prod never do. See environment_config.py.
    return _env_cfg.get_http_credentials(_ACTIVE_ENV_KEY)

_SCAN_PROGRESS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scan_progress.json")

# _write_progress MOVED to scan_shared.write_progress (E6) — the two copies had
# already drifted in their comments while writing the same file the same way.
_write_progress = _shared_write_progress

_DISCOVERED_SAFE = True     # False once a load found the catalogue present-but-unreadable


def load_discovered():
    """The environment's catalogue, and a flag saying whether it may be written back over.

    A torn read used to fall through to `{"models": []}` silently, and `save_discovered` — which
    runs once per model during a scan — would then atomically write that emptiness over the real
    catalogue. The write side was made bulletproof; the read side could still hand it nothing.
    An empty catalogue does not look like corruption to anyone downstream, it looks like the app
    forgot every model."""
    global _DISCOVERED_SAFE
    data, _DISCOVERED_SAFE = _env_cfg.read_json(
        OUT_FILE, {"last_scan": None, "models": []}, label=os.path.basename(OUT_FILE))
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        _DISCOVERED_SAFE = False
        return {"last_scan": None, "models": []}
    return data

def save_discovered(data):
    data["last_scan"] = datetime.now().isoformat()
    # ATOMIC. This ran as a plain truncating write, once per model for the whole scan, on a
    # multi-megabyte file — so anything that stopped the process mid-write (Cancel, the app
    # closing, the machine sleeping) left the catalog truncated. Every reader of it swallows
    # the parse error and degrades to an EMPTY catalog, so the damage would have presented as
    # "the app forgot every model" rather than as a corrupt file, with no backup to fall back
    # on. The lock retry it already had is kept inside the shared helper.
    # AND REFUSE when the load could not read what is already there. The comment above says the
    # damage "would have presented as 'the app forgot every model'" — that is precisely what
    # writing the fallback shape achieves, only deliberately and atomically.
    if not _DISCOVERED_SAFE:
        print("  !! save_discovered: the catalogue on disk could not be read, so it is NOT being "
              "written over. Fix or remove the file (a copy is beside it as .corrupt) and re-run.")
        return
    try:
        _env_cfg.write_machine_json(OUT_FILE, data)
    except PermissionError:
        print(f"  !! save_discovered: {OUT_FILE} stayed locked — this save was skipped, will retry next model")

def _load_master_catalog():
    """Dev's full catalog — the reference every non-master environment
    reconciles against. Returns an empty shape if Dev's file doesn't exist
    yet (e.g. a from-scratch install that's never run Dev discovery).

    An empty shape is also what an UNREADABLE master gives back, deliberately: a scan that
    cannot consult the master must still run, it just has to re-scan everything instead of
    copying known profiles. That is slow and loudly announced, and it is not destructive.
    The destructive half is the write-back, and _add_to_master_catalog re-reads the file
    itself rather than trusting whatever this returned — see the note there.
    """
    default = {"last_scan": None, "models": []}
    data, _safe = _env_cfg.read_json(_env_cfg.master_models_file_path(), default,
                                     label="the master catalog")
    return data


def _clean_name(s):
    """Normalize a model name so trivial RENDERING differences never create a
    duplicate catalog entry or a false 'missing/extra' in verification. The site
    sometimes hands back a name with a trailing space, a non-breaking hyphen
    (U+2011) instead of '-', a non-breaking space, or a stray checkmark (U+2713) —
    and an exact-string compare then treated 'FLUX.2 [Pro] ' and 'FLUX.2 [Pro]' as
    two different models. NFKC folds unicode variants toward ASCII; then we force
    the odd hyphen/checkmark and collapse+trim all whitespace. Applied at every
    point a name is read, stored, or compared, so it's consistent end to end."""
    if not s:
        return s
    import unicodedata
    s = unicodedata.normalize("NFKC", s).replace("‑", "-").replace("✓", "")
    return " ".join(s.split()).strip()


def _dedupe_catalog(discovered):
    """FAILSAFE: collapse accidental duplicate entries — the same model stored
    twice under names that differ only by whitespace/unicode (e.g. 'FLUX.2 [Pro] '
    vs 'FLUX.2 [Pro]'). Groups by (clean-name, type); keeps the richest entry and
    folds the others' active / favorited / visible status into it so nothing is
    ever lost, then normalizes the survivor's stored name. Returns how many dupes
    were removed. Cheap + idempotent, so it runs at the end of every scan as a
    self-heal even if some future path sneaks a dirty name in."""
    groups = {}
    order = []
    for m in discovered.get("models", []):
        key = (_clean_name(m.get("platform_name") or m.get("name", "")).lower(), m.get("type"))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(m)
    removed = 0
    new_models = []
    for key in order:
        group = groups[key]
        if len(group) == 1:
            new_models.append(group[0])
            continue
        # Richest first: visible over hidden, then active, favorited, most settings.
        group.sort(key=lambda m: (not m.get("hidden", False), bool(m.get("active")),
                                  bool(m.get("favorited")), len(m.get("settings") or [])),
                   reverse=True)
        primary = group[0]
        for other in group[1:]:
            if other.get("active"):    primary["active"] = True
            if other.get("favorited"): primary["favorited"] = True
            # The visibility fold that used to sit here is gone, and this is why rather than an
            # omission: the sort above picks the survivor on (visible, active, favorited,
            # settings) — visible FIRST — so a visible copy always wins and the survivor is
            # already visible whenever any copy is. The line could not change anything, in any
            # state the sort permits. Owner's call, 19 August.
            removed += 1
        primary["name"] = _clean_name(primary.get("name", ""))
        if primary.get("platform_name"):
            primary["platform_name"] = _clean_name(primary["platform_name"])
        new_models.append(primary)
    if removed:
        discovered["models"] = new_models
    return removed


def _add_to_master_catalog(master_data, entry):
    """Persist a model that was genuinely unknown even to Dev's master
    catalog back into it, once discovered on some other environment — so Dev
    stays the complete reference for every model ever found ANYWHERE, not
    just ones that happened to appear on Dev first."""
    real_name = entry.get("platform_name", entry["name"])
    already = any(m.get("platform_name", m["name"]) == real_name and m["type"] == entry["type"]
                  for m in master_data.get("models", []))
    if already:
        return
    master_entry = dict(entry)
    # Not confirmed live on Dev during THIS run — default inactive there. A
    # human can activate it on Dev once it's verified to exist there too (it
    # may turn out to be exclusive to the environment that found it).
    master_entry["active"] = False
    master_data.setdefault("models", []).append(master_entry)

    # WRITTEN FROM A FRESH READ, not from the copy this scan has been holding, for two
    # reasons that were both live defects:
    #
    # 1. A torn master read as empty. The loader falls back to {"models": []} when the file
    #    will not parse, and this line used to write that back — one new entry replacing the
    #    complete record of every model ever found on any environment. The comment that used
    #    to sit here said "a truncated one reads as empty" and the code then did it anyway;
    #    only the torn-WRITE half had been fixed. read_json reports whether the bytes were
    #    actually read, so now the save can decline.
    #
    # 2. Lost updates between environments. A scan holds its master copy in memory for the
    #    length of a full discovery pass — tens of minutes. Anything another environment
    #    appended in that window was silently dropped by the next write from this one.
    #
    # The in-memory copy still gets the entry above, because the duplicate check at the top
    # of this function has to see everything added earlier in THIS run.
    master_path = _env_cfg.master_models_file_path()
    on_disk, safe = _env_cfg.read_json(master_path, {"last_scan": None, "models": []},
                                       label="the master catalog")
    if not safe:
        print(f"    (not writing to the master catalog — it could not be read, and saving now "
              f"would replace every known model with this one. {real_name!r} was not recorded.)")
        return
    if not any(m.get("platform_name", m.get("name")) == real_name and m.get("type") == entry["type"]
               for m in on_disk.get("models", [])):
        on_disk.setdefault("models", []).append(master_entry)
    try:
        # Atomic — the master catalog is the file that decides whether a model needs an
        # expensive rescan.
        _env_cfg.write_machine_json(master_path, on_disk)
    except Exception as e:
        print(f"    (could not write back to Dev master catalog: {e})")


def _grow_the_master_from_our_catalogue(master_data, discovered):
    """Add to the master every model THIS environment's file holds that the master lacks.

    THE MASTER IS THE REFERENCE, SO IT CANNOT BE SMALLER THAN WHAT IT REFERENCES. On 2026-09-10 the
    installed master held 115 models against a dev catalogue of 1,217: an install after 08-06 had
    replaced it with a seed, and only discovery's own additions had grown it since. The trainer
    reads the master by design, so `--resume` found nothing to train; the requirements pipeline and
    the chat knew 115 models. Nothing anywhere grew the master back from the environment files.

    Same discipline as _add_to_master_catalog: re-read the file, refuse to write over one that
    will not parse, append only what is absent (by platform name and type), write once. Returns
    the number added; the in-memory master_data is grown too, so the scan that follows sees them."""
    ours = [m for m in (discovered or {}).get("models", []) if isinstance(m, dict) and m.get("name")]
    if not ours:
        return 0
    master_path = _env_cfg.master_models_file_path()
    on_disk, safe = _env_cfg.read_json(master_path, {"last_scan": None, "models": []},
                                       label="the master catalog")
    if not safe:
        print("  (not growing the master catalog — it could not be read, and saving now would "
              "replace every known model with this environment's list)")
        return 0
    known = {(m.get("platform_name", m.get("name")), m.get("type")) for m in on_disk.get("models", [])}
    added = 0
    for m in ours:
        key = (m.get("platform_name", m["name"]), m.get("type"))
        if key in known:
            continue
        entry = dict(m)
        entry["active"] = False
        on_disk.setdefault("models", []).append(entry)
        master_data.setdefault("models", []).append(dict(entry))
        known.add(key)
        added += 1
    if added:
        try:
            _env_cfg.write_machine_json(master_path, on_disk)
            print(f"  master catalog grown by {added} model(s) this environment knew and it did not "
                  f"({len(on_disk['models'])} known now)")
        except Exception as e:
            print(f"  (could not write the grown master catalog: {e})")
            return 0
    return added


def _build_entry(name, page_type, settings, scan_extras, discovered, csv_active_names, profile_override=None):
    """Build a models_discovered.json entry dict for `name`. `scan_extras` can
    be either a fresh scan_extras dict (text_fields/required_fields/...) OR a
    master-catalog entry (same key names, just a full model record) — both
    shapes provide the keys this reads via .get(), so the same builder serves
    the fresh-scan path and the copy-from-Dev-master path."""
    name = _clean_name(name)   # never store a trailing-space / special-char variant
    stored_name = name
    if any(_clean_name(m.get("platform_name", m["name"])) == name and m["type"] != page_type["type"]
           for m in discovered["models"]):
        stored_name = f"{name} [{page_type['type']}]"
    entry = {
        "name": stored_name,
        "type": page_type["type"],
        "url_path": page_type["url"],
        "active": stored_name in csv_active_names or name in csv_active_names,
        "profile": profile_override if profile_override is not None else classify_profile(name, page_type["type"], settings),
        "settings": settings,
        "text_fields": scan_extras.get("text_fields", []),
        "required_fields": scan_extras.get("required_fields", []),
        "required_text_field_count": scan_extras.get("required_text_field_count", 0),
        "unrecognized_controls": scan_extras.get("unrecognized_controls", []),
        "has_prompt": scan_extras.get("has_prompt", False),
        "has_sample_button": scan_extras.get("has_sample_button", False),
        # FROM THE SLOTS, when the scan recorded any: the page's own button scan reads every
        # picker as an image input (315 dev rows wrong, 2026-10-02 — see
        # input_flags_from_slots). The scan's flags stand only for a form with no recorded
        # slots.
        **(input_flags_from_slots(scan_extras.get("file_inputs"))
           if scan_extras.get("file_inputs")
           else {k: scan_extras.get(k, False)
                 for k in ("has_image_input", "has_video_input", "has_audio_input")}),
        # Full per-slot upload detail (label/required/accepts) for the run
        # engine's cheat sheet — see FILE_INPUTS_JS / Phase 3 rebuild.
        "file_inputs": scan_extras.get("file_inputs", []),
        "help_tooltips": scan_extras.get("help_tooltips", []),
        "repeating_groups": scan_extras.get("repeating_groups", []),
        # Read once at discovery time (see select_model_and_scan) so a
        # brand-new model doesn't have to wait for the next "Sync Popular &
        # Favorites" pass to get this flag; that same pass keeps it fresh
        # afterward since a model's published status can change over time.
        "unpublished": scan_extras.get("unpublished", False),
        "auto_trained": True,
        "discovered_at": datetime.now().isoformat()
    }
    if stored_name != name:
        entry["platform_name"] = name
    # MULTI-VIEW 3D AUTO-ROUTING — runs for EVERY discovery path (Update New
    # Models, Update All Models, and environment-switch copy-from-master all
    # build entries here). If this model has directional view slots
    # ("Front/Back/Left/Right Image File") or an "Image Files" multi-angle
    # dropzone, route it to the multiview profile so each slot gets a local
    # angle image instead of an unfetchable URL — so no more models slip through
    # now or in future. Strictly additive (only upgrades I23D models with the
    # signal), so it can't regress any other model. Applied AFTER the profile is
    # set, so it corrects a copied master profile too.
    _mv_labels = [t.get("label", "") for t in entry.get("help_tooltips", [])] + \
                 [s.get("label", "") for s in entry.get("settings", [])]
    entry["profile"] = apply_multiview_upgrade(entry["profile"], entry["type"], _mv_labels)
    return entry


def get_existing_keys(data):
    """Return a set of (platform_name, type) tuples.
    Uses platform_name when present (for models stored with a disambiguation suffix)
    so the check correctly treats same display name + different type as a new entry."""
    keys = set()
    for m in data.get("models", []):
        real_name = _clean_name(m.get("platform_name", m["name"]))
        keys.add((real_name, m["type"]))
    return keys

SCAN_SETTINGS_JS = with_slot_stop("""() => {
    const settings = [];
    const SKIP_LABELS = new Set([
        '', 'seed', 'prompt', 'negative prompt', 'style', 'reset',
        'create', 'browse uploaded files', 'generated media', 'uploads'
    ]);
    const SKIP_BTN_TEXTS = new Set([
        'create', 'reset', 'browse uploaded files', 'close', 'cancel',
        'generated media', 'uploads', 'use selected', 'add to favorites'
    ]);

    const sliders = Array.from(document.querySelectorAll('input[type="range"]'))
        .filter(s => VISIBLE(s) && !s.disabled);

    for (const slider of sliders) {
        let label = '';
        let el = slider.parentElement;
        for (let i = 0; i < 8; i++) {
            if (!el) break;
            const candidates = Array.from(el.querySelectorAll('label, p, span, div, h3, h4'))
                .filter(e =>
                    e.children.length === 0 && VISIBLE(e) &&
                    e.textContent.trim().length > 1 && e.textContent.trim().length < 60 &&
                    !SKIP_LABELS.has(e.textContent.trim().toLowerCase())
                );
            if (candidates.length > 0) { label = candidates[0].textContent.trim(); break; }
            el = el.parentElement;
        }
        if (!label || SKIP_LABELS.has(label.toLowerCase())) continue;
        settings.push({
            type: 'slider', label,
            min: parseFloat(slider.min) || 0,
            max: parseFloat(slider.max) || 100,
            step: parseFloat(slider.step) || 1,
            default: parseFloat(slider.value)
        });
    }

    const seen = new Set();
    for (const container of document.querySelectorAll('div, fieldset, section')) {
        const btns = Array.from(container.querySelectorAll(
            ':scope > button, :scope > div > button, :scope > label, :scope > div > label'
        )).filter(b => {
            const t = (b.innerText || b.textContent || '').trim();
            return t.length > 0 && t.length < 40 &&
                !SKIP_BTN_TEXTS.has(t.toLowerCase()) &&
                VISIBLE(b) && !b.getAttribute('aria-label');
        });
        if (btns.length < 2 || btns.length > 20) continue;
        const texts = btns.map(b => (b.innerText || b.textContent || '').trim());
        const key = texts.slice().sort().join('||');
        if (seen.has(key)) continue;
        seen.add(key);

        let label = '';
        let el = container.parentElement;
        for (let i = 0; i < 5; i++) {
            if (!el) break;
            const lbl = Array.from(el.querySelectorAll('label, p, span, div, h3, h4, legend'))
                .find(e =>
                    e.children.length === 0 && VISIBLE(e) &&
                    e.textContent.trim().length > 1 && e.textContent.trim().length < 60 &&
                    !SKIP_LABELS.has(e.textContent.trim().toLowerCase()) &&
                    !texts.includes(e.textContent.trim())
                );
            if (lbl) { label = lbl.textContent.trim(); break; }
            el = el.parentElement;
        }
        if (!label || SKIP_LABELS.has(label.toLowerCase())) continue;
        settings.push({ type: 'button_group', label, options: texts });
    }

    return settings;
}""")


async def wait_for_picker_btn(page):
    for _ in range(20):
        if _stop_requested():
            return False
        ready = await page.evaluate("""() => !!Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label') || '').includes('Selected model'))""")
        if ready: return True
        await page.wait_for_timeout(500)
    return False


async def wait_for_picker_ready(page, tries=12):
    """Stronger than wait_for_picker_btn: confirms the picker actually OPENS with
    model rows, not merely that its button exists in the DOM. On a cold start (or
    right after a page recovery) the 'Selected model' button renders seconds before
    the picker dialog is functional, so the first several selections fail for no
    real reason. This opens the picker, waits for the dialog + at least one model
    row, then closes it — priming it so the next real selection lands. Returns True
    once the picker has proven it can open with content."""
    if not await wait_for_picker_btn(page):
        return False
    for _ in range(tries):
        if _stop_requested():
            return False
        opened = await page.evaluate("""() => {
            const btn = Array.from(document.querySelectorAll('button'))
                .find(b => (b.getAttribute('aria-label') || '').includes('Selected model'));
            if (btn) { btn.click(); return true; }
            return false;
        }""")
        if opened:
            await page.wait_for_timeout(400)
            rows = await page.evaluate(with_slot_stop("""() => {
                const d = document.querySelector('[role="dialog"]');
                if (!d) return 0;
                const vp = d.querySelector('[data-radix-scroll-area-viewport]') || d;
                return Array.from(vp.querySelectorAll('button'))
                    .filter(b => VISIBLE(b) && !b.getAttribute('aria-label')
                        && (b.innerText || '').trim().length > 1).length;
            }"""))
            try:
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(150)
            except Exception:
                pass
            if rows > 0:
                return True
        await page.wait_for_timeout(500)
    return False


# Reads name + per-row TYPE BADGE + popular + unpublished + favorited-star
# from every model-picker row currently in the DOM. Same nearest-row-center
# matching technique sync_popular_favorites.py's _READ_CARDS_JS already uses
# for the favorite star (DOM adjacency isn't reliable — position is), now
# ALSO applied to the type badge so this works regardless of exact markup.
_READ_ALL_MODELS_JS = with_slot_stop(r"""(typeLabels) => {
    const d = document.querySelector('[role="dialog"]');
    if (!d) return [];
    const scrollVP = d.querySelector('[data-radix-scroll-area-viewport]');
    const root = scrollVP || d;
    const labelSet = new Set(typeLabels);
    const SKIP = new Set([
        'close','cancel','back','next','ok','done','submit','clear',
        'all models','favorites','featured','selected','search','load more',
        ...typeLabels.map(l => l.toLowerCase()),
    ]);

    function isYellowAmber(fill) {
        if (!fill) return false;
        const hex = fill.match(/^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})/i);
        if (hex) {
            const [, r, g, b] = hex.map(s => parseInt(s, 16));
            return r > 200 && g > 120 && b < 75;
        }
        const rgb = fill.match(/rgb[a]?\((\d+),\s*(\d+),\s*(\d+)/);
        if (rgb) {
            const [, r, g, b] = rgb.map(Number);
            return r > 200 && g > 120 && b < 75;
        }
        return false;
    }
    function starIsLit(starBtn) {
        const svg = starBtn.querySelector('svg');
        if (!svg) return (starBtn.getAttribute('aria-label') || '').toLowerCase().includes('remove');
        const cs = window.getComputedStyle(svg);
        if (isYellowAmber(cs.fill) || isYellowAmber(cs.color)) return true;
        const fp = svg.querySelector('path, polygon, circle, rect');
        if (fp) {
            const fps = window.getComputedStyle(fp);
            if (isYellowAmber(fps.fill) || isYellowAmber(fps.color)) return true;
            if (isYellowAmber(fp.getAttribute('fill'))) return true;
        }
        return false;
    }

    const seen = new Set();
    const nameItems = [];
    for (const btn of root.querySelectorAll('button[role="option"]')) {
        if (!VISIBLE(btn)) continue;
        const name = (btn.innerText || '').trim().split('\n')[0].trim();
        if (!name || name.length <= 1 || seen.has(name + '|' + btn.getBoundingClientRect().top)) continue;
        seen.add(name + '|' + btn.getBoundingClientRect().top);
        const popular = Array.from(btn.querySelectorAll('*'))
            .some(el => el.children.length === 0 && el.textContent.trim().toLowerCase() === 'popular');
        const unpublished = Array.from(btn.querySelectorAll('*'))
            .some(el => el.children.length === 0 && el.textContent.trim().toLowerCase() === 'unpublished');
        const r = btn.getBoundingClientRect();
        nameItems.push({ name, popular, unpublished, cy: r.top + r.height / 2 });
    }

    const typeItems = Array.from(root.querySelectorAll('button, span'))
        .filter(el => VISIBLE(el) && labelSet.has((el.innerText || '').trim()))
        .map(el => { const r = el.getBoundingClientRect(); return { label: el.innerText.trim(), cy: r.top + r.height / 2 }; });

    const starItems = Array.from(root.querySelectorAll('button[aria-label*="avorite"]'))
        .filter(b => VISIBLE(b))
        .map(b => { const r = b.getBoundingClientRect(); return { btn: b, cy: r.top + r.height / 2 }; });

    function nearest(items, cy, key) {
        let best = null, bestDist = Infinity;
        for (const it of items) {
            const dist = Math.abs(it.cy - cy);
            if (dist < bestDist) { bestDist = dist; best = it; }
        }
        return best && bestDist < 40 ? (key ? best[key] : best) : null;
    }

    // A single row/card can show MULTIPLE type badges side-by-side (e.g.
    // "Hunyuan Video" with BOTH "Text to Video" and "Image to Video" on the
    // same card) — taking only the single nearest badge silently dropped
    // every additional one, making a model look like it doesn't support a
    // type it genuinely does (confirmed live: this is exactly what caused
    // "Hunyuan Video" [I2V] to be wrongly auto-hidden). Collect EVERY badge
    // within the same distance threshold, not just the closest.
    function nearestAll(items, cy, key) {
        return items.filter(it => Math.abs(it.cy - cy) < 40).map(it => key ? it[key] : it);
    }

    return nameItems.map(({ name, popular, unpublished, cy }) => {
        const typeMatches = nearestAll(typeItems, cy, 'label');
        const starBtn = nearest(starItems, cy, 'btn');
        return {
            name, popular, unpublished,
            type_labels: typeMatches,
            favorited: starBtn ? starIsLit(starBtn) : false,
        };
    });
}""")


# SCROLL TO THE ACTUAL BOTTOM OF THE LIST.
#
# The page loads more rows as you go, so "scrolled to the bottom" means the count has STOPPED
# GROWING, not that the scrollbar reached the end. It waits for the count to hold still across
# several ticks before believing it.
#
# THE OLD THRESHOLD WAS THREE TICKS OF A TENTH OF A SECOND, and it stopped early whenever the
# site took longer than that to fetch the next batch — which is exactly the "it never reaches
# the bottom" bug: a scan that quietly saw two thirds of the catalogue and reported success.
# Interruptible, because a full list takes a while and Stop should not have to wait it out.
async def _scroll_until_the_list_stops_growing(page):
    prev_count, stable_ticks = 0, 0
    for _ in range(300):
        if _stop_requested():
            break
        await page.evaluate("""() => {
            const root = document.querySelector('[role="dialog"]') || document;
            // The scroll viewport that ACTUALLY holds the model options — not
            // just the first radix scroll-area on the page (which could be the
            // type dropdown or some other panel, leaving the list un-scrolled).
            let vp = Array.from(root.querySelectorAll('[data-radix-scroll-area-viewport]'))
                .find(v => v.querySelector('button[role="option"]'));
            if (!vp) {
                // Fallback: walk up from an option to its scrollable ancestor.
                const opt = root.querySelector('button[role="option"]');
                let el = opt && opt.parentElement;
                while (el && el !== root) {
                    const s = getComputedStyle(el);
                    if ((s.overflowY === 'auto' || s.overflowY === 'scroll') &&
                        el.scrollHeight > el.clientHeight + 5) { vp = el; break; }
                    el = el.parentElement;
                }
            }
            if (vp) vp.scrollTop = vp.scrollHeight;
        }""")
        await page.wait_for_timeout(300)
        count = await page.evaluate("""() => {
            const d = document.querySelector('[role="dialog"]');
            if (!d) return 0;
            return d.querySelectorAll('button[role="option"]').length;
        }""")
        if count > 0 and count == prev_count:
            stable_ticks += 1
            if stable_ticks >= 5:
                break
        else:
            stable_ticks = 0
        prev_count = count
    # The final count goes back because the caller reports it — 'scrolled to the bottom'
    # is worth nothing in a log without the number it reached.
    return prev_count


async def _read_every_model_the_site_lists(page, type_labels):
    """Open the picker on ALL types and read every row the site shows. Returns (rows, error).

    Everything that touches the page in catalogue verification happens here: opening the model
    picker, switching the input-type filter to All, scrolling until the virtualised list stops
    growing, and reading the rows out. What comes back is plain data, so the comparison that
    follows needs no browser at all.

    `error` is a dict on any of the five ways this can give up, and it is the CALLER'S to
    return unchanged — verification is designed to report a problem rather than raise, so every
    one of those exits has to reach the caller's return value intact.
    """
    if not await wait_for_picker_btn(page):
        return None, {"error": "model picker never appeared"}
    opened = await page.evaluate("""() => {
        const btn = Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label') || '').includes('Selected model')
                || (b.getAttribute('aria-label') || '').includes('Click to change'));
        if (btn) { btn.click(); return true; }
        return false;
    }""")
    if not opened:
        return None, {"error": "could not open model picker"}
    await page.wait_for_timeout(600)

    # Select "All" in the TYPE dropdown — a precise, scoped JS click
    # (find the listbox containing "All<digits>", click the option
    # whose text is EXACTLY that pattern) rather than a page-wide fuzzy
    # text locator, which previously matched an unrelated model card by
    # accident and changed the live form's selection.
    type_dd = page.locator('button[aria-label="Input type filter"]')
    if not await type_dd.is_visible(timeout=2000):
        await page.keyboard.press("Escape")
        return None, {"error": "type filter dropdown not found"}
    # Open the type dropdown ROBUSTLY. This used to be a bare
    # `.click(timeout=3000)` — a real actionability-gated click that hung
    # (and, because it raised, SKIPPED the entire catalog-verification
    # failsafe) whenever the dialog was still settling or briefly overlaid.
    # Scroll it in, give the real click more room, then fall back to a direct
    # JS click (like every other interaction in this function) so one slow
    # click can never abandon the whole recovery pass again.
    try:
        await type_dd.scroll_into_view_if_needed(timeout=2000)
    except Exception:
        pass
    try:
        await type_dd.click(timeout=8000)
    except Exception:
        await page.evaluate("""() => {
            const b = document.querySelector('button[aria-label="Input type filter"]');
            if (b) b.click();
        }""")
    await page.wait_for_timeout(400)
    picked_all = await page.evaluate(r"""() => {
        const dd = Array.from(document.querySelectorAll('[role="listbox"], [role="menu"]'))
            .find(el => /All\s*\d/.test(el.textContent || ''));
        if (!dd) return false;
        const opt = Array.from(dd.querySelectorAll('[role="option"], [role="menuitem"]'))
            .find(e => /^All\s*\d+$/.test((e.textContent || '').trim()));
        if (!opt) return false;
        opt.click();
        return true;
    }""")
    if not picked_all:
        await page.keyboard.press("Escape")
        await page.keyboard.press("Escape")
        return None, {"error": "could not select All in type filter"}
    await page.wait_for_timeout(500)

    # Also select the "All models (N)" function-category pill — same
    # precise pattern, scoped to its own aria-label prefix.
    await page.evaluate("""() => {
        const btn = Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label') || '').startsWith('All models'));
        if (btn) btn.click();
    }""")
    await page.wait_for_timeout(300)

    # Clear any search text left over from a previous interaction.
    await page.evaluate("""() => {
        const inp = document.querySelector('[role="dialog"] input[placeholder*="Search models"]');
        if (inp) { inp.value = ''; inp.dispatchEvent(new Event('input', {bubbles: true})); }
    }""")
    await page.wait_for_timeout(300)

    # Scroll to load EVERY row into the DOM before reading. This must reach the
    # true bottom of the combined "All" list (1000+ models), so:
    #  - jump to scrollHeight each pass (not +800px) — as new rows lazy-load,
    #    scrollHeight grows, so this reliably drives to the real end instead of
    #    creeping and possibly running out of iterations on a long list;
    #  - wait 300ms (was 100) so a slow lazy-load batch has time to append;
    #  - only conclude "done" after 5 consecutive no-growth passes (~1.5s of no
    #    new rows). The old 3×100ms=300ms threshold stopped early whenever the
    #    site took longer than that to load the next batch — the exact "it never
    #    reaches the bottom" bug.
    _rows = await _scroll_until_the_list_stops_growing(page)
    print(f"  [verify] scrolled the All-list to the bottom: {_rows} rows loaded", flush=True)

    site_rows = await page.evaluate(_READ_ALL_MODELS_JS, type_labels)
    await page.keyboard.press("Escape")
    await page.wait_for_timeout(200)

    if not site_rows:
        return None, {"error": "no rows read after selecting All — picker may not have responded as expected"}
    return site_rows, None



def _hide_models_the_site_no_longer_lists(discovered, our_pairs, site_pairs, our_by_pair):
    """Hide the models we hold that the site's own list no longer shows. Returns
    (what looked missing, how many were actually hidden).

    Hidden, never deleted — the profile stays, it is simply filtered out of every list and
    count, and it un-hides itself the moment this check sees it again.

    THE SAFEGUARD IS THE POINT. "Hidden" here means "not in the site list I just read", so an
    INCOMPLETE read makes a whole tail of real, live models look missing. Genuine removals
    between runs are always a handful. So if the read came back far short of our catalog, or an
    implausible number suddenly look missing, this reports and hides NOTHING rather than nuking
    live models — they cost nothing to leave alone, because the next good read would un-hide
    them anyway.
    """
    extra_in_ours = sorted(our_pairs - site_pairs)

    # AUTO-HIDE extra_in_ours — mirrors exactly what the main scan
    # loop's own reconciliation already does for models it finds
    # missing (hide, never delete — the profile stays, just filtered
    # out of every list/count, and un-hides itself automatically the
    # moment this same check sees it again). This is a pure data
    # mutation (no navigation needed), so it happens right here rather
    # than back in main(). Auto-ADDING missing_from_ours needs actual
    # page navigation per type, so that half happens in main() instead,
    # using this same read-only report.
    # SAFEGUARD against hiding off an INCOMPLETE read. Hiding here is "our model
    # isn't in the site list I just read" — so if that read fell short (the
    # All-list didn't fully scroll), a whole tail of real, live models looks
    # "missing" and would be wrongly hidden. Genuine removals between runs are
    # always a handful, and the read should return roughly what we have. So if
    # the read came back far short of our catalog, OR an implausible number of
    # models suddenly look missing, treat it as a bad read and SKIP auto-hiding
    # this run (report instead) rather than nuking live models. They un-hide
    # themselves automatically on the next good read anyway.
    # ONE BELT, NOT TWO, and the second one is gone because it could never be the deciding vote.
    #
    # This read `if not _read_ok or len(extra_in_ours) > _hide_cap:` — where _read_ok asked
    # whether the site list came back at least 90% the size of ours. The arithmetic makes that
    # term unreachable: extra_in_ours is our_pairs minus site_pairs, so satisfying a cap of 3%
    # means the read already contained 97% of ours, comfortably over the 90% the other term
    # asks for. A read short enough to fail it always leaves far more than the cap looking
    # missing, so the cap has always fired first.
    #
    # IT ONLY STAYS UNREACHABLE WHILE THE CAP IS SMALL. Raise the cap past a tenth of the
    # catalogue and the read-length term starts mattering again — so that arithmetic is asserted
    # in tests/test_discovery_cannot_wipe_the_catalogue.py, which goes red and says to put the
    # guard back. A check that fails when the assumption breaks is worth more than a line that
    # cannot run. Owner's call, 19 August.
    _HIDE_CAP_FRACTION = 0.03
    _hide_cap = max(30, int(_HIDE_CAP_FRACTION * len(our_pairs)))
    hidden_count = 0
    if len(extra_in_ours) > _hide_cap:
        print(f"  ⚠ Verification read {len(site_pairs)} site pairs vs our {len(our_pairs)}, "
              f"with {len(extra_in_ours)} looking missing — too suspicious to be real removals "
              f"(likely a partial list read). SKIPPING auto-hide this run to protect live models.",
              flush=True)
    else:
        for pair in extra_in_ours:
            our_row = our_by_pair.get(pair)
            if our_row and not our_row.get("hidden", False):
                our_row["hidden"] = True
                hidden_count += 1
        if hidden_count:
            save_discovered(discovered)
    return extra_in_ours, hidden_count


async def verify_catalog_deep(page, discovered):
    """Final, additive sanity pass — does NOT touch or change the deep-scan
    loop above in any way, and never adds/hides/deletes anything on its own.
    Selects "All" in the model picker's own type-filter dropdown (one single
    pass sees every type, instead of the per-type-page loop above), scrolls
    to load every row, and reads each row's exact name + type + popular +
    unpublished + favorited straight from the live site — the same
    information the deep scan above already collects, just re-derived
    through a completely different code path (no re-use of scanned_types /
    site_keys from the loop above) as a genuine cross-check.

    This specifically catches the case a raw total-count comparison can't:
    a model listed under several categories on the site but only recorded
    under some of them here (or the reverse) — since it diffs by the exact
    (name, type) pair, not just a count.

    Per explicit, later user request, existence mismatches are now ALSO
    acted on automatically, not just reported:
      - extra_in_ours (we have it, site doesn't) → auto-HIDDEN here directly
        (pure data mutation, no navigation needed) — same "hide, never
        delete" semantics as the main loop's own reconciliation.
      - a pair the site has that we already know but is currently hidden →
        auto-UNHIDDEN here directly (also no navigation/re-scan needed —
        we already have a full profile for it).
      - missing_from_ours (genuinely unknown to us) → still just reported
        by THIS function; main() acts on that list right after calling
        this, since adding a model needs real page navigation per type
        (see _scan_or_copy_names), which belongs in main()'s own flow, not
        buried inside this dialog-scoped helper.
    partial_multi_type stays report-only — genuinely ambiguous (which
    type(s) should be added/removed isn't a single obvious action the way
    "hide" or "unhide" is), so it's surfaced for a human to look at rather
    than guessed at automatically.
    popular/favorited/unpublished are also applied directly onto the
    matching entries (see attrs_updated below): this single pass reads the
    exact same three flags sync_popular_favorites.py's slower per-type-page
    loop already wrote without asking, so this just replaces that loop with
    a faster path to the same, already-accepted behavior.
    Any failure here is swallowed and returned as an "error" key — it can
    never affect the real discovery result already saved before this runs.
    """
    label_to_type = {p["label"]: p["type"] for p in KNOWN_PAGE_TYPES}
    type_labels = list(label_to_type.keys())
    try:
        site_rows, _read_err = await _read_every_model_the_site_lists(page, type_labels)
        if _read_err is not None:
            return _read_err

        # Build the site-side (name, type_code) set — ONE row can carry
        # MULTIPLE type badges (e.g. "Hunyuan Video" showing both "Text to
        # Video" and "Image to Video" on the same card), so this adds a
        # pair for EVERY badge on the row, not just one. Rows with ZERO
        # matched badges are kept out of the diff (nothing reliable to
        # compare) but counted separately so a structural read failure is
        # visible rather than silently ignored.
        site_pairs = set()
        unmatched_type = []
        for row in site_rows:
            type_codes = [label_to_type[lbl] for lbl in row["type_labels"] if lbl in label_to_type]
            if type_codes:
                for type_code in type_codes:
                    site_pairs.add((_clean_name(row["name"]), type_code))
            else:
                unmatched_type.append(row["name"])

        # platform_name, not name: a model with multiple types gets a
        # disambiguation suffix in OUR "name" (e.g. "Alibaba - Happy Horse
        # [I2V]"), but the site's plain-name view has no such suffix for any
        # type. Comparing raw "name" treated every multi-type model as a
        # totally different (and therefore "missing") entry — same fix
        # get_existing_keys()/the hide-show reconciliation above already use.
        live_models = [m for m in discovered["models"] if not m.get("hidden", False)]
        our_pairs = {(_clean_name(m.get("platform_name", m["name"])), m["type"]) for m in live_models}
        our_by_pair = {(_clean_name(m.get("platform_name", m["name"])), m["type"]): m for m in live_models}
        # ALL models regardless of hidden status — needed to tell "genuinely
        # unknown" apart from "we already have this, it's just hidden" when
        # deciding what counts as missing_from_ours below. get_existing_keys()
        # (used everywhere else in this file) makes the identical distinction.
        all_pairs = {(_clean_name(m.get("platform_name", m["name"])), m["type"]) for m in discovered["models"]}
        all_by_pair = {(_clean_name(m.get("platform_name", m["name"])), m["type"]): m for m in discovered["models"]}
        # Same row mapped under EACH of its type codes — popular/favorited/
        # unpublished are row-level attributes (not per-type), so reusing
        # the same row's data for every type pair it belongs to is correct.
        site_row_by_pair = {}
        for row in site_rows:
            for lbl in row["type_labels"]:
                type_code = label_to_type.get(lbl)
                if type_code:
                    site_row_by_pair[(_clean_name(row["name"]), type_code)] = row

        # Genuinely unknown to us at all — these need a real scan-or-copy.
        missing_from_ours = sorted(site_pairs - all_pairs)
        # Known to us but currently hidden, and the site says it's live —
        # just un-hide (cheap, no navigation), never re-scan/re-add
        # something we already have a full profile for.
        should_unhide = sorted(site_pairs & (all_pairs - our_pairs))
        unhidden_count = 0
        for pair in should_unhide:
            row = all_by_pair.get(pair)
            if row and row.get("hidden", False):
                row["hidden"] = False
                unhidden_count += 1
        if unhidden_count:
            save_discovered(discovered)

        extra_in_ours, hidden_count = _hide_models_the_site_no_longer_lists(
            discovered, our_pairs, site_pairs, our_by_pair)

        # For every (name, type) BOTH sides agree exists, also diff AND
        # APPLY the per-model flags themselves — popular/favorited/
        # unpublished. This is exactly what sync_popular_favorites.py's own
        # per-type-page loop already does (see its m["popular"]/
        # m["favorited"]/m["unpublished"] assignments) — this single "All"
        # pass reads the same three flags for every model in one screen, so
        # it can take over that job outright rather than just reporting a
        # diff a separate, slower script would still need to go fix.
        # site_pairs/our_pairs are built from live_models (hidden excluded),
        # so this never touches a hidden model's stored flags.
        attr_mismatches = []
        attrs_updated = 0
        for pair in site_pairs & our_pairs:
            site_row = site_row_by_pair.get(pair)
            our_row = our_by_pair.get(pair)
            if not site_row or not our_row:
                continue
            diffs = {}
            for field in ("popular", "favorited", "unpublished"):
                site_val = bool(site_row.get(field, False))
                our_val = bool(our_row.get(field, False))
                if site_val != our_val:
                    diffs[field] = {"site": site_val, "ours": our_val}
                    our_row[field] = site_val
            if diffs:
                attr_mismatches.append({"name": our_row.get("name", pair[0]), "type": pair[1], "diffs": diffs})
                attrs_updated += 1
        if attrs_updated:
            save_discovered(discovered)

        # The specific case explicitly called out: a NAME the site lists
        # under multiple types where we're missing at least one of them.
        # Recomputed from a FRESH live-model pass, not the original
        # our_pairs snapshot from before this function's own auto-hide/
        # auto-unhide ran — using the stale snapshot here reported a
        # "mismatch" for cases THIS SAME function call had already fixed
        # moments earlier (confirmed live: "Hunyuan Video"'s extra I2V
        # association was auto-hidden above, then still printed here as if
        # still wrong, purely because this read from the pre-hide set).
        our_pairs_after = {
            (m.get("platform_name", m["name"]), m["type"])
            for m in discovered["models"] if not m.get("hidden", False)
        }
        site_types_by_name = {}
        for name, type_code in site_pairs:
            site_types_by_name.setdefault(name, set()).add(type_code)
        our_types_by_name = {}
        for name, type_code in our_pairs_after:
            our_types_by_name.setdefault(name, set()).add(type_code)
        partial_multi_type = []
        for name, site_types in site_types_by_name.items():
            if len(site_types) < 2:
                continue
            have = our_types_by_name.get(name, set())
            if have and have != site_types:
                partial_multi_type.append({
                    "name": name,
                    "site_types": sorted(site_types),
                    "our_types": sorted(have),
                })

        return {
            "site_row_count": len(site_rows),
            "site_pair_count": len(site_pairs),
            "our_pair_count": len(our_pairs),
            "unmatched_type_badge": unmatched_type[:20],
            "missing_from_ours": [{"name": n, "type": t} for n, t in missing_from_ours],
            # our_by_pair[...]["name"] — the actual DISPLAYED name (possibly
            # bracket-suffixed), not the bare platform_name used for
            # matching, so this is directly findable in Dashboard/Catalog.
            "extra_in_ours": [{"name": our_by_pair[(n, t)]["name"], "type": t} for n, t in extra_in_ours],
            "hidden_count": hidden_count,
            "unhidden_count": unhidden_count,
            "partial_multi_type": partial_multi_type,
            "attr_mismatches": attr_mismatches,
            "attrs_updated": attrs_updated,
        }
    except Exception as e:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        return {"error": str(e)}


async def _wait_interruptible(page, ms, step=300):
    """wait_for_timeout that checks the stop flag every `step` ms."""
    remaining = ms
    while remaining > 0:
        if _stop_requested():
            return True   # stopped
        chunk = min(step, remaining)
        await page.wait_for_timeout(chunk)
        remaining -= chunk
    return False


# ── API-driven model listing (replaces the per-page scroll-scrape) ────────────
# /api/models returns EVERY model with its `category` array (which includes the
# generation page-type slug, e.g. "image-to-image"), plus `unpublished` and
# `suspended` flags — the authoritative catalog. This is dramatically faster and
# more accurate than opening the picker on each of the ~8 pages and scrolling 80×
# to scrape button text. The DOM scrape stays as an automatic fallback (below)
# for when the API is unreachable. Env-agnostic via BASE_URL; auth inherited from
# the discovery context's http_credentials.
_API_MODELS = None   # raw list from /api/models, or [] if the fetch failed


async def _load_api_models(page):
    """Fetch the authoritative full catalog from /api/models ONCE per run, with
    retries. This is what GUARANTEES complete per-category discovery: it's a
    single HTTP request returning every model, immune to page-load timing (the
    thing the DOM scrape below is at the mercy of).

    Robustness matters here. A SUCCESSFUL load is cached for the whole run (the
    catalog doesn't change mid-run). A FAILURE is NOT cached permanently — the
    only reasons this fails are a transient/slow/not-yet-authenticated session,
    so we retry with backoff (giving the site ~10s to be ready) before giving
    up. The previous version cached the very first failure and then DOM-scraped
    EVERY category for the rest of the run — one early hiccup silently dropped
    the whole run onto the fragile, timing-dependent path."""
    global _API_MODELS
    if _API_MODELS:            # cache only a SUCCESSFUL (non-empty) load
        return _API_MODELS
    for _attempt in range(4):
        if _stop_requested():
            return _API_MODELS or []
        try:
            resp = await page.request.get(f"{BASE_URL}/api/models?category=all", timeout=20000)
            if resp.status == 200:
                data = await resp.json()
                models = data if isinstance(data, list) else (data.get("models") or data.get("data") or [])
                if models:
                    _API_MODELS = models
                    print(f"  [API] loaded {len(models)} model(s) from /api/models", flush=True)
                    return _API_MODELS
                print(f"  [API] /api/models returned an empty list (attempt {_attempt+1}/4) — retrying", flush=True)
            else:
                print(f"  [API] /api/models returned {resp.status} (attempt {_attempt+1}/4) — retrying", flush=True)
        except Exception as e:
            print(f"  [API] model list fetch failed (attempt {_attempt+1}/4: {e}) — retrying", flush=True)
        # Backoff: 1.5s, 3s, 4.5s between attempts — lets a slow/just-loading
        # session catch up before we ever consider DOM-scraping.
        await page.wait_for_timeout(1500 * (_attempt + 1))
    # Genuinely unavailable after real retries — fall back to the DOM scrape for
    # this run. Cache [] so each category doesn't repeat the full backoff.
    _API_MODELS = []
    print("  [API] /api/models unavailable after retries — DOM-scraping each category instead", flush=True)
    return _API_MODELS


def _api_names_for_type(api_models, page_types, type_code):
    """Names of every non-suspended model whose category set includes the given
    page-type. A model listed under several generation pages (e.g. both
    text-to-image and image-to-image) is returned for EACH — matching the old
    per-page scrape, which found it in every picker it appeared in."""
    # slug → type code, e.g. "image-to-image" → "I2I" (from the detected pages)
    url_slugs = {p["url"].strip("/"): p["type"] for p in page_types}
    names, seen = [], set()
    for m in api_models:
        if m.get("suspended"):
            continue
        cats = m.get("category") or []
        if isinstance(cats, str):
            cats = [cats]
        model_types = {url_slugs[c] for c in cats if c in url_slugs}
        if type_code in model_types:
            nm = m.get("name")
            # Skip raw slug-format names (e.g. "bytedance/seedance-2.0/fast/
            # reference-to-video"). The picker only matches a model's DISPLAY
            # name, so trying to select by a slug ALWAYS fails ("could not
            # select") — pure phantom-failure noise every run. The full-site
            # verification pass adds these correctly by their display name, so
            # nothing is lost by not attempting them in the fast per-category pass.
            if nm and "/" in nm:
                continue
            if nm and nm not in seen:
                seen.add(nm)
                names.append(nm)
    return names


def _apply_api_popular_unpublished(discovered):
    """Set popular + unpublished from the API catalog already fetched during
    name-collection (_API_MODELS). `weight == 100` is the site's curated/popular
    set (verified: 76 ≈ the 75 the DOM scrape found); `unpublished` is the flag
    field. Authoritative and free (no extra request), and far more reliable than
    reading 'Popular'/'Unpublished' badge text off cards. FAVORITED is left
    untouched — it's set by verify_catalog_deep's per-card star scrape, since the
    account favorites API is env-global (175), not this env's ~50. No-op if the
    API list is empty (name-collection fell back to the DOM scrape)."""
    if not _API_MODELS:
        return
    flags = {}
    for m in _API_MODELS:
        nm = m.get("name")
        if nm:
            flags[nm] = (m.get("weight") == 100, bool(m.get("unpublished")))
    changed = 0
    for m in discovered.get("models", []):
        nm = m.get("platform_name", m["name"])
        f = flags.get(nm)
        if not f:
            continue
        pop, unp = f
        if bool(m.get("popular")) != pop or bool(m.get("unpublished")) != unp:
            changed += 1
        m["popular"] = pop
        m["unpublished"] = unp
    pop_n = sum(1 for m in discovered.get("models", []) if m.get("popular"))
    unp_n = sum(1 for m in discovered.get("models", []) if m.get("unpublished"))
    print(f"  [API] popular/unpublished applied: {pop_n} popular, {unp_n} unpublished ({changed} changed)")


def _apply_favorited_scrape_guarded(discovered, fav_set, rows_before):
    """Write the scraped favourites onto the catalog — unless the scrape looks incomplete.

    THE MEASURED BUG. This write is MEMBERSHIP-BASED: every model not in fav_set is set to
    favorited=False. So a scrape that under-reads does not lose a little, it wipes the lot. And
    the scrape does under-read: across the retained logs it returned 0 on six occasions. The one
    that happened during a Popular/Favourites sync was refused, because sync has the guard below
    ("scrape found only 0 vs 36 already favorited — keeping existing favorites this run"). The
    four that happened during discovery all wrote favorited=false to every model, saved, and
    printed "Done!  0 errors". The dev catalog was observed going 9 -> 0 -> 9 across three
    discovery runs ninety seconds apart with nobody touching a star.

    WHAT IT COSTS. run_scheduled resolves a "Favorites" queue from this flag at fire time, so a
    scheduled favourites run that fires after a bad discovery run executes ZERO models and
    reports success. Two identical scrapes, one guarded caller and one unguarded, and the
    catalog's answer depended on which ran last.

    ROWS ON BOTH SIDES, not names. A scraped name can expand to several catalog rows — today 9
    favorited rows collapse to 6 platform_names, with one name owning 4 of them — so comparing
    6 scraped names against 9 existing rows compares different units and mis-calibrates the
    trigger. Projecting the scrape onto rows first means a healthy scrape scores 9 against 9.

    A STOP MID-SCRAPE IS NOT AN ANSWER. The scroll loop breaks on the stop flag and still
    returns what it had, so a cancelled scrape looks like a small one. Never persist it.

    This does NOT mask a site-side problem: the under-read is stated plainly in the log, in the
    same words sync uses, and nothing is retried or worked around. The next healthy scrape still
    applies genuine un-favourites.
    """
    if fav_set is None:
        return                                  # scrape failed outright — leave the flags alone
    if _stop_requested():
        print("  [Favorites] stop requested mid-scrape — keeping existing favorites")
        return
    models = discovered.get("models", [])
    rows_after = sum(1 for m in models if m.get("platform_name", m["name"]) in fav_set)
    if rows_before >= 5 and rows_after < rows_before / 2:
        print(f"  [Favorites] scrape found only {rows_after} vs {rows_before} already "
              f"favorited — likely incomplete; keeping existing favorites this run")
        return
    for m in models:
        m["favorited"] = m.get("platform_name", m["name"]) in fav_set
    print(f"  [Favorites] applied to catalog: {rows_after} favorited")


# _collect_favorited_pinned MOVED to scan_shared.collect_pinned_favorites (E6) — the
# sync file's superset implementation, shared instead of drifting. This caller does
# not navigate first (goto_first=False) and ignores the saw-the-end marker, exactly
# as its own copy behaved.


async def collect_all_model_names(page, page_type, page_types=None):
    # API-first: authoritative, instant, no navigation/scroll. Falls through to
    # the DOM scrape only if the API is unavailable OR returns nothing for this
    # type (which would be suspicious — better to double-check via the picker).
    api_models = await _load_api_models(page)
    if api_models:
        names = _api_names_for_type(api_models, page_types or KNOWN_PAGE_TYPES, page_type["type"])
        if names:
            print(f"  [API] {page_type['type']}: {len(names)} model(s)", flush=True)
            return names
        print(f"  [API] no models for {page_type['type']} — falling back to DOM scrape", flush=True)

    try:
        await page.goto(f"{BASE_URL}{page_type['url']}", wait_until="domcontentloaded", timeout=30000)
    except Exception:
        pass
    if await _wait_interruptible(page, 1500):
        return []
    try:
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(150)
    except Exception:
        pass
    if _stop_requested():
        return []

    if not await wait_for_picker_btn(page):
        return []

    opened = await page.evaluate("""() => {
        const btn = Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label') || '').includes('Selected model'));
        if (btn) { btn.click(); return true; }
        return false;
    }""")
    if not opened: return []
    if await _wait_interruptible(page, 800):
        await page.keyboard.press("Escape")
        return []

    await page.evaluate("""() => {
        const btn = Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label') || '').startsWith('All models'));
        if (btn) btn.click();
    }""")
    if await _wait_interruptible(page, 300):
        await page.keyboard.press("Escape")
        return []

    await page.evaluate("""() => {
        const inp = document.querySelector('[role="dialog"] input[placeholder*="Search models"]');
        if (inp) { inp.value = ''; inp.dispatchEvent(new Event('input', {bubbles: true})); }
    }""")
    if await _wait_interruptible(page, 400):
        await page.keyboard.press("Escape")
        return []

    print("  Scrolling to load all models...", flush=True)
    prev_count = 0
    # FIX: require count > 0 before the stable-count break so that a count==0
    # on the first iteration (scroll-area selector not yet rendered) doesn't
    # exit immediately having discovered nothing.
    stable_ticks = 0
    for _ in range(80):
        if _stop_requested():
            break
        await page.evaluate("""() => {
            const vp = document.querySelector('[data-radix-scroll-area-viewport]');
            if (vp) vp.scrollTop += 800;
        }""")
        await page.wait_for_timeout(100)
        count = await page.evaluate(with_slot_stop("""() => {
            const d = document.querySelector('[role="dialog"]');
            if (!d) return 0;
            return Array.from(d.querySelectorAll('button'))
                .filter(b => VISIBLE(b) && !b.getAttribute('aria-label')
                    && b.innerText.trim().length > 2).length;
        }"""))
        if count > 0 and count == prev_count:
            stable_ticks += 1
            if stable_ticks >= 2:  # two consecutive stable ticks = fully loaded
                break
        else:
            stable_ticks = 0
        prev_count = count

    names = await page.evaluate(with_slot_stop("""() => {
        const d = document.querySelector('[role="dialog"]');
        if (!d) return [];
        // Real model cards live inside the scrollable viewport.
        // Category filter buttons (e.g. "Text to Image", "Image to 3D") are in
        // the fixed header above the scroll area — scoping to the viewport
        // excludes them structurally, regardless of what OTOY adds in the future.
        const scrollVP = d.querySelector('[data-radix-scroll-area-viewport]');
        const root = scrollVP || d;
        // Secondary safety net for any UI chrome that leaks into the viewport
        const SKIP = new Set([
            'close', 'cancel', 'back', 'next', 'ok', 'done', 'submit', 'clear',
            'all models', 'favorites', 'featured', 'selected', 'search', 'load more',
            'text to image', 'image to image', 'text to video', 'image to video',
            'video to video', 'image to 3d', 'text to audio', 'audio to audio'
        ]);
        const seen = new Set();
        return Array.from(root.querySelectorAll('button'))
            .filter(b => VISIBLE(b) && !b.getAttribute('aria-label'))
            .map(b => (b.innerText || '').trim().split('\\n')[0].trim())
            // was n.length > 3 — silently dropped every real 1-3 char model
            // name (LTX, OVI, UNO, USO confirmed missing for exactly this
            // reason: all four are exactly 3 characters). > 1 still clears
            // stray single characters/icons rendered as text while keeping
            // genuine short names; the SKIP set below is the real defense
            // against UI chrome, not name length.
            .filter(n => n && n.length > 1 && n.length < 100
                && !SKIP.has(n.toLowerCase()) && !seen.has(n) && seen.add(n));
    }"""))

    await page.keyboard.press("Escape")
    await page.wait_for_timeout(200)
    return names


async def _select_model_for_discovery(page, model_name):
    """Open the model picker, search, and click the matching model — the pure
    SELECTION half of select_model_and_scan(), factored out (2026-07-10, no
    behavior change) so a caller that only needs to LAND on a model — not run
    its full deep settings scan — can reuse it. Concretely: a model being
    COPIED from the master catalog already has its settings known, but NOT its
    per-environment cost (the master catalog doesn't carry cost at all — see
    project_otoy_feature_backlog memory), so it still needs one real page
    visit to read that. Returns the 'unpublished' flag (bool) on success,
    None on failure (mirrors select_model_and_scan's None-on-failure
    convention)."""
    if _stop_requested():
        return None
    opened = await page.evaluate("""() => {
        const btn = Array.from(document.querySelectorAll('button'))
            .find(b => (b.getAttribute('aria-label') || '').includes('Selected model'));
        if (btn) { btn.click(); return true; }
        return false;
    }""")
    if not opened: return None
    if await _wait_interruptible(page, 600):
        await page.keyboard.press("Escape")
        return None

    try:
        inp = page.locator('[role="dialog"] input[placeholder*="Search models"]').first
        await inp.wait_for(state="visible", timeout=5000)
        if _stop_requested():
            await page.keyboard.press("Escape")
            return None
        search_term = model_name.replace('[', '').replace(']', '').replace('{', '').replace('}', '').strip()
        await inp.fill(search_term)
        if await _wait_interruptible(page, 400):
            await page.keyboard.press("Escape")
            return None
    except Exception:
        await page.keyboard.press("Escape")
        return None

    # Reads the same "Unpublished" badge sync_popular_favorites.py reads
    # (identical leaf-text-node detection, verified against the real site) —
    # captured HERE, on first discovery, so a newly-found model doesn't have
    # to wait for the next sync pass to get this flag.
    click_result = await page.evaluate(with_slot_stop(f"""() => {{
        const d = document.querySelector('[role="dialog"]');
        if (!d) return {{ clicked: false, unpublished: false }};
        const target = {repr(model_name)}.toLowerCase();
        const match = Array.from(d.querySelectorAll('button'))
            .filter(b => VISIBLE(b) && !b.getAttribute('aria-label'))
            .find(b => {{
                const first = (b.innerText || '').trim().split('\\n')[0].trim().toLowerCase();
                return first === target || first.includes(target) || target.includes(first);
            }});
        if (!match) return {{ clicked: false, unpublished: false }};
        const unpublished = Array.from(match.querySelectorAll('*'))
            .some(el => el.children.length === 0
                && el.textContent.trim().toLowerCase() === 'unpublished');
        match.click();
        return {{ clicked: true, unpublished }};
    }}"""))

    if not click_result["clicked"]:
        await page.keyboard.press("Escape")
        return None

    if await _wait_interruptible(page, 400):
        await page.keyboard.press("Escape")
        return None
    if await page.evaluate("""() => !!document.querySelector('[role="dialog"]')"""):
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(150)

    if await _wait_interruptible(page, 500):
        return None
    return click_result["unpublished"]


async def _select_with_retry(page, model_name, attempts=4):
    """Select a model in the picker, retrying a few times before giving up.

    Selection is occasionally FLAKY — the picker dialog isn't mounted yet, or the
    search filter hasn't settled — and a single try returns None. With no retry
    that dropped the model from the scan entirely, which is what made ~half the
    models fail a full "Update All" (they only succeeded later when a fresh
    environment switch happened to retry them). A short wait + re-open recovers
    almost all of them within one pass. The first-try success path is unchanged
    (returns immediately, no added time). Stops right away on a cancel."""
    for _attempt in range(attempts):
        if _stop_requested():
            return None
        result = await _select_model_for_discovery(page, model_name)
        if result is not None:
            return result
        if _attempt < attempts - 1:
            await page.wait_for_timeout(700)   # let the page/picker settle, then re-open + retry
    return None


# Full upload-slot capture — the one thing models_discovered.json never stored
# but the run engine's cheat sheet (model_requirements.json) needs: every file
# input's label, required flag, and accepted media types. Ported verbatim from
# scan_models.py's proven capture. A freshly-selected model has empty slots, so
# the Browse buttons + "Required" markers are already visible (no clearing step
# needed here the way the old standalone scanner needed one).
REPEATING_GROUPS_JS = with_slot_stop(r"""() => {
    // A LIST, NOT A FIELD. Some forms hold a heading and a button that creates a row of boxes
    // under it — the LoRA group (a Path and a Weight Name per entry), Bria's keypoints. The
    // rows do not exist until the button is pressed, so a form like this scans as having no
    // fields at all, and a model whose only required input lives in one reads as input-less.
    //
    // Measured before this existed: ZERO of 1,207 models recorded such a group, and several
    // plainly have one. Bria's keypoint erasers failed every attempt of every run partly
    // because nothing in our records said the field was there.
    //
    // NOTED, NOT OPENED — the owner's decision (2026-09-02). The scan writes down that the
    // list exists and what it is called; it does not press the button. So this costs one DOM
    // pass and cannot leave a half-filled row behind on a form it does not own.
    const out = [];
    for (const b of Array.from(document.querySelectorAll('button'))) {
        if (!ADD_BUTTON(b)) continue;
        // WHAT THE LIST IS CALLED: the nearest heading above the button, found the same way a
        // box's own name is. Climb until something short and label-shaped turns up, and stop
        // at the slot boundary so this never reads the whole form's text.
        // THE NEAREST HEADING, not the shortest text on the way up. Keeping whatever short
        // text the climb last saw ends at the OUTERMOST container, which on a form with two
        // groups returns both of them plus the button captions — the first version of this
        // named the LoRA list "LoRAs* Path* Weight Name + Add Delete Prompt". Asking each
        // ancestor for its own heading and stopping at the first one that answers gives the
        // heading that actually belongs to this button.
        let label = '', el = b.parentElement;
        for (let i = 0; i < 8 && el; i++) {
            if (SLOT_STOP(el)) break;
            const h = el.querySelector('h1,h2,h3,h4,h5,h6,legend,label');
            if (h) {
                const t = (h.innerText || h.textContent || '').replace(/\s+/g, ' ').trim();
                if (t && t.length < 90) { label = t; break; }
            }
            el = el.parentElement;
        }
        out.push({
            label: label.slice(0, 70),
            button: ((b.getAttribute('aria-label') || '') + ' '
                     + (b.innerText || '')).replace(/\s+/g, ' ').trim().slice(0, 40),
            // Whether the group itself is marked required — the signal that decides whether a
            // model can run at all without opening it.
            required: /\*|required/i.test(label),
        });
    }
    return out;
}""")


FILE_INPUTS_JS = """() => {
    return Array.from(document.querySelectorAll('input[type="file"]')).map((inp) => {
        const acc = inp.getAttribute('accept') || '';
        const accepts = [];
        if (/image|jpg|jpeg|png|webp|gif/i.test(acc)) accepts.push('image');
        if (/video|mp4|webm|mov|avi/i.test(acc)) accepts.push('video');
        if (/audio|mp3|wav|flac|m4a|ogg|aiff/i.test(acc)) accepts.push('audio');
        let label = '', required = false, p = inp.parentElement;
        for (let i = 0; i < 20 && p && p !== document.body; i++) {
            const leaves = Array.from(p.querySelectorAll('*')).filter(el => el.children.length === 0);
            if (!required && leaves.some(el => el.textContent.trim() === 'Required')) required = true;
            if (!label) {
                const lbl = leaves.find(el => {
                    const t = el.textContent.trim();
                    return /^(image files?|video files?|audio files?|reference image|input image|source image|upload image|input video)/i.test(t) && t.length < 60;
                });
                if (lbl) label = lbl.textContent.trim();
            }
            if (label && required) break;
            p = p.parentElement;
        }
        return {label, required, accepts, accept_attr: acc.slice(0, 120)};
    });
}"""


# ONE ROUND TRIP FOR THE FOUR READS OF ONE UNCHANGED FORM (B42, 2026-09-10). The four programs
# below ran as four separate evaluates per model - three avoidable round trips, about 3,400 per
# full scan. Each keeps its own function scope, and each part is try/caught INSIDE the page so
# one part throwing cannot blank the other three (the shape the A9 fix taught: a blank record and
# a crashed scan must never look the same). Wrapped at definition; with_slot_stop is idempotent on
# text already spliced, so the parts that were wrapped at their own definitions are unchanged.
SCAN_ALL_JS = with_slot_stop("""() => {
    const out = {};
    const part = (name, fn) => { try { out[name] = fn(); } catch (e) { out[name + '_error'] = String(e); } };
    part('settings', (""" + SCAN_SETTINGS_JS + """));
    part('deep', (""" + DEEP_SCAN_JS + """));
    part('file_inputs', (""" + FILE_INPUTS_JS + """));
    part('repeating_groups', (""" + REPEATING_GROUPS_JS + """));
    return out;
}""")


async def select_model_and_scan(page, model_name):
    unpublished = await _select_with_retry(page, model_name)
    if unpublished is None:
        # Return a 2-tuple (not a bare None) so the caller's
        # `settings, extras = await select_model_and_scan(...)` unpack succeeds and
        # reaches its own clean "could not select" handling, instead of crashing on
        # the unpack — that crash was the confusing "cannot unpack non-iterable
        # NoneType object" printed for every dropped model.
        return None, None
    try:
        _all = await page.evaluate(SCAN_ALL_JS) or {}
    except Exception as e:
        print(f"    scan FAILED for this model — recorded with empty fields: {str(e)[:120]}")
        _all = {}
    basic_settings = _all.get("settings") or []

    # Deep scan — captures aria-labeled buttons, Radix sliders, comboboxes,
    # toggles, selects, AND (added) every text field + every "Required"
    # marker. The text_fields/required_fields aren't merged into settings
    # (merge_enhanced only handles button-group-style controls); they're
    # returned separately so the caller stores them as their own model keys —
    # same treatment as auto_trainer.py, so the button-triggered "Update New
    # Models"/"Update All Models" discovery records the exact same required-
    # field data the standalone re-run does.
    # COMPLETENESS FIX: a model added via THIS quick-reconcile path used to get
    # settings/text_fields/required_fields/unrecognized_controls (below), but
    # help_tooltips and the has_*_input/has_prompt capability flags did not —
    # those were only ever captured by auto_trainer.py's separate `--resume`
    # pass, which SKIPS any model already marked auto_trained=True... and this
    # function's caller stamps that flag on immediately after adding the entry.
    # So a model discovered here permanently never got them. Fix: capture both
    # right here, inline, so a newly-discovered model gets ONE complete scan,
    # not a partial one waiting on a follow-up step that never actually runs
    # for it. DEEP_SCAN_JS already computes has_prompt/has_sample_button/
    # has_image_input/has_video_input/has_audio_input (see auto_trainer.py) —
    # it just wasn't being read out into the returned extras before now.
    extras = {"text_fields": [], "required_fields": [], "required_text_field_count": 0,
              "unrecognized_controls": [], "has_prompt": False, "has_sample_button": False,
              "has_image_input": False, "has_video_input": False, "has_audio_input": False,
              "help_tooltips": [], "unpublished": unpublished,
              # lists a row can be added to — noted, never opened (see REPEATING_GROUPS_JS)
              "repeating_groups": []}
    try:
        if _all.get("deep_error"):
            raise RuntimeError(_all["deep_error"])
        deep = _all.get("deep")
        if deep:
            basic_settings = merge_enhanced(basic_settings, deep)
            extras["text_fields"] = deep.get("text_fields", [])
            extras["required_fields"] = deep.get("required_fields", [])
            extras["required_text_field_count"] = sum(
                1 for t in deep.get("text_fields", [])
                if t.get("required") and not t.get("is_main_prompt"))
            extras["unrecognized_controls"] = deep.get("unrecognized_controls", [])
            extras["has_prompt"] = deep.get("has_prompt", False)
            extras["has_sample_button"] = deep.get("has_sample_button", False)
            extras["has_image_input"] = deep.get("has_image_input", False)
            extras["has_video_input"] = deep.get("has_video_input", False)
            extras["has_audio_input"] = deep.get("has_audio_input", False)
    except Exception as e:
        # SAY SO. This was `pass`, and it hid a broken program for weeks: DEEP_SCAN_JS was
        # evaluated without its marker splice, threw "VISIBLE is not defined" on its first
        # line, and every model this function recorded came out BLANK — no prompt, no image
        # input, no required fields — with auto_trained stamped True so nothing repaired it.
        # Seventy models in the installed dev catalogue carried that signature on 2026-09-10.
        # A blank record and a crashed scan must never look the same in the log.
        print(f"    deep scan FAILED for this model — recorded with empty fields: {str(e)[:120]}")

    # Full upload-slot list — feeds the run engine's cheat sheet (Phase 3).
    extras["file_inputs"] = _all.get("file_inputs") or []

    # THE LISTS A ROW CAN BE ADDED TO. Cheap — one DOM pass, nothing pressed — and it is the
    # difference between a model reading as input-less and reading as "its inputs are behind a
    # button". See REPEATING_GROUPS_JS for what that cost us.
    extras["repeating_groups"] = _all.get("repeating_groups") or []

    try:
        extras["help_tooltips"] = await capture_help_tooltips(page)
    except Exception:
        pass

    return basic_settings, extras


async def _scan_or_copy_names(page, page_type, names, discovered, master_data, csv_active_names,
                               existing_names, new_model_names):
    """Add every name in `names` (all confirmed NEW for this page_type) to
    `discovered` — copied straight from the master catalog when already
    known there, otherwise a genuine live deep-scan via
    select_model_and_scan(). Extracted out of the main per-page_type loop
    unchanged (pure refactor, same logic, same behavior) so the new
    auto-add-from-verification step below can reuse the exact same,
    already-proven copy-or-scan path instead of a second implementation of
    it. Mutates `discovered`/`existing_names`/`master_data`/`new_model_names`
    in place (matching how the original inline code worked); returns
    (added_count, error_count, was_cancelled) for the caller's own counters.
    """
    added = 0
    errors = 0
    cancelled = False

    # Anything already known to the master catalog gets COPIED (no page
    # navigation or live scan at all — the whole point of treating the
    # master as the single source of truth). Only genuinely-unknown-
    # anywhere names need an actual live scan. Uniform for every
    # environment, Dev included.
    # Index the master ONCE for O(1) lookups instead of a linear scan per name
    # (that was O(n²) — ~1M+ comparisons when copying a full ~1100-model env).
    master_index = {}
    for _mm in master_data.get("models", []):
        master_index.setdefault((_clean_name(_mm.get("platform_name", _mm["name"])), _mm["type"]), _mm)
    names_to_copy = [n for n in names if (_clean_name(n), page_type["type"]) in master_index]
    names_to_scan = [n for n in names if n not in names_to_copy]
    if names_to_copy:
        print(f"  {len(names_to_copy)} already known via the master catalog (copying, no scan needed)")

    if not names:
        return added, errors, cancelled

    # Credits-awareness (#2 of the sync design, see project_otoy_feature_
    # backlog memory): a "new model" is by definition missing from THIS
    # environment's cost cache (see COSTS_FILE in otoy_automation.py — it's
    # environment-scoped, and the master catalog never carries cost at all,
    # since price can differ per environment). So EVERY name here — copied or
    # scanned — needs one real page visit to read its cost, which is why
    # navigation now happens up front regardless of whether anything needs a
    # full deep-scan (previously this only navigated when names_to_scan was
    # non-empty, since copies never touched the page at all).
    try:
        await page.goto(f"{BASE_URL}{page_type['url']}", wait_until="domcontentloaded", timeout=30000)
        if await _wait_interruptible(page, 2500):
            _clear_stop_flag()
            return added, errors, True
    except Exception:
        pass
    if _stop_requested():
        _clear_stop_flag()
        return added, errors, True

    await wait_for_picker_ready(page)   # prime the picker (cold start) before the first select

    for i, name in enumerate(names_to_copy, 1):
        if _stop_requested():
            print("\n⚠ Stop requested — finishing current model then stopping.")
            _clear_stop_flag()
            cancelled = True
            break
        _write_progress(detail=f"{page_type['label']}: copying {name} ({i}/{len(names_to_copy)})…")
        master_entry = master_index[(_clean_name(name), page_type["type"])]
        entry = _build_entry(name, page_type, master_entry.get("settings", []), master_entry,
                              discovered, csv_active_names, profile_override=master_entry.get("profile"))
        entry["hidden"] = False
        discovered["models"].append(entry)
        existing_names.add((name, page_type["type"]))
        # Batch the save: rewriting the whole multi-MB catalog after EVERY copied
        # model (1000+ full-file writes) was the slow part of an env switch. Save
        # every 200 here + once right after the loop — same crash-safety, far
        # fewer disk writes.
        if i % 200 == 0:
            save_discovered(discovered)
        added += 1
        new_model_names.append({"name": name, "type": page_type["type"]})
        cost_note = ""
        # Price check ONLY for ACTIVE models (the ones you'll actually run).
        # Reading a per-environment price means one slow per-model page visit
        # (~2.4s each); doing it for EVERY copied model is what made a first switch
        # into an environment take ~30-40 min (~1000 models × 2.4s). Inactive models
        # are copied instantly from the master catalog and get priced when they're
        # activated/run. This does NOT change add/remove detection — a genuinely new
        # model is still scanned in the loop below; this only skips the price lookup
        # for models you haven't activated.
        if entry.get("active"):
            try:
                if await _select_model_for_discovery(page, name) is not None:
                    cost = await _auto._read_credits_required(page)
                    if cost is not None:
                        _auto._record_model_cost(name, estimated=cost)
                        cost_note = f", ~{cost}cr"
            except Exception:
                pass
        print(f"  [{i}/{len(names_to_copy)}] {name} ... ✓ (copied from master catalog{cost_note})")

    if names_to_copy:
        save_discovered(discovered)   # flush the batched copies to disk

    if cancelled:
        return added, errors, cancelled
    if not names_to_scan:
        return added, errors, cancelled

    consecutive_fails = 0
    for i, name in enumerate(names_to_scan, 1):
        if _stop_requested():
            print("\n⚠ Stop requested — finishing current model then stopping.")
            _clear_stop_flag()
            cancelled = True
            break

        print(f"  [{i}/{len(names_to_scan)}] {name} ...", end=" ", flush=True)
        _write_progress(detail=f"{page_type['label']}: deep-scanning {name} ({i}/{len(names_to_scan)})…")
        try:
            settings, scan_extras = await select_model_and_scan(page, name)
            if settings is None:
                if _stop_requested():
                    print("(cancelled)")
                    _clear_stop_flag()
                    cancelled = True
                    break
                print("✗ could not select")
                errors += 1
                consecutive_fails += 1
                # Cascade recovery: the dominant Update-All failure mode is the
                # picker breaking mid-category and then failing for EVERY model
                # after it (one bad model left 82 of 108 unscanned in one run).
                # Light re-opens can't fix a stuck picker — a fresh page load
                # rebuilds it. After 2 in a row, reload the category page and
                # re-prime, then reset the counter so a still-broken picker
                # retries in another 2 rather than reloading on every model.
                if consecutive_fails >= 2:
                    print("     ↻ picker unresponsive — reloading page to recover…", flush=True)
                    try:
                        await page.goto(f"{BASE_URL}{page_type['url']}",
                                        wait_until="domcontentloaded", timeout=30000)
                        await wait_for_picker_ready(page)
                    except Exception:
                        pass
                    consecutive_fails = 0
                continue
            consecutive_fails = 0
            entry = _build_entry(name, page_type, settings, scan_extras, discovered, csv_active_names)
            entry["hidden"] = False
            discovered["models"].append(entry)
            existing_names.add((name, page_type["type"]))
            # BATCHED, BUT NOT LIKE THE COPY LOOP, and the difference is what a lost
            # entry costs. That loop saves every 200 because a copied model is a dict
            # copy — redoing 200 of them is instant. A SCANNED model is a page load, a
            # model selection and a deep scan: seconds each. Losing 200 to a crash
            # would throw away half an hour of work, so the same number would be the
            # wrong answer to the same-looking question.
            #
            # Ten is the compromise: a tenth of the writes, and at most ten models to
            # redo. Together with the catalogue now being written compact, a full
            # 1,147-model scan goes from about 100 seconds of serialising to about two.
            if i % 10 == 0:
                save_discovered(discovered)
            added += 1
            new_model_names.append({"name": name, "type": page_type["type"]})
            # Credits-awareness: the model is ALREADY selected on the page
            # right here (select_model_and_scan just landed on it) — no extra
            # navigation needed, just read the label it's already showing.
            cost_note = ""
            try:
                cost = await _auto._read_credits_required(page)
                if cost is not None:
                    _auto._record_model_cost(name, estimated=cost)
                    cost_note = f", ~{cost}cr"
            except Exception:
                pass
            print(f"✓ ({len(settings)} settings{cost_note})")
            # Genuinely unknown to the master catalog — write it back so it
            # stays the complete reference for every model ever found
            # anywhere, regardless of which environment found it first.
            _add_to_master_catalog(master_data, dict(entry))
        except Exception as e:
            print(f"✗ {str(e)[:60]}")
            errors += 1

    # FLUSH WHAT THE BATCH DID NOT. The loop above saves every tenth model, so without
    # this the final one to nine scanned models are dropped on the floor — and they are
    # the most expensive ones to redo, because a scan is a page load per model. This is
    # also the path a Stop takes: the loop breaks out and comes straight here, so work
    # already done survives being cancelled.
    save_discovered(discovered)

    return added, errors, cancelled


# THE --full FLAG: THE NUCLEAR OPTION.
#
# Wipes the master catalog AND every environment's own list, so the next scan rebuilds all of
# them from the site rather than reconciling against what is already known.
#
# MASTER ENVIRONMENT ONLY, and that guard is load-bearing rather than defensive. Only Dev is
# the master; Beta-Prod and Production hold catalogs that were COPIED from it, and wiping one
# of those from a non-master environment throws away a list that nothing there can rebuild.
def _apply_full_refresh_wipe():
    # --full flag: the NUCLEAR option — wipes the master catalog AND every
    # environment's own list (Dev, Beta-Prod, Production), then rebuilds
    # everything from a real, full live scan of Dev's site. Restricted to
    # Dev, since only Dev's site gets scanned. Deliberately destructive by
    # design (confirmed): the everyday "this one model changed" need is
    # covered by the per-model delete-and-relearn button instead (see
    # server.py's delete endpoints), so nobody needs to reach for this just
    # to refresh one model — this is reserved for genuinely wanting to start
    # over. Beta-Prod/Production will show zero models until each is
    # separately visited afterward (their own catch-up reconcile only runs
    # when something touches them — see FullRefreshModal's warning copy).
    if "--full" in sys.argv:
        if not _IS_MASTER_ENV:
            print(f"!! --full is Dev-only (current environment: '{_ACTIVE_ENV_KEY}') — "
                  f"running the normal quick reconcile instead.\n")
        else:
            wipe_paths = [_env_cfg.master_models_file_path()] + [
                _env_cfg.models_file_path(k) for k in _env_cfg.ENVIRONMENT_KEYS
            ]
            for _wipe_path in set(wipe_paths):
                if os.path.exists(_wipe_path):
                    os.remove(_wipe_path)
            print("Full refresh: cleared the master catalog and every environment's list.\n")



# WHAT IS ALREADY KNOWN, before the browser opens.
#
# Returns the discovered catalog, the names already in it, and whether this environment's own
# list is being created for the very first time — which changes what a scan MEANS. A first
# scan is establishing the catalog; every later one is reconciling against it, and the
# difference decides whether an absent model counts as "gone from the site" or as "not looked
# at yet".
def _load_catalog_state():
    profile_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "browser_profile_discovery")
    discovered = load_discovered()
    existing_names = get_existing_keys(discovered)
    # True only the very first time this environment's own catalog file is
    # populated (e.g. the first-ever switch to Beta-Prod/Production) — almost
    # everything found this run will be copied from Dev's master rather than
    # freshly discovered, so the dashboard popup should read as a one-time
    # catalog init, not an alarming "N new models added".
    is_bootstrap = len(existing_names) == 0
    # A live-site model already known to the MASTER catalog gets its full
    # profile COPIED instead of re-scanned — the whole point of treating the
    # master as the single source of truth (see environment_config.py's
    # module docstring). Uniform across every environment now, Dev included
    # — Dev used to short-circuit this entirely by treating its own file AS
    # the master, which meant routine Dev reconcile could silently delete
    # master data. Splitting them means Dev is just another environment here.
    master_data = _load_master_catalog()
    _grow_the_master_from_our_catalogue(master_data, discovered)      # never smaller than our own file (A26)
    print(f"Reconciling against the master catalog ({len(master_data.get('models', []))} known models)\n")

    # Load CSV active names so newly discovered models inherit active status
    csv_active_names = set()
    csv_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models_config.csv")
    if os.path.exists(csv_file):
        import csv
        with open(csv_file, newline='', encoding='utf-8') as f:
            for row in csv.DictReader(f):
                if row.get('active', '').strip().upper() == 'YES':
                    csv_active_names.add(row['name'].strip())
    return profile_dir, discovered, existing_names, is_bootstrap, master_data, csv_active_names


# OPENING THE SCANNER'S OWN BROWSER, and getting it into a usable state.
#
# Returns (context, page). Its own profile directory, separate from the run's, because Chromium
# takes an exclusive lock on one — two processes cannot share it. The cookies ARE shared, which
# is what keeps a sign-in from being asked for twice; see browser_session.
#
# The icon is branded before launch. Discovery opens a browser of its own, so without this the
# scanner window kept Chrome's icon and looked like a stray browser rather than part of the app.
#
# Extra tabs are closed on the way out: a restored session can bring back whatever was open when
# this profile was last killed, and the scan expects exactly one page.
async def _launch_scanner_browser(p, profile_dir):
    # Brand the browser Chromium (exe + framework) with the OTOY icon before
    # it launches — discovery opens its own browser, so without this the
    # discovery window kept Chrome's icon (or a stale one). Runs before launch
    # while the module isn't in use; marker skips it when already current.
    try:
        _auto._ensure_browser_icon_branded(p.chromium.executable_path)
    except Exception:
        pass
    # Record that THIS script opened a browser, in the same permanent log the run
    # writes to. Two browser windows on screen at once could not be explained from
    # any log — there was no record of which code opened which window. Now every
    # launch names itself, so the answer comes from the log instead of guesswork.
    try:
        _auto._ledger("browser_open", which="discovery_scan",
                      profile=os.path.basename(profile_dir),
                      hidden=os.path.exists(_auto.TRAY_MINIMIZE_FLAG))
    except Exception:
        pass
    ctx = await p.chromium.launch_persistent_context(
        user_data_dir=profile_dir, headless=False, slow_mo=0,
        no_viewport=True,
        # OFF-SCREEN WHEN THE APP IS IN THE TRAY.
        #
        # This browser runs on browser_profile_discovery — a DIFFERENT profile from the
        # run's — so it can and does sit on screen at the same time as a run's browser.
        # That is the second window the user kept reporting: not the main/edit handoff,
        # but this one, appearing during an environment switch, "Update New Models", or
        # a Popular & Favorites sync, including the sync a scheduled run triggers.
        # Nothing here knew about the tray flag, so it showed up even during a run that
        # is supposed to be invisible. Same shared constant as the run's browser.
        args=_bsess.launch_args(_auto._offscreen_args()),
        http_credentials=load_creds(),
    )
    # Take whatever the last signed-in browser left behind. This profile is a separate
    # DIRECTORY from the run's because Chrome locks one exclusively — which also meant
    # a separate login, so a sign-in here was invisible to the run that followed and
    # the user was asked twice for the same environment. The folders still can't be
    # shared; the cookies are. Restored BEFORE the first page is opened so the very
    # first navigation already carries the session.
    try:
        await _bsess.restore_async(ctx, "scanner browser")
    except Exception as _e:
        print(f"  [session] shared session unavailable ({_e})")

    page = await ctx.new_page()

    # Close any extra tabs Chrome restored from the previous session
    for _p in list(ctx.pages):
        if _p != page:
            try:
                await _p.close()
            except Exception:
                pass

    return ctx, page


async def main():
    from playwright.async_api import async_playwright

    _apply_full_refresh_wipe()

    profile_dir, discovered, existing_names, is_bootstrap, master_data, csv_active_names = _load_catalog_state()
    print("=" * 55)
    print("  OTOY Model Discovery")
    print("=" * 55)
    print(f"Already discovered: {len(existing_names)} models")
    print("Opening browser...\n")

    async with async_playwright() as p:
        ctx, page = await _launch_scanner_browser(p, profile_dir)
        # A broken in-page program must be LOUD even when its caller swallows the error — see
        # oa_timing.install_wait_tracer. This page never had the tracer; the deep scan threw on
        # its first line for weeks and every except around it read the crash as an empty form.
        _timing.install_wait_tracer(page)

        # Navigate first — Chrome applies its saved window_placement during this.
        # _apply_window_position is called AFTER goto so the OS move overrides Chrome's restore.
        try:
            await page.goto(BASE_URL, wait_until="domcontentloaded", timeout=30000)
            for _ in range(9):  # 2.7 s settle for Chrome's window_placement restore, interruptible
                if _stop_requested():
                    break
                await page.wait_for_timeout(300)
        except Exception:
            pass

        cdp_session, window_id = await _apply_window_position(page, ctx)
        # Mirror the desktop shell's "Minimize to Tray" onto THIS scan browser too,
        # so it hides with the dashboard mid-scan (previously only the model-run
        # browser did — the scan window ignored the button). See tray_watch.
        asyncio.create_task(tray_watch.watch(page, "discovery"))
        # setWindowBounds only moves/resizes the window — it doesn't raise it,
        # so it was opening BEHIND whatever else was already on screen.
        # bring_to_front() activates the tab, which also raises the native
        # window at the OS level.
        try:
            await page.bring_to_front()
        except Exception:
            pass

        await _wait_for_site_recovery(page, BASE_URL, stop_requested=_stop_requested)

        logged_in = False
        try:
            logged_in = await page.evaluate("""() =>
                !!document.querySelector('[aria-label*="Signed in"], [aria-label*="credits available"]')
            """)
        except Exception:
            pass
        if not logged_in:
            # VISUAL overlay, not just a console message — this console window
            # is easy to miss (it's a separate window from the browser the
            # user is actually looking at), which is exactly what happened
            # switching to a not-yet-logged-in environment (e.g. Production):
            # the script was correctly waiting, but nothing in the BROWSER
            # itself said so. Mirrors otoy_automation.py's session-expired
            # overlay, worded for "never signed in here yet" instead.
            print("Not logged in — please log in to OTOY Studio in the browser window.")
            print("Discovery will start automatically once you are logged in...")
            try:
                await page.evaluate(_NOT_LOGGED_IN_OVERLAY_JS)
            except Exception:
                pass
            # THE SHARED WAIT — see login_overlay.wait_until_signed_in. This was a fourth
            # copy of the same polling loop; sharing the session on the way out now happens
            # there, for every caller, rather than being remembered separately in each.
            # ITS OWN stop check. Cancel on a scan writes stop_discovery.flag, which the
            # run's check does not look at — see the note in wait_until_signed_in.
            logged_in = await wait_until_signed_in(
                page, ctx, why="the catalogue scan", stop_requested=_stop_requested)
            try:
                await page.evaluate(_NOT_LOGGED_IN_OVERLAY_REMOVE_JS)
            except Exception:
                pass
            # (the shared wait already handed this sign-in to every other browser the app
            #  opens — that used to be a separate block here, and in three other files)
            print("Logged in — starting discovery!\n")

        # THE FLAG BELONGS TO WHOEVER CLAIMED IT, and for an app-launched scan that is the
        # parent, not this script. A scan is usually a CHAIN: the app writes a .bat that runs
        # discover_models, then auto_trainer --resume, then run_scan_pipeline
        # --requirements-only, and it claims discovery_running.flag once for the whole chain
        # and stamps the `cmd /c bat` PID into it.
        #
        # Stamping OUR pid over that was half of a real bug: this process exits first, so from
        # that moment the flag's owner is dead, _flag_is_live self-heals it away, and the
        # dashboard will happily start a second discovery or a Popular & Favorites sync — both
        # of which open browser_profile_discovery, which Chromium allows exactly one process to
        # hold, while the trainer is still using it and still writing the catalog.
        #
        # So only claim it if nobody else has: a hand-run `python discover_models.py` still
        # shows up in the interface, and an app-launched scan leaves the chain's owner alone.
        # Nothing here deletes it either — _watch_scan_completion waits on the whole chain's
        # process handle and releases it when the chain has actually finished, which is the
        # only signal that is accurate however many commands the .bat strings together. A
        # hand-run scan's flag self-heals off its dead PID.
        _RUNNING_FLAG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "discovery_running.flag")
        if not os.path.exists(_RUNNING_FLAG):
            with open(_RUNNING_FLAG, 'w') as _rf:
                _rf.write(str(os.getpid()))
        total_new = 0
        total_errors = 0
        cancelled = False
        new_model_names = []
        # Reconciliation tracking: every (name, type) actually present on the
        # site right now, plus the set of categories we successfully collected.
        # After the run we delete catalog entries whose category WAS collected
        # but whose name is no longer on the site (renamed/removed models like
        # "Maya - Stream"). Scoping deletion to collected categories only is
        # the safety guard — a category that failed to load never enters
        # scanned_types, so its models are never wrongly purged.
        site_keys = set()
        scanned_types = set()

        page_types = await detect_page_types(page)
        _write_progress(category_total=len(page_types))

        # Warm up the authoritative catalog NOW — right after login is confirmed
        # and before any category is processed — so the guaranteed-complete API
        # list (with its retries/backoff) loads at the ideal moment and any
        # problem surfaces up front, rather than the first category silently
        # dropping the whole run onto the timing-dependent DOM scrape.
        await _load_api_models(page)

        for cat_i, page_type in enumerate(page_types, 1):
            if _stop_requested():
                print("\n⚠ Stop requested — shutting down discovery gracefully.")
                _clear_stop_flag()
                cancelled = True
                break

            print(f"\n── {page_type['label']} ({page_type['url']}) ──")
            _write_progress(category_index=cat_i, category_label=page_type["label"],
                             detail=f"Scanning {page_type['label']}…")
            all_names = await collect_all_model_names(page, page_type, page_types)
            all_names = [_clean_name(n) for n in all_names]   # trim/normalize so no dup ever forms
            if _stop_requested():
                _clear_stop_flag()
                cancelled = True
                break
            # Record what's actually on the site for reconciliation. Only mark
            # this category "collected" if we got a non-empty list — an empty
            # result means collection failed/loaded-nothing, and we must NOT
            # then treat every existing model of this type as stale.
            if all_names:
                scanned_types.add(page_type["type"])
                for n in all_names:
                    site_keys.add((n, page_type["type"]))
            new_names = [n for n in all_names if (n, page_type["type"]) not in existing_names]
            print(f"  Found {len(all_names)} total, {len(new_names)} new to scan")
            _write_progress(detail=f"{page_type['label']}: found {len(all_names)} total, {len(new_names)} new")

            if not new_names:
                continue

            added, errors, was_cancelled = await _scan_or_copy_names(
                page, page_type, new_names, discovered, master_data, csv_active_names,
                existing_names, new_model_names)
            total_new += added
            total_errors += errors
            if was_cancelled:
                cancelled = True

            if cancelled:
                break

        # ── Reconciliation: HIDE (never delete) entries no longer on the
        # site. This is now the only thing that happens to a model that's
        # gone missing here — no confirmation needed, since nothing is
        # destroyed: its full profile stays in this environment's own file,
        # just flagged hidden, filtered out of every user-facing list/card/
        # count. If it reappears later, this same loop flips it straight back
        # to showing — no rescan needed, since the profile was never lost.
        # The only ways a model's data is ever actually deleted now are the
        # manual per-model delete button (a deliberate "forget this one,
        # relearn it" action) and "Update All Models" (the Dev-only nuclear
        # wipe). Same safety scoping as before: only NON-cancelled runs, and
        # only within categories we actually collected (scanned_types), so a
        # category that failed to load can never wrongly hide its models.
        # The 8 numbered categories are done; the rest is finalize/verify work.
        # Update category_label so the progress header stops claiming the last
        # category (e.g. "8 of 8 — Audio to Audio") while these cross-category
        # steps run — that mismatch looked like a bug.
        _write_progress(category_label="Finalizing catalog", detail="Reconciling hidden/showing models…", finalizing=True)
        newly_hidden = []
        newly_shown = []
        if not cancelled:
            for m in discovered["models"]:
                if m["type"] not in scanned_types:
                    continue
                key = (m.get("platform_name", m["name"]), m["type"])
                is_live = key in site_keys
                was_hidden = bool(m.get("hidden", False))
                if is_live and was_hidden:
                    m["hidden"] = False
                    newly_shown.append({"name": m.get("platform_name", m["name"]), "type": m["type"]})
                # NOTE: HIDING is intentionally NOT done here anymore. This quick
                # check's site_keys comes from the per-category collect (a narrower
                # name source), and a chunk of models are stored under a slightly
                # different name than it produces — so hiding on a site_keys miss
                # wrongly hid ~18 LIVE models every run, which the verification pass
                # below then immediately un-hid (pointless hide/un-hide churn, and
                # it looked like models were vanishing/reappearing). Hiding is now
                # owned solely by verify_catalog_deep below, which reads the site's
                # COMPLETE model list and hides genuine 'extra_in_ours' correctly.
                # Un-hiding stays here because showing a confirmed-live model is
                # never wrong. (Runs in every environment, not just Dev.)
            # newly_hidden is always empty here - hiding moved to verify_catalog_deep (the NOTE
            # above) and nothing appends to it - so the list stays only for the result file's
            # shape, and the print that reported it is gone (E16).
            if newly_shown:
                save_discovered(discovered)
            if newly_shown:
                print(f"\n  {len(newly_shown)} previously-hidden model(s) are back:")
                for sc in newly_shown:
                    print(f"    - [{sc['type']}] {sc['name']}")

        # Ensure the browser is on a page that HAS the model picker before the
        # DOM-based finalize steps below (verification + favorites re-sync). On a
        # re-switch with nothing new to scan, the per-category loop — which normally
        # navigates here — is skipped, leaving the browser on the landing page where
        # BOTH silently fail (verification "picker never appeared"; favorites never
        # refreshed). Favorited stars change in real time (the user stars models
        # between switches), so we always want them re-synced on an env switch. One
        # navigation covers both steps, since they share the same picker page.
        if not cancelled:
            try:
                if not await wait_for_picker_btn(page):
                    _first_url = page_types[0]["url"] if page_types else "/text-to-image"
                    await page.goto(f"{BASE_URL}{_first_url}", wait_until="domcontentloaded", timeout=30000)
                    await wait_for_picker_ready(page)
            except Exception:
                pass

        # Final one-stop-shop sanity pass, requested explicitly — purely
        # additive, doesn't touch anything the deep scan above already did.
        # Skipped on a cancelled run: partial data would make a mismatch
        # meaningless (of course the counts are off, the scan didn't finish).
        # HOW MANY MODELS WERE STARRED BEFORE THIS RUN TOUCHED ANYTHING.
        #
        # Taken here, and outside the `if not cancelled:` below, for two reasons. It must be
        # read BEFORE verify_catalog_deep, which writes its own favorited reading into the
        # catalog — measuring after it would measure an already-decayed count and the guard
        # would compare a bad number against a bad number. And a cancelled-then-resumed path
        # must not leave it undefined.
        _fav_rows_before = sum(1 for m in discovered.get("models", []) if m.get("favorited"))

        catalog_verification = None
        if not cancelled:
            _write_progress(category_label="Running final verification", detail="Verifying full catalog against the live site…", finalizing=True)
            catalog_verification = await verify_catalog_deep(page, discovered)
            if catalog_verification.get("error"):
                print(f"\n  (Catalog verification skipped: {catalog_verification['error']})")
            else:
                cv = catalog_verification
                print(f"\n  Catalog verification — read {cv['site_row_count']} rows from the site "
                      f"({cv['site_pair_count']} name+type pairs), we have {cv['our_pair_count']}")
                if cv["unhidden_count"]:
                    print(f"    Un-hid {cv['unhidden_count']} model(s) we already had — site says they're live again")
                # AUTO-ADD missing_from_ours — same copy-or-deep-scan path
                # the main loop above uses (_scan_or_copy_names), just
                # triggered by this pass's own cross-check instead of the
                # per-type page scan. Grouped by type so each type's page
                # is visited once for however many names are missing there.
                verification_added = 0
                if cv["missing_from_ours"]:
                    print(f"    Missing from ours ({len(cv['missing_from_ours'])}) — adding via deep scan:")
                    type_to_pagetype = {p["type"]: p for p in KNOWN_PAGE_TYPES}
                    missing_by_type = {}
                    for e in cv["missing_from_ours"]:
                        missing_by_type.setdefault(e["type"], []).append(e["name"])
                    for type_code, names in missing_by_type.items():
                        pt = type_to_pagetype.get(type_code)
                        if not pt:
                            print(f"      ! unknown type code '{type_code}' — skipping {len(names)} model(s)")
                            continue
                        # Name the category actually being re-scanned so the header
                        # matches the detail line (e.g. header + detail both say
                        # "Image to 3D"), instead of the stale "8 of 8 — Audio to Audio".
                        _write_progress(category_label=f"Final verification — {pt['label']}", finalizing=True)
                        added, errs, was_cancelled = await _scan_or_copy_names(
                            page, pt, names, discovered, master_data, csv_active_names,
                            existing_names, new_model_names)
                        verification_added += added
                        total_errors += errs
                        if was_cancelled:
                            cancelled = True
                            break
                    total_new += verification_added
                    print(f"    Added {verification_added} of {len(cv['missing_from_ours'])} missing model(s)")
                if cv["extra_in_ours"]:
                    print(f"    Extra in ours, not seen on site — hidden automatically ({cv['hidden_count']}):")
                    for e in cv["extra_in_ours"][:20]:
                        print(f"      - [{e['type']}] {e['name']}")
                if cv["partial_multi_type"]:
                    print(f"    Same name, different categories on site vs ours ({len(cv['partial_multi_type'])}):")
                    for e in cv["partial_multi_type"][:20]:
                        print(f"      - {e['name']}: site has {e['site_types']}, we have {e['our_types']}")
                if cv["attr_mismatches"]:
                    print(f"    Popular/Favorited/Unpublished mismatches ({len(cv['attr_mismatches'])}):")
                    for e in cv["attr_mismatches"][:20]:
                        parts = ", ".join(f"{k}: site={v['site']} ours={v['ours']}" for k, v in e["diffs"].items())
                        print(f"      - [{e['type']}] {e['name']}: {parts}")
                if not (cv["missing_from_ours"] or cv["extra_in_ours"] or cv["partial_multi_type"]
                        or cv["attr_mismatches"] or cv["unhidden_count"]):
                    print("    Everything matches.")

        # API-authoritative popular/unpublished override (favorited untouched).
        # Runs on every discovery — including the environment-switch catch-up,
        # which is the flow this enhances: switching envs now gets correct
        # popular/unpublished straight from that env's /api/models, no badge
        # reading. Free (data already fetched), skipped if the API was down.
        if not cancelled:
            _apply_api_popular_unpublished(discovered)
            # Favorited via the SAME fast pinned-to-top scrape sync uses (user
            # asked for it on env-switch too). Only overrides if the scrape
            # succeeded — otherwise verify_catalog_deep's DOM read stands.
            fav_set, _ = await collect_pinned_favorites(page, BASE_URL, _stop_requested, goto_first=False)
            _apply_favorited_scrape_guarded(discovered, fav_set, _fav_rows_before)
            # FAILSAFE: collapse any whitespace/unicode-duplicate entries before
            # saving, so a stray trailing-space copy can never linger or get
            # wrongly hidden. Self-heals the catalog every scan.
            _dupes = _dedupe_catalog(discovered)
            if _dupes:
                print(f"  Removed {_dupes} duplicate entr(y/ies) (same model stored under a "
                      f"whitespace/special-char variant).", flush=True)
            save_discovered(discovered)

        # THE FLAG IS NOT RELEASED HERE. It used to be, ~50 lines before this script's own
        # browser was even closed — so for the rest of this function, plus the whole of the
        # trainer and the requirements pass that follow it in the chain, the app believed
        # nothing was running while three processes were still queuing for one browser
        # profile. Releasing it is the parent's job now (see _watch_scan_completion), which
        # is also the only place that knows when the chain has really finished.
        # Reconcile the popup's hide/show report against the FINAL catalog
        # state. newly_hidden/newly_shown are computed by the per-page reconcile
        # loop ABOVE, before verify_catalog_deep runs. Verification's All-view
        # cross-check can legitimately un-hide a model the per-page scrape merely
        # MISSED (a live model that didn't load during that page's scroll), so
        # such a model ends up hidden=False and must NOT still be reported as
        # "hidden" on the result popup. Filter both lists to whatever the flags
        # actually say now — the catalog data was already correct; only the
        # report lagged. Confirmed live on Beta-Prod: "Otoy Studio Ltx 2 Extend
        # Video" [V2V] was flagged by the V2V page scrape, then restored by
        # verification, yet the popup still claimed it was hidden.
        if not cancelled:
            _hidden_now = {
                (m.get("platform_name", m["name"]), m["type"]): bool(m.get("hidden", False))
                for m in discovered["models"]
            }
            newly_shown = [s for s in newly_shown if not _hidden_now.get((s["name"], s["type"]), False)]
        _result_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "discovery_result.json")
        # ATOMIC, both branches. This is a ONE-SHOT: the server reads it once and deletes it in
        # the same breath, so there is no second chance. A truncating write interrupted here
        # leaves a file that fails to parse, and the "discovery complete" popup — the only
        # report of what a four-hour scan found — is lost with nothing to say why.
        if not cancelled:
            _env_cfg.atomic_write_json(_result_file, {
                "new_models": total_new, "names": new_model_names,
                "newly_hidden": newly_hidden,
                "newly_shown": newly_shown,
                "total": len(discovered["models"]),
                "bootstrap": is_bootstrap,
                "catalog_verification": catalog_verification})
        elif total_new > 0:
            _env_cfg.atomic_write_json(_result_file, {
                "new_models": total_new, "total": len(discovered["models"]),
                "names": new_model_names,
                "cancelled": True, "bootstrap": is_bootstrap})
        # newly_hidden/newly_shown come from the older per-type-page
        # reconciliation; hidden_count/unhidden_count (verification's own
        # auto-hide/auto-unhide) are a second, independent source of the
        # same two actions — summed here so the final tally reflects both
        # instead of silently undercounting.
        verification_hidden = (catalog_verification or {}).get("hidden_count", 0)
        verification_unhidden = (catalog_verification or {}).get("unhidden_count", 0)
        status = "Cancelled" if cancelled else "Done!"
        print(f"\n{'=' * 55}")
        print(f"  {status}  {total_new} new models added, {len(newly_hidden) + verification_hidden} hidden, "
              f"{len(newly_shown) + verification_unhidden} restored, {total_errors} errors")
        print(f"  Total: {len(discovered['models'])} models in file")
        print(f"{'=' * 55}")
        await ctx.close()

if __name__ == "__main__":
    # A REAL FRONT DOOR. This script had no --help at all — ANY invocation started a
    # live scan, which meant "does it start as a program?" could only be answered by
    # actually scanning. With the site up that answered in seconds; the night it went
    # down for maintenance, --help sat in the login wait until the suite's 90s ceiling
    # killed it. Usage must never require the site.
    if "--help" in sys.argv or "-h" in sys.argv:
        print("discover_models.py — reconcile the model catalogue against the live site.")
        print()
        print("  (no flags)  quick reconcile: add new site models, flag vanished ones")
        print("  --full      Dev-only: wipe and re-scan the whole catalogue from scratch")
        print("  --help      this text (exits without touching the site)")
        sys.exit(0)
    asyncio.run(main())
