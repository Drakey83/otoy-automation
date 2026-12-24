"""The URL paste lands in the URL box — both shapes of it — and never in the prompt.

TWO FAILURES IN ONE NIGHT (2026-08-22), in opposite directions, because this mechanism had
no offline test and could only ever be proven against the live site:

  * Pixverse v5 (Effects) generated with an R2 DOWNLOAD LINK AS ITS PROMPT — the paste
    landed in a prompt-like box ("why did you randomly use this as a prompt").
  * The fence built for that banned textareas outright — and on many models the site's URL
    box IS a textarea, so the paste silently failed everywhere, every platform pick fell
    back to a pool file, and the owner watched 5 of 9 thumbnails come from local files
    hours after being told the split was fixed.

This drives the REAL paste functions against a stand-in form carrying all three boxes the
site presents: a prompt textarea ("Enter your prompt here..."), an input-style URL box, and
a textarea-style URL box (the Sam-3 shape). The rules it holds: the paste lands in the URL
box whichever shape it takes, and the prompt is never touched — in that priority order,
because a wrong-box paste costs a garbage generation while a failed paste only costs the
platform pick.
"""

import asyncio
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_platform_picks as U  # the URL route lives here since E5  # noqa: E402
from oa_current_model import RUN                                        # noqa: E402

# The stand-in form. Structure mirrors the live site: a labelled field block whose header
# row holds the "Use URL" switch, with the URL entry revealed next to it; the prompt sits
# in its own block. The switch flips a data attribute so the page behaves like the real
# toggle (the URL box exists either way — visibility is what the toggle changes, which is
# also true on the site once the box has rendered once).
PAGE = """
<!doctype html><html><body>
  <div class="field">
    <div class="generation-field-label">Prompt</div>
    <textarea placeholder="Enter your prompt here..." id="prompt"></textarea>
  </div>
  <div class="field" id="imgfield">
    <div class="generation-field-label">Image Url</div>
    <div>Use URL<button role="switch" aria-checked="false" id="sw"
         onclick="this.setAttribute('aria-checked','true');
                  document.getElementById('urlbox').style.display='block'">t</button></div>
    <div>Currently using file upload for image url. Toggle to switch to URL input.</div>
    <URLBOX>
  </div>
</body></html>
"""

INPUT_BOX = ('<input id="urlbox" type="text" placeholder="https://example.com/image.jpg"'
             ' style="display:none">')
TEXTAREA_BOX = ('<textarea id="urlbox" placeholder="https://example.com/image.jpg"'
                ' style="display:none"></textarea>')


async def drive():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        RUN.model_name = "URL Fill Fixture Model"
        for shape, box in (("input-style", INPUT_BOX), ("textarea-style", TEXTAREA_BOX)):
            await page.set_content(PAGE.replace("<URLBOX>", box))
            got = await U._fill_media_url_via_toggle(
                page, "image_url", "https://example.com/picked-file.png")
            val = await page.eval_on_selector("#urlbox", "el => el.value")
            prompt = await page.eval_on_selector("#prompt", "el => el.value")
            chk(f"{shape} URL box receives the paste", got is True
                and val == "https://example.com/picked-file.png",
                f"returned {got}, box holds {val!r} — a failed paste is a platform pick "
                "silently converted to a pool file")
            chk(f"  and the prompt is untouched ({shape})", prompt == "",
                f"prompt holds {prompt!r} — the Pixverse failure, a download link "
                "generated as a prompt")

        # The trap: NO URL box at all, just the prompt. The paste must REFUSE, not improvise.
        await page.set_content(PAGE.replace("<URLBOX>", ""))
        got = await U._fill_media_url_via_toggle(
            page, "image_url", "https://example.com/picked-file.png")
        prompt = await page.eval_on_selector("#prompt", "el => el.value")
        chk("with no URL box the paste refuses", got is not True,
            "claiming success with nowhere to paste is how a pick evaporates unreported")
        chk("  and still never touches the prompt", prompt == "", repr(prompt))

        # ── THE OTHER FILL, which shares this one's code and had no check of its own ─────
        # These two were forty near-identical lines twice over, differing in a single word:
        # this one aims at a KIND of media and asks whether ANY of its words appear, where
        # the one above aims at a named schema field and asks for ALL of them. Merging them
        # into one script with a matchAll flag is what paid for the additions in this change
        # — and a flag passed the wrong way round would silently swap the two behaviours,
        # with nothing here to notice, because only the every-path was ever driven.
        await page.set_content(PAGE.replace("<URLBOX>", INPUT_BOX))
        got = await U._fill_any_media_url_field(
            page, "image", "https://example.com/any-kind.png")
        val = await page.eval_on_selector("#urlbox", "el => el.value")
        prompt = await page.eval_on_selector("#prompt", "el => el.value")
        chk("the by-kind fill lands in the URL box too", got is True
            and val == "https://example.com/any-kind.png",
            f"returned {got}, box holds {val!r}")
        chk("  and it does not touch the prompt either", prompt == "", repr(prompt))

        # AND IT MUST STILL BE THE **ANY**-WORD RULE. The field here is headed "Image Url",
        # so a fill demanding every one of image/picture/photo/reference would find nothing
        # — which is exactly what a matchAll flag stuck on True would do to it.
        chk("  a partial word match is enough for the by-kind fill", val != "",
            "the box stayed empty, so this fill is now demanding every word — the two "
            "behaviours have been swapped by the shared script's flag")

        # ── THE LONE TOGGLE THAT NAMES ANOTHER KIND ─────────────────────────────────────
        # XAI - Grok Imagine (Edit) [V2V], 2026-09-28: ONE Use-URL toggle on the form,
        # labelled for VIDEO, and the by-kind rescue asked for an IMAGE box took it anyway —
        # an image link in the video box, "Invalid content type: image/png. Expected:
        # video/", three attempts running. A lone toggle is only "unlabelled" when it names
        # no kind at all; one that says video is the video one. The toggle's own block
        # carries the helper text here, as the live form's does (the census printed the
        # switch as "USE URL Currently using URL input for video ur").
        video_page = """
<!doctype html><html><body>
  <div class="field">
    <div class="generation-field-label">Prompt</div>
    <textarea placeholder="Enter your prompt here..." id="prompt"></textarea>
  </div>
  <div class="field" id="vidfield">
    <div class="generation-field-label">Video Url</div>
    <div>Use URL<button role="switch" aria-checked="false" id="sw"
         onclick="this.setAttribute('aria-checked','true');
                  document.getElementById('urlbox').style.display='block'">t</button>
         Currently using file upload for video url. Toggle to switch to URL input.</div>
    <input id="urlbox" type="text" placeholder="https://example.com/clip.mp4"
           style="display:none">
  </div>
</body></html>
"""
        await page.set_content(video_page)
        got = await U._fill_any_media_url_field(
            page, "image", "https://example.com/wrong-kind.png")
        val = await page.eval_on_selector("#urlbox", "el => el.value")
        chk("a lone toggle that names VIDEO refuses an IMAGE link", got is not True
            and val == "",
            f"returned {got}, box holds {val!r} — the image-in-the-video-box failure")
        got = await U._fill_any_media_url_field(
            page, "video", "https://example.com/right-kind.mp4")
        val = await page.eval_on_selector("#urlbox", "el => el.value")
        chk("  and still takes a VIDEO link", got is True
            and val == "https://example.com/right-kind.mp4",
            f"returned {got}, box holds {val!r}")
        await browser.close()


asyncio.run(drive())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
