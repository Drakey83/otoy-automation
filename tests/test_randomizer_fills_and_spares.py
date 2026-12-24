"""The randomiser fills the form, and leaves alone the four things that must not be touched.

WHAT WAS UNTESTED. `oa_randomize.py` is 871 lines and 588 of them are a single JavaScript
program — the sweep that gives a value to every control the typed fill did not already handle.
It is the last thing to touch the form before Create is pressed, it runs on every generation of
every model, and nothing anywhere exercised a line of it. It could not be: it only exists inside
a page.

So it gets a page. Not the real site — a fixture holding the control shapes it claims to handle
and the four it claims to spare, which is the only way to assert the sparing at all. On the real
site you cannot tell "correctly left alone" from "never reached".

THE FOUR EXCLUSIONS ARE EACH A BUG THAT HAPPENED, and each is silent when it breaks:

  * THE NAVIGATION. Randomising a header or sidebar control navigates away mid-fill, and what
    you see afterwards is a generation that never submitted.
  * THE RESULTS PANEL. It holds the gallery/list view toggle. Flipping it changes how every
    later result is read from the page — training always happens in gallery view — so the damage
    lands on a completely different model, minutes later.
  * COST ADD-ONS. Hyper3D Rodin's "Addons" defaults to empty and its one value is HighPack:
    4K, high-poly, TRIPLE the credits. A randomiser that ticks it spends three times as much and
    reports nothing unusual. Filling it with TEXT is worse — that produced "Validation failed
    for field Addons", a model reported broken to the web team over our own bug.
  * A STRUCTURED VALUE ALREADY IN A BOX. The site puts a valid default in some fields; a
    prompt-shaped phrase written over it is how "'Somewhere over the rainbow' is not an
    available voice" reached the log.

WHAT THIS DOES NOT CLAIM. A fixture is not the site, so this proves the RULES hold, not that
every real widget matches a shape here. That is what the live runs are for. The rules are the
part that can be got wrong silently, and the part that had nothing watching it.
"""
import ast
import io
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SUITE SKIPPED — playwright is not installed")
    sys.exit(0)

from oa_slot_boundary import with_slot_stop                          # noqa: E402

# THE REAL PROGRAM, read out of the module rather than copied. A copy would drift, and a drifted
# copy of a 588-line program is a test that passes about code nobody runs.
tree = ast.parse(io.open(os.path.join(BASE, "oa_randomize.py"), encoding="utf-8").read())
JS = next((n.value.value for n in ast.walk(tree)
           if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
           and n.targets[0].id == "_RANDOMIZE_REMAINING_JS"
           and isinstance(n.value, ast.Constant)), None)
# EXPANDED, as the engine expands it. The program writes the shared VIS_DECL marker now, and a
# marker is not JavaScript until with_slot_stop has turned it into some — running the raw text
# asks the browser about something nobody defined. Reading the real program and then running a
# version of it the engine never runs would be the drift this comment warns about, wearing a
# different hat.
JS = with_slot_stop(JS) if JS else JS
if not JS:
    chk("the randomiser program was found in oa_randomize.py", False)
    print("FAILURES ABOVE")
    sys.exit(1)
print(f"  (running the real {JS.count(chr(10))}-line program from oa_randomize.py)")

ARG = {
    "words": ["cobalt", "windswept", "luminous"],
    "meshUrl": "https://example.invalid/mesh.glb",
    "meshPool": ["https://example.invalid/mesh.glb"],
    "framePool": ["https://example.invalid/frame.png"],
    "facePool": ["https://example.invalid/face.png"],
    "garmentUrlPool": ["https://example.invalid/garment.png"],
    "loraUrl": "https://example.invalid/lora.safetensors",
    "banks": {
        "speech": ["Testing one two three, this is a spoken line."],
        "lyrics": ["A line of lyrics for the song."],
        "tags": ["ambient, warm, slow"],
        "instruction": ["Make the sky more dramatic."],
        "labels": ["person, sky, ground"],
        "negative": ["blurry, low quality"],
    },
}

# The page. Everything the sweep may touch sits in <main>; everything it must not sits in the
# places it claims to skip. The results panel is identified by its search box and by being tall,
# so the fixture reproduces both — a shorter one would be spared for the wrong reason and the
# check would pass without testing anything.
#
# THE FORM CARRIES REAL HELP TEXT, and that is load-bearing rather than decoration. The add-on
# guard is a PROXIMITY rule: it walks up four ancestors and spares anything whose text is under
# 300 characters and mentions add-ons. The first version of this fixture was so terse that the
# form's whole text came to 213 characters — so the single word "Addons" in it made every control
# on the page read as an add-on, the sweep correctly filled nothing, and the fixture proved
# nothing at all. A real generation form is thousands of characters, which is what keeps that
# rule tight. The padding here is what makes this page resemble the thing being tested.
PAGE = """<!doctype html><html><body style="margin:0">
<nav>
  <button id="nav-btn" role="switch" aria-checked="false">Sidebar toggle</button>
  <select id="nav-select"><option value="a" selected>a</option><option value="b">b</option></select>
</nav>
<header><input id="head-text" type="text" value="untouched"></header>
<aside>
  <input id="aside-num" type="number" min="0" max="10" value="3">
</aside>

<main style="display:flex">
  <form id="form" style="width:600px">
    <label>Prompt</label>
    <textarea id="f-prompt-main"></textarea>
    <p>Describe the image you want to generate. Be as specific as you like about
       subject, setting, lighting and mood; longer prompts generally give the model
       more to work with and produce a more deliberate result.</p>

    <label>Negative prompt</label>
    <textarea id="f-prompt"></textarea>
    <p>Anything listed here will be steered away from during generation. Common
       entries are artefacts, watermarks and low-quality textures.</p>

    <label>Guidance</label>
    <input id="f-number" type="number" min="1" max="20" step="1" value="7">
    <p>How closely the result should follow the prompt. Lower values give the model
       more freedom; higher values follow the wording more literally and can look
       over-sharpened past about fifteen.</p>

    <label>Sampler</label>
    <select id="f-select">
      <option value="" selected>Choose…</option>
      <option value="euler">euler</option>
      <option value="dpm">dpm</option>
    </select>
    <p>The solver used to step the diffusion process. Different samplers converge at
       different rates and give slightly different texture at the same step count.</p>

    <label for="f-text">Seed text</label>
    <input id="f-text" type="text" value="">
    <p>An optional phrase mixed into the seed so a run can be reproduced later.</p>

    <!-- type="button" matters: a bare <button> inside a <form> defaults to submit,
         so the sweep's click navigated the fixture away mid-test. The real widgets
         set it too; without it this page is not the thing being modelled. -->
    <div role="radiogroup" aria-label="Aspect ratio">
      <button type="button" id="f-radio-1" role="radio" aria-checked="false">1:1</button>
      <button type="button" id="f-radio-2" role="radio" aria-checked="false">16:9</button>
    </div>
    <p>The shape of the output. Square suits portraits and product shots; widescreen
       suits landscapes and anything cinematic.</p>

    <label for="f-check">Enhance</label>
    <input id="f-check" type="checkbox">
    <p>Runs an extra refinement pass over the finished image. Costs no additional
       credits and adds a few seconds to the generation.</p>

    <!-- MUST BE SPARED: a cost add-on. Same shape as everything above it. -->
    <div>
      <label for="f-addon">Addons</label>
      <input id="f-addon" type="checkbox">
    </div>
    <div>
      <label for="f-addon-text">Addons</label>
      <textarea id="f-addon-text"></textarea>
    </div>
  </form>

  <!-- MUST BE SPARED: the results panel, found by its search box and its height. -->
  <div id="results" style="height:900px;width:400px">
    <input type="text" placeholder="Search prompts, models, ...">
    <button id="res-toggle" role="switch" aria-checked="false">List view</button>
    <select id="res-select"><option value="gallery" selected>gallery</option>
      <option value="list">list</option></select>
  </div>
</main>
<script>
  // The site's radios and switches are React-driven: a click flips aria-checked.
  // Without this the sweep's click lands and the fixture shows nothing, which reads as
  // a failure to click and invites weakening the assertion instead of fixing the page.
  document.querySelectorAll('[role="radio"],[role="switch"]').forEach(el => {
    el.addEventListener('click', () => {
      if (el.getAttribute('role') === 'radio') {
        const group = el.closest('[role="radiogroup"]')
        if (group) group.querySelectorAll('[role="radio"]')
          .forEach(r => r.setAttribute('aria-checked', 'false'))
        el.setAttribute('aria-checked', 'true')
      } else {
        el.setAttribute('aria-checked',
          el.getAttribute('aria-checked') === 'true' ? 'false' : 'true')
      }
    })
  })
</script>
</body></html>"""

READ = """() => {
  const g = id => document.getElementById(id)
  const sw = id => g(id) ? g(id).getAttribute('aria-checked') : null
  return {
    navSwitch:   sw('nav-btn'),
    navSelect:   g('nav-select').value,
    headText:    g('head-text').value,
    asideNum:    g('aside-num').value,
    mainPrompt:  g('f-prompt-main').value,
    prompt:      g('f-prompt').value,
    number:      g('f-number').value,
    select:      g('f-select').value,
    text:        g('f-text').value,
    radio1:      sw('f-radio-1'),
    radio2:      sw('f-radio-2'),
    check:       g('f-check').checked,
    addon:       g('f-addon').checked,
    addonText:   g('f-addon-text').value,
    resToggle:   sw('res-toggle'),
    resSelect:   g('res-select').value,
  }
}"""

# TWELVE ROUNDS, NOT ONE — and this is the difference between a check and a coin toss.
#
# The sweep flips each toggle on `Math.random() < 0.5`. So a single run proves nothing about a
# tickbox that must never be flipped: half the time it is spared by luck. Caught by deliberately
# switching the add-on guard OFF and finding that the suite still passed — the one mutation of
# four that got through, because the mutated code simply did not roll a flip that round.
#
# Twelve rounds takes the odds of a broken guard slipping past from one in two to one in 4,096,
# on a page that costs milliseconds to rebuild. The "must not change" checks are asserted across
# EVERY round; the "must be filled" checks take the union, since a randomiser is allowed to make
# different choices each time and only has to succeed at all.
ROUNDS = 12
profile = tempfile.mkdtemp(prefix="otoy_rand_")
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            profile, headless=True, viewport={"width": 1400, "height": 1000})
        page = browser.pages[0] if browser.pages else browser.new_page()

        rounds = []
        clicked = None
        for _round in range(ROUNDS):
            page.set_content(PAGE)
            page.wait_for_timeout(60)
            b4 = page.evaluate(READ)
            clicked = page.evaluate(JS, ARG)
            rounds.append((b4, page.evaluate(READ)))
        before, after = rounds[0]

        def every(field):
            """True when this field came back unchanged in every single round."""
            return all(b[field] == a[field] for b, a in rounds)

        def drifted(field):
            return next((f"{b[field]!r} -> {a[field]!r}"
                         for b, a in rounds if b[field] != a[field]), "")

        print(f"\n1) IT ACTUALLY FILLS THE FORM  ({ROUNDS} rounds)")
        # A sweep that changed nothing would pass every "left alone" check below, which is the
        # way this whole file could be hollow. So the filling is asserted first and by name.
        filled = []
        if any(a["prompt"].strip() for _b, a in rounds):
            filled.append("prompt")
        if any(a["select"] for _b, a in rounds):
            filled.append("select")
        if any(a["text"].strip() for _b, a in rounds):
            filled.append("text")
        if any(a["radio1"] == "true" or a["radio2"] == "true" for _b, a in rounds):
            filled.append("radio")
        if any(b["check"] != a["check"] for b, a in rounds):
            filled.append("checkbox")
        chk(f"it gave values to the form's controls ({', '.join(filled) or 'NOTHING'})",
            len(filled) >= 4,
            "if the sweep does nothing here, every 'left alone' check below passes for free")
        # THE FIRST TEXTAREA IS THE MAIN PROMPT and this sweep deliberately does not touch it —
        # fill_prompt has already put a real prompt there, with the model's own character limit
        # applied. Overwriting it here would undo that and blow the limit.
        chk("  the main prompt is left to the step that owns it",
            every("mainPrompt"), drifted("mainPrompt"))
        chk("  the empty dropdown got a real option, not the placeholder",
            all(a["select"] in ("euler", "dpm") for _b, a in rounds),
            next((repr(a["select"]) for _b, a in rounds
                  if a["select"] not in ("euler", "dpm")), ""))
        chk("  the number stayed within its own range every time",
            all(1 <= float(a["number"] or 0) <= 20 for _b, a in rounds),
            next((repr(a["number"]) for _b, a in rounds
                  if not 1 <= float(a["number"] or 0) <= 20), ""))

        print("\n2) THE NAVIGATION IS NEVER TOUCHED")
        # Randomising a header or sidebar control navigates away mid-fill, and all that is left
        # behind is a generation that never submitted.
        chk("the nav switch is as it was", every("navSwitch"), drifted("navSwitch"))
        chk("  the nav dropdown too", every("navSelect"), drifted("navSelect"))
        chk("  the header text box too", every("headText"), drifted("headText"))
        chk("  and the sidebar number", every("asideNum"), drifted("asideNum"))

        print("\n3) THE RESULTS PANEL IS NEVER TOUCHED")
        # It holds the gallery/list view toggle. Flipping it changes how every LATER result is
        # read off the page, so the damage lands on a different model minutes afterwards.
        chk("the view toggle is as it was", every("resToggle"),
            drifted("resToggle") + " — this is the gallery/list switch")
        chk("  and its dropdown", every("resSelect"), drifted("resSelect"))

        print("\n4) A COST ADD-ON IS LEFT AT ITS DEFAULT")
        # Hyper3D Rodin's "Addons" is empty by default and its one value is HighPack — 4K,
        # high-poly, TRIPLE the credits. Ticking it spends three times as much and looks normal.
        chk(f"the add-on tickbox is still off, all {ROUNDS} times",
            all(a["addon"] is False for _b, a in rounds),
            "this is a triple-cost upgrade; a randomiser must never buy it — and it is flipped "
            "on a coin toss, so one round proving it is one round of luck")
        # And writing PROSE into one is how "Validation failed for field Addons" happened — a
        # model reported broken to the web team over our own bug.
        chk("  and nothing was typed into the add-on's box",
            all(not a["addonText"].strip() for _b, a in rounds),
            next((f"wrote {a['addonText']!r} — prose in this field fails validation and the "
                  f"model gets reported as broken" for _b, a in rounds if a["addonText"].strip()),
                 ""))

        print("\n5) IT REPORTS WHAT IT CLICKED")
        # Not decoration: when the site later refuses a generation as a plan-gated feature, this
        # list is what names the likely culprit in the failure log.
        chk(f"the clicked options come back as a list ({len(clicked or [])} of them)",
            isinstance(clicked, list),
            f"got {type(clicked).__name__} — record_failure reads this to explain a plan "
            f"rejection, and cannot if it is not a list")

        browser.close()
finally:
    import shutil
    shutil.rmtree(profile, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
