"""A target size is about the image you uploaded, not a number copied from the schema.

THE OWNER FOUND THIS ONE BY HAND. Smart Resize failed every attempt of every run, and they
ran it manually: a 1024x1024 upload, Target Sizes "900 x 900", accepted first time. Their
reading was that the uploaded image's own size must be what matters, and the field's
description says exactly that:

    "The list of target dimensions to generate, each written as <width>x<height> … The
     endpoint internally picks the smallest nano-banana-pro preset that fully covers each
     target so the final image is a pixel-perfect match with NO UPSCALING."

We were sending the schema's first example — a fixed 1024x1024 — whatever had been uploaded.
A published example describes the field in general; it is not an answer about this image,
and asking for a target the source cannot cover is asking for an upscale the model refuses.

WHAT THE INVESTIGATION RULED OUT FIRST, recorded so nobody repeats it:

  the value never landed     it lands. Driven on the live form, the box and React both read
                             back 1024x1024 after the app's own setter runs.
  the row was missing        it is there. "Item #1" is an accordion BUTTON rather than a
                             field label, which is why a first probe reported it absent.
  the add button was wrong   it is not. Its aria-label is "Add another Target Sizes",
                             exactly what the group opener looks for.
  the spacing DID matter     the unspaced form its own description gives — "1024x1024" —
                             was refused on every attempt, including at a size the source
                             could cover. The owner's manual "900 x 900" is the only value
                             this model has been seen to accept, so that is the form used.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.argv.append("--no-browser")

from playwright.async_api import async_playwright                       # noqa: E402
from oa_text_fields import a_target_size_the_source_can_cover as fits   # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


def page_with(caption):
    # The site prints the upload's dimensions under its thumbnail, exactly like this.
    return f"""
      <div class="generation-field-label">Image File</div>
      <div><img alt="preview"><span>{caption}</span></div>
      <div class="generation-field-label">Target Sizes</div>
      <button type="button">Item #1</button>
      <textarea placeholder="Enter text here"></textarea>
    """


async def main():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()

        print("\nthe target is drawn from what was uploaded")
        await page.set_content(page_with("1024 × 1024"))
        got = await fits(page)
        chk("a 1024x1024 upload yields a square target", got == "920 x 920")
        # NO UPSCALING is the whole rule, so the target must fit inside the source on BOTH
        # sides — the owner's own successful run was 1024 down to 900.
        w, h = (int(v.strip()) for v in got.split("x"))
        chk("...that is smaller than the source on both sides", w < 1024 and h < 1024)
        chk("...and on the pixel grid these models prefer", w % 8 == 0 and h % 8 == 0)

        print("\nand it keeps the source's shape, rather than forcing a square")
        await page.set_content(page_with("1920 × 1080"))
        wide = await fits(page)
        chk("a 16:9 upload yields a wide target", wide == "920 x 512")
        ww, wh = (int(v.strip()) for v in wide.split("x"))
        chk("...still inside the source", ww < 1920 and wh < 1080)
        chk("...and still landscape", ww > wh)

        await page.set_content(page_with("2048 × 2048"))
        big = await fits(page)
        chk("an upload larger than a 1K preset is brought under it", big == "920 x 920")

        await page.set_content(page_with("768 × 1344"))
        tall = await fits(page)
        tw, th = (int(v.strip()) for v in tall.split("x"))
        chk("a tall upload yields a tall target", th > tw and tw < 768 and th < 1344)
        chk("...with its long side under the 1K preset", max(tw, th) <= 1024)

        print("\nthe site writes it with spaces too, and that is the same measurement")
        await page.set_content(page_with("1024 x 1024"))
        chk("an 'x' reads the same as a '×'", await fits(page) == "920 x 920")

        print("\nand when there is nothing to measure, it says so rather than inventing one")
        # The caller then falls back to the schema's example, exactly as before.
        await page.set_content("<div class='generation-field-label'>Target Sizes</div>"
                               "<textarea placeholder='Enter text here'></textarea>")
        chk("no dimensions on the page means no answer", await fits(page) is None)
        await page.set_content(page_with("12 × 12"))
        chk("a caption too small to be an image is ignored", await fits(page) is None)
        await page.set_content("<p>Generated 3 of 4</p><p>version 2 x 2</p>")
        chk("stray numbers elsewhere are not mistaken for a size", await fits(page) is None)

        # THE BIGGEST ONE WINS. A form can show several sizes — a result thumbnail, a preset
        # label — and the upload is the largest thing measured on it.
        await page.set_content(page_with("1024 × 1024")
                               + "<div><span>256 × 256</span></div>")
        chk("with several sizes shown, the largest is taken as the source",
            await fits(page) == "920 x 920")

        print("\nand a dead page answers with nothing rather than raising")
        class Dead:
            async def evaluate(self, *a, **k):
                raise RuntimeError("the page is gone")
        chk("no exception escapes", await fits(Dead()) is None)

        await b.close()


asyncio.run(main())
print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
