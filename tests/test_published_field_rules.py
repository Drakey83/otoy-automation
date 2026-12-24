"""Honour the combination rules the site publishes in its own field descriptions.

THREE FAILURES IN ONE RUN, all from flipping switches the site had already said could not be
used together. Before Create we set every toggle on a coin toss; nothing read the descriptions
sitting right next to them.

  Luma Agent - Ray v3.2 [V2V]   four fields each say "Cannot be combined with auto_controls".
                                We set them anyway, alongside it. Three attempts, three
                                rejections.
  Bytedance - Seed Audio v1.0   "Images and audio can't be combined in one request." We
                                attached both, three times.
  Hyper3d - Rodin v2.5 (Fast)   the one that looks least like ours. The site said "the 'Micro'
                                feature is exclusive to Extreme-High tier subscribers. Upgrade
                                your plan." That reads like an account problem — and it is not.
                                That variant's own specification lists three quality tiers and
                                Extreme-High is not one of them, so no subscription could ever
                                have made the job pass. We turned on a switch that cannot be
                                legal on that model. (The site's wording misnames a model
                                setting as a subscription tier, which is worth telling the web
                                team, but it did not cause the failure. We did.)

SEVEN MODELS publish twelve such rules today. Read from the site's own text, so a
newly-scanned model is covered the moment its description says so — no per-model knowledge and
no new data file.

CONSERVATIVE BY CONSTRUCTION, and the tests below pin every part of that:
  * it only ever turns a switch OFF, never on;
  * only when the rule names a real sibling control;
  * only when that sibling is currently ON;
  * a field whose rule names ITSELF is skipped, because that is the site describing the pair
    from the other side and acting on it would disable the wrong one.
It cannot invent a combination. It can only decline one the site has said is impossible.

RUN AGAINST A REAL BROWSER: it finds controls by their accessible label and clicks them, and
whether a <label> wrapper, a `for=` attribute or an aria-label is picked up — and whether a
click actually toggles a role="switch" — are facts about a real page.
"""
import asyncio
import re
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
from oa_current_model import RUN  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def arm(tooltips):
    RUN.reset_for_run()
    RUN.begin_model(name="Probe", platform_name="Probe", model_type="V2V",
                    text_fields=[], help_tooltips=tooltips, started_at=0)


print("1) PARSING the site's own words")
arm([
    {"label": "Edit Strength", "help": "How much to change. Cannot be combined with auto_controls."},
    {"label": "Auto Controls", "help": "Cannot be combined with auto_controls."},
    {"label": "Hdr",           "help": "Requires HDR access. Cannot be combined with auto_controls."},
    {"label": "Steps",         "help": "Number of denoising steps."},
])
rules = fp._published_rules_for("Probe")
byfield = {r["field"] for r in rules}
chk("a rule is found for each field that declares one", byfield == {"Edit Strength", "Hdr"}, rules)
chk("every rule names the sibling", all(r["other"] == "auto_controls" for r in rules), rules)
chk("a field with no rule is not implicated", "Steps" not in byfield)
chk("a field whose rule names ITSELF is skipped", "Auto Controls" not in byfield,
    "that is the site describing the pair from the other side — acting on it disables the "
    "wrong control")

print("\n2) NO TOOLTIPS, NO RULES — it cannot invent one")
arm([])
chk("a model with no descriptions yields nothing", fp._published_rules_for("Probe") == [])
arm([{"label": "Steps", "help": "Number of steps."}])
chk("descriptions with no rule yield nothing", fp._published_rules_for("Probe") == [])


PAGE = """<!doctype html><html><body>
  <label for="auto">Auto Controls</label>   <input id="auto" type="checkbox" {auto}>
  <label for="edit">Edit Strength</label>   <input id="edit" type="checkbox" {edit}>
  <label for="steps">Steps</label>          <input id="steps" type="checkbox" {steps}>
</body></html>"""


async def drive(auto_on, edit_on):
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_rules_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(PAGE.format(
                auto="checked" if auto_on else "",
                edit="checked" if edit_on else "",
                steps="checked"))
            await fp._enforce_published_field_rules(page, "Probe")
            state = await page.evaluate(
                "() => ({auto: document.getElementById('auto').checked,"
                "        edit: document.getElementById('edit').checked,"
                "        steps: document.getElementById('steps').checked})")
            await ctx.close()
            return state
    finally:
        shutil.rmtree(prof, ignore_errors=True)


print("\n3) THE ILLEGAL COMBINATION IS UNDONE — the reported failure")
arm([
    {"label": "Edit Strength", "help": "Cannot be combined with auto_controls."},
    {"label": "Auto Controls", "help": "The automatic control mode."},
])
try:
    st = asyncio.run(drive(auto_on=True, edit_on=True))
    chk("the conflicting field is turned off", st["edit"] is False, st)
    chk("the field the rule NAMES is left alone", st["auto"] is True, st,)
    chk("an unrelated control is untouched", st["steps"] is True, st)
except Exception as e:
    chk("the pass ran against a real page", False, repr(e))

print("\n4) IT DOES NOTHING WHEN THERE IS NO CONFLICT")
try:
    st = asyncio.run(drive(auto_on=False, edit_on=True))
    chk("with the sibling OFF, the field stays on", st["edit"] is True, st)
    chk("nothing else moved", st["auto"] is False and st["steps"] is True, st)
except Exception as e:
    chk("the no-conflict case ran", False, repr(e))

print("\n5) THE EXCLUSION PASS NEVER TURNS ANYTHING ON")
# The most important safety property: a corrective pass that could ENABLE a control would be
# able to create a combination nobody asked for, which is the bug in reverse.
try:
    st = asyncio.run(drive(auto_on=True, edit_on=False))
    chk("a field already off is not switched on", st["edit"] is False, st)
    chk("and neither is anything else", st["auto"] is True and st["steps"] is True, st)
except Exception as e:
    chk("the never-enable case ran", False, repr(e))

print("\n5b) THE OTHER HALF: a switch the site says is a PREREQUISITE gets turned ON")
# Meshy v6 (Multi Image) failed with "To use advanced lighting (PBR), please enable
# texturing." We had turned PBR on and left texturing off. Reported as true of every model
# carrying that option, so it is handled as a class.
#
# The site publishes the requirement in its own words — "Requires should_texture to be true."
# appears verbatim on three of that model's fields — so this needs no per-model knowledge.
#
# It is deliberately NOT driven by which field the tooltip is attached to: on that model the
# site's tooltips are misattached (both 'Enable Pbr' and 'Should Texture' are handed the
# remesh text). The requirement itself is still trustworthy because the field it names is in
# the text. So the prerequisite is matched by its own concept, and switched on only when
# something on the form is relying on it.
arm([
    {"label": "Texture Prompt",     "help": "Text prompt to guide texturing. Requires should_texture to be true."},
    {"label": "Texture Image File", "help": "2D image to guide texturing. Requires should_texture to be true."},
    {"label": "Steps",              "help": "Number of denoising steps."},
])
pre = fp._prerequisites_for("Probe")
chk("the requirement is read out of the site's own text",
    [p["field"] for p in pre] == ["should texture"], pre)
chk("and it is stated once, not once per field that mentions it", len(pre) == 1, pre)
chk("the concept drops the leading verb so it matches the dependent fields",
    bool(pre) and pre[0]["concept"] == "texture",
    "'should_texture' must match 'Texture Prompt' / 'Texture Image File' — got " + repr(pre))
chk("PBR is carried as a partner, because its label contains no 'texture'",
    bool(pre) and "pbr" in pre[0]["partners"], repr(pre))

arm([{"label": "Steps", "help": "Number of steps."}])
# Thirteen models carry a PBR control and only three describe the requirement, so the pair is
# stated in code as well — otherwise the model that surfaced it gets fixed and the other ten
# fail the same way. It is still bounded: it does nothing unless PBR is on AND the model has a
# texturing switch to turn on.
silent = fp._prerequisites_for("Probe")
chk("PBR's requirement is known even when the model does not describe it",
    [p["field"] for p in silent] == ["texture"], repr(silent))

MESHY = """<!doctype html><html><body>
  <label for="pbr">Enable Pbr</label>          <input id="pbr" type="checkbox" {pbr}>
  <label for="tex">Should Texture</label>      <input id="tex" type="checkbox" {tex}>
  <label for="tp">Texture Prompt</label>       <input id="tp" type="text" value="{tp}">
  <label for="rig">Enable Rigging</label>      <input id="rig" type="checkbox" {rig}>
</body></html>"""


async def drive_meshy(pbr_on, tex_on, texture_prompt=""):
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_prereq_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(MESHY.format(
                pbr="checked" if pbr_on else "", tex="checked" if tex_on else "",
                tp=texture_prompt, rig=""))
            await fp._enforce_prerequisite_switches(page, "Probe")
            state = await page.evaluate(
                "() => ({pbr: document.getElementById('pbr').checked,"
                "        tex: document.getElementById('tex').checked,"
                "        rig: document.getElementById('rig').checked})")
            await ctx.close()
            return state
    finally:
        shutil.rmtree(prof, ignore_errors=True)


arm([{"label": "Texture Prompt", "help": "Requires should_texture to be true."}])
try:
    st = asyncio.run(drive_meshy(pbr_on=True, tex_on=False))
    chk("PBR on with texturing off — texturing is switched on", st["tex"] is True,
        "this is the exact combination the site rejected — got " + repr(st))
    chk("PBR itself is left alone", st["pbr"] is True,
        "the fix is to satisfy the requirement, not to give up the setting — got " + repr(st))
    chk("an unrelated switch is untouched", st["rig"] is False, st)
except Exception as e:
    chk("the prerequisite pass ran against a real page", False, repr(e))

try:
    st = asyncio.run(drive_meshy(pbr_on=False, tex_on=False, texture_prompt="mossy stone"))
    chk("a filled texture prompt also requires it", st["tex"] is True,
        "the site says so on that field in as many words — got " + repr(st))
except Exception as e:
    chk("the typed-value case ran", False, repr(e))

print("\n5c) AND IT STAYS BOUNDED — nothing is switched on speculatively")
try:
    st = asyncio.run(drive_meshy(pbr_on=False, tex_on=False))
    chk("with nothing relying on it, the prerequisite stays off", st["tex"] is False,
        "turning it on regardless would change what the run tests, and cost credits, for "
        "no reason the site gave — got " + repr(st))
    chk("and nothing else moved", st["pbr"] is False and st["rig"] is False, st)
except Exception as e:
    chk("the bounded case ran", False, repr(e))

arm([{"label": "Steps", "help": "Number of steps."}])
try:
    st = asyncio.run(drive_meshy(pbr_on=True, tex_on=False))
    chk("a model that never describes the requirement is still covered", st["tex"] is True,
        "ten of the thirteen models with a PBR control say nothing about texturing — "
        "got " + repr(st))
except Exception as e:
    chk("the undescribed-model case ran", False, repr(e))

# Hunyuan-3d offers PBR and has NO texturing control. There is nothing to switch on, and the
# pass must not go looking for the nearest thing that sounds similar.
NO_TEXTURE = """<!doctype html><html><body>
  <label for="pbr">Enable Pbr</label>       <input id="pbr" type="checkbox" checked>
  <label for="rig">Enable Rigging</label>   <input id="rig" type="checkbox">
</body></html>"""
try:
    from playwright.async_api import async_playwright as _apw

    async def _no_texture():
        prof = tempfile.mkdtemp(prefix="otoy_prereq2_")
        try:
            async with _apw() as p:
                ctx = await p.chromium.launch_persistent_context(prof, headless=True)
                page = ctx.pages[0] if ctx.pages else await ctx.new_page()
                await page.set_content(NO_TEXTURE)
                await fp._enforce_prerequisite_switches(page, "Probe")
                st = await page.evaluate("() => ({pbr: document.getElementById('pbr').checked,"
                                         "        rig: document.getElementById('rig').checked})")
                await ctx.close()
                return st
        finally:
            shutil.rmtree(prof, ignore_errors=True)

    st = asyncio.run(_no_texture())
    chk("with no texturing control, nothing is touched", st["rig"] is False and st["pbr"] is True,
        "a model that offers PBR without texturing must be left exactly as it was — "
        "got " + repr(st))
except Exception as e:
    chk("the no-texturing-control case ran", False, repr(e))

print("\n5d) THE SITE'S REAL SWITCHES — which carry no accessible label at all")
# THIS IS THE ONE THAT MATTERED. The rules above passed against <input type=checkbox> with a
# <label for>, and did nothing whatsoever on the live site: Meshy v5 (Multi) was rejected for
# PBR-without-texturing AFTER the fix shipped. The real control is
#
#     <button type="button" role="switch" aria-checked="false" value="on" class="peer ...">
#
# with no aria-label, no name, no id, no <label for> and no wrapping <label>. Its accessible
# name is empty, so a lookup built from accessible relationships returns "" for every switch on
# the page and no rule can match one. That had been true of the exclusion pass since it was
# written, too — it was passing its tests and doing nothing.
#
# The label is a separate <h3 class="generation-field-label"> in the field's own block. This
# markup is copied from the live form.
REAL = """<!doctype html><html><body>
  <div class="field">
    <div class="flex"><h3 class="generation-field-label">Should Texture</h3>
      <button type="button" aria-label="Show help"></button></div>
    <button type="button" role="switch" aria-checked="{tex}" value="on" class="peer"></button>
  </div>
  <div class="field">
    <div class="flex"><h3 class="generation-field-label">Enable Pbr</h3>
      <button type="button" aria-label="Show help"></button></div>
    <button type="button" role="switch" aria-checked="{pbr}" value="on" class="peer"></button>
  </div>
  <div class="field">
    <div class="flex"><h3 class="generation-field-label">Enable Safety Checker</h3></div>
    <button type="button" role="switch" aria-checked="false" value="on" class="peer"></button>
  </div>
</body></html>"""


async def drive_real(pbr_on, tex_on):
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_realswitch_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(REAL.format(
                pbr="true" if pbr_on else "false", tex="true" if tex_on else "false"))
            # ONLY A REAL POINTER CLICK COUNTS HERE, and that is the point of this harness.
            #
            # The live switches are React-controlled, and as click_create puts it: "JS .click()
            # is silently ignored by React on controlled form buttons." The rules pass used
            # el.click(), so the DOM attribute changed — reading aria-checked back said 'true',
            # which is what I checked against the live form and reported as fixed — while the
            # React state that builds the SUBMITTED payload never moved. The server kept
            # receiving texturing=off and kept rejecting it, reported twice as still broken.
            #
            # A plain HTML page cannot reproduce that: it answers a synthetic click as happily
            # as a real one, which is why this suite passed throughout. Gating on
            # event.isTrusted makes it behave like the real control — synthetic clicks do
            # nothing, real pointer clicks work — so this fails if the code ever goes back.
            await page.evaluate("""() => {
                for (const b of document.querySelectorAll('[role="switch"]'))
                    b.addEventListener('click', (e) => {
                        if (!e.isTrusted) return;     // what React does with a synthetic click
                        b.setAttribute('aria-checked',
                            b.getAttribute('aria-checked') === 'true' ? 'false' : 'true');
                    });
            }""")
            await fp._enforce_prerequisite_switches(page, "Probe")
            state = await page.evaluate("""() => {
                const g = t => {
                    for (const f of document.querySelectorAll('.field'))
                        if ((f.querySelector('h3').textContent || '').trim() === t)
                            return f.querySelector('[role="switch"]').getAttribute('aria-checked');
                    return null;
                };
                return {tex: g('Should Texture'), pbr: g('Enable Pbr'),
                        safety: g('Enable Safety Checker')};
            }""")
            await ctx.close()
            return state
    finally:
        shutil.rmtree(prof, ignore_errors=True)


arm([{"label": "Texture Prompt", "help": "Requires should_texture to be true."}])
try:
    st = asyncio.run(drive_real(pbr_on=True, tex_on=False))
    chk("a switch with NO accessible label is still found by its heading", st["tex"] == "true",
        "this is the live failure — the rule matched nothing and the site rejected the job; "
        "got " + repr(st))
    chk("PBR is left on", st["pbr"] == "true", repr(st))
    chk("and the neighbouring switch is not touched", st["safety"] == "false",
        "reading a heading from too far out attaches the rule to the wrong switch — "
        "got " + repr(st))
except Exception as e:
    chk("the real-markup case ran", False, repr(e))

try:
    st = asyncio.run(drive_real(pbr_on=False, tex_on=False))
    chk("and with PBR off it still does nothing", st["tex"] == "false", repr(st))
except Exception as e:
    chk("the real-markup bounded case ran", False, repr(e))

print("\n5e) AND IT CLICKS FOR REAL — the reason the earlier fix did nothing")
src = io.open(os.path.join(BASE, "oa_form_prefill.py"), encoding="utf-8").read()

# THIS CHECK HAD NEVER BEEN ARMED. It banned the literal strings "mine.click()" and "hit.click()"
# — local variable names from one historical version of one pass — and BOTH occur zero times in
# the file. It could not fail, and the thing it describes was live in two other passes with
# different variable names. A ban on a spelling is not a ban on a behaviour.
#
# The rule itself is real: a synthetic .click() on the site's switches flips aria-checked and
# nothing else, so the payload still carries the old value and the pass silently does nothing.
#
# Named variables, so a rename cannot disarm it again.
JS_SWITCH_CLICK = re.compile(
    r"\b(\w+)\.click\(\)", re.M)
SWITCHY = re.compile(r"role=[\"']?switch|input\[type=checkbox\]", re.I)

# The detector scans BOTH form modules: E7 moved the shape-specific fillers (and with them
# the one legitimate switch-click this regex proves itself against) into oa_form_fillers.py,
# which left this scan of oa_form_prefill alone matching nothing — and the found-something
# guard below rightly failed rather than let the verdict go vacuous. The governed passes
# still live in oa_form_prefill, so only ITS offenders can be in scope.
fillers_src = io.open(os.path.join(BASE, "oa_form_fillers.py"), encoding="utf-8").read()
offenders = []
for _fname, _src in (("oa_form_prefill.py", src), ("oa_form_fillers.py", fillers_src)):
    for m in JS_SWITCH_CLICK.finditer(_src):
        var = m.group(1)
        line_no = _src[:m.start()].count("\n") + 1
        # Is this variable a switch? Look back a little for where it was bound.
        window = _src[max(0, m.start() - 700):m.start()]
        if re.search(rf"\b(?:const|let|var)\s+{re.escape(var)}\s*=", window) and SWITCHY.search(window):
            offenders.append((line_no, _src.splitlines()[line_no - 1].strip()[:70], _fname))

# The passes THIS suite governs must be clean.
GOVERNED = ("_enforce_published_field_rules", "_enforce_prerequisite_switches")
governed_spans = []
for fn in GOVERNED:
    i = src.find(f"async def {fn}(")
    if i < 0:
        continue
    j = src.find("\nasync def ", i + 10)
    governed_spans.append((src[:i].count("\n") + 1,
                           src[:j if j > 0 else len(src)].count("\n") + 1))
in_scope = [o for o in offenders
            if o[2] == "oa_form_prefill.py" and any(a <= o[0] <= b for a, b in governed_spans)]

# THE DETECTOR HAVING FOUND SOMETHING IS THE GUARD ON THE NEXT CHECK, not a note. This was
# `True if offenders else True` — a conditional whose two branches are the same value, so it
# passed for every possible input, marked "informational".
#
# It is not informational, and that is why it is now asserted. `not in_scope` below is
# trivially true when `offenders` is empty, so if the JavaScript pattern this file scans for
# ever stops matching — a rename, a reformat, a different way of writing the same click — the
# real check goes quietly vacuous and reports PASS. This is the line that notices.
chk(f"the switch-click detector found something to judge ({len(offenders)} JS switch clicks)",
    bool(offenders),
    "the scan matched nothing at all, so the verdict below is about an empty list")
chk("no pass this suite governs clicks a switch from JavaScript", not in_scope,
    f"{in_scope} — el.click() changes aria-checked and nothing else, so the payload keeps the "
    f"old value and the pass silently does nothing")

# ELSEWHERE IN THE FILE, REPORTED RATHER THAN FAILED. Two sites outside these passes do click a
# switch from JS — the "Use URL" toggle, which is legacy and environment-gated (the dev backend
# cannot fetch external URLs at all, so the URL path is not exercised there). Whether they are
# defective is a question about the site's behaviour on prod, not something to infer from here.
# Named so they are visible, and counted so a THIRD one cannot appear unnoticed.
out_of_scope = [o for o in offenders if o not in in_scope]
KNOWN_JS_SWITCH_CLICKS = 2
if out_of_scope:
    print(f"     {len(out_of_scope)} JS switch click(s) outside this suite's passes:")
    for ln, text, fname in out_of_scope:
        print(f"       {fname}:{ln}  {text}")
chk(f"no new JS switch click has appeared elsewhere ({len(out_of_scope)} of at most "
    f"{KNOWN_JS_SWITCH_CLICKS})", len(out_of_scope) <= KNOWN_JS_SWITCH_CLICKS,
    "the two known ones are the legacy Use-URL toggle; a third needs the same scrutiny")
def _body(fn):
    """One function's source, so a real click elsewhere in the file cannot stand in for it."""
    i = src.index(f"async def {fn}(")
    j = src.find("\nasync def ", i + 10)
    return src[i:j if j > 0 else len(src)]


for fn in ("_enforce_published_field_rules", "_enforce_prerequisite_switches",
           "heal_prerequisite_from_error"):
    chk(f"{fn} clicks for real", "_click_switch_by_tag(" in _body(fn),
        "the exclusion pass and the prerequisite pass had never actually moved a switch on "
        "the live site — the DOM changed and the payload did not")
    chk(f"{fn} does not click a screen coordinate", "page.mouse.click(" not in _body(fn),
        "a DOUBLE CREATE was reported minutes after these passes started clicking by x/y: the "
        "point is measured in the page and used a round-trip later, so anything that moves the "
        "layout leaves the pointer aimed at whatever slid into that spot — and this runs "
        "immediately before Create")
chk("the shared click targets the element itself",
    "page.locator(f'[data-otoy-switch=" in src and "await loc.click(" in src,
    "Playwright scrolls it into view, waits for it to be stable and hittable, and clicks ITS "
    "centre — it cannot land on a different control")
chk("and the mark is cleaned up", "removeAttribute('data-otoy-switch')" in src,
    "a stale tag would let a later pass act on the wrong switch")

print("\n5f) AND IT IS RE-CHECKED AT SUBMIT TIME")
# The rules were applied mid-fill, with five later passes and four other Create call sites after
# them. Pressing Create is the only moment the form's state actually matters.
create_src = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("click_create re-applies the site's rules",
    "_enforce_published_field_rules(page" in create_src)
# THE LOOP, NOT THE NOTE ABOVE IT. This ordered itself against the words "Wait up to 12 s for
# the button", which are a comment — so the boundary it measured moved whenever the comment was
# reworded, and vanished if anyone tidied it away. The wait-for-enabled loop is the thing the
# rule enforcement has to come before.
chk("before it presses the button",
    create_src.index("_enforce_published_field_rules(page")
    < create_src.index("for i in range(60):"),
    "after the press it would be pointless")

print("\n6) IT CANNOT FAIL A MODEL IT WAS TRYING TO SAVE")
class Hostile:
    async def evaluate(self, *a, **k):
        raise RuntimeError("page is gone")

arm([{"label": "Edit Strength", "help": "Cannot be combined with auto_controls."}])
try:
    asyncio.run(fp._enforce_published_field_rules(Hostile(), "Probe"))
    chk("a page that raises is survivable", True)
except Exception as e:
    chk("a page that raises is survivable", False, repr(e))

print("\n7) IT RUNS AFTER THE RANDOM SWEEP, or it has nothing to undo")
src = open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()


def _runs_at(fn):
    """The line in the fill path where `fn` runs, however the call is spelled.

    THIS ASKED FOR ONE SPELLING — "_enforce_published_field_rules(page" — and the fill steps are
    handed to a timer now, `_timed('name', fn, page)`, which puts the name and the page on
    opposite sides of a comma. The check went looking for text that had stopped existing and
    reported the pass as not running at all. An `await` on the line is what separates the two
    real calls from the import block that also lists both names.
    """
    lines = src.splitlines()
    hits = [i for i, ln in enumerate(lines, 1)
            if re.search(r"\b%s\b" % re.escape(fn), ln)
            and "await" in ln and not ln.lstrip().startswith("#")]
    return hits[0] if hits else 0


enum_at = _runs_at("_enforce_schema_enum_selection")
rules_at = _runs_at("_enforce_published_field_rules")
chk("it is called in the fill path", rules_at > 0)
chk("and after the enum pass that precedes it", 0 < enum_at < rules_at,
    "running before the sweep means undoing a combination that has not been made yet "
    f"(enum at {enum_at}, rules at {rules_at})")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
