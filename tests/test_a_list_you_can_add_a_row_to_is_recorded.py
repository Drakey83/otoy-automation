"""A form field hidden behind an "add a row" button is not an absent field.

Some forms hold a LIST rather than a field: a heading, and a button that creates a row of boxes
under it. The LoRA group is one — a Path and a Weight Name per entry. Bria's keypoints is
another. **The rows do not exist until the button is pressed**, so a form like this scans as
having no fields at all, and a model whose only required input lives in one reads as
input-less: `file_inputs: []`, `has_image_input: false`.

Measured 2026-09-02, before this existed: **zero of 1,207 scanned models recorded such a
group**, and several plainly have one. Bria's keypoint erasers failed every attempt of every
run for weeks, and part of why it took so long to place was that nothing in our records said
the field was there at all.

NOTED, NOT OPENED — the owner's decision, asked and answered plainly: record that the list
exists and what it is called, do not press the button. So this costs one DOM pass per model and
can never leave a half-filled row behind on a form it does not own.

AND ONE RULE FOR "IS THIS AN ADD BUTTON", shared with the filler that actually presses them.
Two places need the same answer for different reasons, and a rule written twice is a rule that
drifts — which is exactly what had just happened to "is this the box headed X" (see
tests/test_a_style_is_taken_back.py), where the clear pass and the never-fill guards disagreed
and four Recraft models paid for it.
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


from oa_slot_boundary import with_slot_stop                              # noqa: E402

print("ONE RULE FOR WHAT AN ADD BUTTON IS")
_boundary = io.open(os.path.join(BASE, "oa_slot_boundary.py"), encoding="utf-8").read()
chk("the rule lives with the other shared browser helpers",
    "_ADD_BUTTON_BODY" in _boundary and "MARKER_ADD_BUTTON" in _boundary)
chk("  it refuses a Remove button", "remove|delete|clear" in _boundary,
    "pressing Remove empties the group instead of growing it")
_js = with_slot_stop("(b) => ADD_BUTTON(b)")
chk("  and the marker expands", "ADD_BUTTON(" not in _js and "__otoyAddButton" in _js)
chk("  with the visibility test filled in", "@@VIS@@" not in _js)

_filler = io.open(os.path.join(BASE, "oa_form_fillers.py"), encoding="utf-8").read()
chk("the filler that PRESSES them uses it", "ADD_BUTTON(b)" in _filler,
    "a second hand-written copy is the drift coming back")
_scan = io.open(os.path.join(BASE, "discover_models.py"), encoding="utf-8").read()
chk("  and so does the scan that only NOTES them", "if (!ADD_BUTTON(b)) continue" in _scan)
# THE THIRD CALLER, and the one that proves why this is worth a suite. The LoRA group opener
# demanded an aria-label of exactly "Add another Loras" — one wording away from finding nothing.
# LTX v2.3 - [Quality] Inpaint LoRA marks `loras` REQUIRED and failed every attempt on "The
# provided LoRA URL must point to a valid safetensors file"; the URL is real and answers 200,
# but no row was ever opened for it to go in.
chk("  and so does the LoRA group opener", "ADD_BUTTON(b) && mentionsLora(b)" in _filler,
    "an exact aria-label test is one wording change away from silence")
chk("    scoped, so a stray Add elsewhere on the form is not pressed",
    "mentionsLora" in _filler and "/lora/i.test" in _filler)
# NOBODY KEEPS THEIR OWN. Counted rather than read — the same way the never-fill guards are
# checked in test_a_style_is_taken_back.py, and for the same reason.
import re as _re_a                                                       # noqa: E402
_own = {}
for _f in ("oa_form_fillers.py", "discover_models.py", "oa_randomize.py", "oa_create.py"):
    _b = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    _hits = _re_a.findall(r"Add another [A-Za-z]+\$?/i\.test", _b)
    if _hits:
        _own[_f] = _hits
chk("no caller matches an add button by its exact wording any more: %s" % (_own or "none"),
    not _own, "that is the copy coming back")

print("\nTHE SCAN RECORDS IT, AND PERSISTS IT")
chk("the scan has a pass for these groups", "REPEATING_GROUPS_JS" in _scan)
# SINCE B42 (2026-09-10) the four reads of one form are ONE composite program, SCAN_ALL_JS, and the
# groups pass rides inside it; either shape counts, as long as the answer lands in extras.
chk("  it is evaluated during a model's scan",
    "extras[\"repeating_groups\"] = await page.evaluate(REPEATING_GROUPS_JS)" in _scan
    or ("REPEATING_GROUPS_JS + " in _scan and "page.evaluate(SCAN_ALL_JS)" in _scan
        and "extras[\"repeating_groups\"] = _all.get(\"repeating_groups\")" in _scan))
chk("  it defaults to empty rather than missing",
    "\"repeating_groups\": []}" in _scan,
    "a key that is sometimes absent is a key every reader has to guard")
chk("  and it reaches the catalogue entry",
    'scan_extras.get("repeating_groups", [])' in _scan)
# PRESSES NOTHING. The whole safety argument for this being cheap and harmless.
_body = _scan[_scan.index("REPEATING_GROUPS_JS"):]
_body = _body[:_body.index('FILE_INPUTS_JS')]
chk("  and it never clicks anything", ".click()" not in _body,
    "the decision was to note the button, not open it")

print("\nAND IT FINDS A REAL ONE, ON A REAL FORM")
# The rule is only worth having if it fires. Built here as a page rather than asserted about:
# a heading, two boxes, and the button that makes more of them — the shape of the LoRA group
# the owner photographed.
PAGE = """<!doctype html><html><body>
  <div id="form">
    <div class="group">
      <h4>LoRAs*</h4>
      <div class="row"><label>Path*</label><input type="text"></div>
      <div class="row"><label>Weight Name</label><input type="text"></div>
      <button aria-label="Add another LoRA">+ Add</button>
      <button aria-label="Remove this LoRA">Delete</button>
    </div>
    <div class="group">
      <h4>Prompt</h4>
      <textarea></textarea>
    </div>
    <button style="display:none" aria-label="Add hidden thing">Add</button>
  </div>
</body></html>"""


async def _probe():
    from playwright.async_api import async_playwright
    import discover_models as DM
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page()
        await pg.set_content(PAGE)
        found = await pg.evaluate(DM.REPEATING_GROUPS_JS)
        await b.close()
        return found


try:
    groups = asyncio.run(_probe())
except Exception as e:
    groups = None
    chk("the probe ran", False, str(e)[:120])

if groups is not None:
    chk("exactly one list is found (%d)" % len(groups), len(groups) == 1, str(groups))
    if groups:
        g = groups[0]
        chk("  it is named after its own heading: %r" % g.get("label"),
            "lora" in (g.get("label") or "").lower(), str(g))
        chk("  the button it found is the ADD one, not the Delete",
            "add" in (g.get("button") or "").lower()
            and "delete" not in (g.get("button") or "").lower(), str(g))
        chk("  and a starred heading is recorded as required", g.get("required") is True,
            "a required list nothing can see is a model that cannot run")
    # A HIDDEN BUTTON IS NOT A BUTTON — the same visibility rule everything else here uses, and
    # the page above carries one on purpose.
    chk("  a hidden add button is ignored",
        all("hidden" not in (x.get("button") or "").lower() for x in groups), str(groups))
    # AND A PLAIN FIELD IS NOT A LIST.
    chk("  a prompt box is not mistaken for one",
        all("prompt" not in (x.get("label") or "").lower() for x in groups), str(groups))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
