"""The spoken box must be LONG at the moment Create is pressed — proven on a real DOM.

The user photographed the live form at submit time with "I really enjoy listening to music while
I work." in the Text Input: 46 characters, against a frame count needing far more. Three separate
routes can write that box, and each time one was fixed another wrote a short line after it. The
pre-Create check existed but its field-matcher did not find that box, so it reported nothing wrong.

This drives the real function against a form shaped like AI Avatar's — a main prompt with its
Clear/Sample controls, plus a separate Text Input holding one of our own canned phrases — and
requires the field to be long afterwards. It also requires the main prompt to be left alone.
"""
import asyncio, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import otoy_automation as a  # noqa: E402
# These caches live in oa_model_knowledge now, and patching them on the ENGINE would
# silently set a dead attribute — the engine no longer holds them, so the real function
# would read the real (empty) cache and quietly answer wrong. Patch the owner.
import oa_model_knowledge as _mk

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False

SHORT = "I really enjoy listening to music while I work."
PROMPT = "Introduce falling leaves, drifting in a gentle diagonal"

FORM = """
<div style="width:520px">
  <div>
    <div><span>PROMPT</span> <button>Clear</button> <button>Sample</button></div>
    <textarea id="prompt">%s</textarea>
  </div>
  <div>
    <label for="ti">TEXT INPUT</label>
    <textarea id="ti">%s</textarea>
  </div>
  <div><label>VOICE</label><select><option>George</option></select></div>
</div>
""" % (PROMPT, SHORT)


async def run():
    from playwright.async_api import async_playwright
    _mk._MODEL_SCHEMAS = {"AI Avatar (single-text)": {"properties": {"voice": {}, "text_input": {}}}}
    a.RUN.model_name = "AI Avatar (single-text)"
    a.RUN.platform_name = "AI Avatar (single-text)"
    a.RUN.model_type = "I2V"
    chk("the model is recognised as speaking its text", a._model_speaks_its_text() is True)

    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1200, "height": 900})
        await pg.set_content(f"<body>{FORM}</body>")
        await pg.wait_for_timeout(120)

        before = await pg.input_value("#ti")
        chk("the form starts with a short line in Text Input, as photographed",
            before == SHORT, before)

        await a._verify_spoken_text_before_create(pg)

        after = await pg.input_value("#ti")
        chk(f"Text Input is long at Create time ({len(after)} chars, need {a._SPOKEN_MIN_CHARS})",
            len(after) >= a._SPOKEN_MIN_CHARS, f"{len(after)}: {after[:60]!r}")
        chk("it no longer holds a bare canned phrase",
            after.strip() not in set(a._SPEECH_PHRASES))
        chk("the main prompt was left alone", await pg.input_value("#prompt") == PROMPT)

        # A model that does NOT speak its text must be untouched.
        _mk._MODEL_SCHEMAS = {"Plain": {"properties": {"prompt": {}}}}
        a.RUN.model_name = a.RUN.platform_name = "Plain"
        await pg.set_content(f"<body>{FORM}</body>")
        await pg.wait_for_timeout(100)
        await a._verify_spoken_text_before_create(pg)
        chk("a model that only reads text is left completely alone",
            await pg.input_value("#ti") == SHORT)
        await b.close()


asyncio.run(run())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
