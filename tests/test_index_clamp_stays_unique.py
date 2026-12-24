"""Clamping several sibling INDEX fields must not collapse them onto one value.

REPORTED LIVE: "FLUX 3 (Keyframes) [Draft] · 16.1s · Each keyframe must have a unique frame
index. Please ensure each frame_index value is different, as frame_index 10 is currently used
multiple times."

The fill was RIGHT. Three keyframes were given 18, 14 and 62 — all different. Then one
constraint matched all three fields and pulled every one of them to the shared ceiling:

    constraint clamp [FLUX 3 (Keyframes) [Draft]] 'keyframes': 18 → 10
    constraint clamp [FLUX 3 (Keyframes) [Draft]] 'keyframes': 14 → 10
    constraint clamp [FLUX 3 (Keyframes) [Draft]] 'keyframes': 62 → 10

Three distinct values in, one value out, three times. The clamp manufactured the collision the
site then complained about, and the run spent three attempts on identical input.

RUN AGAINST A REAL BROWSER, deliberately. The clamp is JavaScript evaluated in the page, and
its behaviour depends on real DOM details — how a field's accessible name is assembled, what
counts as visible, how the value setter fires React's events. A hand-built fake DOM was tried
first and quietly exercised nothing: the clamp matched no constraint and every assertion about
"the values are distinct" passed on three values it had never touched. So this drives the
actual function over a real page, which is the only version that can fail for the right reason.

The second half matters as much as the first: two "Width" fields clamped to the same 1024 is
CORRECT, and de-duplicating those would break every model with a width/height pair.
"""
import asyncio
import io
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

# The clamp moved to oa_form_prefill, and it resolves _constraints_for_model in ITS OWN module.
# Patching oa._constraints_for_model would set a name nothing reads: the real function would
# consult the real (empty) constraints, clamp nothing, and every assertion below would compare
# three untouched values — passing on a test that exercised none of the code it names.
import oa_form_prefill as fp

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def form(fields):
    """A page holding one number input per (label, value)."""
    rows = "".join(
        f'<div><label for="f{i}">{lab}</label>'
        f'<input id="f{i}" type="number" aria-label="{lab}" value="{val}"></div>'
        for i, (lab, val) in enumerate(fields))
    return f"<!doctype html><html><body>{rows}</body></html>"


async def clamp(fields, constraints):
    """Run the REAL _apply_constraints_before_create over a real page; return the values."""
    from playwright.async_api import async_playwright
    profile = tempfile.mkdtemp(prefix="otoy_clamp_")
    real = fp._constraints_for_model
    fp._constraints_for_model = lambda *a, **k: constraints
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(profile, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(form(fields))
            await fp._apply_constraints_before_create(page, "Probe Model")
            vals = await page.eval_on_selector_all(
                "input[type=number]", "els => els.map(e => e.value)")
            await ctx.close()
            return [float(v) for v in vals]
    finally:
        fp._constraints_for_model = real
        shutil.rmtree(profile, ignore_errors=True)


print("1) THE REPORTED CASE — three keyframe indices, one ceiling of 10")
try:
    finals = asyncio.run(clamp(
        [("Keyframes frame_index", 18),
         ("Keyframes frame_index", 14),
         ("Keyframes frame_index", 62)],
        {"keyframes": {"min": 0, "max": 10}}))
except Exception as e:
    finals = None
    chk("the clamp ran against a real page", False, repr(e))

if finals:
    chk("the clamp ran against a real page", True)
    chk("every value is inside the allowed range", all(0 <= v <= 10 for v in finals), finals)
    chk("and no two are the same", len(set(finals)) == 3,
        f"{finals} — identical values are exactly what the site rejected")
    chk("the highest still sits at the ceiling", max(finals) == 10, finals)
    chk("they stay whole numbers", all(v == int(v) for v in finals), finals)

print("\n2) fields that SHOULD share a value still do")
try:
    w = asyncio.run(clamp([("Width in pixels", 4096), ("Width in pixels", 8192)],
                          {"width in pixels": {"min": 64, "max": 1024}}))
except Exception as e:
    w = None
    chk("the width clamp ran", False, repr(e))
if w:
    chk("the width clamp ran", True)
    chk("two width fields both clamp to the same maximum", w == [1024.0, 1024.0],
        f"{w} — de-duplicating these would break every width/height pair")

print("\n3) a seed is still never clamped")
try:
    s = asyncio.run(clamp([("Seed value", 790944876)], {"seed value": {"min": 0, "max": 10}}))
except Exception as e:
    s = None
    chk("the seed clamp ran", False, repr(e))
if s:
    chk("the seed clamp ran", True)
    chk("a huge random seed is left alone", s == [790944876.0], s)

print("\n4) one index below the ceiling is left where it is")
try:
    m = asyncio.run(clamp([("Keyframes frame_index", 3), ("Keyframes frame_index", 40)],
                          {"keyframes": {"min": 0, "max": 10}}))
except Exception as e:
    m = None
    chk("the mixed clamp ran", False, repr(e))
if m:
    chk("the mixed clamp ran", True)
    chk("an in-range index keeps its own value", 3.0 in m, m)
    chk("and the out-of-range one lands somewhere else", len(set(m)) == 2, m)

print("\n5) the rule is written down where the next person will see it")
src = io.open(os.path.join(BASE, "oa_form_prefill.py"), encoding="utf-8").read()
chk("the block names the reported failure", "unique frame index" in src)
chk("and says why width/height must NOT be de-duplicated",
    "de-duplicate on the constraint label alone" in src)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
