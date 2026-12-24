"""A slot the model will have to drop is never filled in the first place.

Bytedance - Seed Audio v1.0, three attempts on 2026-10-02, the same four lines each time:

    image upload (file chooser + crop-OK) -> slot#0 ✓ stored
    slot#0 [image] filled through the split door
    both cannot be sent, and this model makes audio — keeping the audio and dropping the image
    WARNING: ... nothing here could clear 'Image URL' — the site will refuse this pairing

Everything after the first line was right. The schema says image_url "Cannot be combined with
audio references"; the model is text-to-speech; the pass before Create decided to drop the
image. But the image had gone in through the site's crop dialog, which moves the file out of
the <input> and leaves a preview with no remove control this project knows, so there was
nothing on the page the pass could clear. The site refused all three.

THE FIX IS UPSTREAM. The pair is known before the form is touched — published in the schema,
or learned on an earlier attempt — and so is which side the model keeps. So the one question
every fill path already asks of a slot ("does any file of ours belong here?") now also says no
to the side the model drops, and the pass before Create becomes the backstop it should have
been rather than the only line of defence.

WHICH SIDE A MODEL KEEPS is one table, read by the door and by the pass. Its INPUT kind when
its type names one — an [I2V] model is about its image — and otherwise the kind it MAKES. The
old rule in the pass alone was "what it makes", which told an [I2V] model to keep the VIDEO of
an image/video pair; the pair suite's own docstring had always said an [I2V] model keeps its
image, and now the code agrees with it.
"""
import asyncio
import io
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_model_knowledge as mk                                          # noqa: E402
import oa_selfheal as S                                                  # noqa: E402
from oa_current_model import RUN                                         # noqa: E402

SEED = "Bytedance - Seed Audio v1.0"

print("1. WHICH SIDE A MODEL KEEPS — its input kind when the type names one, else what it makes")
for t, want in [("T2A", "audio"), ("A2A", "audio"), ("I2V", "image"), ("I2I", "image"),
                ("I23D", "image"), ("V2V", "video"), ("T2V", "video"), ("T2I", "image"),
                ("XYZ", None)]:
    got = mk.the_kind_this_model_keeps(t)
    chk(f"{t!s:5s} keeps {want!r}", got == want, f"got {got!r}")

print()
print("2. SEED AUDIO, WHOSE SCHEMA PUBLISHES THE PAIR")
if not mk.schema_for(SEED):
    print("  SKIP  no schema for Seed Audio on this machine")
else:
    RUN.model_name, RUN.platform_name, RUN.model_type = SEED, SEED, "T2A"
    chk("a text-to-speech model drops the image", mk.the_kinds_this_model_drops(SEED) == {"image"},
        f"got {mk.the_kinds_this_model_drops(SEED)!r}")
    chk("  so 'Image File' is a slot no file of ours belongs in",
        mk.a_slot_no_file_of_ours_belongs_in(SEED, "Image File") is True)
    chk("  and 'Audio Files' is not", mk.a_slot_no_file_of_ours_belongs_in(SEED, "Audio Files") is False)
    chk("  and the model-level question is still no — the model does take media",
        mk.a_slot_no_file_of_ours_belongs_in(SEED) is False)
    # A type that keeps NEITHER side of an image/audio pair drops nothing: a guess would be
    # worse than the honest failure the site will name.
    RUN.model_type = "T2V"
    chk("a model that keeps neither side drops nothing", mk.the_kinds_this_model_drops(SEED) == set(),
        f"got {mk.the_kinds_this_model_drops(SEED)!r}")
    chk("  so the image slot is filled as before",
        mk.a_slot_no_file_of_ours_belongs_in(SEED, "Image File") is False)

print()
print("3. A PAIR LEARNED FROM A REFUSAL, ON A MODEL THAT KEEPS ITS IMAGE")
WAN = ("body: Value error, Cannot provide both image_url and video_url. Use image_url for "
       "first-frame-to-video, or video_url for video continuation.")
scratch = os.path.join(tempfile.gettempdir(), "otoy_losing_side_probe.json")
io.open(scratch, "w", encoding="utf-8").write("{}")
_rp, _rc, _rm = (mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS, mk._MODEL_CONSTRAINTS)
mk._learned_constraints_path = lambda: scratch
mk._LEARNED_CONSTRAINTS = None
mk._MODEL_CONSTRAINTS = None
try:
    RUN.model_name, RUN.platform_name, RUN.model_type = "Wan v2.7 [I2V]", "Wan v2.7", "I2V"
    asyncio.run(S._heal_two_fields_that_cannot_both_be_sent(None, WAN))
    mk._LEARNED_CONSTRAINTS = None
    mk._MODEL_CONSTRAINTS = None
    chk("the pair is learned", ("image_url", "video_url") in mk.fields_that_cannot_be_combined("Wan v2.7"))
    chk("an [I2V] model drops the video", mk.the_kinds_this_model_drops("Wan v2.7") == {"video"},
        f"got {mk.the_kinds_this_model_drops('Wan v2.7')!r}")
    chk("  so 'Video File' is refused", mk.a_slot_no_file_of_ours_belongs_in("Wan v2.7", "Video File") is True)
    chk("  and 'Image File' is filled", mk.a_slot_no_file_of_ours_belongs_in("Wan v2.7", "Image File") is False)
    chk("  and a heading that names no kind is left alone",
        mk.a_slot_no_file_of_ours_belongs_in("Wan v2.7", "Mask Url") is False)
finally:
    mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS = _rp, _rc
    mk._MODEL_CONSTRAINTS = _rm
    if os.path.exists(scratch):
        os.remove(scratch)

print()
print("4. THE PASS BEFORE CREATE READS THE SAME TABLE — two copies of this rule is how they drift")
_create = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("the pass asks the_kind_this_model_keeps()", "the_kind_this_model_keeps()" in _create)
chk("  and holds no table of its own", "_makes = {" not in _create)
_prof = io.open(os.path.join(BASE, "oa_profiles.py"), encoding="utf-8").read()
chk("the split door still asks the one question", "a_slot_no_file_of_ours_belongs_in(_mdl, s.get('name') or '')" in _prof)

print()
print("5. AND EVERY PATH THAT HOLDS A KIND AND NO HEADING ASKS THE KIND-BASED TWIN")
# The proving run of 2026-10-02 (19:48): the door refused Seed Audio's image slot by its
# heading, the URL-mode rescue put a library picture in anyway, the ghost-prefill pass took
# that picture for a leftover and uploaded a local one over it through the landing every
# local upload goes through. Three paths, each holding a kind and never asking.
RUN.model_name, RUN.platform_name, RUN.model_type = SEED, SEED, "T2A"
if mk.schema_for(SEED):
    chk("a picture is dropped by Seed Audio", mk.a_file_of_this_kind_is_dropped_by(SEED, "image") is True)
    chk("  a clip is not", mk.a_file_of_this_kind_is_dropped_by(SEED, "audio") is False)
    chk("  and no kind at all is not", mk.a_file_of_this_kind_is_dropped_by(SEED, None) is False)
_upload = io.open(os.path.join(BASE, "oa_upload.py"), encoding="utf-8").read()
_picks = io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
chk("the local-upload landing asks it with the slot's kind",
    "a_file_of_this_kind_is_dropped_by(RUN.platform_name or RUN.model_name, want)" in _upload)
chk("the chooser upload asks it too — it hands the file to the browser's dialog and never reaches the landing",
    "a_file_of_this_kind_is_dropped_by(RUN.platform_name or RUN.model_name, _kind_here)" in _upload)
chk("the URL-mode rescue asks it with its media type",
    "a_file_of_this_kind_is_dropped_by(RUN.platform_name or RUN.model_name, media_type)" in _picks)
chk("the ghost-prefill refill asks it before uploading over a leftover",
    "a_file_of_this_kind_is_dropped_by(RUN.platform_name or RUN.model_name, 'image')" in _picks)

print()
print("6. A SLOT LEFT EMPTY ON PURPOSE IS A DECISION, NOT A FAILED UPLOAD")
# Run 5 of 2026-10-02: every path left Seed Audio's image slot empty, the model passed, and
# the log still said "submitting WITHOUT an image — it could not be supplied" and "the site
# will refuse this pairing". Both lines were false, and a false line sends the next
# diagnosis the wrong way.
import contextlib
from oa_current_model import _records_a_failed_upload


@_records_a_failed_upload("an image")
async def _declined(page):
    return False


RUN.media_upload_failures.clear()
RUN.slots_left_empty_on_purpose.clear()
RUN.slots_left_empty_on_purpose.add("image")
_buf = io.StringIO()
with contextlib.redirect_stdout(_buf):
    asyncio.run(_declined(None))
chk("a withheld image is not recorded as a failed upload", RUN.media_upload_failures == [],
    repr(RUN.media_upload_failures))
chk("  and the log says it was on purpose", "left empty on purpose" in _buf.getvalue(),
    _buf.getvalue()[:120])
RUN.slots_left_empty_on_purpose.clear()
with contextlib.redirect_stdout(io.StringIO()):
    asyncio.run(_declined(None))
chk("a genuinely missing image still is", RUN.media_upload_failures == ["an image"],
    repr(RUN.media_upload_failures))
RUN.media_upload_failures.clear()
_create = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("the pass before Create says 'nothing to clear' for a side left empty on purpose, "
    "instead of predicting a refusal",
    "left empty on purpose and no slot " in _create and "holds one; nothing to clear" in _create)
# Run 6: the line above was in place and the WARNING printed anyway, because create-truth
# emptied the set one line before the pass read it. The door's decisions are per model and
# reset where RUN is reset; nothing in the pre-Create phase may wipe them.
chk("  and create-truth does not wipe the door's decisions before the pass reads them",
    "RUN.slots_left_empty_on_purpose = set()" not in _create,
    "the set is emptied inside oa_create, so the pass and part B read nothing the door decided")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
