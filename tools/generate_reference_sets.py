"""
Batch-generates 9 reference image sets (9 angles each = 81 images total).
Loads SDXL-Turbo once, then generates all images without reloading.
Run with the sd_env Python.
"""

import torch
from diffusers import AutoPipelineForText2Image
from pathlib import Path

BASE = Path(__file__).parent / "reference_images"

STYLE = "product photography, pure white background, studio lighting, sharp focus, photorealistic, 8k"

ANGLE_SUFFIXES = {
    "front":       "straight front view, facing camera directly",
    "back":        "straight rear view, from directly behind",
    "left":        "pure left side profile view",
    "right":       "pure right side profile view",
    "top":         "top-down overhead bird's-eye view",
    "bottom":      "bottom view, from directly underneath",
    "front_left":  "front-left 3/4 angle view",
    "front_right": "front-right 3/4 angle view",
    "front_top":   "elevated front angle, looking slightly down from above",
}

OBJECTS = {
    "brass_compass": "an antique brass pocket compass with detailed engravings and a glass cover",
    "coffee_mug":    "a classic white ceramic coffee mug",
    "vintage_suitcase": "a vintage brown leather travel suitcase with brass latches and stitched trim",
    "toy_fire_truck": "a bright red toy fire truck with a small ladder and yellow details",
    "astronaut_helmet": "a white NASA astronaut helmet with gold visor, space suit collar visible",
    "vintage_typewriter": "a classic black vintage typewriter with round chrome keys",
    "chess_king":    "a dark wooden chess king piece, ornate carved crown",
    "succulent_plant": "a small green succulent plant in a round terracotta pot",
    "crystal_geode": "a purple amethyst crystal geode, sparkling interior, rough rocky exterior",
}

def main():
    print("Loading SDXL-Turbo...")
    pipe = AutoPipelineForText2Image.from_pretrained(
        "stabilityai/sdxl-turbo",
        torch_dtype=torch.float16,
        variant="fp16",
    ).to("cuda")
    pipe.enable_attention_slicing()
    print("Model loaded. Generating 81 images...\n")

    total = len(OBJECTS) * len(ANGLE_SUFFIXES)
    done = 0

    for obj_key, obj_desc in OBJECTS.items():
        out_dir = BASE / obj_key
        out_dir.mkdir(parents=True, exist_ok=True)

        for angle_key, angle_desc in ANGLE_SUFFIXES.items():
            out_path = out_dir / f"{angle_key}.jpg"
            if out_path.exists():
                done += 1
                print(f"  [{done}/{total}] skip (exists): {obj_key}/{angle_key}.jpg")
                continue

            prompt = f"{obj_desc}, {angle_desc}, {STYLE}"
            result = pipe(
                prompt=prompt,
                num_inference_steps=4,
                guidance_scale=0.0,
                height=1024,
                width=1024,
            )
            result.images[0].save(out_path, quality=92)
            done += 1
            print(f"  [{done}/{total}] {obj_key}/{angle_key}.jpg")

    print(f"\nDone. All {total} images saved to reference_images/")

if __name__ == "__main__":
    main()
