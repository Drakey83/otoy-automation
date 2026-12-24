"""A media group the form keeps closed is opened before anything looks for a slot.

Nano Banana Lite (Edit), three attempts on 2026-10-02, in this order every time:

    open_file_browser: found 0 Browse button(s)
    image: the site's picker would not open — uploading 35.jpg from the pool instead
    _upload_local_file: no slot accepts 'image' — skipped (won't mis-target)
    !! an image was asked for and the slot is still empty
    fill_missing_required_groups: opening optional media group 'Image Files' — the form has
        no file slot at all, so there is nowhere to put anything
    ⚠️  submitting 'Nano Banana Lite (Edit)' WITHOUT an image

The opener was right and a step too late. Its own docstring says to call it BEFORE the upload
steps "so whatever appears gets picked up by them", and the generic profile does — but the
type handler that uploads the image runs before the generic profile is even considered, and the
shared call in the main flow sat after the handler. So the slot came into existence after the
only pass that would have filled it had already given up.

The opener is idempotent — a group with an item, or one marked neither Required nor media on a
form that has a slot, is left alone — so asking it first costs nothing on every other form.
This suite pins the ORDER, which is the whole fix, and that the later call still exists for the
groups a dedicated profile reveals.
"""
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
OPEN = "await _timed('fill_missing_required_groups', fill_missing_required_groups, page)"
FRAMES = "await _timed('_fill_paired_frame_images', _fill_paired_frame_images, page)"
HANDLER = "await _timed('handler', handler, page)"
GENERIC = "await _timed('profile_generic', profile_generic, page"

i_open, i_frames, i_handler, i_generic = (src.find(OPEN), src.find(FRAMES), src.find(HANDLER),
                                           src.find(GENERIC))
print("1. THE ORDER IN THE MAIN FLOW")
chk("the opener is called", i_open > 0)
chk("the paired-frame fill, the handler and the generic profile are where they were",
    min(i_frames, i_handler, i_generic) > 0)
chk("the opener runs before the paired-frame fill", 0 < i_open < i_frames,
    "the first upload pass runs before the group exists, which is the reported failure")
chk("  and before the type handler", 0 < i_open < i_handler)
chk("  and before the generic profile", 0 < i_open < i_generic)
chk("the later call is still there, for the groups a dedicated profile reveals",
    src.count(OPEN) >= 2, f"found {src.count(OPEN)}")

print()
print("2. AND THE OPENER STILL OPENS A CLOSED MEDIA GROUP ON A MODEL THAT TAKES MEDIA IN")
prof = io.open(os.path.join(BASE, "oa_profiles.py"), encoding="utf-8").read()
chk("the optional-media branch is intact", "opening optional media group" in prof)
chk("  and it asks the one name for the types that take media in",
    "if RUN.model_type not in MEDIA_IN_TYPES:" in prof)
chk("  and I2I is one of them (Nano Banana Lite (Edit) is I2I)",
    "MEDIA_IN_TYPES = ('I2I'," in prof)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
