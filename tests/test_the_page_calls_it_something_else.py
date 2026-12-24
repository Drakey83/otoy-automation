"""The heading on the page is not always the title in the schema. Match on what the page says.

THE DEFECT, seen live on 2026-08-29. Bria - Fibo Edit v1.5 was refused with

    "A reference image is required: pass image_url, or image_urls with 1-4 images"

and the repair worked perfectly right up to the last step:

    self-heal: the site says 'image_urls' is also needed and its schema offers
    '["https://…126_1.jpg", "https://…126_2.jpg"]', but no control named 'image urls'
    is on this form

Four times, on a form that had the control the whole time. The schema titles that field
"Image Urls"; the page heads it "Image Files", because on the page it is an upload slot. The
same mismatch is why three separate models in that run submitted with the warning "WITHOUT an
image — it was asked for and could not be supplied": Fibo Gen, Fibo Edit and Recraft v4 (Style)
all have an `image_urls` the page calls "Image Files".

THE TWO HALVES WERE ALREADY JOINABLE. Discovery captures every tooltip off the live page as
{label, help}, and the help text IS that field's schema description. So the description is the
key that turns a schema field into the heading the page shows — for every model at once, with no
list of special cases and nothing hardcoded.

AND A WRONG LABEL IS WORSE THAN NO LABEL, which is the part that needs guarding. The captured
tooltip is TRUNCATED to what the bubble displayed, so Hunyuan3d v2 (Multi-view)'s four view
images all begin "URL of the … view image (PNG/JPEG/W…". Matching each description to the first
tooltip sharing its prefix mapped `back_image_url` to "Front Image File" — which would not fail
loudly, it would quietly upload the back view into the front slot and generate something wrong
from inputs that all look filled. A pair therefore survives only if it is unambiguous in BOTH
directions, and everything else falls back to the published title exactly as before.
"""
import atexit
import io
import json
import os
import shutil
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

# The app's own schema cache is not this suite's scratch space — _apply_loaded_schemas WRITES
# what it is handed to model_schemas.json. Same guard as the sibling suites.
_CACHE = os.path.join(BASE, "model_schemas.json")
_BACKUP = _CACHE + ".pagelabel-backup"
if os.path.exists(_CACHE):
    shutil.copy2(_CACHE, _BACKUP)


@atexit.register
def _put_the_cache_back():
    try:
        if os.path.exists(_BACKUP):
            shutil.copy2(_BACKUP, _CACHE)
            os.remove(_BACKUP)
    except OSError:
        pass


ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_model_knowledge as mk  # noqa: E402

# A throwaway catalogue, so this never depends on what has been discovered on this machine.
_FAKE = os.path.join(BASE, "_pagelabel_catalogue.json")
CATALOGUE = {"models": [
    {"name": "Probe Edit", "help_tooltips": [
        # Truncated exactly the way discovery stores them.
        {"label": "Image Files", "help": "1-4 reference images (files or URLs). "},
        {"label": "Mask File", "help": "Mask (file or URL) marking the region "},
        {"label": "Seed", "help": "Random seed for reproducibility."},
    ]},
    {"name": "Probe Views", "help_tooltips": [
        # The collision: four views, all cut at the same point.
        {"label": "Front Image File", "help": "URL of the view image (PNG/JPEG/W"},
        {"label": "Back Image File", "help": "URL of the view image (PNG/JPEG/W"},
        {"label": "Prompt", "help": "The text prompt describing what you want to generate"},
    ]},
]}
SCHEMAS = {
    "Probe Edit": {"properties": {
        "image_urls": {"title": "Image Urls",
                       "description": "1-4 reference images (files or URLs). Order is "
                                      "significant: resolved against them in order."},
        "mask_url": {"title": "Mask Url",
                     "description": "Mask (file or URL) marking the region to regenerate."},
        "seed": {"title": "Seed", "description": "Random seed for reproducibility."},
    }},
    "Probe Views": {"properties": {
        "front_image_url": {"title": "Front Image Url",
                            "description": "URL of the view image (PNG/JPEG/WebP, up to 20MB)."},
        "back_image_url": {"title": "Back Image Url",
                           "description": "URL of the view image (PNG/JPEG/WebP, up to 20MB)."},
        "prompt": {"title": "Prompt",
                   "description": "The text prompt describing what you want to generate"},
    }},
}
with io.open(_FAKE, "w", encoding="utf-8") as fh:
    json.dump(CATALOGUE, fh)
atexit.register(lambda: os.path.exists(_FAKE) and os.remove(_FAKE))

mk._env_cfg.models_file_path = lambda *a, **k: _FAKE
mk._apply_loaded_schemas(SCHEMAS)
mk._PAGE_LABELS = None
mk._PAGE_LABEL_BY_FIELD = {}

print("1) THE PAGE'S OWN HEADING WINS OVER THE SCHEMA TITLE")
chk("the reported one: image_urls is 'Image Files', not 'Image Urls'",
    mk.the_label_the_site_shows_for("Probe Edit", "image_urls") == "Image Files",
    f"got {mk.the_label_the_site_shows_for('Probe Edit', 'image_urls')!r}")
chk("  and a truncated tooltip still matches its full description",
    mk.the_label_the_site_shows_for("Probe Edit", "mask_url") == "Mask File",
    f"got {mk.the_label_the_site_shows_for('Probe Edit', 'mask_url')!r}")
chk("where the two agree, nothing changes",
    mk.the_label_the_site_shows_for("Probe Edit", "seed") == "Seed")

print("\n2) AMBIGUITY IS REFUSED, NOT GUESSED — the check that matters most")
_views = mk._page_labels_for_model("Probe Views")
chk("neither colliding view is given a label at all",
    "front_image_url" not in _views and "back_image_url" not in _views,
    f"got {_views}")
chk("  so back_image_url falls back to its own title, never the front slot's",
    mk.the_label_the_site_shows_for("Probe Views", "back_image_url") == "Back Image Url",
    f"got {mk.the_label_the_site_shows_for('Probe Views', 'back_image_url')!r}")
chk("  while an unambiguous field on the same model is unaffected",
    mk.the_label_the_site_shows_for("Probe Views", "prompt") == "Prompt")

print("\n3) A DESCRIPTION TOO GENERIC TO IDENTIFY ANYTHING IS NOT USED")
# "Random seed for reproducibility." is on hundreds of models verbatim; short strings like it
# must not become a matching key, or one model's heading lands on another's field.
chk("the identifying-length floor exists and is meaningful",
    mk._ENOUGH_TO_IDENTIFY >= 20, f"floor is {mk._ENOUGH_TO_IDENTIFY}")
mk._PAGE_LABEL_BY_FIELD = {}
mk._apply_loaded_schemas({"Probe Short": {"properties": {
    "x": {"title": "X", "description": "A colour."}}}})
mk._PAGE_LABELS = None
chk("a field with a two-word description matches nothing",
    mk.the_label_the_site_shows_for("Probe Short", "x") == "X")

print("\n4) NOTHING AT ALL FROM DISCOVERY MEANS THE OLD BEHAVIOUR, EXACTLY")
mk._env_cfg.models_file_path = lambda *a, **k: os.path.join(BASE, "_no_such_catalogue.json")
mk._PAGE_LABELS = None
mk._PAGE_LABEL_BY_FIELD = {}
mk._apply_loaded_schemas(SCHEMAS)
chk("with no catalogue, the published title is returned",
    mk.the_label_the_site_shows_for("Probe Edit", "image_urls") == "Image Urls",
    "a missing catalogue must never blank a label")

print("\n5) AGAINST THE REAL CATALOGUE AND THE REAL SCHEMAS")
_live_cat = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation",
                         "models_discovered_dev.json")
_live_sch = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation",
                         "model_schemas.json")
if os.path.exists(_live_cat) and os.path.exists(_live_sch):
    mk._env_cfg.models_file_path = lambda *a, **k: _live_cat
    mk._PAGE_LABELS = None
    mk._PAGE_LABEL_BY_FIELD = {}
    with io.open(_live_sch, encoding="utf-8") as fh:
        mk._apply_loaded_schemas(json.load(fh))
    _got = mk.the_label_the_site_shows_for("Bria - Fibo Edit v1.5", "image_urls")
    chk(f"Bria - Fibo Edit v1.5's image_urls reads as {_got!r}", _got == "Image Files",
        "this is the exact lookup that failed four times in the run of 29 August")
    # No label may ever be claimed by two fields of the same model.
    _collisions = []
    for _name in mk.all_schemas():
        _seen = {}
        for _f, _l in mk._page_labels_for_model(_name).items():
            _seen.setdefault(_l, []).append(_f)
        _collisions += [(_name, _l, _fs) for _l, _fs in _seen.items() if len(_fs) > 1]
    chk(f"no label is shared by two fields anywhere in the catalogue ({len(_collisions)})",
        not _collisions, f"{_collisions[:3]}")
else:
    print("  SKIP  no installed catalogue/schemas to read")

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
