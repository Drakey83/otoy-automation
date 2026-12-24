"""
OTOY Model Profile Classifier
==============================
Automatically assigns the best profile handler key for any discovered model
based on its name, type, and discovered settings.

Called by discover_models.py whenever a new model is saved, and can be
run in batch to reclassify all models already in models_discovered.json.

Profile keys map to handler functions in otoy_automation.py.
When no specific profile is matched, 'generic' is returned — the generic
profile handles every model type (fills prompt, uploads image/video,
runs all discovered button/slider settings) and is a safe fallback.
"""

from __future__ import annotations
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
import environment_config as _ec

# ---------------------------------------------------------------------------
# Core classifier
# ---------------------------------------------------------------------------

# Profile keys whose handler function actually performs a media upload
# (upload_image_from_platform / select_video_from_platform / _upload_local_file /
# select_audio_from_platform somewhere in its body) — verified by grepping
# otoy_automation.py directly, not guessed. Anything NOT in this set is a
# text-only (T2I/T2V-style) handler.
_MEDIA_CAPABLE_PROFILES = {
    'generic', 'nano_banana_pro_2_edit', 'gpt_image_2_edit', 'seedance_2',
    'seedream_v45_edit', 'flux_pro_kontext', 'kling_v25_turbo', 'seedvr_upscale',
    'flux_lora_edit', 'flux_lora_i2i', 'flux_lora_multiple_angles', 'birefnet_v2',
    'bria_bg_remove', 'hunyuan3d_multiview', 'hyper3d_rodin', 'wan_v2v',
}
# Model types whose form has a required media input — if the picked profile
# can't supply one, the Create button will never enable no matter how long
# click_create() waits (this was the root cause behind the bulk of the overnight
# training run's "Could not click Create button" failures: name-matching rules
# below route by family/name before checking type, so e.g. any "[Dev]" FLUX
# variant — including I2I ones like "FLUX.1 [Dev] [I2I]" — landed on
# profile_flux_dev, a T2I-only handler that never uploads anything).
_MEDIA_REQUIRED_TYPES = {'I2I', 'I2V', 'V2V', 'I23D', 'A2A'}


import re as _re_mv
# A multi-view 3D model has SEVERAL image-input slots for different angles of
# the SAME object — either directional view slots ("Front/Back/Left/Right Image
# File") or a single multi-angle "Image Files" dropzone. Fed one image via the
# single-image path, its other view slots stay empty and get a URL the dev
# backend can't fetch ("couldn't access the left view image"). These two
# patterns are matched against the model's scanned field/tooltip labels.
_MV_DIRECTIONAL_RE = _re_mv.compile(r'\b(front|back|rear|left|right|side)\b[\w\s]{0,10}\b(image|view|file|photo)\b', _re_mv.I)
_MV_DROPZONE_RE    = _re_mv.compile(r'^\s*image files\s*$|multi[-\s]?view', _re_mv.I)


def looks_multiview_3d(model_type, labels) -> bool:
    """True ONLY for an image-to-3D model whose scanned labels show multiple
    angle/view image slots. Deliberately narrow — gated to I23D and requiring a
    directional view slot or an "Image Files" dropzone — so it can NEVER catch a
    start/end-frame pair, a subject/scene/style composite, a "Num Images" count,
    or any non-3D model. `labels` = the model's tooltip + setting label strings."""
    if (model_type or '').upper() != 'I23D':
        return False
    for l in labels or ():
        s = str(l or '')
        if _MV_DIRECTIONAL_RE.search(s) or _MV_DROPZONE_RE.search(s):
            return True
    return False


def apply_multiview_upgrade(profile, model_type, labels) -> str:
    """Additive guard shared by discovery AND the run-time profile selector: if a
    model is a genuine multi-view 3D model (see looks_multiview_3d) route it to
    'hunyuan3d_multiview' (which uploads a distinct LOCAL angle image to every
    slot). ONLY ever upgrades — a model already on multiview, or without the
    multi-view signal, is returned unchanged. No model without directional view
    slots / an Image Files dropzone is ever affected, so it can't regress
    anything else."""
    if profile == 'hunyuan3d_multiview':
        return profile
    if looks_multiview_3d(model_type, labels):
        return 'hunyuan3d_multiview'
    return profile


def classify_profile(name: str, model_type: str, settings=None) -> str:
    """Return the profile key best suited for this model.

    Wraps _classify_profile_by_name with a safety net: if the model's type
    requires a media upload but the name-matched profile can't perform one,
    fall back to 'generic' (which handles upload correctly for every type)
    instead of silently routing to a handler that will always fail.
    """
    profile = _classify_profile_by_name(name, model_type, settings)
    mt = (model_type or 'T2I').upper()
    if mt in _MEDIA_REQUIRED_TYPES and profile not in _MEDIA_CAPABLE_PROFILES:
        return 'generic'
    return profile


def _classify_profile_by_name(name: str, model_type: str, settings=None) -> str:
    """Return the profile key matched purely by name/type patterns —
    see classify_profile() for the media-capability safety net wrapped around this."""
    n  = name.lower()
    mt = (model_type or 'T2I').upper()
    setting_labels = [s.get('label', '').lower() for s in (settings or [])]
    has_lora_setting = any('lora' in lbl for lbl in setting_labels)

    # ── Nano Banana family ────────────────────────────────────────────────
    if 'nano banana' in n:
        if 'edit' in n or mt == 'I2I':
            return 'nano_banana_pro_2_edit'
        if 'pro' in n:
            return 'nano_banana_pro'
        # "Nano Banana 2" — check base name (before any bracket/paren)
        base = name.split('[')[0].split('(')[0].strip()
        if base.rstrip().endswith('2') or ' 2 ' in base:
            return 'nano_banana_2'
        return 'nano_banana'

    # ── GPT Image family ──────────────────────────────────────────────────
    if 'gpt image' in n or 'gpt img' in n:
        if 'edit' in n:
            return 'gpt_image_2_edit'
        return 'gpt_image_2'

    # ── Qwen Image family ─────────────────────────────────────────────────
    if 'qwen image' in n or 'qwen img' in n:
        return 'qwen_image_v2'

    # ── XAI / Grok ────────────────────────────────────────────────────────
    if ('xai' in n or 'grok' in n) and mt == 'T2I':
        return 'xai_grok'

    # ── Z-Image family ────────────────────────────────────────────────────
    if ('z-image' in n or 'z image' in n) and mt == 'T2I':
        return 'z_image_turbo'

    # ── AuraFlow ──────────────────────────────────────────────────────────
    if 'auraflow' in n or 'aura flow' in n:
        return 'flux_schnell'

    # ── FLUX family ───────────────────────────────────────────────────────
    if 'flux' in n:
        # Kontext (image editing / inpainting)
        if 'kontext' in n:
            return 'flux_pro_kontext'
        # LoRA variants
        if '(lora)' in n or ' lora ' in n:
            if 'multiple angle' in n:
                return 'flux_lora_multiple_angles'
            if mt == 'I2I':
                return 'flux_lora_i2i'
            if 'edit' in n:
                return 'flux_lora_edit'
            return 'flux_lora_t2i'
        # FLUX1.1 (note: "1.1" not "1.1.")
        if '1.1' in name or 'flux1.1' in n:
            return 'flux_pro_v11_ultra' if 'ultra' in n else 'flux_pro_v11'
        # Schnell
        if 'schnell' in n:
            return 'flux_schnell'
        # Dev
        if '[dev]' in n or '(dev)' in n:
            return 'flux_dev'
        # FLUX.2 [Pro]
        if '.2 [pro]' in n or '.2[pro]' in n:
            return 'flux_2_pro'
        # Generic FLUX [Pro] / FLUX.1 [Pro]
        if '[pro]' in n:
            return 'flux_pro_v11' if mt == 'T2I' else 'flux_pro_kontext'
        # FLUX SRPO, Flex, Krea, Vision, other FLUX variants
        if mt == 'T2I':
            return 'flux_dev'
        if mt == 'I2I':
            return 'flux_pro_kontext'
        return 'generic'

    # ── WAN family ────────────────────────────────────────────────────────
    # Matches "Wan ...", "wan vace ...", "wan krea ...", "wan motion ..."
    if n.split(' ')[0] == 'wan' or n.startswith('wan v') or 'wan vace' in n \
            or 'wan krea' in n or 'wan motion' in n or 'wan effects' in n:
        if mt == 'V2V':
            return 'wan_v2v'
        if mt == 'T2I':
            return 'flux_dev'
        return 'generic'

    # ── Kling family ──────────────────────────────────────────────────────
    if 'kling' in n:
        if 'image' in n and mt == 'T2I':
            return 'kling_image_v3'
        if mt in ('T2V', 'V2V'):
            if 'v2.6' in name or '2.6' in name.replace(' ', ''):
                return 'kling_v26_pro'
            return 'kling_v3'
        if mt == 'I2V':
            # v2.5 / turbo → kling_v25_turbo; everything else also maps here
            return 'kling_v25_turbo'
        return 'generic'

    # ── Bytedance / Seedream / Seedance / SeedVR ─────────────────────────
    if 'seedream' in n:
        if 'edit' in n or mt == 'I2I':
            return 'seedream_v45_edit'
        return 'flux_2_pro'

    if 'seedvr' in n:
        return 'seedvr_upscale'

    if 'seedance' in n:
        return 'seedance_2'

    # Bytedance SeedVR (name may not contain 'seedvr' directly)
    if 'bytedance' in n and ('upscale' in n or 'sr' in n):
        return 'seedvr_upscale'

    # ── Hunyuan 3D ────────────────────────────────────────────────────────
    if 'hunyuan' in n and ('3d' in n or mt == 'I23D'):
        if 'multi' in n or 'view' in n:
            return 'hunyuan3d_multiview'
        return 'hyper3d_rodin'

    # ── Hyper3D / Rodin / other single-image 3D ───────────────────────────
    if 'hyper3d' in n or ('rodin' in n and mt == 'I23D'):
        return 'hyper3d_rodin'

    # Meshy, Tripo3d, Trellis, TripoSR, Pixal3d — all single-image I23D
    if mt == 'I23D' and any(k in n for k in ('meshy', 'tripo', 'trellis', 'pixal3d',
                                              'triposr', 'image to 3d', 'recon')):
        return 'hyper3d_rodin'

    # ── BiRefNet ──────────────────────────────────────────────────────────
    if 'birefnet' in n:
        return 'birefnet_v2'

    # ── Bria (non-video) ──────────────────────────────────────────────────
    if 'bria' in n and mt not in ('V2V', 'T2V'):
        return 'bria_bg_remove'

    # ── Other background removal tools ───────────────────────────────────
    if mt == 'I2I' and ('rembg' in n or 'background remov' in n or 'bg remov' in n):
        return 'bria_bg_remove'

    # ── CSM (Conversational Speech Model) ────────────────────────────────
    # Uses React Hook Form; the generic setVal synthetic-event trick fails.
    # Dedicated profile uses Playwright native fill() for all text fields.
    if ('csm' in n or 'conversational speech' in n) and mt == 'T2A':
        return 'csm_1b'

    # ── ElevenLabs Eleven v3 (multi-speaker dialogue) ────────────────────
    # Dedicated profile already existed in otoy_automation.py (PROFILES dict
    # has 'elevenlabs_eleven_v3') but had no name-matching rule here, so it
    # was silently falling through to 'generic' — whose single-textarea
    # fill_prompt() never touches the DialogueBlock TEXT/VOICE fields this
    # model actually requires.
    if 'elevenlabs' in n and 'v3' in n:
        return 'elevenlabs_eleven_v3'

    # ── Settings-based heuristics (last resort before generic) ───────────
    if has_lora_setting:
        return 'flux_lora_i2i' if mt == 'I2I' else 'flux_lora_t2i'

    # ── Fallback ──────────────────────────────────────────────────────────
    # generic handles all types correctly:
    #   T2I / T2V / T2A: fill prompt + discovered settings
    #   I2I / I2V / I23D: fill prompt + upload image + discovered settings
    #   V2V: fill prompt (50% Sample) + select video + discovered settings
    #   A2A: discovered settings only
    return 'generic'


# ---------------------------------------------------------------------------
# Batch reclassification utility
# ---------------------------------------------------------------------------

def reclassify_all(discovered_path: str, *, dry_run: bool = False) -> dict:
    """Re-run the classifier on every model in models_discovered.json.

    Updates the 'profile' field for each model and saves the file (unless
    dry_run=True).  Returns a dict mapping profile key → count.

    Usage:
        python -c "from profile_classifier import reclassify_all; reclassify_all('models_discovered.json')"
    """
    import json

    with open(discovered_path, encoding='utf-8') as f:
        data = json.load(f)

    counts: dict[str, int] = {}
    changed = 0
    for m in data['models']:
        new_profile = classify_profile(
            m['name'],
            m.get('type', 'T2I'),
            m.get('settings', []),
        )
        if m.get('profile') != new_profile:
            changed += 1
        m['profile'] = new_profile
        counts[new_profile] = counts.get(new_profile, 0) + 1

    if not dry_run:
        # Atomic — a truncated catalog reads as EMPTY everywhere, with no backup.
        _ec.atomic_write_json(discovered_path, data)

    print(f"Reclassified {len(data['models'])} models ({changed} changed):")
    for key, cnt in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {cnt:4d}  {key}")
    return counts


if __name__ == '__main__':
    import sys, os
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(__file__), 'models_discovered.json')
    reclassify_all(path)
