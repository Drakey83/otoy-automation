"""A rule from a sibling variant's schema is not this form's — and nothing hunts for it.

THE SITE PUBLISHES ONE INPUT SCHEMA PER DISPLAY NAME, and the catalogue holds 310 rows across
143 display names that are shared by two or more categories (measured 2026-10-02). For every
one of them the schema can describe only one variant. XAI - Grok Imagine (Edit) has an [I2I]
form and a [V2V] form; the schema is the [I2I] one and says "image_url is required". On
2026-09-28 the [V2V] run inherited it:

    [schema] this model requires 1x image and we have not filled image ourselves
    [schema] required file input 'image_url' still empty → uploading image
    [schema] 'image_url': the form shows no slot and no Use-URL field for it — the schema
             disagrees with the form (see OPEN_DEFECTS); trying the picker dialog before
             anything local
    image: the picker would not open — took a random file from the site's own library
           through the field's URL mode instead
    FAIL  Invalid content type: image/png. Expected: video/

Seventy-five live rows carry a required file of a kind their own form has no slot for. Two
rules now hold, and this suite holds both:

  1. KNOWLEDGE (oa_model_knowledge): a variant can say whether its schema may be a sibling's,
     and what kinds of slot discovery actually saw on its own form. An empty answer to the
     second means UNKNOWN — discovery saw no slots, or an "Add another" group it cannot see —
     and is never read as "none".
  2. POLICY (oa_platform_picks): the required-file net drops a sibling's rule BEFORE it says
     "this model requires 1x image". The phantom branch — no empty slot, no URL box — still
     reaches for the picker, because a slot holding a leftover picture looks the same to the
     counter and must be uploaded over; what made that path dangerous is closed at the URL
     door (test_the_url_fill_lands_in_the_right_box.py).

Driven against a scratch catalogue, so the real one is never read for an assertion and a
renamed model cannot turn this suite red for the wrong reason.
"""
import json
import os
import re
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_model_knowledge as K  # noqa: E402

SCRATCH = tempfile.mkdtemp(prefix="otoy_sibling_rule_")
CATALOG = os.path.join(SCRATCH, "models_fixture.json")
json.dump({"models": [
    # The shared display name, two categories. Each form has ONE slot, of its own kind.
    {"name": "Fixture Edit", "platform_name": "Fixture Edit", "type": "I2I",
     "file_inputs": [{"label": "Image File", "accepts": ["image"], "required": True}]},
    {"name": "Fixture Edit [V2V]", "platform_name": "Fixture Edit", "type": "V2V",
     "file_inputs": [{"label": "Video File", "accepts": ["video"], "required": True}]},
    # Two rows, one display name, the SAME category: a duplicate scan, not a sibling.
    {"name": "Fixture Twin", "platform_name": "Fixture Twin", "type": "T2I", "file_inputs": []},
    {"name": "Fixture Twin (copy)", "platform_name": "Fixture Twin", "type": "T2I",
     "file_inputs": []},
    # A row on its own, and a row discovery saw no slots on at all.
    {"name": "Lone Model", "platform_name": "Lone Model", "type": "T2A",
     "file_inputs": [{"label": "Audio File", "accepts": ["audio"], "required": False}]},
    {"name": "Unscanned Model", "platform_name": "Unscanned Model", "type": "I2V",
     "file_inputs": []},
]}, open(CATALOG, "w", encoding="utf-8"))

print("1) the knowledge: whose schema is it, and what slots does THIS form have")
_real_path = K._env_cfg.models_file_path
K._env_cfg.models_file_path = lambda *a, **k: CATALOG
try:
    chk("a [V2V] row whose display name an [I2I] row shares may hold the sibling's schema",
        K.the_schema_may_belong_to_a_sibling("Fixture Edit [V2V]") is True)
    chk("  and the [I2I] row says the same of itself — the doubt is mutual",
        K.the_schema_may_belong_to_a_sibling("Fixture Edit") is True)
    chk("two rows of the SAME category sharing a name are not siblings",
        K.the_schema_may_belong_to_a_sibling("Fixture Twin") is False,
        "a duplicate scan is not a different form")
    chk("a row with its own display name has no sibling",
        K.the_schema_may_belong_to_a_sibling("Lone Model") is False)
    chk("a name the catalogue does not hold is not a sibling of anything",
        K.the_schema_may_belong_to_a_sibling("Nobody At All") is False)
    chk("the [V2V] form's slots are exactly {video}",
        K.file_kinds_the_catalogue_gives("Fixture Edit [V2V]") == {"video"},
        repr(K.file_kinds_the_catalogue_gives("Fixture Edit [V2V]")))
    chk("  and the [I2I] form's are exactly {image}",
        K.file_kinds_the_catalogue_gives("Fixture Edit") == {"image"})
    chk("a form discovery saw no slots on answers EMPTY — unknown, not none",
        K.file_kinds_the_catalogue_gives("Unscanned Model") == set())
    chk("an optional slot still counts as a slot the form has",
        K.file_kinds_the_catalogue_gives("Lone Model") == {"audio"})

    # THE ONE QUESTION THE NET ASKS, answered from the two above.
    _w = [("image", "image_url"), ("video", "video_url")]
    chk("the [V2V] row's required files: the image one is the sibling's, the video one its own",
        K.the_required_files_that_are_a_siblings("Fixture Edit [V2V]", _w)
        == [("image", "image_url")],
        repr(K.the_required_files_that_are_a_siblings("Fixture Edit [V2V]", _w)))
    chk("  a form discovery saw no slots on gives up NOTHING — unknown is not none",
        K.the_required_files_that_are_a_siblings("Unscanned Model", _w) == [],
        "an unscanned form would lose every one of its rules")
    chk("  a row with no sibling gives up nothing either, whatever it requires",
        K.the_required_files_that_are_a_siblings("Lone Model", _w) == [])
    chk("  and nothing required means nothing to drop",
        K.the_required_files_that_are_a_siblings("Fixture Edit [V2V]", []) == [])
finally:
    K._env_cfg.models_file_path = _real_path


print("\n2) the policy: the net drops a sibling's rule first, and a phantom is LEFT")
src = open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
# Comments are not code. A check that reads them has already been fooled six times in this
# project — a comment quoting the old behaviour satisfies a search for the new one.
code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("#"))

i_net = code.find("async def _ensure_schema_file_inputs(")
chk("the required-file net exists where this suite expects it", i_net > 0)
net = code[i_net:]
i_filter = net.find("the_required_files_that_are_a_siblings(RUN.model_name, wanted)")
i_count = net.find("_required_media_we_have_not_filled(wanted)")
chk("the net asks the knowledge module which required files are a sibling's",
    i_filter > 0, "the sibling filter is gone from _ensure_schema_file_inputs")
chk("  BEFORE it counts what the schema requires",
    0 < i_filter < i_count, f"filter at {i_filter}, count at {i_count}")
chk("  and drops exactly those from what it goes on to fill",
    re.search(r"wanted = \[p for p in wanted if p not in _siblings\]", net) is not None,
    "the sibling's files are named but still filled")

# THE PHANTOM BRANCH STILL REACHES FOR THE PICKER. A `continue` there was tried on
# 2026-10-02 and failed test_a_leftover_picture_is_not_a_filled_slot inside the hour: a slot
# holding a previous model's picture, with no Browse button, looks exactly like "no slot" to
# the counter, and the pick is what replaces the leftover. The sibling case never reaches the
# branch (dropped above), and the URL door now refuses a box of another kind — so the branch
# is safe to keep, and this holds that it was kept.
i_ph = net.find("the schema disagrees with the form")
i_elif = net.find("elif not uploaded:", i_ph)
chk("the phantom branch is where this suite expects it", i_ph > 0 and i_elif > i_ph)
branch = net[i_ph:i_elif]
chk("a phantom still reaches for the picker (a leftover picture must be replaced)",
    "_pick_image_from_platform" in branch and "continue" not in branch,
    "the branch skips the field — test_a_leftover_picture_is_not_a_filled_slot will say so")


print("\n3) for information — how wide the class is in the real catalogue right now")
try:
    data = K._env_cfg.read_catalog(_real_path())
    rows = [m for m in data.get("models", []) if not m.get("hidden")]
    by = {}
    for m in rows:
        by.setdefault(m.get("platform_name") or m.get("name"), set()).add(m.get("type"))
    shared = sum(1 for m in rows if len(by.get(m.get("platform_name") or m.get("name"), ())) > 1)
    print(f"  {shared} of {len(rows)} live rows share their display name with another category "
          f"(not asserted — the catalogue is the owner's data and it moves)")
except Exception as e:  # pragma: no cover — information only
    print(f"  (could not read the real catalogue: {e})")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
