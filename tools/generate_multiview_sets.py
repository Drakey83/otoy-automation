"""
Two-phase multi-view reference image generator.

Phase 1: Generate high-quality front views with SDXL-Turbo (8 steps).
         Skips objects that already have a front.jpg.
Phase 2: Generate 6 consistent angle views from each front.jpg using Zero123++.
         Uses local pipeline_zero123plus.py (no HuggingFace auth required).

Zero123++ generates a fixed 2x3 grid of 6 views at predetermined angles:
  Tile 0 (top-left):     front_right view  (~30 deg, +20 elevation)
  Tile 1 (top-center):   right view        (~90 deg, +20 elevation)
  Tile 2 (top-right):    back view         (~150 deg, +20 elevation)
  Tile 3 (bottom-left):  back_left view    (~210 deg, -10 elevation)
  Tile 4 (bottom-center):left view         (~270 deg, -10 elevation)
  Tile 5 (bottom-right): front_left view   (~330 deg, -10 elevation)

Run with: sd_env\Scripts\python.exe generate_multiview_sets.py
"""

import sys
import torch
from pathlib import Path
from PIL import Image

BASE = Path(__file__).parent / "reference_images"
LOCAL_PIPELINE = str(Path(__file__).parent / "pipeline_zero123plus.py")

# ── Phase 1: Front view prompts ───────────────────────────────────────────────

OBJECTS = {
    "brass_compass": (
        "a single antique brass pocket compass open and lying flat, "
        "detailed engraved lid, glass cover, compass needle visible, "
        "isolated on a pure white background, studio product photography, "
        "shot straight-on from the front, sharp focus, 8k"
    ),
    "coffee_mug": (
        "a single classic white ceramic coffee mug with a handle, "
        "isolated on a pure white background, studio product photography, "
        "front view, soft studio lighting, sharp focus, 8k"
    ),
    "vintage_suitcase": (
        "a single vintage brown leather travel suitcase with brass buckles "
        "and stitched trim, isolated on a pure white background, "
        "studio product photography, front view, sharp focus, 8k"
    ),
    "toy_fire_truck": (
        "a single bright red toy fire truck with a yellow extending ladder, "
        "isolated on a pure white background, studio product photography, "
        "side front view, sharp focus, 8k, no text or labels"
    ),
    "astronaut_helmet": (
        "a single white NASA astronaut space helmet with gold reflective visor, "
        "isolated on a pure white background, studio product photography, "
        "front view, dramatic studio lighting, sharp focus, 8k"
    ),
    "vintage_typewriter": (
        "a single classic black vintage typewriter with round chrome keys, "
        "isolated on a pure white background, studio product photography, "
        "front view, sharp focus, 8k"
    ),
    "chess_king": (
        "a single large dark wooden chess king piece with ornate carved crown, "
        "isolated on a pure white background, studio product photography, "
        "front view, one piece only, sharp focus, 8k"
    ),
    "succulent_plant": (
        "a single small green echeveria succulent in a round terracotta pot, "
        "isolated on a pure white background, studio product photography, "
        "front view at eye level, sharp focus, 8k"
    ),
    "crystal_geode": (
        "a single purple amethyst crystal geode sliced open showing sparkling "
        "crystal interior, rough rocky exterior, isolated on a pure white background, "
        "studio product photography, front view, sharp focus, 8k"
    ),
}

NEGATIVE = (
    "blurry, multiple objects, duplicates, text, watermark, background clutter, "
    "dark background, gray background, shadow, low quality"
)

# Zero123++ tile index → output filename
TILE_NAMES = [
    "front_right",  # tile 0: ~30 deg azimuth, +20 elevation
    "right",        # tile 1: ~90 deg azimuth, +20 elevation
    "back",         # tile 2: ~150 deg azimuth, +20 elevation
    "back_left",    # tile 3: ~210 deg azimuth, -10 elevation
    "left",         # tile 4: ~270 deg azimuth, -10 elevation
    "front_left",   # tile 5: ~330 deg azimuth, -10 elevation
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def split_grid(grid_img):
    """Split the Zero123++ 2x3 output grid into 6 individual tiles.

    Upscales each tile to at least 512×512 so they meet the minimum resolution
    required by 3D models like Hunyuan3d v2 (raw tiles are 213×480).
    """
    w, h = grid_img.size
    tw, th = w // 3, h // 2
    tiles = []
    for row in range(2):
        for col in range(3):
            tile = grid_img.crop((col * tw, row * th, (col + 1) * tw, (row + 1) * th))
            if tile.width < 512 or tile.height < 512:
                new_w = max(512, tile.width)
                new_h = max(512, tile.height)
                tile = tile.resize((new_w, new_h), Image.LANCZOS)
            tiles.append(tile)
    return tiles  # always 6


# ── Phase 1 ───────────────────────────────────────────────────────────────────

def run_phase1():
    from diffusers import AutoPipelineForText2Image

    to_generate = [(n, p) for n, p in OBJECTS.items()
                   if not (BASE / n / "front.jpg").exists()]

    if not to_generate:
        print("\n=== PHASE 1: All front views already exist — skipping ===\n")
        return

    print(f"\n=== PHASE 1: Generating {len(to_generate)} front views with SDXL-Turbo ===\n")
    pipe = AutoPipelineForText2Image.from_pretrained(
        "stabilityai/sdxl-turbo",
        torch_dtype=torch.float16,
        variant="fp16",
    ).to("cuda")
    pipe.enable_attention_slicing()

    for i, (name, prompt) in enumerate(to_generate, 1):
        out_path = BASE / name / "front.jpg"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        print(f"[{i}/{len(to_generate)}] {name}")
        result = pipe(
            prompt=prompt,
            negative_prompt=NEGATIVE,
            num_inference_steps=8,
            guidance_scale=0.0,
            height=1024,
            width=1024,
        )
        result.images[0].save(out_path, quality=95)
        print("  Saved front.jpg")

    del pipe
    torch.cuda.empty_cache()
    print("\nPhase 1 complete.\n")


# ── Phase 2 ───────────────────────────────────────────────────────────────────

def load_zero123():
    from diffusers import DiffusionPipeline, EulerAncestralDiscreteScheduler
    print(f"Loading Zero123++ v1.2 with local pipeline ({LOCAL_PIPELINE})...")
    pipe = DiffusionPipeline.from_pretrained(
        "sudo-ai/zero123plus-v1.2",
        custom_pipeline=LOCAL_PIPELINE,
        torch_dtype=torch.float16,
        trust_remote_code=True,
    )
    pipe.scheduler = EulerAncestralDiscreteScheduler.from_config(
        pipe.scheduler.config, timestep_spacing="trailing"
    )
    return pipe.to("cuda")


def process_set_phase2(pipe, set_dir):
    front_path = set_dir / "front.jpg"
    if not front_path.exists():
        print(f"  Skipping {set_dir.name} — no front.jpg")
        return

    already_done = all((set_dir / f"{name}.jpg").exists() for name in TILE_NAMES)
    if already_done:
        print("  All 6 angle views already exist — skipping.")
        return

    img = Image.open(front_path).convert("RGB").resize((512, 512))

    print("  Running Zero123++ (75 steps)...")
    result = pipe(img, num_inference_steps=75, guidance_scale=4.0)
    grid = result.images[0]
    tiles = split_grid(grid)

    for name, tile in zip(TILE_NAMES, tiles):
        out_path = set_dir / f"{name}.jpg"
        tile.save(out_path, quality=92)
        print(f"    saved {name}.jpg")


def run_phase2():
    print("\n=== PHASE 2: Generating angle views with Zero123++ ===\n")
    pipe = load_zero123()

    sets = sorted(d for d in BASE.iterdir() if d.is_dir() and (d / "front.jpg").exists())
    sets = [d for d in sets if d.name != "dragon"]

    for i, s in enumerate(sets, 1):
        print(f"\n[{i}/{len(sets)}] {s.name}")
        process_set_phase2(pipe, s)

    print("\nPhase 2 complete.")


# ── Main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if not torch.cuda.is_available():
        print("ERROR: CUDA required.")
        sys.exit(1)

    run_phase1()
    run_phase2()
    print("\nAll done. Sets ready in reference_images/")
