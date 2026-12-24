"""Build a real silhouette mask for each pool file, using the site's own segmentation.

WHY THIS EXISTS. A model that erases part of a picture needs a mask the same size as that
picture, marking what to remove. Drawing a white rectangle matches the size — which was the
failing half — but it is not what a mask is: the owner's own example is a crab traced down to
its legs, and the verdict on the rectangles was "these are awful!".

Segmentation is not something ffmpeg filters can do. Two attempts were measured and both were
poor: edge energy found the ROCKS in a picture whose subject was a smooth-shaded leopard, and
luminance thresholding gave noise across the whole frame. It needs a real model.

The site has several, and two of them say exactly what we want in their own schema:

    images   BiRefNet V2 (Background removal : Seg)   output_mask: "Whether to output the mask
             used to remove the background" — set it true and the result IS the silhouette.
    video    BiRefNet v2                              video_output_type: "PRORES4444 (.mov)"
             carries an alpha channel; ffmpeg's alphaextract turns that into the same thing.

Run once. Every mask is cached in _object_masks/ and matched to its source by filename stem, so
the second run of this costs nothing and a mask model gets a genuine silhouette from then on.

    python -X utf8 build_object_masks.py --one 44.jpg     prove one, look at it
    python -X utf8 build_object_masks.py --images         the whole image pool
    python -X utf8 build_object_masks.py --videos         the video pool
"""
import argparse
import asyncio
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# KEPT BEFORE IT IS WIPED. The engine's modules read sys.argv as they import (--no-browser and
# friends), so it has to be cleared before importing them — which also ate this script's OWN
# arguments, so `--one 44.jpg` silently became "do the entire pool".
_ARGV = list(sys.argv[1:])
sys.argv = [sys.argv[0]]

from playwright.async_api import async_playwright          # noqa: E402

import browser_session as _bsess                           # noqa: E402
import environment_config as env                           # noqa: E402
import oa_masks as masks                                   # noqa: E402
import oa_navigation as nav                                # noqa: E402
import oa_windows as win                                   # noqa: E402
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
from oa_upload import _wait_uploads_idle  # noqa: E402
from oa_upload import _upload_image_smart  # noqa: E402

BASE = env.base_url()
PROFILE = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "OTOY Automation",
                       "browser_profile")
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_object_masks")

IMAGE_MODEL = "BiRefNet V2 (Background removal : Seg)"
VIDEO_MODEL = "BiRefNet v2"

# THE SWITCH HAS NO ACCESSIBLE NAME. Every one of the site's switches is labelled by a sibling
# heading rather than by anything a locator can read, which is a trap this project has paid for
# before — so the heading is what gets matched, and the switch is the one inside its section.
_TURN_ON_JS = """(want) => {
    const hits = [];
    for (const sw of document.querySelectorAll('[role=switch],input[type=checkbox]')) {
        let el = sw, words = '';
        for (let i = 0; i < 6 && el; i++) {
            words = (el.innerText || el.parentElement?.innerText || '');
            if (words.toLowerCase().includes(want)) break;
            el = el.parentElement;
        }
        if (!words.toLowerCase().includes(want)) continue;
        const on = sw.getAttribute('aria-checked') === 'true' || sw.checked === true;
        hits.push({on});
        if (!on) sw.click();
        return {found: true, wasOn: on};
    }
    return {found: false};
}"""

# The newest finished generation for a model, straight from the account API — the same source
# the watcher uses, and far steadier than reading the results grid.
# WHICH GENERATIONS EXIST RIGHT NOW, by id. Identity, not recency: the rows carry no reliable
# createdAt, so a "newer than this timestamp" filter degraded to "whatever is newest" and picked
# up the PREVIOUS model's result. On the fast image jobs that was invisible because our own
# result really was newest; on the slower video ones it crossed the wires — 7.mp4 (960x960) came
# back with 6.webm's 1280x720 mask, and only the dimension check caught it.
_IDS_JS = """async () => {
    const r = await fetch('/api/account/generations?page=1&record_limit=100',
                          {credentials: 'same-origin'});
    if (!r.ok) return [];
    return ((await r.json()).data || []).map(row => String(row.id));
}"""

# The first generation whose id was NOT there before we pressed Create. That is ours.
_MINE_JS = """async (args) => {
    const r = await fetch('/api/account/generations?page=1&record_limit=100',
                          {credentials: 'same-origin'});
    if (!r.ok) return null;
    const before = new Set(args.before || []);
    for (const row of ((await r.json()).data || [])) {
        const id = String(row.id);
        if (before.has(id)) continue;
        const a = row.attributes || {};
        if (a.failureMessage) return {failed: String(a.failureMessage), id};
        const url = (row.meta || {}).download_url;
        if (!url) continue;
        // AND IT HAS TO BE THE RIGHT SHAPE. A snapshot of existing ids cannot cover a job from
        // an earlier attempt that is still finishing — it completes, its id was never in the
        // list, and it looks like ours. 6.webm (1280x720) was handed a 960x960 mask twice this
        // way. The row states its own size, so the wrong one is skipped and the wait continues
        // instead of accepting it and failing the dimension check after a download.
        const fm = a.fileMetadata || {};
        const w = Number(fm.width || 0), h = Number(fm.height || 0);
        if (args.w && args.h && w && h && (w !== args.w || h !== args.h)) continue;
        return {url, id, w, h};
    }
    return null;
}"""


async def _ids_before(page):
    """Every generation id the account already has, so ours is the one that is not in it."""
    try:
        return await page.evaluate(_IDS_JS)
    except Exception:
        return []


async def _wait_for_result(page, before, want=None, timeout_s=420):
    for _ in range(int(timeout_s / 3)):
        try:
            got = await page.evaluate(_MINE_JS, {"before": before,
                                                 "w": (want or [0, 0])[0],
                                                 "h": (want or [0, 0])[1]})
        except Exception:
            got = None
        if got:
            return got
        await page.wait_for_timeout(3000)
    return None


async def _download(page, url, dest):
    """Fetch through the BROWSER's own context, not urllib.

    These are signed links on the site's storage host and they answered urllib with 404 — the
    signature and the session belong to the browser, so the fetch has to come from there. Same
    reason the pick paths probe URLs through page.request rather than from Python."""
    resp = await page.request.get(url, timeout=120000)
    if resp.status not in (200, 206):
        return False
    with open(dest, "wb") as f:
        f.write(await resp.body())
    return os.path.exists(dest) and os.path.getsize(dest) > 0


def _has_alpha(path):
    """Does this file carry an alpha channel? Asked by NAME, because ffprobe returns the fields
    in its own order — reading them positionally is how 'rgba' got tested as '768'."""
    fp = masks._tool("ffprobe")
    out = subprocess.run([fp, "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=pix_fmt", "-of",
                          "default=noprint_wrappers=1:nokey=1", path],
                         capture_output=True, text=True, timeout=30).stdout.strip().lower()
    return out.endswith("a") or "argb" in out or "yuva" in out


def _alpha_to_mask(src, dest, is_video, frames=None):
    """The alpha channel IS the silhouette — pull it out as plain black and white.

    THE SEGMENTER RETURNS A CUTOUT, not a mask: the subject on transparency. That is better than
    a mask, because the alpha is exactly the silhouette and one ffmpeg pass turns it into the
    black-and-white the erase models want. It also means the model's own `output_mask` switch is
    not needed at all — which is just as well, since flipping it had no effect on the result.
    """
    ff = masks._tool("ffmpeg")
    cmd = [ff, "-y", "-loglevel", "error", "-i", src, "-vf", "alphaextract,format=gray"]
    if is_video:
        # PINNED TO THE SOURCE'S OWN FRAME COUNT. The segmenter returned a clip 5.062s long for
        # a 5.042s source — one frame over, which is exactly the overshoot the drawn masks were
        # already fixed for. A mask must never outlast the thing it masks.
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
        if frames:
            cmd += ["-frames:v", str(int(frames))]
    else:
        cmd += ["-frames:v", "1"]
    subprocess.run(cmd + [dest], capture_output=True, timeout=300)
    return os.path.exists(dest) and os.path.getsize(dest) > 0


async def _link_the_library_copy(page, source):
    # THIS MODEL'S IMAGE INPUT IS A URL BOX, not the upload widget. The form showed one empty
    # field placeheld "https://example.com/image.jpg" and one Required marker while our file sat
    # in the widget beside it, and there is no "Use URL" switch to turn off — the box is the
    # input. The upload still did something useful though: it put the file in the account's own
    # library, which gives it a real https URL. So: upload, then ask the library what it called
    # it, then paste that in. Matched on SIZE as well as name, because the library is full of
    # earlier copies of the same pool files under renamed forms.
    linked = await page.evaluate("""async (args) => {
        const r = await fetch('/api/account/files?page=1&record_limit=8',
                              {credentials: 'same-origin'});
        if (!r.ok) return {ok: false, why: 'files api ' + r.status};
        for (const row of ((await r.json()).data || [])) {
            const m = (row.attributes || {}).metadata || {};
            const url = (row.meta || {}).download_url;
            if (!url) continue;
            if (args.bytes && Number(m.file_size || m.size || 0) !== args.bytes) continue;
            const box = Array.from(document.querySelectorAll('input,textarea')).find(el => {
                const r2 = el.getBoundingClientRect();
                return (r2.width || r2.height) && /example\\.com|https?:\\/\\//i.test(
                    el.placeholder || '') && !String(el.value || '').trim();
            });
            if (!box) return {ok: false, why: 'no empty url box'};
            const proto = box.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype
                                                     : window.HTMLInputElement.prototype;
            Object.getOwnPropertyDescriptor(proto, 'value').set.call(box, url);
            box.dispatchEvent(new Event('input', {bubbles: true}));
            box.dispatchEvent(new Event('change', {bubbles: true}));
            return {ok: true, url: url.slice(0, 70)};
        }
        return {ok: false, why: 'no matching library file'};
    }""", {"bytes": os.path.getsize(source)})
    print("    image URL: %s" % (linked,), flush=True)
    await page.wait_for_timeout(1200)
    return linked


async def _say_why_create_is_grey(page):
        # WHAT IS ACTUALLY STOPPING IT. "something required is still empty" is not a diagnosis,
        # and guessing at it costs a browser round trip each time.
        why = await page.evaluate("""() => {
            const out = [];
            for (const el of document.querySelectorAll('input,textarea,select,[role=textbox]')) {
                const r = el.getBoundingClientRect();
                if (!r.width && !r.height) continue;
                if (el.type === 'file') { out.push({kind: 'file', files: el.files.length}); continue; }
                let lab = el.getAttribute('aria-label') || el.placeholder || '';
                if (!lab) {
                    let p = el.parentElement;
                    for (let i = 0; i < 4 && p && !lab; i++) {
                        lab = (p.innerText || '').split('\\n')[0].slice(0, 40); p = p.parentElement;
                    }
                }
                out.push({label: lab.slice(0, 40), value: String(el.value || '').slice(0, 40)});
            }
            const req = Array.from(document.querySelectorAll('*'))
                .filter(e => !e.children.length &&
                             (e.textContent || '').trim().toLowerCase() === 'required').length;
            return {controls: out.slice(0, 18), requiredMarkers: req};
        }""")
        print("    form state: requiredMarkers=%s" % why.get("requiredMarkers"), flush=True)
        for c in why.get("controls") or []:
            print("       %s" % c, flush=True)


async def build_one(page, source, is_video):
    """Segment one pool file. Returns the mask's path, or None with a reason printed."""
    stem = os.path.splitext(os.path.basename(source))[0]
    want = masks.the_shape_of(source)
    if not want:
        print("  %s: cannot measure it — skipped" % os.path.basename(source), flush=True)
        return None

    model = VIDEO_MODEL if is_video else IMAGE_MODEL
    page_path = "/video-to-video" if is_video else "/image-to-image"
    await page.goto(BASE + page_path, wait_until="domcontentloaded", timeout=60000)
    try:
        await nav._wait_for_page_ready(page, BASE + page_path)
    except Exception:
        pass
    await nav.ensure_table_view_and_close_nav(page)
    await nav.select_model_on_page(page, model)
    await page.wait_for_timeout(1200)

    # USE-URL OFF FIRST, or the upload goes into a slot the form is not reading. This model
    # showed an empty box placeheld "https://example.com/image.jpg" and one Required marker
    # while our file sat in the upload widget beside it, so Create stayed grey. The engine has
    # the mirror of this (it turns these ON to paste a platform link); here the local file IS
    # the input, so the switch has to be off. Same scope walk: find the words, click the switch
    # inside their own container, never a neighbour's.
    off = await page.evaluate("""() => {
        let flipped = 0;
        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT,
            {acceptNode: n => /use\\s*url/i.test(n.nodeValue) ? 1 : 2});
        let node;
        while ((node = walker.nextNode())) {
            let p = node.parentElement;
            for (let i = 0; i < 6 && p; i++) {
                const sw = p.querySelector('input[type=checkbox],[role=switch]');
                if (sw) {
                    const on = sw.getAttribute('aria-checked') === 'true' || sw.checked === true;
                    if (on) { sw.click(); flipped++; }
                    break;
                }
                p = p.parentElement;
            }
        }
        return flipped;
    }""")
    if off:
        print("    turned %d 'Use URL' switch(es) off so the upload counts" % off, flush=True)
        await page.wait_for_timeout(800)

    inputs = await page.locator('input[type="file"]').count()
    if not inputs:
        print("  %s: no upload slot on %s" % (os.path.basename(source), model), flush=True)
        return None
    # THROUGH THE ENGINE'S OWN UPLOAD, not a bare set_input_files. Several of these widgets
    # ignore a plain write to the file input — they want the chooser, and then an OK on the crop
    # dialog — so the slot stayed EMPTY, and the pre-Create pass then filled the model's URL
    # field from the schema's example. The first attempt segmented a stock photograph.
    landed = await _upload_image_smart(page, 0, source)
    print("    upload landed: %s" % (landed,), flush=True)
    await page.wait_for_timeout(2500)

    if is_video:
        # ProRes 4444 is the only listed output that carries alpha, and the alpha IS the mask.
        # THE DROPDOWN IS LABELLED WITH ITS OWN CURRENT VALUE, not with the field's name. Asking
        # for "Video Output Type" found nothing and the clip silently stayed X264, which carries
        # no alpha — so ten videos came back with no silhouette in them. Identify it by the value
        # it is SHOWING, which is the same trick the engine's enum setter learned.
        picked = await page.evaluate(r"""() => {
            const b = Array.from(document.querySelectorAll('button,[role=combobox]'))
                .find(x => /^X264|\.mp4\)/.test((x.innerText || '').trim()));
            if (!b) return {opened: false};
            b.click();
            return {opened: true};
        }""")
        await page.wait_for_timeout(700)
        if picked.get("opened"):
            picked = await page.evaluate("""() => {
                const o = Array.from(document.querySelectorAll('[role=option],li,button'))
                    .find(x => /PRORES4444/i.test((x.innerText || '')));
                if (!o) return {set: false};
                o.click();
                return {set: true};
            }""")
            await page.wait_for_timeout(600)
        print("    output type -> %s" % (picked,), flush=True)
        if not picked.get("set"):
            print("    could not switch to ProRes — the clip will carry no alpha", flush=True)
    else:
        got = await page.evaluate(_TURN_ON_JS, "output mask")
        print("    output-mask switch: %s" % got, flush=True)
        if not got.get("found"):
            print("  %s: could not find the Output Mask switch" % os.path.basename(source), flush=True)
            return None

    await _link_the_library_copy(page, source)

    # AND WAIT FOR THE UPLOAD TO REALLY LAND. "upload landed: True" means the file reached the
    # widget, not that the site has it: the preview stays a blob: URL until the POST/PUT/finalize
    # round trip completes, and until then the form has no image URL and Create stays disabled.
    try:
        await _wait_uploads_idle(page)
    except Exception:
        pass
    for _ in range(40):
        state = await page.evaluate("""() => {
            const b = document.querySelector('[data-testid="submit-for-generation-button"]');
            return b ? {found: true, disabled: !!b.disabled} : {found: false};
        }""")
        if state.get("found") and not state.get("disabled"):
            break
        await page.wait_for_timeout(1500)
    print("    create ready: %s" % (state,), flush=True)
    if state.get("disabled"):
        await _say_why_create_is_grey(page)

    before_ids = await _ids_before(page)
    # PRESSED DIRECTLY, NOT THROUGH click_create. That routine runs the whole pre-Create
    # finalisation, which exists to make a RANDOM run submittable: it fills empty fields from
    # the schema's own examples. For a tool whose entire purpose is exact inputs that is not a
    # help, it is the bug — it overwrote the image with a stock URL.
    ok = await page.evaluate("""() => {
        const b = document.querySelector('[data-testid="submit-for-generation-button"]')
               || Array.from(document.querySelectorAll('button'))
                    .find(x => (x.innerText || '').trim().toLowerCase() === 'create');
        if (!b || b.disabled) return {pressed: false, found: !!b, disabled: !!(b && b.disabled)};
        b.click();
        return {pressed: true};
    }""")
    print("    create pressed: %s" % (ok,), flush=True)
    if not ok.get("pressed"):
        print("  %s: Create was not clickable — something required is still empty"
              % os.path.basename(source), flush=True)
        return None
    got = await _wait_for_result(page, before_ids, want=want[:2])
    if got and got.get("failed"):
        print("  %s: the site refused it — %s" % (os.path.basename(source), got["failed"][:120]),
              flush=True)
        return None
    if not got:
        print("  %s: no result came back in time" % os.path.basename(source), flush=True)
        return None

    os.makedirs(OUT_DIR, exist_ok=True)
    raw = os.path.join(OUT_DIR, "_raw_" + stem + (".mov" if is_video else ".png"))
    print("    result row: meta=%s attrs=%s urlFields=%s" % (got.get("meta"), got.get("attrs"),
          got.get("urls")), flush=True)
    # THE ROW APPEARS BEFORE THE FILE DOES, and the row carries no status to wait on — the
    # attributes hold only fileMetadata. So the download itself is the readiness test: 404 means
    # "not written yet", and it is retried until it is, or until this gives up honestly.
    ok_dl = False
    for _try in range(60):
        if await _download(page, got["url"], raw):
            ok_dl = True
            break
        await page.wait_for_timeout(4000)
    if not ok_dl:
        print("  %s: the result would not download" % os.path.basename(source), flush=True)
        return None
    dest = os.path.join(OUT_DIR, stem + (".mp4" if is_video else ".png"))
    # SAME RULE FOR BOTH NOW. The segmenter hands back a cutout — the subject on transparency —
    # and its alpha channel IS the silhouette, for a still exactly as for a clip. Only if the
    # result carries no alpha is it taken at face value.
    if _has_alpha(raw):
        made = _alpha_to_mask(raw, dest, is_video,
                              frames=(round(want[2] * want[3]) if want[2] else None))
        try:
            os.remove(raw)
        except OSError:
            pass
        if not made:
            print("  %s: could not read the alpha out of the result"
                  % os.path.basename(source), flush=True)
            return None
    elif is_video:
        print("  %s: the clip came back with no alpha — no silhouette in it"
              % os.path.basename(source), flush=True)
        return None
    else:
        os.replace(raw, dest)

    # AND IT HAS TO MARK SOMETHING. A landscape with no foreground segments to an entirely
    # black frame, which is the right answer from the model and a useless mask — saving it would
    # put a file on disk that passes the size check and marks nothing to erase.
    if not masks.a_mask_marks_something(dest):
        pct = (masks.the_white_fraction_of(dest) or 0) * 100
        print("  %s: nothing to segment — the mask came back %.0f%% white, discarded"
              % (os.path.basename(source), pct), flush=True)
        try:
            os.remove(dest)
        except OSError:
            pass
        return None

    got_shape = masks.the_shape_of(dest)
    if not got_shape or got_shape[0] != want[0] or got_shape[1] != want[1]:
        # DELETED, NOT KEPT. "Kept for inspection" left a wrong-sized mask on disk under the
        # right name — the one thing this whole feature exists to prevent, sitting where the
        # picker looks. The size check downstream would reject it, but a file that is only safe
        # because something else catches it is not safe.
        print("  %s: the mask came back %s, source is %s — discarded"
              % (os.path.basename(source), got_shape[:2] if got_shape else "?", want[:2]),
              flush=True)
        try:
            os.remove(dest)
        except OSError:
            pass
        return None
    print("  %s -> %s  %dx%d  OK" % (os.path.basename(source), os.path.basename(dest),
                                     got_shape[0], got_shape[1]))
    return dest


async def main(which, only):
    pool = []
    if which in ("images", "one"):
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "media_upload", "images")
        pool += [(os.path.join(d, f), False) for f in sorted(os.listdir(d))
                 if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
    if which in ("videos", "one"):
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "media_upload", "videos")
        if os.path.isdir(d):
            pool += [(os.path.join(d, f), True) for f in sorted(os.listdir(d))
                     if f.lower().endswith((".mp4", ".mov", ".webm"))]
    if only:
        pool = [p for p in pool if os.path.basename(p[0]).lower() == only.lower()]
    # ALREADY DONE IS ALREADY DONE — this is meant to be re-runnable without redoing the pool.
    pool = [(s, v) for s, v in pool if not masks.the_real_mask_for(s)]
    if not pool:
        print("Nothing to do — every file already has a mask.", flush=True)
        return
    print("Building silhouettes for %d file(s) on %s" % (len(pool), BASE), flush=True)

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=PROFILE, headless=False, no_viewport=True,
            args=_bsess.launch_args(), http_credentials=env.get_http_credentials())
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(BASE, wait_until="domcontentloaded")
        await win._apply_window_position(page, ctx)
        await page.wait_for_timeout(4000)
        done = 0
        for source, is_video in pool:
            try:
                if await build_one(page, source, is_video):
                    done += 1
            except Exception as e:
                first = (str(e).splitlines() or [""])[0][:120]
                print("  %s: %s" % (os.path.basename(source), first), flush=True)
                # A CRASHED RENDERER POISONS EVERY FILE AFTER IT. The engine has a recovery
                # path for exactly this and this one-off tool skipped it, so one crash became
                # fifty identical failures and zero masks. A crashed page cannot be navigated:
                # it has to be replaced.
                if "crash" in first.lower() or "closed" in first.lower():
                    try:
                        await page.close()
                    except Exception:
                        pass
                    page = await ctx.new_page()
                    try:
                        await page.goto(BASE, wait_until="domcontentloaded", timeout=60000)
                        await page.wait_for_timeout(3000)
                        print("    renderer replaced after a crash — carrying on", flush=True)
                    except Exception as e2:
                        print("    could not recover: %s" % str(e2).splitlines()[0][:90],
                              flush=True)
                        break
        print("\n%d of %d built into %s" % (done, len(pool), OUT_DIR), flush=True)
        await ctx.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", action="store_true")
    ap.add_argument("--videos", action="store_true")
    ap.add_argument("--one", default=None, help="one pool filename, e.g. 44.jpg")
    a = ap.parse_args(_ARGV)
    kind = "one" if a.one else ("videos" if a.videos and not a.images else "images")
    asyncio.run(main(kind, a.one))
