"""
Stable Diffusion image generator for the OTOY automation.
Usage:
    python generate_image.py "a prompt here" --out output.png
    python generate_image.py "a prompt here" --out output.png --steps 20 --size 1024

The script downloads the SDXL-Turbo model on first run (~7GB, cached in HuggingFace cache).
SDXL-Turbo was chosen because it generates good images in 1-4 steps — very fast on an RTX 4090.
"""

import argparse
import sys
from pathlib import Path

def parse_args():
    p = argparse.ArgumentParser(description="Generate an image with Stable Diffusion XL Turbo")
    p.add_argument("prompt", help="Text prompt")
    p.add_argument("--out", required=True, help="Output file path (.png/.jpg)")
    p.add_argument("--steps", type=int, default=4, help="Inference steps (1-8, default 4)")
    p.add_argument("--size", type=int, default=1024, help="Image size (512/768/1024, default 1024)")
    p.add_argument("--seed", type=int, default=None, help="Random seed for reproducibility")
    return p.parse_args()


def main():
    args = parse_args()

    import torch
    from diffusers import AutoPipelineForText2Image

    if not torch.cuda.is_available():
        print("ERROR: CUDA not available — GPU required for image generation", file=sys.stderr)
        sys.exit(1)

    print("Loading SDXL-Turbo (downloads on first run, cached after)...")
    pipe = AutoPipelineForText2Image.from_pretrained(
        "stabilityai/sdxl-turbo",
        torch_dtype=torch.float16,
        variant="fp16",
    )
    pipe = pipe.to("cuda")
    pipe.enable_attention_slicing()

    generator = torch.Generator("cuda").manual_seed(args.seed) if args.seed is not None else None

    print(f"Generating: {args.prompt!r}  steps={args.steps}  size={args.size}")
    result = pipe(
        prompt=args.prompt,
        num_inference_steps=args.steps,
        guidance_scale=0.0,          # SDXL-Turbo doesn't use CFG
        height=args.size,
        width=args.size,
        generator=generator,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    result.images[0].save(out_path)
    print(f"Saved: {out_path}")


if __name__ == "__main__":
    main()
