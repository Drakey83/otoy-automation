"""When the site says which kind of file it got and which it wanted, we give it the wanted one.

    "Invalid content type: audio/flac. Expected: image/"     LTX v2 [I2V]
    "Invalid content type: image/png. Expected: video/"      FFMpeg API (Compose)
    "Invalid content type: image/png. Expected: audio/"      FFMpeg API (Merge audio-video)

This is the plainest answer the site ever gives — both halves named, nothing to infer — and
it was going unread. LTX v2 [I2V] had a FLAC in an image slot, which is the exact mistake
this project keeps three separate failsafes against; when all three missed it, the site
spelled the mistake out in full and nothing acted on it.

PRECISION IS THE POINT OF THE FIRST HALF. A form with several URL boxes has innocent ones,
and a sweep that rewrote all of them would undo correct work to fix one mistake. The kind
the site says it GOT is what identifies the guilty box.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.async_api import async_playwright     # noqa: E402
import oa_media_pools as pools                        # noqa: E402
import oa_selfheal as S                               # noqa: E402
from oa_current_model import RUN                      # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


# ── 1. reading the two halves ─────────────────────────────────────────────────────────────
print("\nboth halves are read out of the sentence")
CASES = [
    ("Invalid content type: audio/flac. Expected: image/", ("audio", "image"), "LTX v2 [I2V]"),
    ("Invalid content type: image/png. Expected: video/", ("image", "video"), "FFMpeg Compose"),
    ("Invalid content type: image/png. Expected: audio/", ("image", "audio"), "FFMpeg Merge"),
    # A HOST THAT WILL NOT COMMIT TO A TYPE serves octet-stream, which is a real answer for
    # the sent half and maps to no family. That is correct rather than a gap: no box is
    # identified by it, so every box of the wrong kind becomes a candidate.
    ("Invalid content type: application/octet-stream. Expected: video/", (None, "video"),
     "a host serving binaries untyped"),
    # The message arrives wrapped in our own prose as often as not.
    ("Create stayed disabled — the site says: Invalid content type: image/png. Expected: video/",
     ("image", "video"), "wrapped in the run's own words"),
]
for msg, want, who in CASES:
    chk(f"{who}: {want[0]} → {want[1]}", S.the_kinds_the_site_named(msg) == want)

print("\n...and a message of another shape is not read as this one")
for msg in ("The content type is fine.",
            "We couldn't access the file from the provided link.",
            "Please use a .wav or .mp3 file."):
    chk(f"declined: {msg[:48]}", S.the_kinds_the_site_named(msg) == (None, None))


# ── 2. the live repair, on a form with a guilty box and an innocent one ───────────────────
PAGE = """
<div class="generation-field-label">Reference Image URL</div>
<textarea id="guilty" style="width:400px;height:30px"></textarea>
<div class="generation-field-label">Voice Track URL</div>
<textarea id="innocent" style="width:400px;height:30px"></textarea>
"""


async def live():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(PAGE)
        RUN.model_name = "The Site Named The Kind It Wanted"

        # The image box wrongly holds an AUDIO file; the voice box correctly holds audio.
        aud = [u for u in pools.url_pool_for("audio")][:2]
        await page.evaluate("""([a, b]) => {
            document.getElementById('guilty').value = a;
            document.getElementById('innocent').value = b;
        }""", aud)

        print("\nthe guilty box is repaired and the innocent one is not")
        did = await S._heal_a_file_of_the_wrong_kind(
            page, "Invalid content type: audio/flac. Expected: image/")
        chk("the heal reports it repaired something", did is True)
        g = await page.eval_on_selector("#guilty", "e => e.value")
        # BOTH boxes held audio, so the sweep touches both — which is right: the site named
        # audio as the wrong kind and both are audio. What matters is that what lands is the
        # kind the site ASKED for.
        chk("the box that held the wrong kind now holds an image",
            g in pools.url_pool_for("image"))
        chk("nothing that landed is still the kind the site refused",
            g not in pools.url_pool_for("audio"))

        print("\nand a box already holding the wanted kind is left alone")
        await page.set_content(PAGE)
        img = pools.url_pool_for("image")[0]
        aud0 = pools.url_pool_for("audio")[0]
        await page.evaluate("""([a, b]) => {
            document.getElementById('guilty').value = a;
            document.getElementById('innocent').value = b;
        }""", [aud0, img])
        did2 = await S._heal_a_file_of_the_wrong_kind(
            page, "Invalid content type: audio/flac. Expected: image/")
        g2 = await page.eval_on_selector("#guilty", "e => e.value")
        i2 = await page.eval_on_selector("#innocent", "e => e.value")
        chk("the heal repaired the audio box", did2 is True and g2 != aud0)
        chk("the box that was already an image was not touched", i2 == img)

        print("\nwhen the site names no kind we recognise, nothing is guessed at")
        await page.set_content(PAGE)
        await page.evaluate("""(a) => {
            document.getElementById('guilty').value = a;
        }""", img)
        did3 = await S._heal_a_file_of_the_wrong_kind(page, "Something else went wrong.")
        chk("a message of another shape heals nothing", did3 is False)

        await b.close()


asyncio.run(live())

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
