"""A box already holding one of OUR OWN hosted files must never be blanked by a later pass.

SIX OF TWENTY-ONE FAILURES IN ONE RUN, all from a single habit.

Two passes fill the same secondary text boxes. An early one knows about our curated hosted
assets — LoRA weights, rigged meshes — and puts a real, working link in. A later pass
recalculates every box from scratch, treats itself as the final authority, finds it has
nothing sensible to say about this one, and CLEARS it.

  The four LTX LoRA models: the working LoRA weights link was blanked, so the site correctly
  greyed out Create and no job was ever submitted. The proof is inside the same run — four
  sibling LoRA models that happen not to expose that box succeeded minutes apart on the
  identical file.

  Meshy (Rigging): our curated rigged-humanoid mesh was blanked, a fallback quietly
  substituted a generic test shape, and the site said the mesh was not a valid humanoid.
  It was right. We sent it the wrong thing.

WHERE THE GUARD LIVES, and why it is not in the caller. Every path that writes a secondary
text box goes through one function. A rule about what may be done TO a field belongs there,
not in whichever pass happens to be asking — otherwise the next caller reintroduces the bug
by not knowing about it. Only BLANKING is refused: overwriting one of our assets with a
different real value is a pass that has something better to say, and is still allowed.

WHAT MUST NOT BREAK. Blanking is a real and necessary behaviour — a field we genuinely cannot
supply has to be left empty and has to fail loudly, because inventing a value there is how the
site ends up rejecting a job for a reason nobody can trace. So this asserts BOTH directions:
our own file survives, and everything else still clears.

RUN AGAINST A REAL BROWSER. The guard reads a live element's value through the same matcher
that writes it, and whether that matcher finds the field, whether reading `.value` works on
an input versus a contenteditable, and whether the write is genuinely skipped are all facts
about a real page.
"""
import asyncio
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import oa_media_pools as mp  # noqa: E402
import oa_text_fields as tf  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) THE REGISTRY knows our own files and nothing else")
assets = sorted(mp._our_hosted_assets())
chk("the curated pools were found", len(assets) >= 3, f"{len(assets)} assets")
chk("one of our own is recognised", bool(assets) and mp.is_one_of_our_assets(assets[0]))
chk("with surrounding whitespace too", bool(assets) and mp.is_one_of_our_assets(f"  {assets[0]}  "))
chk("a stranger's URL is not ours", not mp.is_one_of_our_assets("https://example.com/thing.safetensors"))
chk("the empty string is not ours", not mp.is_one_of_our_assets(""))
chk("None is not ours", not mp.is_one_of_our_assets(None))
# A substring test would also protect the SITE's own example URL sitting in a placeholder,
# and treating the site's example as a value WE chose is a different bug in the other
# direction — one that also showed up in this run, on Bria.
if assets:
    chk("a URL that merely CONTAINS one of ours is not ours",
        not mp.is_one_of_our_assets(assets[0] + "?stripped=1"),
        "matching loosely would protect the site's own example text as though we had chosen it")


async def drive(initial_value, write_value):
    """Put `initial_value` in a real field, ask the real setter to write `write_value`,
    return (did_it_report_success, what_the_field_holds_afterwards)."""
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_blank_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(
                '<!doctype html><html><body><div>'
                '<label for="w">Lora Weights Url</label>'
                f'<input id="w" type="text" placeholder="https://…/weights.safetensors" '
                f'value="{initial_value}">'
                '</div></body></html>')
            res = await tf._set_text_field_value(page, "Lora Weights Url", "", write_value)
            after = await page.eval_on_selector("#w", "el => el.value")
            await ctx.close()
            return res, after
    finally:
        shutil.rmtree(prof, ignore_errors=True)


print("\n2) BLANKING one of our own files is refused — the reported failure")
if assets:
    ours = assets[0]
    try:
        reported, after = asyncio.run(drive(ours, ""))
        chk("the file is still there", after == ours,
            f"got {after!r} — this is the LTX LoRA failure exactly: Create greys out and no "
            f"job is ever submitted")
        chk("and it reports that it did not write", reported is False,
            "reporting success would make the caller record a blank as the submitted value "
            "and learn it for next time")
    except Exception as e:
        chk("the guard ran against a real page", False, repr(e))

print("\n3) BLANKING ANYTHING ELSE still works — the behaviour that must not be lost")
for label, initial in (("a random sentence", "Add a dense Pacific fog rolling in"),
                       ("someone else's URL", "https://example.com/other.safetensors"),
                       ("an already-empty box", "")):
    try:
        reported, after = asyncio.run(drive(initial, ""))
        chk(f"{label} is cleared", after == "",
            f"got {after!r} — a field we cannot supply MUST be left empty and MUST fail "
            f"loudly; inventing values there is how a job gets rejected untraceably")
    except Exception as e:
        chk(f"{label} case ran", False, repr(e))

print("\n4) OVERWRITING one of our files with a real value is still allowed")
# The guard is about having nothing to say, not about who spoke last. A pass with a better
# answer must still be able to give it.
if len(assets) >= 2:
    try:
        reported, after = asyncio.run(drive(assets[0], assets[1]))
        chk("a different real value replaces it", after == assets[1], after)
        chk("and it reports success", reported is True)
    except Exception as e:
        chk("the overwrite case ran", False, repr(e))

print("\n5) THE GUARD IS AT THE CHOKEPOINT, not in one caller")
src = open(os.path.join(BASE, "oa_text_fields.py"), encoding="utf-8").read()
i = src.index("async def _set_text_field_value")
body = src[i:src.index("\nasync def ", i + 10)]
chk("it lives inside the shared setter", "is_one_of_our_assets" in body,
    "in a caller instead, the next pass to write a field reintroduces the bug by not knowing")
chk("and only bites on a blank write", 'if value == "":' in body,
    "guarding every write would stop a pass that genuinely has a better answer")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
