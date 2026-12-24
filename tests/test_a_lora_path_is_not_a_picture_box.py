"""A LoRA path box is never handed a picture.

WHAT IT COST, on 2026-09-08, watching LTX v2.3 - [Quality] Inpaint LoRA fail three attempts in
a row. The run log has the whole thing in five consecutive lines:

    self-heal: this variant wants the LINK form, not the repository one — Path is the full
               URL now and Weight Name is empty, and that is remembered for next time
    self-heal: the site refused https://huggingface.co/joyfox/.../ltx2.3-transition.safetensors (image)
    self-heal: replaced 1 link(s) with media from storage.googleapis.com — retrying
    self-heal: the site refused .../postpro-input.jpg (image)
    self-heal: replaced 1 link(s) with media from v3.fal.media — retrying

One heal put the correct adapter in. The next sweep took it straight back out and put a JPEG
there, then a video. The census printed at Create says exactly where they landed:

    textarea  'PATH' = 'https://v3.fal.media/files/rabbit/F6dvKPFL9VzK'

and the site said what it always says: "The LoRA URL you provided must link to a valid
safetensors file."

THIS PROJECT'S SIGNATURE DEFECT — a rule with a writer that never consults it. Three separate
sweeps fix links on a form: the link healer, the could-not-fetch healer, and the pre-Create
URL sweep. Not one of them knew what a LoRA was, and all three reach the form through ONE
reader, _URL_FIELDS_ON_FORM_JS. So the rule goes in the reader: a box it never returns is a
box none of the three can overwrite. Fixing them one at a time would have left two.

AND THE OVER-REACH IS TESTED TOO, because the obvious way to write this rule breaks more than
it fixes. "Is the word LoRA anywhere above this box" is true of EVERY box on a form whose model
is named "...Inpaint LoRA" — the model chooser sits at the top of the same form. That version
would have stopped the link sweep working at all on precisely the models that need it. The
climb stops at the first container holding a second text box, which is this project's own
sibling-bleed rule, and the last check below is what proves it.

AND THERE IS A SECOND WAY TO LOSE THE ADAPTER, so the file covers that too: the pass that
empties every non-required text box before a final retry treats a LoRA path as one more
optional box. It had never actually run, which is why nobody had noticed.
"""

import asyncio
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

from playwright.async_api import async_playwright   # noqa: E402

from oa_form_prefill import _URL_FIELDS_ON_FORM_JS  # noqa: E402


ok = True


def chk(name, cond, extra=""):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}" + ("" if cond else "   " + extra))
    ok = ok and bool(cond)
    return bool(cond)


# The Inpaint form, in the shape the census reported it: a LoRA group whose row heads its box
# "PATH", and beside it an ordinary media URL box of the kind the link sweep exists to fix.
INPAINT = """
<div class="generation-field-label">Video Url</div>
<textarea id="vid">https://v3.fal.media/files/panda/some-input.mp4</textarea>
<div class="generation-field-label">Loras</div>
<div id="row">
  <div class="generation-field-label">LoRAInput #1</div>
  <div><div class="generation-field-label">Path</div>
       <textarea id="lora">URL_HERE</textarea></div>
  <div><div class="generation-field-label">Scale</div>
       <input type="text" value="1.0"></div>
</div>
"""

# The over-reach case: the model's own name carries the word LoRA, at the top of the same form,
# and the only other box is an ordinary picture box that MUST still be offered to the sweep.
NAMED_LORA = """
<h2>LTX v2.3 - [Quality] Inpaint LoRA</h2>
<div class="generation-field-label">Image Url</div>
<textarea id="img">https://storage.googleapis.com/falserverless/x/photo.jpg</textarea>
"""


async def boxes(page):
    got = await page.evaluate(_URL_FIELDS_ON_FORM_JS)
    return {(b.get("label") or "").strip().lower(): b.get("value") for b in got}


async def main():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()

        print("\nthe adapter the user proved by hand, in the box the site heads 'PATH'")
        await page.set_content(INPAINT.replace(
            "URL_HERE",
            "https://huggingface.co/joyfox/LTX-2.3-Transition-LORA/resolve/main/"
            "ltx2.3-transition.safetensors"))
        got = await boxes(page)
        chk("the LoRA path is NOT offered to the link sweeps", "path" not in got)
        chk("the ordinary media box still is", "video url" in got)

        print("\n...and after a sweep has already replaced it once")
        # The value is no longer a safetensors link, so the leg that reads the VALUE can no
        # longer help. The words around the box have to carry it on their own — otherwise the
        # rule protects the first overwrite and nothing after it.
        await page.set_content(INPAINT.replace(
            "URL_HERE", "https://v3.fal.media/files/rabbit/F6dvKPFL9VzK"))
        got = await boxes(page)
        chk("a LoRA box holding a video link is still not offered", "path" not in got)
        chk("the ordinary media box is unaffected", "video url" in got)

        print("\n...but a PICTURE hosted on Hugging Face is a picture (D10, 2026-10-02)")
        # The site's own example images include several huggingface JPGs. "huggingface.co
        # anywhere in the value" declared every image box that received one to be weights, so
        # the link sweeps skipped it from then on — and a link the site refused stayed in it
        # (1 run in 20 of test_a_refused_link_is_not_used_again; mechanism confirmed by probe).
        await page.set_content(NAMED_LORA.replace(
            "https://storage.googleapis.com/falserverless/x/photo.jpg",
            "https://huggingface.co/datasets/huggingface/documentation-images/resolve/main/"
            "transformers/tasks/car.jpg"))
        got = await boxes(page)
        chk("an image box holding a huggingface JPG is still offered to the sweeps",
            "image url" in got, repr(sorted(got)))
        await page.set_content(INPAINT.replace(
            "URL_HERE", "https://huggingface.co/joyfox/LTX-2.3-Transition-LORA"))
        got = await boxes(page)
        chk("a huggingface REPOSITORY (no media extension) is still weights", "path" not in got)
        chk("  and the media box beside it is still offered", "video url" in got)

        print("\nthe mark the LoRA opener leaves is honoured on its own")
        await page.set_content(
            '<div class="generation-field-label">Path</div>'
            '<textarea data-otoy-lora-path="1">https://example.com/a.bin</textarea>')
        chk("a marked box is never offered", not await boxes(page))

        print("\nthe over-reach that would break the sweeps it is meant to protect")
        await page.set_content(NAMED_LORA)
        got = await boxes(page)
        chk("a model NAMED LoRA still offers its ordinary picture box", "image url" in got)

        print("\nnested the way the real form is — the two must not bleed into each other")
        # The synthetic form above is flat, so the climb stops at <body> almost at once and
        # cannot show whether the guards work. The real form nests the LoRA group five to
        # seven levels deep and shares ancestors with every other field on the page, which is
        # where a careless climb starts declaring the video box "weights" as well.
        await page.set_content("""
        <div id="form"><div><div>
          <div><div><div class="generation-field-label">Video Url</div>
                    <textarea id="vid">https://v3.fal.media/files/panda/in.mp4</textarea></div></div>
          <div><div class="generation-field-label">Loras</div>
            <div><div><div class="generation-field-label">LoRAInput #1</div>
              <div><div class="generation-field-label">Path</div>
                   <textarea id="lora">https://v3.fal.media/files/rabbit/F6dv</textarea></div>
              <div><div class="generation-field-label">Weight Name</div>
                   <input type="text" value=""></div>
              <div><div class="generation-field-label">Scale</div>
                   <input type="text" value="1.0"></div>
            </div></div></div>
        </div></div></div>""")
        got = await boxes(page)
        chk("the buried LoRA path is still found", "path" not in got)
        chk("...and the video box beside it is still healable", "video url" in got)

        print("\nMUTATION PROOF — with the rule taken out, the bug comes back")
        # Exactly the reader as it stood before, so a green run above cannot be green for some
        # reason other than this rule.
        without = _URL_FIELDS_ON_FORM_JS.replace(
            "if ((window.__otoyHoldsWeights", "if (false && (window.__otoyHoldsWeights")
        chk("the mutation actually changed the script", without != _URL_FIELDS_ON_FORM_JS)
        await page.set_content(INPAINT.replace(
            "URL_HERE",
            "https://huggingface.co/joyfox/LTX-2.3-Transition-LORA/resolve/main/"
            "ltx2.3-transition.safetensors"))
        raw = await page.evaluate(without)
        labels = {(x.get("label") or "").strip().lower() for x in raw}
        chk("without it the LoRA path IS handed to the sweeps", "path" in labels)

        print("\nnor is it EMPTIED by the final-attempt clear-out")
        # A SECOND WAY TO LOSE THE ADAPTER, and it arrived in this same change. The pass that
        # blanks every non-required text box before a last retry had been throwing on its own
        # first line for as long as it has existed (see test_no_marker_reaches_the_page); with
        # that fixed it runs for the first time, and the LoRA Path box is exactly what it goes
        # for — optional, unmarked, and holding a value we put there.
        #
        # But it is the opposite of what that pass is for. It exists to throw away values WE
        # GUESSED, like random prose in a slug field. An adapter is the thing the run is
        # testing; emptying it makes the final attempt a test of no LoRA at all.
        from oa_slot_boundary import with_slot_stop                      # noqa: E402
        import oa_text_fields as tf                                      # noqa: E402
        await page.set_content("""
        <h2>settings for this generation, filled in automatically by the app</h2>
        <div><div class="generation-field-label">Prompt</div>
             <div><textarea id="main">a cinematic shot of a harbour at dawn, wide angle</textarea></div></div>
        <div><div class="generation-field-label">Style Id</div>
             <div><input type="text" id="style" value="steampunk"></div></div>
        <div><div class="generation-field-label">Loras</div>
          <div><div><div class="generation-field-label">LoRAInput #1</div>
            <div><div class="generation-field-label">Path</div>
                 <input type="text" id="lora"
                        value="https://huggingface.co/joyfox/X/resolve/main/a.safetensors"></div>
            <div><div class="generation-field-label">Scale</div>
                 <input type="text" value="1.0"></div>
          </div></div></div>""")
        await page.evaluate(with_slot_stop(tf._CLEAR_SECONDARY_TEXT_JS),
                            {"textTitles": [], "reqTitles": [], "allTitles": [],
                             "haveSchema": False})
        marked = await page.evaluate(
            "() => Array.from(document.querySelectorAll('[data-otoy-clear]')).map(e => e.id)")
        chk("the guessed value IS still cleared", "style" in marked, f"marked {marked}")
        chk("  and the adapter is left alone", "lora" not in marked, f"marked {marked}")

        await b.close()


asyncio.run(main())

print()
print("EVERY sweep that fills an empty box from its placeholder asks the rule")
# THE CHECK THAT CATCHES THE NEXT ONE. Everything above proves the three sweeps sharing
# _URL_FIELDS_ON_FORM_JS are covered. They were not the only writers: a fourth reads every
# visible box on the page and fills any empty one whose PLACEHOLDER looks like a link — and
# a LoRA path box advertises itself with exactly that, "https://example.com/path/to/
# lora.safetensors". A fifth already refuses one, through a private regex of its own.
#
# So the rule now exists in more than one form, which is how this project loses rules. This
# does not try to merge them — the private one covers masks and depth maps as well, which
# the weights rule does not — but it does insist that a sweep of this shape consult SOME
# version of it, so a writer added next year fails the gate instead of the run.
import io                                                                # noqa: E402
import re                                                                # noqa: E402

PLACEHOLDER_SWEEP = re.compile(r"test\(\(el\.placeholder")
KNOWS = ("HOLDS_WEIGHTS(", "BAD_RE", "__otoyHoldsWeights")
# A sweep only matters here if it WRITES a link into the box it found. Two of the five this
# first flagged do not: one only reaches for URL boxes so it can switch their toggles back
# off, and one is the LoRA filler itself, whose whole job IS to write there.
#
# THE EXEMPTION IS THE MARKER, NOT THE WORD. Exempting any sweep with "lora" in its text was
# the first attempt and it silenced this check completely within the minute: fixing the three
# sweeps below meant writing the word "LoRA" into a comment beside each, which made every one
# of them exempt. The section printed no checks at all and read as green. Only the filler
# STAMPS the box it fills, so that stamp is what says "this one owns the box".
WRITES = ("'value').set", "setter.call", "REACT_SET_VALUE")
OWNS_THE_BOX = "data-otoy-lora-path"

checked = 0
for name in sorted(os.listdir(BASE)):
    if not name.startswith("oa_") or not name.endswith(".py"):
        continue
    src = io.open(os.path.join(BASE, name), encoding="utf-8").read()
    for m in PLACEHOLDER_SWEEP.finditer(src):
        # THE ENCLOSING SCRIPT, not a fixed number of characters either side. A ±4000 window
        # was the first version and it reached out of one script into the next: the FFmpeg
        # track sweep sits a few dozen lines above the LoRA filler, picked up that filler's
        # stamp, and was exempted as though it owned the box. A script literal is the real
        # unit — it is what runs in the page as one program.
        start = max(src.rfind('"""', 0, m.start()) + 3, 0)
        end = src.find('"""', m.end())
        # PLUS A LITTLE PAST THE CLOSING QUOTES, because two of these scripts are assembled
        # by concatenation — `""" + REACT_SET_VALUE_JS + """` — so the write that matters
        # sits just outside the literal holding the filter.
        window = src[start:(end + 200) if end > 0 else m.end() + 2000]
        line = src[:m.start()].count(chr(10)) + 1
        # A SCRIPT THAT NEVER SETS A VALUE cannot put a picture anywhere — the only one of
        # these that is purely a reader walks URL boxes to switch their toggles back off.
        #
        # Deliberately asked of the whole script rather than of the lines right after the
        # filter. A tighter radius was tried, to stop oa_randomize's very long settings sweep
        # being flagged for a mesh fill thirty lines below an unrelated block — and it went
        # blind instead, dropping four of the five real sweeps because their writes sit just
        # past a comment. Over-inclusive is the safe direction for this check: the answer to
        # a sweep it flags fairly is to guard that sweep, which costs one line and is true.
        if not any(w in window for w in WRITES):
            continue                       # a reader, not a writer
        if OWNS_THE_BOX in window:
            continue                       # the filler that stamps the box — its job IS this
        checked += 1
        chk(f"{name}:{line} consults the weights rule",
            any(k in window for k in KNOWS),
            "this sweep fills an empty box because its placeholder looks like a link, and "
            "a LoRA path box says exactly that — it needs HOLDS_WEIGHTS(el) or an "
            "equivalent guard of its own")


# AND THE SECTION CANNOT GO QUIET. It already did once — every sweep became exempt and the
# section printed nothing, which reads exactly like "all clear". A count is what tells the two
# apart. Three is what is there today; the floor is deliberately below it so that DELETING a
# sweep is fine and narrowing the search until it finds nothing is not.
chk(f"the search actually reached some sweeps (found {checked})", checked >= 3,
    "no sweep was examined at all — the filters above have narrowed to nothing, and a "
    "section that examines nothing prints no failures either")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
