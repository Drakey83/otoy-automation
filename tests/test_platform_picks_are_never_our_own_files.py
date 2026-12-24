"""A platform pick never returns one of OUR OWN files — measured, not assumed.

THE NIGHT THIS EXISTS FOR (2026-08-23): the 25/75 roll was mathematically perfect
(5 local of 22 rolls, zero census LEAK lines) and the owner still counted ~10 of 25
cards showing "those same 10 local images" — because the picks were honest and the
LIBRARY was not: 24% of the site's whole Uploaded-files library (≈6,000 of 24,659)
are copies of media_upload/ files uploaded by weeks of past runs, and mid-run the
NEWEST files in the picker are exactly what a local-rolled model uploaded minutes
earlier (Kling picked "8.jpg" five minutes after another model uploaded it). A
platform pick that lands one of our own files is a local image on the owner's
screen no matter what the census calls it.

What this proves, offline and deterministically:
  1. the name predicate itself (boundaries: "14.png" never trips on "4.png");
  2. the picker-dialog JS refuses cards named like our files — and the SAME fixture
     with the exclusion disabled picks them, so the filter is proven load-bearing
     (mutation-proof, not a tautology);
  3. structural rings: both API URL sources carry the pool filter and the
     known-bad-rejects/unknown-passes metadata semantics (the 2026-08-23 regression
     where a missing duration field silently emptied the whole library), the schema
     net tries the second platform door before any local file and reports its local
     landings to the census, and the ghost-prefill net is wired in.
"""

import asyncio
import io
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


import oa_platform_picks as U      # the picks live here since E5       # noqa: E402
import oa_upload as U_mech         # only for reset_slot_record cleanup # noqa: E402
from oa_media_pools import is_local_pool_name, local_pool_names         # noqa: E402

# ── 1. the predicate ────────────────────────────────────────────────────────
names = local_pool_names()
chk("the pool-name set is real and non-trivial", len(names) > 50, f"only {len(names)}")
chk("a real pool file is recognised ('4.png')", is_local_pool_name('4.png'))
chk("  case-insensitively ('4.PNG')", is_local_pool_name('4.PNG'))
chk("  and inside a URL ('https://r2.example/x/4.png?sig=1')",
    is_local_pool_name('https://r2.example/x/4.png?sig=1'))
chk("a stranger's file is NOT ('zz_not_ours_99.png')",
    not is_local_pool_name('zz_not_ours_99.png'))
# BOUNDARY SAFETY, ASKED AGAINST THE STEM — because the test is now matching stems, and the
# old wording could no longer tell the two failures apart. The site hands our uploads back
# under a new extension and a size suffix ("44.jpg" → "44_1024x1024.png"), so a match on the
# whole filename almost never fired and the library kept serving the same fifty pictures back
# as "platform" picks. Matching the stem is the cure; the risk it introduces is a stem
# swallowing a longer name, and THAT is what these check.
_stem_of_14 = '14.jpg' in names          # our pool is numbered, so this is why '14.png' hits
chk("'14.png' is ours only because '14.jpg' is", is_local_pool_name('14.png') == _stem_of_14,
    "if 14.jpg left the pool this must stop matching")
chk("a longer number is NOT ours ('148.png')",
    not is_local_pool_name('148.png') or '148.jpg' in names,
    "the right-hand boundary — '14' must not swallow '148'")
chk("nor is a name that merely starts with a pool stem ('1080p_clip.mp4')",
    not is_local_pool_name('1080p_clip.mp4'))
chk("nor one that merely contains one ('9lives_poster.jpg')",
    not is_local_pool_name('9lives_poster.jpg'))
chk("nor '35mm_film_grain.png'", not is_local_pool_name('35mm_film_grain.png'))
chk("but a real re-encode IS ('4_1024x1024.png')", is_local_pool_name('4_1024x1024.png'),
    "this is the exact shape the site renames our uploads to, and the whole reason for stems")

# ── 2. the picker dialog refuses our files (and the mutation is caught) ────
OURS, LEGIT = "4.png", "otoy_studio_image_sunset_over_a_calm_bay_2026.webp"
PANEL = f"""
<!doctype html><html><body>
  <div role="dialog" style="width:600px;height:400px">
    <div role="tab">Uploaded Files</div>
    <button aria-label="Select {OURS}" style="width:120px;height:90px"></button>
    <button aria-label="Select {LEGIT}" style="width:120px;height:90px"></button>
  </div>
</body></html>
"""
ONLY_OURS = f"""
<!doctype html><html><body>
  <div role="dialog" style="width:600px;height:400px">
    <div role="tab">Uploaded Files</div>
    <button aria-label="Select {OURS}" style="width:120px;height:90px"></button>
  </div>
</body></html>
"""


async def drive():
    from playwright.async_api import async_playwright
    pool = sorted(local_pool_names())
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        await page.set_content(PANEL)
        picked = set()
        for _ in range(20):
            got = await page.evaluate(U._PICK_MEDIA_ITEM_JS,
                                      {"recentKeys": [], "mediaType": None,
                                       "maxSec": None, "poolNames": pool})
            if got:
                picked.add(got["key"] if isinstance(got, dict) else got)
        chk("20 draws from a mixed panel never pick our file",
            picked and all(OURS not in k for k in picked), f"picked={sorted(picked)}")
        chk("  and DO pick the legitimate card", any(LEGIT[:20] in k for k in picked),
            f"picked={sorted(picked)} — the filter must exclude ours, not everything")

        # MUTATION: the same panel with the exclusion off picks our file within 20
        # draws (P(miss) = 0.5^20) — proves the filter above did the work.
        loose = set()
        for _ in range(20):
            got = await page.evaluate(U._PICK_MEDIA_ITEM_JS,
                                      {"recentKeys": [], "mediaType": None,
                                       "maxSec": None, "poolNames": []})
            if got:
                loose.add(got["key"] if isinstance(got, dict) else got)
        chk("with the exclusion disabled the same panel picks it (mutation caught)",
            any(OURS in k for k in loose), f"picked={sorted(loose)}")

        await page.set_content(ONLY_OURS)
        got = await page.evaluate(U._PICK_MEDIA_ITEM_JS,
                                  {"recentKeys": [], "mediaType": None,
                                   "maxSec": None, "poolNames": pool})
        chk("a panel holding ONLY our files returns null (caller moves to the URL door)",
            not got, f"returned {got!r}")
        await browser.close()


asyncio.run(drive())

# ── 3. structural rings on the source itself ───────────────────────────────
src = io.open(os.path.join(BASE, 'oa_platform_picks.py'), encoding='utf-8').read()
# ONE BODY NOW, WHICH IS STRONGER THAN TWO COPIES AGREEING. These used to count each rule
# twice, because uploaded-files and generated-media were fifty near-identical lines apiece.
# That duplication is not a tidiness point: the recently-picked rule in one copy compared
# against a list the OTHER copy wrote in a different shape, so neither could see the other's
# picks and the same image came back seven times in one page of history.
chk("there is one library filter, not two copies",
    src.count("_RANDOM_LIBRARY_ROW_JS") == 2,          # the definition and its one use
    "two copies is how a rule gets fixed in one of them")
chk("  and both libraries go through it",
    src.count("await _a_random_row_from(page,") == 2
    and "'/api/account/files'" in src and "'/api/account/generations'" in src)
chk("  which filters by our pool stems", "pool.some(p => stem === p ||" in src)
chk("  passed once, from the Python side", src.count('"pool": sorted(local_pool_stems())') == 1)
# STEMS, NOT WHOLE NAMES, and stripped on the Python side so the grid filter and the Python
# predicate cannot disagree about what counts as one of ours. The library returns our uploads
# renamed, so the whole-name form this used to assert almost never matched anything.
chk("the picker call passes the pool STEMS",
    '"poolNames": sorted(local_pool_stems())' in src)
chk("  and the stripping is not repeated in the JavaScript",
    "replace(/\\.[a-z0-9]+$/" not in src,
    "two places deciding what a stem is, is how they drift")
chk("unknown duration PASSES the min filter (the library-emptying regression)",
    src.count("m.duration && m.duration < minSec") == 1
    and "(m.duration || 0) < minSec" not in src)
chk("unknown extension PASSES the format filter",
    src.count("e && e.length < 6 && !exts.includes(e)") == 1)
chk("the schema net tries the keyless URL door before any local file",
    "note_landing(mtype, 'platform', 'keyless url')" in src)
chk("the schema net's local landings reach the census",
    "'schema-net local'" in src and "'schema-net pool routing'" in src)
chk("upload_image's local branch reaches the census",
    src.count("note_landing('image', 'curated' if needs_specific_pool else 'local'") == 1)
chk("the ghost-prefill net exists and is wired twice into the schema net",
    "async def _replace_ghost_prefill" in src
    and src.count("await _replace_ghost_prefill(page)") == 2)
chk("platform dialog picks write the slot record (all three types)",
    src.count("record_slot_upload(0, 'image')") == 2   # the picker + the URL-after-empty door
    and src.count("record_slot_upload(0, 'video')") == 1
    and src.count("record_slot_upload(0, 'audio')") == 1)

# ── 4. picks are remembered ACROSS runs, and both routes consult the memory ─
import json                                                             # noqa: E402
import tempfile                                                         # noqa: E402
_tmp = os.path.join(tempfile.gettempdir(), 'recent_picks_probe.json')
U._RECENT_PICKS_FILE = _tmp
U._RECENT_PICKS_CACHE = None
if os.path.exists(_tmp):
    os.remove(_tmp)
U._remember_pick('otoy_studio_image_alpha.webp')
U._remember_pick('Select A contemporary close-up editorial')
U._RECENT_PICKS_CACHE = None   # force a re-read from disk — the next-run situation
# NORMALISED ON THE WAY IN AND OUT. The dialog route stores a button's label and the API
# route a bare file name; until they were reduced to one shape, each route's picks were
# invisible to the other's filter.
chk("a pick is remembered across a process restart, in one shape",
    U._recent_picks() == ['otoy_studio_image_alpha.webp',
                          'a contemporary close-up editorial'],
    repr(U._recent_picks()))
for i in range(400):
    U._remember_pick(f'filler_{i}.png')
chk("the memory is capped so nothing is banned forever",
    len(U._recent_picks()) == U._RECENT_PICKS_KEEP
    and 'otoy_studio_image_alpha.webp' not in U._recent_picks(),
    f"{len(U._recent_picks())} entries")
os.remove(_tmp)

chk("both API sources receive and filter the cross-run memory",
    src.count('"rec": _recent_picks()') == 1
    and "skip.has(keyOf(nm))" in src,
    "one shared body, so both libraries get the memory or neither does")
chk("the dialog merges the memory into its skip list and remembers its clicks",
    "recent = list(recent) + _recent_picks()" in src
    and src.count("_remember_pick(key_str)") == 1)
chk("the URL route remembers its picks across runs",
    "_remember_pick(got['name'])" in src)
# THE DESCENT GOT DEEPER, on the owner's decision of 31 August. Ten page-loads is not deep
# against fifteen thousand generations: a run's newest items are its OWN output, so one result
# sat near the top of the grid for every model after it and the same picture kept coming back.
# The delivery split is untouched — clicks are still the majority, still the customer path.
chk("clicks are the majority (the owner's option 3)",
    "_PLATFORM_DELIVERY_WEIGHTS = [7, 3]" in src)
chk("  and the descent reaches past the newest few hundred",
    "_DESCENT_MAX_STEPS = 40" in src and "random.random() ** 0.5" in src,
    "sqrt-weighted, because a uniform depth still over-samples the top however high the "
    "ceiling goes")
chk("  and is bounded by a clock as well as a step count",
    "_DESCENT_BUDGET_S" in src and "_time.monotonic() > _until" in src,
    "the cost lands on every browse — a slow grid must not turn one pick into a minute")
chk("both tab loops draw the weighted tab and WAIT for its grid",
    src.count("page.evaluate(_TAB_HAS_CONTENT_JS)") == 2
    and "for tab in (\"Uploaded Files\", \"Generated Media\"):" not in src)

# ── 5. THE DESCENT reaches files a top-window click never could ────────────
# A stand-in infinite loader, the exact shape of the site's picker grid: 30 cards
# up front, 30 more appended every time the scroller reaches its bottom, up to 300.
# The old picker jumped around inside whatever was loaded and so could never leave
# the first 30 (the same-card-7-times click log). The descent scrolls to the bottom
# a random number of times, waiting for each new page, like the human the owner
# says it should behave like — so across a handful of picks it MUST land past 30.
LOADER = """
<!doctype html><html><body>
  <div role="dialog" style="width:640px;height:420px">
    <div role="tab">Generated Media</div>
    <div id="scroller" style="height:360px;overflow-y:auto">
      <div id="grid"></div>
    </div>
  </div>
  <script>
    let n = 0;
    function addPage() {
      const g = document.getElementById('grid');
      for (let i = 0; i < 30 && n < 300; i++, n++) {
        const b = document.createElement('button');
        b.setAttribute('aria-label', 'Select gen_' + n + '.webp');
        b.style.cssText = 'display:block;width:120px;height:60px';
        b.innerHTML = '<img width="40" height="40">';
        const my = n;
        b.onclick = () => { window.__clicked = my; };
        g.appendChild(b);
      }
    }
    addPage();
    const sc = document.getElementById('scroller');
    sc.addEventListener('scroll', () => {
      if (sc.scrollTop + sc.clientHeight >= sc.scrollHeight - 4) addPage();
    });
  </script>
</body></html>
"""


async def drive_descent():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        deepest = -1
        for _ in range(8):
            # A FRESH PAGE each time: set_content after a real mouse click does not
            # re-run the loader script (the old window state even survives), so a
            # reused page reads as an empty panel from the second pick onward.
            page = await browser.new_page()
            await page.set_content(LOADER)
            clicked = await U._click_random_item(page, media_type=None)
            got = await page.evaluate("() => window.__clicked")
            await page.close()
            if clicked and isinstance(got, (int, float)):
                deepest = max(deepest, int(got))
        chk("the descent reaches past the initial window (card index > 30 in 8 picks)",
            deepest > 30, f"deepest card reached: {deepest} of 300 — the pick is still "
            "trapped in the first loaded page")
        print(f"        (deepest card clicked across 8 picks: #{deepest} of 300)")
        await browser.close()


asyncio.run(drive_descent())

# ── 6. THE GHOST GATE at Create time — the site's remembered file never ships ──
# The site re-inserts a form's last file at unpredictable moments and it SURVIVES the x
# ("clicked but thumbnail persists", 2026-08-24 — three of that run's thirteen local-image
# cards). The gate reads the ghost signature straight off the form (a preview while our own
# record says we filled nothing) and REPLACES it through the split door instead of trying
# to clear it. Proven here with the door faked to a recorder.
GHOST_PAGE = """
<!doctype html><html><body>
  <div class="field">
    <div class="generation-field-label">Image</div>
    <div><input type="file" accept=".jpg,.jpeg,.png,.gif,.webp" style="width:1px;height:1px">
         <img width="80" height="80"><button>View Uploaded File</button></div>
  </div>
</body></html>
"""
# A VIDEO slot showing a poster <img> and a View-Uploaded button for OUR OWN video — the
# state that fooled the net on Sonilo v1.1 (2026-08-24): it filled an image URL over the
# video and the site answered "Invalid content type: image/png. Expected: video/". Only a
# slot that ACCEPTS images can host an image ghost.
VIDEO_POSTER_PAGE = """
<!doctype html><html><body>
  <div class="field">
    <div class="generation-field-label">Video File</div>
    <div><input type="file" accept=".mp4,.mov" style="width:1px;height:1px">
         <img width="80" height="80"><button>View Uploaded File</button></div>
  </div>
</body></html>
"""
CLEAN_PAGE = """
<!doctype html><html><body>
  <div class="field">
    <div class="generation-field-label">Image</div>
    <div><input type="file" accept=".jpg,.jpeg,.png,.gif,.webp" style="width:1px;height:1px"></div>
  </div>
</body></html>
"""


async def drive_ghost():
    from playwright.async_api import async_playwright
    door_calls = []

    async def fake_door(page, idx, image_slots_on_form=1):
        door_calls.append(idx)
        return True

    async def stuck_clear(page, mtype='image'):
        return False                        # the x that never takes

    _real_door = U.fill_image_slot_with_the_split
    _real_clear = U._clear_media_slot
    U.fill_image_slot_with_the_split = fake_door
    U._clear_media_slot = stuck_clear
    try:
        from oa_current_model import RUN as _RUN
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            _RUN.model_name = 'Ghost Gate Model'
            U_mech.reset_slot_record()

            await page.set_content(GHOST_PAGE)
            got = await U._replace_ghost_prefill(page)
            chk("a ghost preview with no recorded fill is REPLACED through the door",
                got is True and door_calls == [0], repr(door_calls))

            # we DID fill this model → the gate must not touch the form
            door_calls.clear()
            U.record_slot_upload(0, 'image')
            got = await U._replace_ghost_prefill(page)
            chk("  but a file WE placed is never touched", got is False and not door_calls)

            # no preview at all → nothing to do
            U_mech.reset_slot_record()
            await page.set_content(CLEAN_PAGE)
            got = await U._replace_ghost_prefill(page)
            chk("  and an empty form is left alone", got is False and not door_calls)

            # a VIDEO slot's poster is OUR video, not an image ghost (Sonilo v1.1)
            U_mech.reset_slot_record()
            door_calls.clear()
            await page.set_content(VIDEO_POSTER_PAGE)
            got = await U._replace_ghost_prefill(page)
            chk("  and a video slot's poster is never mistaken for an image ghost",
                got is False and not door_calls,
                "an image URL over a video slot is exactly the Sonilo failure")
            await browser.close()
    finally:
        U.fill_image_slot_with_the_split = _real_door
        U._clear_media_slot = _real_clear
        U_mech.reset_slot_record()


asyncio.run(drive_ghost())
src2 = io.open(os.path.join(BASE, 'otoy_automation.py'), encoding='utf-8').read()
chk("the ghost gate stands immediately before the first Create press",
    'if await _replace_ghost_prefill(page):' in src2
    and 'caller="first_press"' in src2
    and src2.index('if await _replace_ghost_prefill(page):')
    < src2.index('caller="first_press"'))

# ── 7. ONE PICK PER BATCH PER RUN + the retired-content gate ────────────────
# Four models in one run wore the same golden portrait: the generated library holds
# huge same-prompt batches, and uniform randomness hits a big batch proportionally
# ("these images should not all be using images that are all from the same batch",
# 2026-08-24). A generated name embeds its prompt; the stem identifies the batch.
sA = U._pick_stem('otoy_studio_image_Golden_haloed_portrait_of_a_bearded_man_2026-08-20T01-02-03.jpg')
sB = U._pick_stem('otoy_studio_image_Golden_haloed_portrait_of_a_bearded_man_2026-08-21T09-08-07.jpg')
sC = U._pick_stem('Select Golden haloed portrait of a bearded man')
chk("batch-mates share one stem, name or label", bool(sA) and sA == sB and sA == sC,
    repr((sA, sB, sC)))
chk("a UUID name yields no stem (nothing to over-ban)",
    U._pick_stem('a93cd7ea-21c7-4e6a-b7f0-647fc8632ed0') is None
    or len(U._pick_stem('a93cd7ea-21c7-4e6a-b7f0-647fc8632ed0') or '') >= 12)
chk("both pick routes record their stem",
    src.count("note_pick_stem(got['name'])") == 1
    and src.count("note_pick_stem(key_str)") == 1)
chk("the URL redraw loop refuses a used stem and retired content",
    "_stem in _PICK_STEMS_THIS_RUN" in src and "_PICK_LOOKS_RETIRED_JS" in src
    and "retired pool" in src)
chk("the dialog receives the used stems (soft filter, same shape as skipRecent)",
    '"usedStems": sorted(_PICK_STEMS_THIS_RUN)' in src
    and "freshBatch" in src)
# The gate lives in its own leaf since 2026-09-10 (A24); the pick loop imports it.
gate_src = io.open(os.path.join(BASE, "oa_retired_pictures.py"), encoding="utf-8").read()
chk("the retired-ten fingerprints load from the parked folder",
    "_replaced_images_2026-08-24" in gate_src and "def _retired_image_hashes" in gate_src
    and "_retired_image_hashes()" in src)

print()
print("A LIBRARY LINK IS A SIGNED LINK, AND A SIGNATURE HAS A CLOCK ON IT")
# Measured 2026-08-25: every download_url the site's library hands out is presigned with
# X-Amz-Expires=259200 (72h) and X-Amz-Date is when the ASSET WAS MADE, not when we asked.
# The library spans months, so most URL-mode picks were already dead: 21 of 31 real links
# in this app's own records were past the window, and the site answered "Can not access
# file" nine times in one run. The expiry is written in the URL, so this costs no network.
import asyncio as _aio3                                                 # noqa: E402


async def _judge(urls):
    from playwright.async_api import async_playwright
    async with async_playwright() as _pw:
        _b = await _pw.chromium.launch(headless=True)
        _pg = await _b.new_page()
        _js = "(us) => {" + U._STILL_SIGNED_JS + " return us.map(u => STILL_SIGNED(u)); }"
        _out = await _pg.evaluate(_js, urls)
        await _b.close()
        return _out


def _signed(hours_ago):
    _t = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(hours=hours_ago)
    return ("https://r2.example.com/otoy/x.png?X-Amz-Date="
            + _t.strftime("%Y%m%dT%H%M%SZ") + "&X-Amz-Expires=259200")


import datetime as _dt                                                  # noqa: E402
_verdicts = _aio3.run(_judge([
    _signed(1), _signed(70), _signed(73), _signed(2813),
    "https://raw.githubusercontent.com/org/repo/pool.png",
    "https://example.com/thing.mp4?token=abc",
]))
chk("a link signed an hour ago is kept", _verdicts[0] is True)
chk("  and one with two hours left is still kept", _verdicts[1] is True,
    "the window is 72h; rejecting a live link would throw away the library")
chk("a link an hour PAST its window is rejected", _verdicts[2] is False,
    "this is the one the site answers 'Can not access file' to")
chk("  and a four-month-old one certainly is", _verdicts[3] is False,
    "eleven of fourteen picks in the last run were this shape")
chk("a link with no signature at all is never judged", _verdicts[4] is True,
    "our own hosted pools and the schema's own examples carry no expiry — unknown passes, "
    "exactly like the duration rule beside it")
chk("  nor is an unrelated query string", _verdicts[5] is True)
chk("the library filter asks the question",
    src.count("if (!STILL_SIGNED(u)) return false;") == 1,
    "uploaded files and generated media share one body, so this covers both")

print()
print("A SIGNED LINK CAN STILL POINT AT A DELETED FILE")
# The freshness gate reads the clock in the URL and cannot see a deletion, so a pick well
# inside its window can still 404 — "URL returned 404: Not Found", Pixverse v5 (Effects),
# 2026-08-26, with the gate already in force. One ranged request answers it. Driven against
# a stand-in page whose request client returns whatever this test says.


class _FakeRequest:
    def __init__(self, status):
        self._status = status
        self.asked = []

    async def get(self, url, **kw):
        self.asked.append((url, kw))

        class _R:
            status = self._status
        return _R()


class _FakePage:
    def __init__(self, status):
        self.request = _FakeRequest(status)


_alive = asyncio.run(U._the_file_is_really_there(_FakePage(206), "https://x/y.png"))
_gone = asyncio.run(U._the_file_is_really_there(_FakePage(404), "https://x/y.png"))
_okc = asyncio.run(U._the_file_is_really_there(_FakePage(200), "https://x/y.png"))
chk("a file that answers 206 is kept", _alive is True)
chk("  and one that answers 200 is kept", _okc is True)
chk("a file that answers 404 is rejected", _gone is False,
    "this is the exact status behind 'URL returned 404: Not Found'")


class _AngryPage:
    class request:
        @staticmethod
        async def get(url, **kw):
            raise RuntimeError("network hiccup")


chk("  and a probe that cannot answer does NOT reject the pick",
    asyncio.run(U._the_file_is_really_there(_AngryPage(), "https://x/y.png")) is True,
    "unknown passes: a flaky probe that rejected would empty the library on every hiccup")
chk("the pick loop asks before handing a URL over",
    "_the_file_is_really_there(page, got['url'])" in src,
    "a probe nothing calls is a comment")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
