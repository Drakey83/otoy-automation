"""The site's refusal of a link is a verdict, and it has to change what we paste next.

WHAT THIS IS FOR. In the run of twenty on 2026-08-26, five models failed all three of their
attempts on the same complaint — FFMpeg Compose, FFmpeg Extract frame, FFMpeg Merge
audio-video, FLUX 3 (Draft Enhance), LTX v2 [I2V] — each phrased slightly differently:

    "We couldn't access the image link you provided..."
    "We couldn't open the file from that link..."
    "We couldn't access the file from the provided link..."
    "We couldn't access your audio file. Please check the URL..."
    "...ensure the audio URL is a valid web address..."

Every retry pasted the SAME link. The only health check the app had was a ranged GET from its
own browser, and the link answered it perfectly well — our browser and the site's backend
fetcher are different clients with different rules about content types, hotlinking and user
agents, so no probe from this side can discover what that side refuses. The site is the only
party who can answer, it answered every single time, and the answer was discarded.

WHY IT DRIVES A REAL BROWSER. The half that kept breaking is the DOM half: which box holds a
link, and what KIND of media that box is asking for. Writing this against a fake page object
would have proved the arithmetic and missed the actual defect, which is exactly what it did
find — see the third section.
"""
import asyncio
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.async_api import async_playwright              # noqa: E402
import oa_media_pools as pools                                 # noqa: E402
import oa_selfheal as S                                        # noqa: E402
from oa_current_model import RUN                               # noqa: E402
from oa_learning import classify_error, link_is_unreachable    # noqa: E402

ok = True


def chk(name, cond, detail=""):
    """detail, when given, is printed ONLY on failure — what the check actually saw."""
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    if not cond and detail:
        print(f"          {detail}")
    ok = ok and bool(cond)
    return bool(cond)


# ── 1. the five real wordings are recognised, and their neighbours are not ────────────────
print("\nthe site's own wordings, verbatim from the run of 2026-08-26")

REAL = [
    "We couldn't access the image link you provided. Please check that it's a direct link "
    "to a publicly accessible image and is correctly formatted.",
    "We couldn't open the file from that link. Please check if the URL is correct and the "
    "file is publicly accessible, then try again.",
    "We couldn't access the file from the provided link. Please ensure the link is correct "
    "and the file is publicly accessible.",
    "We couldn't access your audio file. Please check the URL to make sure it's correct "
    "and publicly accessible, then try again.",
    "We had trouble processing your audio. Please ensure the audio URL is a valid web "
    "address and try again.",
]
for m in REAL:
    chk(f"recognised: {m[:52]}...", classify_error(m) == "LINK_UNREACHABLE")

# AND THE FOUR-WORD VERSION, which names no link at all. Decart - Lucy Edit (Pro), Lightx
# Recamera and Wan Vace Apps (Long Reframe) all failed the run of 25 August with it, and a
# test for link-words alone let every one past. The cure is the same either way: the thing
# we pointed at could not be got.
for m in ("Can not access file.",
          "Create stayed disabled — the site says: Can not access file.",
          "Cannot access file",
          "We can't access file."):
    chk(f"recognised the terse wording: {m[:46]}", classify_error(m) == "LINK_UNREACHABLE")

# THE LAST ONE IS THE POINT OF ASKING IN TWO HALVES. It contains "trouble processing", which
# routes to TRANSIENT — and a transient costs no attempt, so Sync Lipsync - React 1 was
# re-submitted with the same unreachable link up to six times and learned nothing.
chk("a link complaint outranks the transient wording it happens to contain",
    classify_error(REAL[4]) == "LINK_UNREACHABLE")

print("\n...and what it must NOT swallow")
NOT_OURS = [
    ("URL must use HTTP or HTTPS protocol", "names a link but no failure to reach it"),
    ("We're having trouble processing your request right now due to high demand.",
     "a real transient with no link in it"),
    ("The guidance scale must be 5 or less. Please choose a lower value to proceed.",
     "a numeric rule"),
    ("We couldn't access your account. Please sign in again.",
     "a reach-failure with no link in it"),
]
for m, why in NOT_OURS:
    chk(f"left alone ({why})", classify_error(m) != "LINK_UNREACHABLE")
    chk(f"  ...and not matched by the predicate either ({why})", not link_is_unreachable(m))


# ── 2 & 3. the live repair, driven on a real page ─────────────────────────────────────────
PAGE = """
<div class="generation-field-label">Image URL</div>
<textarea id="a" style="width:400px;height:40px"></textarea>
<div class="generation-field-label">Audio URL</div>
<textarea id="b" style="width:400px;height:40px"></textarea>
<div class="generation-field-label">Notes</div>
<textarea id="c" style="width:400px;height:40px">not a link at all</textarea>
"""
MSG = REAL[2]


async def live():
    global ok
    if os.path.exists("url_health.json"):
        os.rename("url_health.json", "url_health.json.bak")
    pools._REFUSED_URLS = None
    try:
        img0 = pools.url_pool_for("image")[0]
        aud0 = pools.url_pool_for("audio")[0]
        async with async_playwright() as pw:
            b = await pw.chromium.launch()
            page = await b.new_page()
            await page.set_content(PAGE)
            await page.evaluate("""([i, a]) => {
                document.getElementById('a').value = i;
                document.getElementById('b').value = a;
            }""", [img0, aud0])
            RUN.model_name = "A Refused Link Is Not Used Again"

            print("\nthe repair happens in the same attempt, not the next run")
            did = await S._heal_a_link_the_site_could_not_fetch(page, MSG)
            chk("the heal reports it repaired something", did is True)
            a1 = await page.eval_on_selector("#a", "e => e.value")
            b1 = await page.eval_on_selector("#b", "e => e.value")
            c1 = await page.eval_on_selector("#c", "e => e.value")
            chk("the image box holds a different link", a1 != img0)
            chk("the audio box holds a different link", b1 != aud0)
            chk("a box holding no link is left alone", c1 == "not a link at all")
            chk("the new image is on a host the site has not refused",
                pools._host_of(a1) != pools._host_of(img0))
            chk("the new audio is on a host the site has not refused",
                pools._host_of(b1) != pools._host_of(aud0))

            # THE DEFECT THIS SUITE ACTUALLY FOUND, and the reason it drives a browser.
            #
            # The reader that says which box is which took the first label inside an
            # ancestor, and querySelector returns the first match in the whole subtree — so
            # on a form whose fields share a container, every box read the FIRST field's
            # label. The box below, labelled "Audio URL" and holding an .mp3, was reported
            # as an image field and handed a JPG. That is the shape of FFMpeg Merge
            # audio-video's failure. It reads in document order now: a field's label is the
            # last label above it, which cannot bleed and is what a person uses.
            print("\nand each box gets its OWN kind of media (sibling bleed)")
            chk("the audio box got AUDIO, not whatever was drawn first",
                b1 in pools.url_pool_for("audio"))
            chk("the image box got an IMAGE", a1 in pools.url_pool_for("image"))

            print("\nthe refusal outlives the attempt")
            # READ DEFENSIVELY so that "nothing was written down at all" reports as a
            # failed check rather than a stack trace. Found by mutation-proving this very
            # suite: stubbing the recorder made the run crash on a missing file, and a
            # crash and a failure look different enough in the gate's output that the
            # reason gets lost.
            try:
                refused = json.load(io.open("url_health.json", encoding="utf-8"))["refused"]
            except (OSError, ValueError, KeyError):
                refused = {}
            chk("the refused image link is written down", img0 in refused)
            chk("the refused audio link is written down", aud0 in refused)
            chk("the site's own words are kept beside it",
                MSG[:30] in (refused.get(img0) or {}).get("why", ""))
            chk("a refused link is gone from the pool it came from",
                img0 not in pools.url_pool_for("image"))
            chk("...and so is the audio one", aud0 not in pools.url_pool_for("audio"))

            # A SECOND REFUSAL MUST MOVE ON AGAIN. Recording the first and then redrawing
            # into it is the shape of an infinite retry, and it is what the old code did in
            # effect: three attempts, one link.
            print("\nand a second refusal moves on again rather than circling")
            did2 = await S._heal_a_link_the_site_could_not_fetch(page, MSG)
            a2 = await page.eval_on_selector("#a", "e => e.value")
            chk("the heal repaired something a second time", did2 is True)
            # NAMES THE THREE LINKS ON FAILURE. This assertion failed once in a commit hook and
            # once in twenty isolated runs (2026-09-10) with no way to tell which of the two
            # refused links came back, or from which host — so the intermittent could not be
            # diagnosed. A check that fails without saying what it saw has to be run twenty more
            # times to learn anything; this one now says it the first time.
            chk("the third link is neither of the two already refused",
                a2 not in (img0, a1),
                f"third={a2!r} refused image={img0!r} refused audio={a1!r} — the pool draw "
                f"handed back a link the site had already refused")
            await b.close()
    finally:
        if os.path.exists("url_health.json"):
            os.remove("url_health.json")
        if os.path.exists("url_health.json.bak"):
            os.rename("url_health.json.bak", "url_health.json")
        pools._REFUSED_URLS = None


asyncio.run(live())


# ── 4. the pool can never be emptied by its own lessons ───────────────────────────────────
#
# A BLANK BOX IS A WORSE FAILURE THAN A BAD LINK: the site's complaint changes to one about a
# missing field, which reads as a different bug entirely and sends whoever reads the report
# looking in the wrong place.
print("\nthe lessons can never empty a pool")
_saved = pools._REFUSED_URLS
try:
    every = pools.url_pool_for("image")
    pools._REFUSED_URLS = {u: {"why": "x", "at": 0} for u in every}
    chk("refusing every image link still returns a pool", len(pools.url_pool_for("image")) > 0)
    # A HOST WITH THREE REFUSALS IS DEMOTED, NOT DROPPED — the inference is weaker than the
    # fact, so it changes the order rather than the contents.
    host = pools._host_of(every[0])
    same = [u for u in every if pools._host_of(u) == host][:3]
    if len(same) >= 3:
        pools._REFUSED_URLS = {u: {"why": "x", "at": 0} for u in same}
        after = pools.url_pool_for("image")
        chk("a suspect host's other links are kept",
            any(pools._host_of(u) == host for u in after))
        chk("...but sent to the back", pools._host_of(after[0]) != host)
        chk("the three refused ones are still gone", not any(u in after for u in same))
finally:
    pools._REFUSED_URLS = _saved

# ── 5. a link that could never have worked is not pasted at all ───────────────────────────
#
# BETTER THAN LEARNING IT THE HARD WAY. The refusal store above turns one wasted attempt
# into a recovery, and that is the right backstop — but some links are knowably unfetchable
# before we paste them. The library API hands back private-bucket objects:
#
#     https://ddd3ad…r2.cloudflarestorage.com/otoy-ai-private-staging/8e8fed…
#     https://otoy-ai-rndrstaging-us-east-1.s3.amazonaws.com/8e8fed…/852f…
#
# Inside the picker DIALOG that is fine — the site resolves its own asset. Pasted into a URL
# BOX it becomes a plain fetch, and the site answers "We couldn't access the file from the
# provided link" about an object it owns. Rife and Rife [V2V] each spent an attempt on
# exactly that on 2026-08-26.
#
# The freshness gate cannot catch it: it reads X-Amz-Date and X-Amz-Expires and correctly
# says "not a signed link — nothing to judge", which is right for a public link and wrong
# for this one. The two questions have to be asked together.
print("\na private object with no signature is not pasted into a URL box")
from oa_platform_picks import _a_url_box_can_use_this_link as _usable   # noqa: E402
chk("an unsigned private-bucket link is refused",
    not _usable("https://x.r2.cloudflarestorage.com/otoy-ai-private-staging/8e8fed"))
chk("...and the staging S3 one too",
    not _usable("https://otoy-ai-rndrstaging-us-east-1.s3.amazonaws.com/8e8/852f.mp4"))
chk("the SAME object signed is fine — the signature is what makes it readable",
    _usable("https://x.r2.cloudflarestorage.com/otoy-ai-private-staging/8e8fed"
            "?X-Amz-Signature=deadbeef"))

# DELIBERATELY NARROW. A false refusal here empties the platform half of the 25/75 split for
# no reason, so anything not visibly a private store is allowed through.
for _u in ("https://storage.googleapis.com/falserverless/example_inputs/a.jpg",
           "https://v3.fal.media/files/x/y.mp4",
           "https://raw.githubusercontent.com/o/r/main/a.png"):
    chk(f"an ordinary public link is allowed — {_u.split('/')[2]}", _usable(_u))
chk("and something that is not a link at all is refused", not _usable("not-a-url"))

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
