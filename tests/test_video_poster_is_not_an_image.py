"""A video slot showing its poster frame must not be mistaken for a slot holding an image.

WHAT IT COST. Reported as the app "sitting idle for multiple minutes" mid-run, and it was
this. From one live 123-model run:

    44 FILE-TYPE MISMATCH rounds across 20 models
    models WITH the loop:    median 92s
    models WITHOUT it:       median 68s
    ~8 minutes of that run spent re-uploading files that were already correct

The sequence in the log is unmistakable once you see it:

    local upload -> slot#0 [video] 5.mov
    ⚠️ FILE-TYPE MISMATCH: slot#0 requires video but has image loaded — clearing and reloading
    file-type fix -> slot#0 now holds video: 8.mov
    ⚠️ FILE-TYPE MISMATCH: slot#0 requires video but has image loaded — clearing and reloading
    ...

Upload a video, decide it is an image, delete it, upload another video, repeat.

WHY IT HAPPENED. The safety check identified what was in a slot from its preview element, and
required the <video> to be VISIBLE and at least 40x40 before it counted. A video slot shows a
poster still first — the <video> element is not laid out, or not yet present at all — so in
that window the only sized, visible thing in the slot is an <img>. The check concluded "image",
which for a video-accepting slot is a mismatch, and cleared a perfectly good file. The
replacement upload hit the same window.

The size test was right for its original purpose (ignore icons) and wrong here.

TWO CHANGES, because one of them should not have to be perfect:
  1. A <video> anywhere in the slot's scope means video, laid out or not.
  2. A slot may be corrected ONCE per pass. If it still reads wrong afterwards, the DETECTOR
     is disagreeing with itself, not the file being wrong twice — and doing it again cannot
     help. That bounds the cost of any future misdetection to one round instead of six.

RUN AGAINST A REAL BROWSER, deliberately. This is a judgement about layout and element
presence — whether a <video> has been laid out, whether an <img> is visible and sized — and a
hand-built fake DOM answers those questions however it was written. That mistake has already
been made in this project: a fake-DOM suite passed while exercising nothing at all.
"""
import ast
import asyncio
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

from oa_slot_boundary import with_slot_stop                              # noqa: E402
import oa_slot_boundary as _sb                                          # noqa: E402
sys.argv.append("--no-browser")

import oa_upload  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# The three states a video slot passes through after a file is dropped in, plus the control.
SLOTS = {
    "poster only (the moment that broke it)":
        '<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" '
        'style="width:200px;height:120px;background:#333">',
    "poster AND a video not yet laid out":
        '<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" '
        'style="width:200px;height:120px;background:#333">'
        '<video style="width:0;height:0"></video>',
    "video laid out normally":
        '<video style="width:200px;height:120px;background:#000"></video>',
}


def page_html(slot_inner, accept):
    return (f'<!doctype html><html><body>'
            f'<div style="width:260px;padding:8px">'
            f'  <input type="file" accept="{accept}">'
            f'  {slot_inner}'
            f'  <button aria-label="Remove file">×</button>'
            f'</div></body></html>')


async def what_does_it_see(slot_inner, accept, known=None):
    """Run the REAL detector's JS over a real page; return the mismatch it reports, or None.

    `known` is what the engine would have recorded about slots it filled itself — the ground
    truth that now outranks the preview. Passing {} means "we did not fill this slot", which
    is the DOM-only path the check was originally written for."""
    from playwright.async_api import async_playwright
    profile = tempfile.mkdtemp(prefix="otoy_poster_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(profile, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(page_html(slot_inner, accept))
            # Reach into the engine for the ACTUAL script it runs, so this cannot pass against
            # a copy that has drifted from the real one.
            #
            # BY STRUCTURE, NOT BY OFFSET. This used to be str.index('bad = await
            # page.evaluate(r"""'), which broke the moment the script was wrapped in
            # with_slot_stop() — and broke by RAISING, so the suite exited non-zero rather than
            # saying anything useful. Finding the assignment in the parse tree survives any
            # rewrapping, and the shared slot-boundary rule is expanded exactly as the engine
            # expands it.
            src = open(os.path.join(BASE, "oa_upload.py"), encoding="utf-8").read()
            js = None
            for node in ast.walk(ast.parse(src)):
                if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                        and isinstance(node.targets[0], ast.Name)
                        and node.targets[0].id == "bad"):
                    continue
                # THE SCRIPT IS NOT ALWAYS ONE STRING LITERAL. Taking the single Constant that
                # mentions acceptType worked until the shared slot-scope climb was spliced into
                # the middle of it — the script became `"""A""" + SLOT_SCOPE_JS + r"""B"""`, and
                # this picked up the FRAGMENT after the splice. An unbalanced fragment is still
                # a string, so it reached the browser and came back "SyntaxError: Unexpected end
                # of input" five times over, describing the extraction rather than the engine.
                #
                # The expression is evaluated whole now, with oa_slot_boundary's own constants
                # in scope, so any further sharing is picked up rather than half-read.
                for sub in ast.walk(node.value):
                    if not (isinstance(sub, ast.Call)
                            and getattr(sub.func, "id", "") == "with_slot_stop"):
                        continue
                    if not any(isinstance(c, ast.Constant) and isinstance(c.value, str)
                               and "acceptType" in c.value for c in ast.walk(sub)):
                        continue
                    js = with_slot_stop(eval(ast.unparse(sub.args[0]),
                                             {n: getattr(_sb, n) for n in dir(_sb)
                                              if n.isupper() or n.endswith("_JS")}))
            assert js, "the engine's `bad = await page.evaluate(...)` script was not found"
            got = await page.evaluate(js, known or {})
            await ctx.close()
            return got
    finally:
        shutil.rmtree(profile, ignore_errors=True)


print("1) A VIDEO SLOT WE FILLED is never reported as holding an image")
# known={'0': 'video'} is what the engine records the instant it uploads. This is the case
# that broke: the page shows a poster, the record says video, and the record wins.
for label, inner in SLOTS.items():
    try:
        verdict = asyncio.run(what_does_it_see(inner, "video/*", {"0": "video"}))
    except Exception as e:
        chk(f"{label}: the detector ran", False, repr(e))
        continue
    chk(f"{label}: no mismatch reported", verdict is None,
        f"{verdict} — clearing this slot deletes a correct video and the replacement lands in "
        f"the same state, which is the loop that cost ~8 minutes of a run")

print("\n2) but a GENUINE mismatch is still caught — the check still works")
real = '<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" style="width:200px;height:120px">'
try:
    verdict = asyncio.run(what_does_it_see(real, "video/*"))
    chk("an image in a video slot IS reported", verdict is not None and verdict.get("got") == "image",
        f"{verdict} — weakening the check into uselessness would be the wrong fix")
    chk("it names the slot and what it wants",
        bool(verdict) and verdict.get("want") == "video" and verdict.get("idx") == 0, verdict)
    chk("and it found the clear handle", bool(verdict) and bool(verdict.get("coord")),
        "without one the engine logs and leaves it alone, deliberately")
except Exception as e:
    chk("the mismatch case ran", False, repr(e))

print("\n3) an IMAGE slot holding an image is fine, and holding a video is not")
try:
    chk("image in an image slot: no mismatch",
        asyncio.run(what_does_it_see(real, "image/*")) is None)
    v = asyncio.run(what_does_it_see(SLOTS["video laid out normally"], "image/*"))
    chk("video in an image slot IS reported", v is not None and v.get("got") == "video", v)
except Exception as e:
    chk("the image-slot cases ran", False, repr(e))

print("\n4) and the correction can only happen ONCE per slot")
src = open(os.path.join(BASE, "oa_upload.py"), encoding="utf-8").read()
i = src.index("async def _verify_and_fix_file_types")
body = src[i:src.index("\nasync def ", i + 10)]
chk("a set records which slots were already corrected", "_already_fixed" in body)
chk("a repeat is refused rather than retried",
    "if idx in _already_fixed:" in body,
    "six rounds of clear-and-reload is what turned a misdetection into 90 seconds")
chk("and it says the check is the likelier culprit", "more likely wrong than the file" in body,
    "so the next person reads it as a detector problem, not a file problem")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
