"""The site's rejection teaches the rule: a switch that needs another switch is learned, not coded.

THREE MODELS HAVE NOW SAID THIS, in three different sentences:

    "Requires should_texture to be true."                        (a field description)
    "To use advanced lighting (PBR), please ensure texturing is also enabled."
    "To use animation, you must also enable rigging. Please turn on both the animation and
     rigging options in your settings."

The first two were handled by reading field descriptions and by naming the PBR/texturing pair
outright. The third arrived anyway — because a rule that has to be written down by hand is a
rule that gets written down after it fails. "This should be learnable", and it is: the site
states the pair plainly every time it rejects us, so the rejection is the lesson.

WHAT HAPPENS NOW: the pair is read out of the error, the switch is turned on, the generation is
retried inside the same attempt, and the pair is written to the learned-constraints file — so
the NEXT run sets it before pressing Create and never pays for that lesson again.

THE HARD PART IS THE WORDING, and that is most of what is tested below. The site's prose and
its switch labels do not agree: it says "texturing" for a switch called "Should Texture", and
"advanced lighting (PBR)" for one called "Enable Pbr". So names are cut back to a root that
matches either way round.

CONSERVATIVE ON PURPOSE: a sentence it does not recognise teaches nothing, rather than a guess.
Turning on the wrong switch changes what the run is testing and costs credits.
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
import oa_model_knowledge as mk  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) THE REAL MESSAGES, word for word")
REAL = [
    ("To use animation, you must also enable rigging. Please turn on both the animation "
     "and rigging options in your settings.", ("animat", "rigg")),
    ("To use advanced lighting (PBR), please ensure texturing is also enabled.",
     ("pbr", "textur")),
    ("To use advanced lighting (PBR), please enable texturing. If you're unsure how, consult "
     "your software's documentation or help section for guidance on enabling texture maps.",
     ("pbr", "textur")),
]
for text, want in REAL:
    got = fp.parse_prerequisite_from_error(text)
    chk(f"“{text[:46]}…”", got == want, f"got {got}, wanted {want}")

print("\n2) THE SAME RULE SAID OTHER WAYS")
for text, want in [
    ("Animation requires rigging to be enabled.", ("animat", "rigg")),
    ("Rigging must be enabled to use animation", ("animat", "rigg")),
    ("To use the animation feature, you must also enable the rigging option.",
     ("animat", "rigg")),
    # THE WORDING THE SITE ACTUALLY USES TODAY, and the reason this case exists.
    #
    # Every sentence above stops at a joining word - 'is', 'to', 'also' - and the name cleaner
    # cut there. The live rejection ends with an ADVERB instead:
    #
    #     'To use Physically Based Rendering (PBR), please enable texturing first.'
    #
    # 'first' is not a joining word, so the switch came back as 'texturingfirst' - a label on no
    # form ever made. The pair was parsed, judged valid, and then matched against nothing: the
    # heal found no such switch, so it flipped nothing and recorded nothing, and
    # learned_constraints.json stayed empty. Meshy v5 (Multi) failed the same way three times in
    # one run and never recovered, with every part of the mechanism behaving as designed on a
    # sentence one word longer than the ones it was tested against.
    ("To use Physically Based Rendering (PBR), please enable texturing first.",
     ("pbr", "textur")),
    # The other adverbs a site reaches for, so the next rewording is already covered rather than
    # being found by a failed generation.
    ("To use PBR, please enable texturing too.", ("pbr", "textur")),
    ("To use PBR, please enable texturing as well.", ("pbr", "textur")),
    ("To use PBR, please enable texturing beforehand.", ("pbr", "textur")),
]:
    chk(f"“{text[:44]}…”", fp.parse_prerequisite_from_error(text) == want,
        str(fp.parse_prerequisite_from_error(text)))

print("\n3) AN UNRELATED FAILURE TEACHES NOTHING")
# The cost of a false positive is a switch nobody asked for, on a model that was working.
for text in ("The site is having a moment, try again later.",
             "Insufficient credits for this generation.",
             "Validation failed for field Aspect Ratio",
             "Your prompt was flagged by the safety checker.",
             ""):
    chk(f"“{(text or '(empty)')[:44]}”", fp.parse_prerequisite_from_error(text) is None,
        str(fp.parse_prerequisite_from_error(text)))

print("\n4) PROSE NAMES ARE MATCHED TO SWITCH LABELS")
# The site says one thing, the switch is called another. This is where a naive fix breaks.
for prose, label in (("texturing", "Should Texture"), ("animation", "Enable Animation"),
                     ("rigging", "Enable Rigging"), ("advanced lighting (PBR)", "Enable Pbr")):
    root = mk._clean_setting_name(prose)
    flat = label.lower().replace(" ", "")
    chk(f"“{prose}” finds “{label}”", bool(root) and root in flat, f"root={root!r} label={flat!r}")

print("\n5) THE SWITCH IS ACTUALLY FLIPPED, on the site's own markup")
REAL_FORM = """<!doctype html><html><body>
  <div class="field"><div><h3 class="generation-field-label">Enable Animation</h3></div>
    <button type="button" role="switch" aria-checked="true" value="on" class="peer"></button></div>
  <div class="field"><div><h3 class="generation-field-label">Enable Rigging</h3></div>
    <button type="button" role="switch" aria-checked="{rig}" value="on" class="peer"></button></div>
  <div class="field"><div><h3 class="generation-field-label">Enable Safety Checker</h3></div>
    <button type="button" role="switch" aria-checked="false" value="on" class="peer"></button></div>
</body></html>"""

SANDBOX = tempfile.mkdtemp(prefix="otoy_prereq_learn_")
_real_path = mk._learned_constraints_path
mk._learned_constraints_path = lambda: os.path.join(SANDBOX, "learned_constraints.json")
mk._LEARNED_CONSTRAINTS = {}


async def drive(error_text, rig_on=False):
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_prereq_page_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(REAL_FORM.format(rig="true" if rig_on else "false"))
            # isTrusted gate — the live switches are React-controlled and ignore a synthetic
            # click, which is precisely how the healer could look correct in the DOM while the
            # submitted payload never changed. A plain page would accept el.click() happily and
            # prove nothing.
            await page.evaluate("""() => {
                for (const b of document.querySelectorAll('[role="switch"]'))
                    b.addEventListener('click', (e) => {
                        if (!e.isTrusted) return;
                        b.setAttribute('aria-checked',
                            b.getAttribute('aria-checked') === 'true' ? 'false' : 'true');
                    });
            }""")
            healed = await fp.heal_prerequisite_from_error(page, "Meshy v6 Preview", error_text)
            state = await page.evaluate("""() => {
                const g = t => {
                    for (const f of document.querySelectorAll('.field'))
                        if ((f.querySelector('h3').textContent || '').trim() === t)
                            return f.querySelector('[role="switch"]').getAttribute('aria-checked');
                };
                return {rig: g('Enable Rigging'), anim: g('Enable Animation'),
                        safety: g('Enable Safety Checker')};
            }""")
            await ctx.close()
            return healed, state
    finally:
        shutil.rmtree(prof, ignore_errors=True)


try:
    ANIM_ERR = ("To use animation, you must also enable rigging. Please turn on both the "
                "animation and rigging options in your settings.")
    healed, st = asyncio.run(drive(ANIM_ERR))
    chk("the rejection is healed", healed is True, st)
    chk("rigging is turned on", st["rig"] == "true", st)
    chk("animation is left alone", st["anim"] == "true", st,)
    chk("no other switch is touched", st["safety"] == "false", st)

    print("\n6) AND IT IS REMEMBERED, so the next run gets it right first time")
    learned = fp._learned_prerequisites("Meshy v6 Preview")
    chk("the pair is stored against the model", bool(learned), learned)
    chk("stored as the switch that must be ON",
        bool(learned) and learned[0]["concept"] == "rigg", learned)
    chk("with the setting that needs it",
        bool(learned) and "animat" in learned[0]["partners"], learned)
    chk("and it survives to the proactive pass",
        any(p["concept"] == "rigg" for p in fp._prerequisites_for("Meshy v6 Preview")),
        fp._prerequisites_for("Meshy v6 Preview"))
    chk("a different model does not inherit it",
        not fp._learned_prerequisites("Some Other Model"))

    print("\n7) IT DOES NOT RETRY WHEN THERE IS NOTHING TO FIX")
    # Both of these would otherwise burn an attempt and a set of credits on an identical
    # submission — the retry is only worth pressing if something actually changed.
    healed, st = asyncio.run(drive(ANIM_ERR, rig_on=True))
    chk("a switch already on is not a fix", healed is False,
        "nothing changed, so retrying would send the same request again")
    healed, st = asyncio.run(drive("Insufficient credits for this generation."))
    chk("an unrelated error heals nothing", healed is False, st)
    healed, st = asyncio.run(drive("To use animation, you must also enable quantum flux."))
    chk("a switch this form does not have heals nothing", healed is False,
        "inventing a control would be worse than reporting the failure")
finally:
    mk._learned_constraints_path = _real_path
    mk._LEARNED_CONSTRAINTS = None
    shutil.rmtree(SANDBOX, ignore_errors=True)

print("\n7b) A FAILURE THAT ARRIVES LATE IS STILL LEARNED FROM")
# Meshy v6 (Multi Image) was rejected for PBR-without-texturing AFTER the job was submitted —
# the site accepted it and failed it seven seconds later. The in-the-moment healer only ever
# sees a rejection that comes back while we are still standing on the form, so it never ran,
# nothing was learned, and the same combination went out again on the next attempt and the
# next run. record_failure is the one place EVERY failure passes through, whenever it arrives.
learn_src = io.open(os.path.join(BASE, "oa_learning.py"), encoding="utf-8").read()
chk("every failure is checked for a prerequisite",
    "parse_prerequisite_from_error" in learn_src and "remember_prerequisite" in learn_src,
    "a rejection that arrives after submit never touches the form-side healer")
# THE INCREMENT, NOT THE WORD. `index("consecutive_failures")` lands on a COMMENT ten lines
# above the code, which happens to say the opposite of what is being ordered against ("do NOT
# increment consecutive_failures"). The comparison then measured a distance to a sentence.
chk("and it is recorded before the failure is counted",
    learn_src.index("remember_prerequisite(")
    < learn_src.index("hint['consecutive_failures'] = hint.get('consecutive_failures', 0) + 1"),
    "learning after the model has been counted out is learning too late")

print("\n7c) THE NAME IT IS FILED UNDER matches the name it is looked up by")
# The catalogue name carries a type suffix the website never shows — "Meshy v6 (Multi Image)
# [I23D]" — and failures are recorded against THAT, while the form pass looks a model up by
# its platform name. Storing under one and reading by the other writes the lesson down and
# never finds it again. This project has been bitten by exactly that mismatch before.
SANDBOX2 = tempfile.mkdtemp(prefix="otoy_prereq_names_")
mk._learned_constraints_path = lambda: os.path.join(SANDBOX2, "learned_constraints.json")
mk._LEARNED_CONSTRAINTS = {}
try:
    fp.remember_prerequisite("Meshy v6 (Multi Image) [I23D]", "pbr", "textur")
    chk("learned under the catalogue name, found by the site name",
        any(p["concept"] == "textur" for p in fp._learned_prerequisites("Meshy v6 (Multi Image)")),
        fp._learned_prerequisites("Meshy v6 (Multi Image)"))
    chk("and still found by the catalogue name",
        any(p["concept"] == "textur"
            for p in fp._learned_prerequisites("Meshy v6 (Multi Image) [I23D]")))
    chk("a different model is unaffected", not fp._learned_prerequisites("Meshy v5 (Multi)"))
finally:
    mk._learned_constraints_path = _real_path
    mk._LEARNED_CONSTRAINTS = None
    shutil.rmtree(SANDBOX2, ignore_errors=True)

print("\n8) WIRED INTO THE SELF-HEALING PASS")
# THE SELF-HEALING CODE MOVED to its own module — 612 lines lifted out of the engine.
# Reading the engine for it now finds nothing, so this asks the file that owns it.
src = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("the healer is called on a rejection", "heal_prerequisite_from_error" in src)
heal = src[src.index("async def _reactive_self_heal"):]
chk("and it is tried before the other repairs",
    heal.index("heal_prerequisite_from_error(page") < heal.index("TEXT TOO LONG"),
    "a prerequisite rejection names no length, enum or number, so the later branches would "
    "not fire — but ordering it first keeps the cheapest, most specific fix in front")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
