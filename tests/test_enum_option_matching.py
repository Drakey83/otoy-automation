"""An on-screen option is matched to the schema's allowed value, whatever the site calls it.

MESHY V6 (MULTI IMAGE) PREVIEW: "Server rejected generation: Invalid form configuration —
Validation failed for field 'Pose Mode'." Twice in one run, then again the next.

The site's own schema for that field allows exactly ['a-pose', 't-pose', ''] and the form
offers three buttons: "A pose", "T pose", "Default". The corrective pass that exists precisely
to stop an out-of-enum selection reaching Create looked at that group and did nothing, for two
independent reasons — either one alone would have been enough to disable it:

  1. PUNCTUATION. Matching compared the raw lowercased text, so 'a-pose' was tested against
     "a pose" — a hyphen against a space. No match. Same for 't-pose'. So not one button
     mapped to a real allowed value.

  2. THE EMPTY STRING. '' is a legitimate value here, meaning "no specific pose". And in
     JavaScript `"anything".includes("")` is TRUE, so EVERY button on the page contained an
     allowed value.

Together: every option looked valid, no option looked out-of-enum, the guard concluded there
was nothing to correct, and the random sweep's choice went to the server unchecked.

Both sides are now flattened to letters and digits, and an empty allowed value is never used
for text matching — it is the absence of a choice, and no wording can stand for it.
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

import oa_form_prefill as fp  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# The real markup: a labelled field whose options are role="radio" buttons carrying only their
# human wording — no value attribute mapping them back to the schema.
PAGE = """<!doctype html><html><body>
  <div class="field">
    <h3 class="generation-field-label">Pose Mode</h3>
    <div class="group">
      <button type="button" role="radio" aria-checked="{a}">A pose</button>
      <button type="button" role="radio" aria-checked="{t}">T pose</button>
      <button type="button" role="radio" aria-checked="{d}">Default</button>
    </div>
  </div>
</body></html>"""

SCHEMA = {
    "Probe": {
        "properties": {
            "pose_mode": {
                "type": "string",
                "title": "Pose Mode",
                "enum": ["a-pose", "t-pose", ""],
                "default": "",
            },
        },
    },
}


async def drive(active):
    """active: which option starts selected — 'a', 't' or 'd'."""
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_enum_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(PAGE.format(
                a="true" if active == "a" else "false",
                t="true" if active == "t" else "false",
                d="true" if active == "d" else "false"))
            await page.evaluate("""() => {
                for (const b of document.querySelectorAll('[role="radio"]'))
                    b.addEventListener('click', () => {
                        for (const o of document.querySelectorAll('[role="radio"]'))
                            o.setAttribute('aria-checked', String(o === b));
                    });
            }""")
            await fp._enforce_schema_enum_selection(page, "Probe")
            state = await page.evaluate("""() => {
                const out = {};
                for (const b of document.querySelectorAll('[role="radio"]'))
                    out[(b.textContent || '').trim()] = b.getAttribute('aria-checked');
                return out;
            }""")
            await ctx.close()
            return state
    finally:
        shutil.rmtree(prof, ignore_errors=True)


# The pass loads schemas from the site; hand it ours instead of going near the network.
async def _fake_schemas(page):
    return SCHEMA


fp._load_model_schemas = _fake_schemas

print("1) THE REPORTED FAILURE — an option that maps to no allowed value")
# "Default" corresponds to the empty string, which cannot be matched by wording. Selecting it
# is what reached the server and came back as "Validation failed for field Pose Mode".
try:
    st = asyncio.run(drive("d"))
    chk("the out-of-enum choice is corrected", st["Default"] == "false", st)
    chk("and a real pose is selected instead",
        st["A pose"] == "true" or st["T pose"] == "true", st,)
except Exception as e:
    chk("the corrective pass ran against a real page", False, repr(e))

print("\n2) A VALID CHOICE IS LEFT ALONE — the run's variety is not overridden")
# This pass exists to catch an illegal value, not to force one answer. Flattening the text
# must not turn it into something that re-picks a 'preferred' option every time.
try:
    st = asyncio.run(drive("t"))
    chk("'T pose' stays selected", st["T pose"] == "true", st)
    st = asyncio.run(drive("a"))
    chk("'A pose' stays selected", st["A pose"] == "true", st)
except Exception as e:
    chk("the leave-alone case ran", False, repr(e))

print("\n3) THE TWO DEFECTS, named")
src = io.open(os.path.join(BASE, "oa_form_prefill.py"), encoding="utf-8").read()
chk("punctuation no longer blocks a match", "replace(/[^a-z0-9]+/g, '')" in src,
    "'a-pose' was compared against 'A pose' — a hyphen against a space")
chk("an empty allowed value is never text-matched",
    "flat(a).length > 0" in src,
    '"anything".includes("") is TRUE, so every button counted as valid')
chk("and the schema default is compared the same way",
    "flat(b.textContent).includes(flat(p.default))" in src,
    "matching the default on raw text while matching options on flattened text would pick "
    "the wrong button, or none")

print("\n4) IT STILL REFUSES TO GUESS")
# A group where nothing maps to the enum is left completely alone — that is a field this pass
# does not understand, and clicking in it would be inventing an answer.
NOTHING = """<!doctype html><html><body>
  <div class="field">
    <h3 class="generation-field-label">Pose Mode</h3>
    <div class="group">
      <button type="button" role="radio" aria-checked="true">Alpha</button>
      <button type="button" role="radio" aria-checked="false">Beta</button>
    </div>
  </div>
</body></html>"""


async def drive_nothing():
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_enum2_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(NOTHING)
            await fp._enforce_schema_enum_selection(page, "Probe")
            state = await page.evaluate("""() => {
                const out = {};
                for (const b of document.querySelectorAll('[role="radio"]'))
                    out[(b.textContent || '').trim()] = b.getAttribute('aria-checked');
                return out;
            }""")
            await ctx.close()
            return state
    finally:
        shutil.rmtree(prof, ignore_errors=True)


try:
    st = asyncio.run(drive_nothing())
    chk("a group that maps to nothing is untouched",
        st["Alpha"] == "true" and st["Beta"] == "false", st,)
except Exception as e:
    chk("the no-mapping case ran", False, repr(e))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
