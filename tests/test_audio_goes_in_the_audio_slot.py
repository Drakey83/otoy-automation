"""An audio file goes in the audio slot, on a form shaped like the ones that failed.

WHAT WENT WRONG. Twenty-nine uploads across fifteen models in the run of 20 August handed an
audio file to an IMAGE slot. The floor every file lands on caught each one and substituted a
picture — so no wrong-type file ever reached the site — and then the caller printed "local upload
verified" and moved on. The audio those models REQUIRED was never uploaded at all.

Four of that run's eighteen failures were this, and the site's words for it are worth keeping:
"We're unable to process this audio. Please upload as an MP3 or WAV file." It was talking about a
photograph of a face.

WHY IT HAPPENED. The same question — what kind of file does this slot want — was being answered
in two places, and the answers disagreed. The floor read the slot's `accept` attribute against
the shared format table. The pass that CHOSE the slot compared that attribute to the bare word
"audio". On this site an accept attribute is always an extension list — ".mp3,.wav,.ogg,.m4a,
.flac,.aiff" — and never a media type, so the second test could not match for ANY type, for any
model, ever. Its strongest signal was dead and nobody could see it, because the floor quietly
covered for it.

There is one rule now, in oa_slot_boundary, and both ends use it.

DRIVEN AGAINST A REAL BROWSER, on a page built here to the shape the catalogue records for Kling
Video - AI Avatar v2 [Standard]: an Image File slot and an Audio File slot, each with its own
accept list, its own heading and its own "Click to upload or drag & drop" placeholder, sitting
inside one shared container. Reading the resolver cannot tell you which slot it picks; the whole
defect was two readings of the same page disagreeing.

Its own throwaway browser, so it never touches the signed-in profile a run uses.
"""

import asyncio
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


from oa_slot_boundary import with_slot_stop  # noqa: E402

# THE FORMS, as the discovery catalogue records them. Each slot carries exactly what the site
# gives it: an accept attribute of extensions, a "<type> File" heading, and the empty-state
# placeholder that disappears when a file attaches.
IMG_ACCEPT = ".jpg,.jpeg,.png,.gif,.webp"
AUD_ACCEPT = ".mp3,.wav,.ogg,.m4a,.flac,.aiff"
VID_ACCEPT = ".mp4,.mov"


def slot(label, accept, filled=False):
    return """
      <div class="slot">
        <div class="generation-field-label">%s</div>
        <div class="dropzone">
          <input type="file" accept="%s">
          <span>%s</span>
        </div>
      </div>""" % (label, accept,
                   "photo.png &nbsp; 1024x1024" if filled else "Click to upload or drag &amp; drop")


def page_html(*slots):
    return ("<!doctype html><html><body><div class='form' style='width:600px'>"
            + "".join(slots) + "</div></body></html>")


KLING_AVATAR = page_html(slot("Image File", IMG_ACCEPT), slot("Audio File", AUD_ACCEPT))
KLING_FILLED = page_html(slot("Image File", IMG_ACCEPT, filled=True),
                         slot("Audio File", AUD_ACCEPT))
WAN_FOUR = page_html(slot("Image File", IMG_ACCEPT), slot("Image File", IMG_ACCEPT),
                     slot("Video File", VID_ACCEPT), slot("Audio File", AUD_ACCEPT))
LONE_IMAGE = page_html(slot("Image File", IMG_ACCEPT))
# A slot with NO signal of its own: no accept attribute and no heading naming a type. This is
# the mis-typed-model case (Nemotron ASR is typed text-only and its schema requires audio), and
# it must stay usable — refusing here leaves a required field empty, which fails just as surely.
UNTYPED = page_html("""
      <div class="slot"><div class="dropzone"><input type="file">
      <span>Click to upload or drag &amp; drop</span></div></div>""")
# No accept attribute, but the slot's own words name the type — the AVIF case is here too,
# because ".avif" contains "avi" and substring matching called an image slot a video one.
WORDS_ONLY = page_html("""
      <div class="slot"><div class="generation-field-label">Reference Audio</div>
      <div class="dropzone"><input type="file">
      <span>Supported Formats: MP3, WAV &nbsp; Click to upload or drag &amp; drop</span>
      </div></div>""")
AVIF_IMAGE = page_html(slot("Image File", ".jpg,.avif,.png"))

# The resolver, lifted from oa_upload by name so this cannot drift from what runs. Its own
# module needs a live page and a real model to call it; the JS is the part that decides.
RESOLVER = None


def resolver_js():
    """The slot-choosing script _upload_local_file actually runs, taken from its source."""
    import re
    import io as _io
    src = _io.open("oa_upload.py", encoding="utf-8").read()
    m = re.search(r'async def _upload_local_file\(page, file_path, accept_hint\):(.*?)\n        '
                  r'if input_index < 0:', src, re.S)
    if not m:
        return None
    body = m.group(1)
    m2 = re.search(r'with_slot_stop\(f"""(.*?)"""\)', body, re.S)
    if not m2:
        return None
    js = m2.group(1)
    # The engine builds this with an f-string: the hint is interpolated and every real brace is
    # doubled. Undo exactly that, so the browser gets the same source a run gives it.
    js = js.replace("{repr(accept_hint)}", "HINT_GOES_HERE")
    js = js.replace("{{", "{").replace("}}", "}")
    return with_slot_stop(js)


RESOLVER = resolver_js()
chk("the resolver could be read from the engine", bool(RESOLVER),
    "this suite checks the script a run actually uses, not a copy of it")


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 900, "height": 700})

        async def pick(html, hint):
            await pg.set_content(html)
            return await pg.evaluate(RESOLVER.replace("HINT_GOES_HERE", repr(hint)))

        async def slot_type(html, idx):
            await pg.set_content(html)
            return await pg.evaluate(with_slot_stop(
                "(i) => SLOT_TYPE(document.querySelectorAll('input[type=file]')[i])"), idx)

        # ── THE ONE SHARED RULE, ON THE SIGNAL THIS SITE ACTUALLY WRITES ────────────────────
        print("1) WHAT EACH SLOT SAYS IT TAKES")
        chk("  an image slot reads as image", await slot_type(KLING_AVATAR, 0) == "image")
        chk("  an audio slot reads as audio", await slot_type(KLING_AVATAR, 1) == "audio",
            "its accept attribute is an extension list, which is all this site ever writes")
        chk("  a video slot reads as video", await slot_type(WAN_FOUR, 2) == "video")
        chk("  words alone are enough when there is no accept attribute",
            await slot_type(WORDS_ONLY, 0) == "audio")
        chk("  a slot with no signal at all reads as unknown, not as a guess",
            await slot_type(UNTYPED, 0) is None)
        chk("  an AVIF image slot is not called a video",
            await slot_type(AVIF_IMAGE, 0) == "image",
            "'.avif' contains 'avi'; extensions are compared whole, not as substrings")

        # ── THE FAILURE THIS IS ABOUT ───────────────────────────────────────────────────────
        print("2) WHERE AN AUDIO FILE GOES — the run of 20 August got this wrong 29 times")
        got = await pick(KLING_AVATAR, "audio")
        chk("  audio goes to the audio slot on Kling's AI Avatar form (slot#%s)" % got, got == 1,
            "slot#0 is the Image File slot — that is the bug, and the site's answer to it was "
            "'We're unable to process this audio. Please upload as an MP3 or WAV file'")
        chk("  and the image goes to the image slot", await pick(KLING_AVATAR, "image") == 0)
        got = await pick(KLING_FILLED, "audio")
        chk("  still the audio slot when the picture is already in (slot#%s)" % got, got == 1,
            "a filled sibling is what made the old ancestor walk bleed")

        print("3) A FOUR-SLOT FORM — Wan v2.7 [I2V]: image, image, video, audio")
        chk("  audio finds slot#3", await pick(WAN_FOUR, "audio") == 3)
        chk("  video finds slot#2", await pick(WAN_FOUR, "video") == 2)
        chk("  an image finds the FIRST empty image slot", await pick(WAN_FOUR, "image") == 0)

        print("4) AND WHAT MUST STILL BE REFUSED")
        chk("  audio is refused when every slot is an image slot",
            await pick(LONE_IMAGE, "audio") == -1,
            "this is the Seedance/OmniHuman 'Unsupported file type' rule and it still holds")
        chk("  a video is refused when every slot is an image slot",
            await pick(LONE_IMAGE, "video") == -1)
        chk("  a picture is refused by an audio-only form",
            await pick(WORDS_ONLY, "image") == -1)
        chk("  but a slot with no signal takes what it is given",
            await pick(UNTYPED, "audio") == 0,
            "Nemotron ASR is typed text-only on the site and its schema requires audio — "
            "refusing here leaves a required field empty")

        await b.close()


asyncio.run(main())

# ── AND THE FLOOR DOES NOT STACK A SECOND FILE ON A GOOD ONE ────────────────────────────────
# The substitution in place_file_in_slot rescues a caller that aimed at the wrong slot. Aimed at
# a slot that already holds the right kind of file — one WE put there — it used to add a second
# picture on top and report success, which is how a required audio field stayed empty while the
# log said "local upload verified".
print("5) THE FLOOR, WHEN IT IS ASKED TO SUBSTITUTE")
import ast  # noqa: E402
import io as _io  # noqa: E402

_src = _io.open("oa_upload.py", encoding="utf-8").read()
_fn = next((n for n in ast.walk(ast.parse(_src))
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "place_file_in_slot"), None)
_body = ast.unparse(_fn) if _fn else ""
chk("  it asks what it already put in that slot", "_SLOT_LOADED.get(idx) == want" in _body,
    "without this the substitution stacks a second file on a good one")
_i_guard = _body.find("_SLOT_LOADED.get(idx) == want")
_i_sub = _body.find("_pick_local_media(_folder, _exts, media_type=want)")
chk("  and it asks BEFORE choosing a replacement", 0 < _i_guard < _i_sub,
    "a guard after the substitution is not a guard")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
