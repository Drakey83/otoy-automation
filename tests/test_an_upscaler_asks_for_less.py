"""When the OUTPUT is too big, the multiplier is what to reduce — not the input file.

READ OFF THE REQUEST BODIES WE ACTUALLY SENT, run of 2026-08-30. Clarity Ai - Crystal Upscaler
[V2V] failed all three attempts against "The video's resolution is too high ... the maximum
supported resolution is 5K (5120x2880 pixels)", and submitted_requests.json shows why:

    attempt 1   scale_factor 7.9
    attempt 2   scale_factor 14
    attempt 3   scale_factor 36.7

A 1080p clip at 36.7x is roughly 39,000 pixels across. The retries got steadily WORSE, because
the randomising sweep re-rolls that slider every attempt and nothing had told it the last roll
was too big. Chrono Edit (LoRA : Upscaler) is the same shape and is handed the cure in words:
"Please try a smaller image or reduce the upscale factor."

Every existing cure for "too big" treats the INPUT as the problem — prefer a smaller file, learn
a maximum side. For a model whose whole job is multiplying its input by a number we chose, that
answers the wrong question: shrink the source and keep 36x and it fails again, smaller.

THE TRAP THIS GUARDS AGAINST is the word "scale". Guidance scale, cfg scale and noise scale are
everywhere on these forms and none of them makes the output a single pixel bigger. Turning one
down to answer a size complaint would leave the size exactly as it was AND quietly change what
the run is testing — worse than not healing at all. So bare "scale" is deliberately not enough,
and most of this suite is about that.
"""
import asyncio
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_model_knowledge as mk                                          # noqa: E402
import oa_selfheal as S                                                  # noqa: E402
from oa_current_model import RUN                                         # noqa: E402

print("WHICH CONTROLS ARE A SIZE MULTIPLIER")
for name in ("Scale Factor", "Upscale Factor", "upscale_factor", "upscaling_factor",
             "scale_factor", "Zoom", "Magnification", "scale by"):
    chk(f"a multiplier: {name!r}", bool(S._A_MULTIPLIER.search(name)),
        "the two models this was written for publish scale_factor and upscale_factor")

print("\n...and which are NOT, however much they look like one")
for name, why in [("Guidance Scale", "diffusion guidance — changes style, not size"),
                  ("cfg scale", "the same thing by its other name"),
                  ("Noise Scale", "also not a size"),
                  ("Scale", "bare, and therefore ambiguous — excluded on purpose"),
                  ("Scaled Dot Product", "a word that merely starts the same way"),
                  ("Seed", "a number, and nothing to do with size"),
                  ("Tile Size", "a size, but not a multiplier")]:
    chk(f"not a multiplier: {name!r} ({why})", not S._A_MULTIPLIER.search(name))


# ── the live repair ───────────────────────────────────────────────────────────────────────
def form(label, value, lo="1"):
    """A field WRAPPED the way the site wraps one, which is not a detail.

    The label is a sibling heading rather than anything the control names, so the reader walks
    up from the control to find it — and stops before <body>, deliberately: climbing all the
    way once let a complaint about one field rewrite another on any form short enough for five
    levels to reach the top. A fixture that drops the label and the input straight into <body>
    puts them on opposite sides of that stop, so the reader correctly sees nothing and the
    suite fails for a reason the real page cannot produce. Written flat first, and it did.
    """
    return """<!doctype html><body><div class="panel"><div class="row">
    <div class="generation-field-label">%s</div>
    <div><input id="m" type="range" min="%s" max="40" step="0.1" value="%s"></div>
    </div></div></body>""" % (label, lo, value)


async def main():
    from playwright.async_api import async_playwright
    global ok
    # THE SUITE DOES NOT WRITE INTO THE REAL LEARNING — a ceiling filed against a model that
    # does not exist is noise nobody can trace, and this one is read by every future run.
    scratch = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_upscale_scratch.json")
    real_path, real_cache = mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS
    mk._learned_constraints_path = lambda: scratch
    mk._LEARNED_CONSTRAINTS = None
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        try:
            RUN.model_name = "Probe Upscaler"
            RUN.platform_name = "Probe Upscaler"
            msg = ("the video's resolution is too high. please try a lower resolution, as the "
                   "maximum supported resolution is 5k (5120x2880 pixels).")

            print("\nTHE LIVE REPAIR, on a form shaped like Clarity Ai's")
            pg = await b.new_page()
            await pg.set_content(form("Scale Factor", "36.7"))
            did = await S._reduce_a_multiplier_that_blew_the_size_limit(pg, msg)
            now = await pg.eval_on_selector("#m", "e => parseFloat(e.value)")
            chk("it reports that it repaired something", did is True)
            chk("  and the multiplier came DOWN", now < 36.7, f"it still reads {now}")
            chk("  and roughly halved rather than bottoming out", 17.0 <= now <= 19.0,
                f"got {now}: 1x tests nothing an upscaler exists to do, and a timid nudge "
                f"just earns the same refusal again")
            await pg.close()

            print("\n...and the ceiling is REMEMBERED, so the next roll cannot undo it")
            # This is the half that actually fixes it. Without a remembered max the sweep
            # re-rolls the slider next attempt and can pick higher than the value just refused
            # — which is exactly how 7.9 became 36.7.
            learned = mk._constraints_for_model("Probe Upscaler") or {}
            caps = [v.get("max") for v in learned.values()
                    if isinstance(v, dict) and v.get("max") is not None]
            chk("a maximum was written down", bool(caps), f"learned {learned}")
            chk("  and it is below what was just refused", bool(caps) and min(caps) < 36.7,
                f"caps {caps}")

            print("\n...but a GUIDANCE scale is never touched")
            pg = await b.new_page()
            await pg.set_content(form("Guidance Scale", "12"))
            did = await S._reduce_a_multiplier_that_blew_the_size_limit(pg, msg)
            still = await pg.eval_on_selector("#m", "e => parseFloat(e.value)")
            chk("nothing was changed", still == 12.0, f"it now reads {still}")
            chk("  and it declines rather than claiming a repair", not did,
                "returning True here would stop the caller trying the cures that shrink the "
                "INPUT, which is the right answer for every model that is not an upscaler")
            await pg.close()

            print("\n...and a multiplier already at the bottom is left alone")
            pg = await b.new_page()
            await pg.set_content(form("Upscale Factor", "1", lo="1"))
            did = await S._reduce_a_multiplier_that_blew_the_size_limit(pg, msg)
            chk("it declines when there is nothing left to give", not did,
                "the size complaint is about something else, so the file cures should run")
            await pg.close()

            print("\n...and a form with no multiplier at all falls through")
            pg = await b.new_page()
            await pg.set_content(form("Seed", "20"))
            chk("nothing to reduce, so it declines",
                not await S._reduce_a_multiplier_that_blew_the_size_limit(pg, msg))
            await pg.close()
        finally:
            await b.close()
            mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS = real_path, real_cache
            if os.path.exists(scratch):
                os.remove(scratch)


asyncio.run(main())
print("\nAND THE OTHER BRANCH REMEMBERS ITS CEILING TOO")
# FlashVSR (Upscale) reaches the same disease by a different route. Its refusal NAMES the
# values — "The upscale factor you entered is too high. Please choose a smaller value (e.g., 2x
# or 4x)" — so it is read and set by _heal_a_number_the_error_names and never gets near the
# branch above. Setting is only half a repair: without a remembered ceiling the sweep re-rolls
# the field next attempt and can pick higher than the value just refused, which is exactly how
# 7.9 became 36.7 on the neighbouring model.
_CEILING = (r'too (?:high|large|big|many)|smaller value|lower value|reduce|too much')
import re as _re                                                         # noqa: E402

for _m in ["The upscale factor you entered is too high. Please choose a smaller value "
           "(e.g., 2x or 4x) to avoid image distortion.",
           "The image is too large. Please try a smaller image or reduce the upscale factor.",
           "You have selected too many frames. Please choose 24 or fewer."]:
    chk(f"a stated ceiling is learned: {_m[:44]!r}", bool(_re.search(_CEILING, _m.lower())))

print("\n...and a SET of valid values is never mistaken for a bound")
# The distinction matters more than it looks. "Choose 81 or 85" names two values the site will
# accept; capping the field at 81 because it was listed first would quietly stop the run ever
# exercising 85 — a narrowing nobody asked for, of exactly the kind this project has had to
# undo before.
for _m, _why in [("Please choose 81 or 85 frames.", "two values, no bound"),
                 ("Use a number of frames that is 6 plus a multiple of 12 (e.g., 18, 30, 42).",
                  "worked examples, no bound"),
                 ("The audio is too short. Please provide audio that is at least 5 seconds.",
                  "a FLOOR — capping here would be exactly backwards")]:
    chk(f"  not a ceiling ({_why})", not _re.search(_CEILING, _m.lower()))

# AND THE ENGINE REALLY DOES THE LEARNING — a gate nothing consults is not a gate.
_src = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("the numeric healer records the ceiling it just set",
    "_save_learned_constraint(RUN.model_name, subj, {'max': target})" in _src,
    "without this the value is set and then rolled away on the next attempt")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
