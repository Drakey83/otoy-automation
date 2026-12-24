"""A general model's image comes from the site's picker 75% of the time — and stays that way.

THE RULE IS OLD; THIS SUITE EXISTS BECAUSE IT DIED WITHOUT A SOUND ON THE DEFAULT PATH. The
odds live in upload_image_from_platform, which some hand-written profiles still call — but the
DEFAULT per-model slot filler (_fill_slots_by_accept), the path most models actually take,
picked a local file directly with no roll. So the odds read perfectly in the source, a handful
of profiled models even used them, and 100% of a seventeen-model run's images still came from
media_upload/images. Reported by the owner, twice, the second time with the folder and the
queue side by side: "there is no mistake that you are getting 100% of your uploaded image
files from media_upload/images" — after having been assured it worked, by someone reading the
odds in the source instead of running the path the models take.

So this suite checks three different kinds of thing, because each catches a different way the
split can die:

  1. THE DOOR'S OWN BEHAVIOUR, driven four hundred times with the halves stubbed — the odds
     are real, and every gate (specific pool, forced-local, multi-slot form) holds.
  2. THE LIVE PATH GOES THROUGH THE DOOR — the per-model slot filler, which is what actually
     feeds models their images, calls it. A door nobody walks through is upload_image again.
  3. NOBODY PICKS A GENERAL IMAGE AROUND IT — the direct local-pick sites that remain are the
     ones with a written reason (failsafes, masks, frame pairs, specific pools).
"""

import asyncio
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


import oa_platform_picks as U      # the split lives here since E5     # noqa: E402
from oa_current_model import RUN                                       # noqa: E402

print("1) THE DOOR ROLLS REAL ODDS, AND EVERY GATE HOLDS")
calls = {"platform": 0, "local": 0}


async def fake_platform(page, _tried_local=False, aim=None):
    calls["platform"] += 1
    return True


async def fake_smart(page, idx, path):
    calls["local"] += 1
    return True


_real = (U._pick_image_from_platform, U._pick_local_media, U._upload_image_smart,
         U.record_slot_upload)
U._pick_image_from_platform = fake_platform
U._pick_local_media = lambda *a, **k: os.path.join(BASE, "media_upload", "images")  # any string
U._upload_image_smart = fake_smart
U.record_slot_upload = lambda *a, **k: None
_real_model = RUN.model_name
try:
    RUN.model_name = "FLUX 3 (Keyframes)"          # general pool — verified live 2026-08-21
    async def drive(n, slots):
        # ONE ROLL PER MODEL now (2026-08-22, the owner counts MODELS): each iteration
        # is a distinct model name so the shares below still measure the dice, and the
        # keyword the pool router reads survives the suffix.
        base = RUN.model_name
        try:
            for _i in range(n):
                RUN.model_name = f"{base} v{_i}"
                U._MODEL_MEDIA_ROLL.pop(RUN.model_name, None)
                await U.fill_image_slot_with_the_split(None, 0, image_slots_on_form=slots)
        finally:
            RUN.model_name = base
    calls.update(platform=0, local=0)
    asyncio.run(drive(400, 1))
    share = calls["platform"] / 400
    chk("general single-slot: platform share is the rule, not a token (%.0f%%)" % (share * 100),
        0.65 <= share <= 0.85,
        "%r — 400 rolls at 75%% land between 65%% and 85%% every practical time; outside that "
        "band the odds are not what the rule says" % calls)
    chk("  and the local quarter still happens", calls["local"] > 0,
        "0 local of 400 — the split has flipped into 100%% platform, the same bug mirrored")

    calls.update(platform=0, local=0)
    asyncio.run(drive(100, 2))
    chk("a multi-image form with NO aimable Browse button never gambles (%d platform)"
        % calls["platform"], calls["platform"] == 0,
        "with no page to ask (and so no slot-owned Browse button found), a pick cannot be "
        "aimed at slot #idx — a keyframes pick could land in the wrong frame")

    RUN.model_name = "HeyGen Avatar 4"             # routed to the face pool
    calls.update(platform=0, local=0)
    asyncio.run(drive(100, 1))
    chk("a specific-pool model stays 100%% local (%d platform)" % calls["platform"],
        calls["platform"] == 0,
        "a random platform pick cannot guarantee a usable face, which is the whole reason "
        "specific pools exist")

    RUN.model_name = "FLUX 3 (Keyframes)"
    _real_forces = U._model_forces_local
    U._model_forces_local = lambda name: True
    try:
        calls.update(platform=0, local=0)
        asyncio.run(drive(100, 1))
        chk("a model that rejected platform formats stays 100%% local (%d platform)"
            % calls["platform"], calls["platform"] == 0)
    finally:
        U._model_forces_local = _real_forces

    print()
    print("1b) A MULTI-IMAGE FORM WITH AN AIMABLE BROWSE BUTTON ROLLS TOO — 2026-08-22")
    # Nearly every modern I2V form carries an optional end-frame slot, so the old
    # slots==1 refusal silently kept a whole 20-model queue local. When the slot's
    # own widget has a Browse button, the door aims the picker at it.
    _real_aim = U._browse_button_for_slot

    async def fake_aim(page, idx):
        return {"x": 10, "y": 20}

    aims_seen = []

    async def fake_platform_aimed(page, _tried_local=False, aim=None):
        calls["platform"] += 1
        aims_seen.append(aim)
        return True

    U._browse_button_for_slot = fake_aim
    U._pick_image_from_platform = fake_platform_aimed
    try:
        calls.update(platform=0, local=0)
        asyncio.run(drive(200, 2))
        share = calls["platform"] / 200
        chk("two-slot form with an aimable Browse: platform share is the rule (%.0f%%)"
            % (share * 100), 0.62 <= share <= 0.88, calls)
        chk("  and every platform pick carried the aim", aims_seen and
            all(a == {"x": 10, "y": 20} for a in aims_seen),
            "%r — an unaimed pick on a multi-image form can land in the wrong slot"
            % aims_seen[:3])
    finally:
        U._browse_button_for_slot = _real_aim
        U._pick_image_from_platform = fake_platform

    print()
    print("1c) NO BROWSE BUTTON IS STILL NOT A LOCAL SENTENCE — the URL-mode platform pick")
    # Owner, 2026-08-22: "the rule should be 25/75" / "local should be a fall back" — a slot
    # whose widget offers no Browse button gets its platform pick through the field's own
    # Use-URL toggle with a file from the account's storage, and only THEN local.
    async def no_aim(page, idx):
        return None

    url_fills = {"n": 0}

    async def fake_url_fill(page, idx, media_type='image'):
        url_fills["n"] += 1
        return True

    _real_urlfill = U._fill_slot_from_platform_via_url
    U._browse_button_for_slot = no_aim
    U._fill_slot_from_platform_via_url = fake_url_fill
    try:
        calls.update(platform=0, local=0)
        asyncio.run(drive(200, 2))
        share = url_fills["n"] / 200
        chk("no-Browse two-slot form: URL-mode platform share is the rule (%.0f%%)"
            % (share * 100), 0.62 <= share <= 0.88,
            "%r url fills of 200 — a widget without a Browse button must still honour the "
            "75, through Use-URL" % url_fills)
        chk("  and the picker dialog was never gambled on unaimed", calls["platform"] == 0,
            calls)
    finally:
        U._browse_button_for_slot = _real_aim
        U._fill_slot_from_platform_via_url = _real_urlfill
        url_fills["n"] = 0

    print()
    print("2) A FAILED PICKER STILL FILLS THE SLOT — the split must never cost a model its image")
    async def broken_platform(page, _tried_local=False, aim=None):
        calls["platform"] += 1
        return False
    U._pick_image_from_platform = broken_platform
    calls.update(platform=0, local=0)
    got = asyncio.run(U.fill_image_slot_with_the_split(None, 0, image_slots_on_form=1))
    # force enough tries that at least one takes the platform branch
    for _ in range(20):
        asyncio.run(U.fill_image_slot_with_the_split(None, 0, image_slots_on_form=1))
    chk("every fill still succeeds", got is True and calls["local"] >= 1,
        str(calls) + " — a picker with nothing in it must fall back, not leave Create disabled")
    print()
    print("2b) A DIALOG PICK THAT NEVER LANDED IS NOT A FILL — the FLF-family bug, 2026-08-24")
    # On a two-same-slot form an AIMED picker pick reported success from a GLOBAL "a preview
    # appeared somewhere" signal while ITS slot stayed empty; the Create-fallback sweep then
    # papered over it with a pool file, and when it didn't, the run died "Could not click
    # Create ... no reason". The door now asks the per-slot emptiness signal about THAT slot
    # before counting a dialog pick. Mutation-proven both ways: verifier says NO → the door
    # must move to its next route; verifier says YES → the dialog pick stands alone.
    async def confident_platform(page, _tried_local=False, aim=None):
        calls["platform"] += 1
        return True                                    # the global signal lied
    url_route = {"n": 0}
    async def rec_url(page, idx, media_type='image'):
        url_route["n"] += 1
        return True
    _real_verify = U._the_slot_actually_took_it
    _real_url2 = U._fill_slot_from_platform_via_url
    _real_weights = U._PLATFORM_DELIVERY_WEIGHTS
    U._pick_image_from_platform = confident_platform
    U._fill_slot_from_platform_via_url = rec_url
    U._PLATFORM_DELIVERY_WEIGHTS = [1, 0]              # dialog always drawn first
    try:
        RUN.model_name = "FLUX 3 (Keyframes) verify-no"
        U._MODEL_MEDIA_ROLL[RUN.model_name] = 'platform'
        async def says_no(page, idx):
            return False
        U._the_slot_actually_took_it = says_no
        calls.update(platform=0, local=0); url_route["n"] = 0
        got = asyncio.run(U.fill_image_slot_with_the_split(None, 0, image_slots_on_form=1))
        chk("a dialog pick the slot never took is demoted to the URL route",
            got is True and calls["platform"] == 1 and url_route["n"] == 1,
            "%r url=%r — the door believed the global signal over the slot's own state, "
            "which is the exact FLF 'Could not click Create' shape" % (calls, url_route))

        RUN.model_name = "FLUX 3 (Keyframes) verify-yes"
        U._MODEL_MEDIA_ROLL[RUN.model_name] = 'platform'
        async def says_yes(page, idx):
            return True
        U._the_slot_actually_took_it = says_yes
        calls.update(platform=0, local=0); url_route["n"] = 0
        got = asyncio.run(U.fill_image_slot_with_the_split(None, 0, image_slots_on_form=1))
        chk("  and a verified dialog pick stands alone (no second route)",
            got is True and calls["platform"] == 1 and url_route["n"] == 0
            and calls["local"] == 0, "%r url=%r" % (calls, url_route))
    finally:
        U._the_slot_actually_took_it = _real_verify
        U._fill_slot_from_platform_via_url = _real_url2
        U._PLATFORM_DELIVERY_WEIGHTS = _real_weights
finally:
    (U._pick_image_from_platform, U._pick_local_media, U._upload_image_smart,
     U.record_slot_upload) = _real
    RUN.model_name = _real_model

print()
print("3) THE LIVE PATH WALKS THROUGH THE DOOR")
profiles = io.open(os.path.join(BASE, "oa_profiles.py"), encoding="utf-8").read()
# AS FAR AS THE NEXT TOP-LEVEL DEFINITION, not a fixed number of characters: a 4000-char
# window ended mid-function the day the video and audio doors joined the loop above the image
# one, and a correctly wired filler read as unwired.
i = profiles.index("def _fill_slots_by_accept")
sect = profiles[i:profiles.index("\nasync def ", i + 10)]
chk("the per-model slot filler calls the door for image slots",
    "fill_image_slot_with_the_split(" in sect,
    "this filler is what actually feeds models their images — around the door it is "
    "media_upload/images, 100%, every card")
chk("  counting the form's image slots from ALL slots, not just the empty ones",
    "all_typed" in sect[:sect.index("fill_image_slot_with_the_split")],
    "counting empties says 1 when the form has two and one is already filled — and then the "
    "picker gambles on a multi-image form")
chk("the platform half is the extracted picker, not a copy",
    "return await _pick_image_from_platform(page, _tried_local=_tried_local)"
    in io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read(),
    "two copies of the picker flow would drift within a week")

print()
print("4) AND THE DOOR IS REALLY WALKED THROUGH — driven, not read")
# The source check above survives `if False and fill_image_slot_with_the_split(...)` — the
# text is still there while the call is dead. So the filler is DRIVEN with a fake page and
# the door has to actually ring.
import oa_profiles as P                                                # noqa: E402


class FakePage:
    async def evaluate(self, js, *a):
        # one empty image slot, exactly what the filler asks the page for
        return [{"type": "image", "idx": 0, "empty": True}]

    async def wait_for_timeout(self, ms):
        return None


rang = {"n": 0}


async def door_recorder(page, idx, image_slots_on_form=1):
    rang["n"] += 1
    return True


_real_door = P.fill_image_slot_with_the_split
_prev_model = RUN.model_name
P.fill_image_slot_with_the_split = door_recorder
try:
    RUN.model_name = "FLUX 3 (Keyframes)"
    got = asyncio.run(P._fill_slots_by_accept(FakePage()))
    chk("the filler rang the door for its image slot", rang["n"] == 1,
        "%r — the call is present in the source and dead at runtime, which is exactly how "
        "the split died the first time" % rang)
    chk("  and reported the slot filled", got is True)
finally:
    P.fill_image_slot_with_the_split = _real_door
    RUN.model_name = _prev_model

print()
print("5) VIDEO AND AUDIO HAVE THEIR OWN DOORS — same disease, found the same day")
# Their odds functions were already whole, so a single-slot form delegates outright; the door
# refuses multi-slot forms (the picker aims by type and cannot hit slot #idx among several).
rang_v = {"n": 0}
rang_a = {"n": 0}


async def rec_v(page, clear_existing=True):
    rang_v["n"] += 1
    return True


async def rec_a(page, clear_existing=True):
    rang_a["n"] += 1
    return True


_real_v, _real_a = U.select_video_from_platform, U.select_audio_from_platform
_real_rec = U.record_slot_upload
U.select_video_from_platform, U.select_audio_from_platform = rec_v, rec_a
U.record_slot_upload = lambda *a, **k: None
try:
    got = asyncio.run(U.fill_video_slot_with_the_split(None, 0, video_slots_on_form=1))
    chk("a single video slot delegates to the odds function", got is True and rang_v["n"] == 1)
    got = asyncio.run(U.fill_video_slot_with_the_split(None, 0, video_slots_on_form=2))
    chk("  and a two-video form refuses (%d extra rings)" % (rang_v["n"] - 1),
        got is False and rang_v["n"] == 1,
        "the picker cannot aim between two video slots")
    got = asyncio.run(U.fill_audio_slot_with_the_split(None, 0, audio_slots_on_form=1))
    chk("a single audio slot delegates to the odds function", got is True and rang_a["n"] == 1)
finally:
    U.select_video_from_platform, U.select_audio_from_platform = _real_v, _real_a
    U.record_slot_upload = _real_rec

print()
print("6) AND THE FILLER RINGS ALL THREE DOORS — driven, per type")
rang3 = {"image": 0, "video": 0, "audio": 0}


class FakePage3:
    def __init__(self, mtype):
        self._m = mtype

    async def evaluate(self, js, *a):
        return [{"type": self._m, "idx": 0, "empty": True}]

    async def wait_for_timeout(self, ms):
        return None


async def door_i(page, idx, image_slots_on_form=1):
    rang3["image"] += 1
    return True


async def door_v(page, idx, video_slots_on_form=1):
    rang3["video"] += 1
    return True


async def door_a(page, idx, audio_slots_on_form=1):
    rang3["audio"] += 1
    return True


_realP = (P.fill_image_slot_with_the_split, P.fill_video_slot_with_the_split,
          P.fill_audio_slot_with_the_split)
P.fill_image_slot_with_the_split = door_i
P.fill_video_slot_with_the_split = door_v
P.fill_audio_slot_with_the_split = door_a
try:
    RUN.model_name = "FLUX 3 (Keyframes)"
    for mtype in ("image", "video", "audio"):
        asyncio.run(P._fill_slots_by_accept(FakePage3(mtype)))
        chk("the filler rang the %s door" % mtype, rang3[mtype] == 1,
            "%r — present in the source and dead at runtime is how the image half died" % rang3)
finally:
    (P.fill_image_slot_with_the_split, P.fill_video_slot_with_the_split,
     P.fill_audio_slot_with_the_split) = _realP

print()
print("6b) ONE MODEL, ONE ROLL — the unit the owner counts")
# "12 of the 25 models used local images" is a per-MODEL count, and per-slot dice with
# two passes make ~44% of model cards show a pool file even at a perfect 75/25. The
# roll is per model per run now: every slot, retry and edit pass agrees with the first.
U._MODEL_MEDIA_ROLL.clear()
_prev = RUN.model_name
RUN.model_name = "One Roll Model"
first = U.the_models_media_roll()
chk("the second ask agrees with the first",
    all(U.the_models_media_roll() == first for _ in range(50)),
    "a re-roll mid-run is how one model shows both sources across its passes")
RUN.model_name = _prev
U._MODEL_MEDIA_ROLL.clear()
import random as _r
outcomes = []
for _i in range(400):
    RUN.model_name = f"Dice Model {_i}"
    outcomes.append(U.the_models_media_roll())
RUN.model_name = _prev
share = outcomes.count("platform") / 400
chk("across 400 models the dice are still 75/25 (%.0f%% platform)" % (share * 100),
    0.65 <= share <= 0.85, share)
U._MODEL_MEDIA_ROLL.clear()

print()
print("7) A COLD PICKER DIALOG IS WAITED FOR, NOT DECLARED EMPTY — 2026-08-22")
# Measured live: a fresh dialog shows its first tile ~0.3-0.6s after opening, and two picks
# in a 20-model run fired before that, read "no items found in panel" and silently fell back
# local. This drives _click_random_item against a page whose tiles only "render" after the
# tiles-visible probe has been polled a few times — if the cold-open wait is removed, the
# pick runs immediately, finds nothing, and this fails.


class ColdPage:
    def __init__(self):
        self.tile_polls = 0
        self.clicks = []
        self.mouse = self

    async def evaluate(self, js, *a):
        if js is U._MEDIA_TILES_VISIBLE_JS:
            self.tile_polls += 1
            return self.tile_polls >= 3          # tiles appear on the third look
        if "getBoundingClientRect" in js and not a:
            return None                          # no panel geometry → skip the scroll dance
        # the pick itself: items exist only once the tiles had time to render
        if self.tile_polls >= 3:
            return {"key": "Select 4.png", "x": 5, "y": 6}
        return None

    async def wait_for_timeout(self, ms):
        return None

    async def click(self, x, y):
        self.clicks.append((x, y))


cold = ColdPage()
got = asyncio.run(U._click_random_item(cold, media_type="image"))
chk("the pick waits out a cold dialog instead of reporting no items",
    got is True and cold.tile_polls >= 3,
    "clicked=%r after %d tile polls — firing before the list renders is how two of the "
    "run's platform rolls became local uploads" % (got, cold.tile_polls))

print()
print("8) THE FORCE-LOCAL LATCH: PROVENANCE-GATED AND MORTAL — 2026-08-22")
# 16 models stood permanently latched 'always local', several against errors like
# "Stop requested" and "something went wrong on our end" — recorded with no proof a
# platform pick was even involved, and with no way to ever clear. The latch now
# requires platform provenance and expires after a week.
import time as _time                                                    # noqa: E402
import oa_learning as L                                                 # noqa: E402

chk("a latch with no timestamp (the poisoned era) expires on sight",
    not L._force_local_still_stands({"force_local": True}),
    "every pre-2026-08-22 latch was recorded without provenance; honouring them keeps "
    "16 models silently local forever")
chk("  a fresh latch stands",
    L._force_local_still_stands({"force_local": True, "force_local_at": _time.time()}))
chk("  an eight-day-old latch has expired",
    not L._force_local_still_stands({"force_local": True,
                                     "force_local_at": _time.time() - 8 * 24 * 3600}),
    "a latch that never expires can never be retested")

_fmt_err = "The file you uploaded isn't in a supported format. Please use JPG or PNG."
L.reset_upload_sources()
_h = L.record_failure({}, "Split Probe Model", _fmt_err, False)
chk("a format error with NO platform pick involved does not latch",
    not (_h.get("Split Probe Model") or {}).get("force_local"),
    "%r — banning the picker over one of OUR OWN pool files fixes nothing and costs the "
    "model its 75%% for a week" % (_h.get("Split Probe Model"),))
L._FORCE_LOCAL_MODELS.discard("Split Probe Model")

L.note_upload_source("image", "platform")
_h = L.record_failure({}, "Split Probe Model", _fmt_err, False)
_entry = _h.get("Split Probe Model") or {}
chk("the same error AFTER a platform pick latches — with a timestamp",
    _entry.get("force_local") is True and bool(_entry.get("force_local_at")),
    _entry)
chk("  and records why", "format" in str(_entry.get("force_local_because", "")).lower(),
    _entry.get("force_local_because"))
L._FORCE_LOCAL_MODELS.discard("Split Probe Model")
L.reset_upload_sources()

print()
print("8b) A URL-FIELD REJECTION ADAPTS THE ENVELOPE — IT DOES NOT RETREAT TO LOCAL")
# Kling v3 [Pro] Turbo, live 2026-08-22: "We couldn't process your file. Please ensure
# the link is a valid HTTPS URL or a Data URI" against an R2 link three other models
# accepted the same hour. The owner's rule: a failure adapts the mechanism, it never
# quietly becomes local ("models will be gated into just using local files which is
# NOT what i want").
L.reset_upload_sources()
L.note_upload_source("image", "platform")
_h = L.record_failure({}, "URL Probe Model",
                      "We couldn't process your file. Please ensure the link is a valid "
                      "HTTPS URL or a Data URI.", 0)
_e = _h.get("URL Probe Model") or {}
chk("the Data-URI ask is learned", _e.get("url_wants_data_uri") is True, _e)
chk("  and it is NOT a force-local", not _e.get("force_local"),
    "delivering base64 keeps the model platform-sourced; latching it local is the "
    "exact quiet retreat the owner forbade")
chk("  and the delivery predicate reads it",
    "URL Probe Model" in L._URL_WANTS_DATA_URI_MODELS)
L._URL_WANTS_DATA_URI_MODELS.discard("URL Probe Model")
L.reset_upload_sources()

print()
print("9) THE SCHEMA SAFETY NET ROLLS BEFORE IT REACHES FOR THE POOLS")
# Source-shape check, bounded by the print the run log showed these models taking:
# Gemini Omni Flash (both), Kling v3 [Pro] Turbo and Pixverse v5 were all filled by
# this net, local-first by construction. The roll must sit between that print and the
# first local attempt, and the label path must respect a door fill.
up_src = io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
# ASCII anchor on purpose: the anchor-resolution suite reads anchors byte-wise and a
# non-ASCII arrow in one turned to mojibake there, failing the whole board.
i = up_src.index("required file input '{key}' still empty")
j = up_src.index("_upload_local_file_by_label", i)
net = up_src[i:j]
chk("the net routes a general slot of EVERY type to that type's door",
    all(d in net for d in ("fill_image_slot_with_the_split",
                           "fill_video_slot_with_the_split",
                           "fill_audio_slot_with_the_split")),
    "image-only was the 2026-08-22 leak: the dice read 20 platform to 4 local while the "
    "run landed 52%% platform, because every loss was a video or audio slot that never "
    "rolled at all")
chk("  and the roll is the shared per-model one, not a private copy",
    "the_models_media_roll()" in net)
chk("  an unreadable or refused slot still rolls, aimed by the field's own label",
    "_fill_media_url_via_toggle(page, key," in net and "_random_platform_url(page, mtype)" in net,
    "the crop-widget contradiction ('still empty' vs 'no empty slots') and a door that "
    "refuses a multi-slot form must both keep the dice — the owner: models would 'be "
    "gated into just using local files which is NOT what i want'")
chk("  and only a curated pool or a learned latch reaches local without rolling",
    "curated pool or learned latch" in net and "_general" in net,
    "any other silent local is the leak coming back")

print()
print("9b) THE URL-TOGGLE MATCHER SURVIVES THE SITE'S SINGULAR/PLURAL MISMATCH")
# The schema says image_urls; the site's own helper text says "image url". Requiring the
# literal word "urls" found nothing and lost two platform picks in one run.
_words_line = up_src[up_src.index("words = [w[:-1] if"):][:200]
chk("plural schema keys are stemmed before matching", "endswith('s')" in _words_line,
    _words_line[:80])

print()
print("10) EVERY PASS THAT PICKS A LOCAL FILE ANSWERS TO THE ONE ROLL — the full census")
# The owner: "why would you not test all of the different passes of automation to make
# sure they are all following the 25/75 logic rule that i demanded?" — because each pass
# was verified only as it was caught leaking. This is the systematic answer: every
# _pick_local_media call site in the engine is found, its enclosing function identified,
# and the function must either CONSULT the per-model roll or stand on this list with its
# reason written down. A new pass that picks local without classifying itself fails here.
import re as _re

EXEMPT = {
    # fallbacks that run only AFTER a platform attempt was made and failed — they rescue
    # a roll already spent on platform, they do not decide the split
    "_pick_image_from_platform": "internal fallbacks after the picker failed",
    "select_video_from_platform": "consults the roll first (go_local); later sites are its fallbacks",
    "select_audio_from_platform": "consults the roll first (go_local); later sites are its fallbacks",
    "upload_image_from_platform": "consults the roll first (go_local); second site is its fallback",
    "_local_file_because_the_picker_will_not_open": "runs only after the URL door also failed",
    "_empty_picker_last_resorts": "tries the platform URL door first; its local pick is the "
                                  "declared last resort and notes its landing as a fallback",
    "_confirm_the_slot_took_the_video": "re-attach of the SAME failed platform pick",
    "_open_the_picker_on_the_videos_tab": "platform-path internal fallback",
    "_pick_from_the_inline_picker": "platform-path internal fallback",
    # the door's own local half
    "fill_image_slot_with_the_split": "the door — the roll lives one line above",
    # curated / correctness paths that never roll, by the owner's own design
    "_fill_tryon_upload_images": "curated garment/tryon pairs",
    "_fill_mask_slots": "masks must match their base image — curated",
    "_verify_and_fix_file_types": "type-safety correction of a wrong file, not a source choice",
    "_populate_all_empty_file_slots": "last-resort correct-type failsafe before Create",
    "_finalize_form_against_create": "same last-resort failsafe, at the Create boundary",
    "_ensure_schema_file_inputs": "the net's local tail — its head consults the roll (section 9)",
    "profile_bria_bg_remove": "curated: needs a subject on clean background",
    "profile_hyper3d_rodin": "curated: multi-view 3D reference set",
    # pure utilities — they transform a path they are HANDED, they do not choose sources
    "image_at_exact_size": "sizing utility",
    # A DEMAND FOR EQUAL SIZES CANNOT BE MET BY A PLATFORM PICK. The site said two of
    # our files must share a size; the pool holds no matched pair at an arbitrary one,
    # so the pictures are MADE. Same reasoning as _fill_mask_slots above.
    "images_at_one_size": "the site demanded equal sizes — the pictures are made, not picked",
    "image_within_max_side": "sizing utility",
    "_upload_image_smart": "delivery mechanism — callers chose the source",
    "_upload_local_matching_slot": "delivery mechanism",
    "_upload_to_browse_button_nth": "delivery mechanism",
    "place_file_in_slot": "delivery mechanism",
    "_fill_slots_by_accept": "rings the three doors first (sections 3/6); these are their local halves",
}

unclassified = []
for fn in sorted(os.listdir(BASE)):
    if not (fn.startswith("oa_") and fn.endswith(".py")):
        continue
    body = io.open(os.path.join(BASE, fn), encoding="utf-8").read()
    func = "?"
    funcs_with_roll = set()
    cur = None
    for ln in body.splitlines():
        m = _re.match(r"(?:async )?def (\w+)", ln)
        if m:
            cur = m.group(1)
        if cur and ("the_models_media_roll()" in ln
                    or "_this_media_comes_from_our_own_folder(" in ln):
            funcs_with_roll.add(cur)
    cur = "?"
    for ln in body.splitlines():
        m = _re.match(r"(?:async )?def (\w+)", ln)
        if m:
            cur = m.group(1)
        if "_pick_local_media(" in ln and "def _pick_local_media" not in ln:
            if cur not in EXEMPT and cur not in funcs_with_roll:
                unclassified.append(f"{fn}::{cur}")
chk("every local-pick site consults the roll or stands declared (%d unclassified)"
    % len(unclassified), not unclassified,
    "%r — a pass that picks local without classifying itself is how the split kept "
    "dying one undiscovered path at a time" % unclassified[:6])
# and the three odds-bearing selectors must ACTUALLY consult it, not just be excused
up_body = io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
for fname in ("upload_image_from_platform", "select_video_from_platform",
              "select_audio_from_platform"):
    i0 = up_body.index(f"async def {fname}")
    seg = up_body[i0:i0 + 4000]
    # EITHER SPELLING COUNTS. The three selectors held one word-for-word copy each of
    # `needs_specific_pool or _model_forces_local(...) or the_models_media_roll() == 'local'`,
    # and three copies of one predicate is how a rule comes to disagree with itself. They call
    # the shared _this_media_comes_from_our_own_folder now, which consults the roll for them —
    # so a check that demands the literal call would be demanding the duplication back.
    _consults = ("the_models_media_roll()" in seg
                 or "_this_media_comes_from_our_own_folder(" in seg)
    chk("  %s consults the per-model roll" % fname, _consults,
        "excused as roll-consulting above, so it had better actually consult it")

print()
print("11. THE PER-RUN QUOTA — the count the owner sees stops being a coin flip")
# Fair dice at 25% deal 6-7 locals to a 25-model run every third night, and the owner
# counts per run ("still seeing 9 or 10 local images on this latest run", 2026-08-24).
# The quota caps local ROLLS at 25% of the queue exactly; the dice keep choosing WHICH.
import random as _rand                                                  # noqa: E402
U._MODEL_MEDIA_ROLL.clear()
U.set_local_roll_quota(25)
_max_seen = 0
for trial in range(30):                     # 30 fresh runs; none may exceed the cap
    U._MODEL_MEDIA_ROLL.clear()
    _rand.seed(trial)
    rolls = []
    for i in range(25):
        RUN.model_name = f"Quota Model {trial}-{i}"
        rolls.append(U.the_models_media_roll())
    _max_seen = max(_max_seen, rolls.count('local'))
chk("no 25-model run ever rolls more than 6 local (30 runs tried)", _max_seen <= 6,
    f"a run rolled {_max_seen} — the quota is not holding")
chk("  and the cap is a ceiling the dice can actually reach", _max_seen == 6,
    f"30 seeded runs peaked at {_max_seen}/25 — the quota may be squeezing below 25%")
# MUTATION-PROOF: with the quota unset the same dice CAN exceed the cap, so the
# assertion above is doing real work.
U._LOCAL_ROLL_QUOTA = None
_exceeded = False
for trial in range(30):
    U._MODEL_MEDIA_ROLL.clear()
    _rand.seed(trial)
    n_local = sum(1 for i in range(25)
                  if (RUN.__setattr__('model_name', f"Free Model {trial}-{i}") or
                      U.the_models_media_roll()) == 'local')
    if n_local > 6:
        _exceeded = True
        break
chk("  with the quota off the dice exceed it (mutation caught)", _exceeded)
U._MODEL_MEDIA_ROLL.clear()
chk("the engine sizes the quota to the real queue",
    "set_local_roll_quota(len(models))" in io.open(os.path.join(BASE, 'otoy_automation.py'),
                                                   encoding='utf-8').read())
_up_src = io.open(os.path.join(BASE, 'oa_platform_picks.py'), encoding='utf-8').read()
chk("the empty-picker fallback tries the URL door before any local file",
    "async def _empty_picker_last_resorts" in _up_src
    and _up_src.count("await _empty_picker_last_resorts(page)") == 2
    and "'url after empty picker'" in _up_src)
chk("the schema-phantom path consults the roll and the dialog before the pool",
    "uploaded = bool(await _pick_image_from_platform(page))" in _up_src)
chk("the pre-roll fillers act only on REAL pairs — one matched slot is not a try-on/frame form",
    # the try-on pair gate lives with the try-on filler, which STAYED in oa_upload at the E5 cut
    "if len(matched) < 2:" in io.open(os.path.join(BASE, 'oa_upload.py'), encoding='utf-8').read()
    and "_fi != _li" in io.open(os.path.join(BASE, 'oa_form_fillers.py'), encoding='utf-8').read(),
    "a lone 'start frame'/'person' match on a single-slot form used to swallow a pool image "
    "before the dice ever rolled — the owner's marked cards, mechanised")
chk("the human door comes first on the schema net (the owner's picking decision)",
    "like a customer would" in _up_src
    and _up_src.index("like a customer would")
    < _up_src.index("aiming the Use-URL toggle by the field's"))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
