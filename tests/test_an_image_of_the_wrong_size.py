"""A model that demands exact image dimensions gets an image at exactly those dimensions.

KANDINSKY v5 WAS REJECTED THREE TIMES IN A ROW:

    The image you uploaded isn't the right size. Please use an image that is 768 pixels wide and
    512 pixels tall.

and then Create stayed dead, which reached the card as "Could not click Create button (a required
field is likely missing or invalid)" — the message that has been reported as unexplained more than
any other. It was never a missing field. The field was filled, with a picture the site would not
accept, and nothing said so.

NO CHOICE FROM THE POOL COULD HAVE FIXED IT. The model states its sizes in its own tooltip — one of
768x512, 512x768, 512x512 — and the curated pool holds not one image at any of them. A demand for
exact dimensions cannot be satisfied by picking a different file; the file has to be made. ffmpeg
is already a hard dependency here, so making one costs nothing new.

COVER THEN CENTRE-CROP, not stretch. A distorted subject is a worse test of a model than a cropped
one, and the point of the run is to exercise the model on something reasonable.

AND THE OPAQUE MESSAGE IS FIXED TOO, separately: when every required field is filled and Create is
still dead, the failure now carries the site's own on-screen words instead of a guess. Those two
together are why this went unexplained for so long — the cause was on screen and we reported a
sentence that contained no information.
"""

import asyncio
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_media_pools as mp                                              # noqa: E402
import oa_selfheal as sh                                                 # noqa: E402


def dims(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "json", path],
            capture_output=True, text=True, timeout=30).stdout
        st = (json.loads(out).get("streams") or [{}])[0]
        return st.get("width"), st.get("height")
    except Exception:
        return None, None


print("1. AN IMAGE CAN BE MADE AT ANY SIZE THE SITE ASKS FOR")
# The three Kandinsky v5 accepts, plus a shape nothing in the pool has.
for w, h in ((768, 512), (512, 768), (512, 512), (640, 360)):
    made = mp.image_at_exact_size(w, h)
    if not made:
        chk("%dx%d can be produced" % (w, h), False,
            "nothing was produced — with no image at this size the model cannot be tested at all")
        continue
    gw, gh = dims(made)
    chk("%dx%d is produced exactly (got %sx%s)" % (w, h, gw, gh), (gw, gh) == (w, h),
        "a near-enough size is still the wrong size: the site rejects on exact dimensions")

# NONSENSE IN, NOTHING OUT. A parse that went wrong must not hand ffmpeg a silly job.
for bad in ((0, 512), (-1, -1), ("x", "y"), (99999, 99999)):
    chk("  refuses %r" % (bad,), mp.image_at_exact_size(*bad) is None,
        "a bad size was accepted; a mis-parsed message would produce a junk file")

print("2. AND THE REJECTION HEALS ITSELF")
FORM = """<!doctype html><body>
  <div><span>Image File</span><input id="f" type="file" accept="image/*"></div>
  <textarea>a prompt</textarea>
</body>"""
CASES = [
    ("the exact wording Kandinsky used", 768, 512,
     "The image you uploaded isn't the right size. Please use an image that is 768 pixels wide "
     "and 512 pixels tall."),
    ("the compact form the site also uses", 512, 512, "Input image must be 512x512."),
]
NOT_A_SIZE = [
    ("an unrelated failure", "We're experiencing a temporary technical issue."),
    ("a content refusal", "Your prompt may violate our content guidelines."),
    # FULL OF NUMBERS AND NOT ABOUT A SIZE — the case that makes the pattern's precision matter.
    # Both messages above contain no digits at all, so they cannot tell a careful pattern from a
    # sloppy one: broadening it to "any two numbers near each other" left them passing. These are
    # verbatim from the run, and a swap on either would replace a good image over a rule about
    # frame counts or video length.
    ("a frame-count rule", "Please choose a number of frames that is 6 plus a multiple of 12 "
                           "(e.g., 18, 30, 42). Values between 18 and 162 are accepted."),
    ("a duration rule", "To create videos longer than 10 seconds, please use 24 or 25 FPS and "
                        "1080p resolution. Your current settings (12 seconds, 48 FPS, 1440p) "
                        "exceed these limits."),
]


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            for label, w, h, err in CASES:
                pg = await b.new_page()
                await pg.set_content(FORM)
                healed = await sh._reactive_self_heal(pg, err)
                name = await pg.evaluate(
                    "() => { const f = document.getElementById('f');"
                    " return f.files.length ? f.files[0].name : null; }")
                chk("%s: healed and re-uploaded" % label, healed is True and bool(name),
                    "the site named a size and nothing was replaced — the retry sends the same "
                    "rejected picture again, which is what happened three times")
                if name:
                    made = os.path.join(BASE, "_sized_cache", name)
                    gw, gh = dims(made) if os.path.exists(made) else (None, None)
                    chk("  and it is %dx%d" % (w, h), (gw, gh) == (w, h),
                        "uploaded %s at %sx%s" % (name, gw, gh))
                await pg.close()

            # AND IT STAYS OUT OF FAILURES THAT ARE NOT ABOUT A SIZE. Replacing the image on an
            # unrelated failure would change what the run is testing and hide the real cause.
            for label, err in NOT_A_SIZE:
                pg = await b.new_page()
                await pg.set_content(FORM)
                await sh._reactive_self_heal(pg, err)
                name = await pg.evaluate(
                    "() => { const f = document.getElementById('f');"
                    " return f.files.length ? f.files[0].name : null; }")
                chk("%s: nothing is replaced" % label, name is None,
                    "an image was swapped in on a failure that says nothing about size")
                await pg.close()
        finally:
            await b.close()


asyncio.run(main())

print("2b. AND ON A FORM WITH NO IMAGE FIELD, THE NUMBERS ARE A RESOLUTION")

# KANDINSKY v5 IS TEXT-TO-VIDEO AND HAS NO FILE INPUT AT ALL, and the site still refuses it with
# "The image you provided is not the correct size. Please ensure your image is exactly 768 pixels
# wide by 512 pixels tall." There is no image and nowhere to put one. An earlier version of this
# branch built the picture anyway and then reported that it could not find a slot — a true
# statement about the wrong problem, and it left the model failing every run.
#
# The model's own Resolution tooltip lists 768x512, 512x768 and 512x512 as the sizes of the
# generated VIDEO, so that is what the site is asking about.

NO_SLOT = """<!doctype html><body>
  <div><span>Resolution</span>
       <select id="res"><option selected>512x512</option><option>768x512</option></select></div>
  <textarea>a prompt</textarea>
</body>"""
# And a form with neither an image field nor a matching setting: nothing can be done, and saying
# so plainly is better than a repair that did not repair anything.
NOTHING = """<!doctype html><body><textarea>a prompt</textarea></body>"""


async def no_slot():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            pg = await b.new_page()
            await pg.set_content(NO_SLOT)
            healed = await sh._reactive_self_heal(
                pg, "The image you provided is not the correct size. Please ensure your image "
                    "is exactly 768 pixels wide by 512 pixels tall.")
            got = await pg.evaluate("() => document.getElementById('res').value")
            chk("the resolution picker is set to what the site named", healed is True
                and got == "768x512",
                "healed=%r resolution=%r — there is no image field, so the numbers can only be "
                "about the video, and the model fails every run until they are used" % (healed, got))
            await pg.close()

            pg = await b.new_page()
            await pg.set_content(NOTHING)
            chk("  and a form with nothing to set reports no repair",
                await sh._reactive_self_heal(pg, "The image you provided is not the correct "
                                                 "size. Please ensure your image is exactly 768 "
                                                 "pixels wide by 512 pixels tall.") is not True,
                "it claimed a repair on a form with no image field and no size setting, so the "
                "retry presses Create on an unchanged form")
            await pg.close()
        finally:
            await b.close()


asyncio.run(no_slot())

print("3. AND A STUCK FORM REPORTS THE SITE'S OWN REASON")
import io                                                               # noqa: E402
import re                                                               # noqa: E402
eng = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
eng_code = re.sub(r"^\s*#.*$", "", eng, flags=re.M)
chk("the opaque 'likely missing or invalid' guess is gone",
    "a required field is likely missing or invalid" not in eng_code,
    "that sentence contains no information and is the most-reported unexplained failure")
chk("  and the site's on-screen error is read instead",
    "get_page_errors(page)" in eng_code and "the site says" in eng_code,
    "the cause was on screen the whole time — Kandinsky displays its size rule right there")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
