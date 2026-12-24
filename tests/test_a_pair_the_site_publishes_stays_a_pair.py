"""Three rules that existed with nothing calling them, and the callers that now do.

Every one of these was already written down somewhere in this repo before the run that failed
for want of it. That is the defect this suite is really about — a rule with no caller reads
exactly like a rule that works.

1. A FILE SLOT WHOSE FORMAT NO POOL OF OURS HOLDS IS LEFT EMPTY.
   _schema_file_media_type learned that `speaker_voice_embedding_file_url` is not audio. The
   split door classifies a slot by the <input>'s own `accept` and never asked, so Qwen 3 TTS
   went on being handed an mp3: "Failed to load the speaker embedding. Please ensure the file
   is in safetensors format." The scan reports each slot's heading now, and the door asks.

2. THE SCHEMA'S NAME FOR A LIST AND THE SITE'S HEADING FOR IT ARE DIFFERENT WORDS.
   `image_urls` is headed "Image Files". The row filler demanded the heading start with the
   schema's name, found nothing, and reported `no group headed image urls` every attempt of
   every run — while the mismatch sat in a comment two modules away.

3. AN IMAGE AND A PROMPT THAT DESCRIBE EACH OTHER TRAVEL TOGETHER OR NOT AT ALL.
   Sam 3 (3d Objects) is given a word and a photograph and must find the word in it. Their
   published default prompt is "car" and their published image is `…_car.jpeg`; their example
   PROMPT is a sentence about a chair. Taking each half from the general reader gets the chair
   sentence and one of our own photographs — two mismatches at once.
"""

import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
failures = []

import oa_form_fillers as ff                                             # noqa: E402
import oa_media_pools as mp                                              # noqa: E402
import oa_model_knowledge as mk                                          # noqa: E402
import oa_profiles as prof                                               # noqa: E402

with open(os.path.join(BASE, "oa_form_fillers.py"), encoding="utf-8") as _fh:
    _FF_SOURCE = _fh.read()

print("1. A SLOT THE SCHEMA CALLS A NON-MEDIA FILE IS NOT FILLED")

# The two the site actually refused, and the three LoRA fields in the same class.
for model, label in (("Qwen 3 TTS : 0.6B (Speech)", "Speaker Voice Embedding File Url"),
                     ("Qwen 3 TTS : 1.7B (Speech)", "Speaker Voice Embedding File Url"),
                     ("Trellis v2 (LoRA)", "Texture Lora Url")):
    if not mk.the_slot_labelled_takes_no_media(model, label):
        failures.append(f"{model}'s {label!r} still reads as a media slot — this is the field "
                        f"the site refuses with 'ensure the file is in safetensors format'")
if not failures:
    print("   the safetensors slots on Qwen x2 and Trellis v2 (LoRA) are refused")

# AND THE REFUSAL IS NARROW. The first version of this predicate inferred the rule from
# "_schema_file_media_type returned None", and None has many causes: 788 ordinary fields —
# num_images, generate_audio, video_quality — came back as unfillable.
mk.schema_for("x")                      # force the store to load before it is walked
_store = mk._MODEL_SCHEMAS or {}
_refused = [(m, k) for m, s in _store.items() for k in ((s or {}).get("properties") or {})
            if mk.the_slot_labelled_takes_no_media(m, re.sub(r"_", " ", k).title())]
if len(_store) < 500:
    failures.append(f"only {len(_store)} schemas loaded — this sweep proves nothing about "
                    f"breadth, so treat it as broken rather than as passing")
elif len(_refused) > 12:
    failures.append(f"{len(_refused)} fields across the catalogue are being refused as "
                    f"non-media; it should be a handful. First few: {_refused[:6]}")
else:
    print(f"   and across {len(_store)} models only {len(_refused)} field(s) are refused")

# EVERY ORDINARY MEDIA FIELD STILL FILLS — the cost of a wrong True is a required upload
# skipped and Create left disabled, which is worse than the failure it is preventing.
for model, label in (("Bria - Fibo Edit v1.5", "Mask Url"),
                     ("Bria - Fibo Edit v1.5", "Image Urls"),
                     ("Sam 3 (3d Objects)", "Image Url"),
                     ("FLUX.1 Pro (Fill)", "Mask Url"),
                     ("Bria (Eraser)", "Mask Url"),
                     ("Krea v2 Trainer", "Images Data Url"),
                     ("Qwen 3 TTS : 0.6B (Speech)", "Voice")):
    if mk.the_slot_labelled_takes_no_media(model, label):
        failures.append(f"{model}'s {label!r} would now be LEFT EMPTY — a real input is being "
                        f"skipped, which disables Create rather than fixing anything")
else:
    print("   and ordinary image/mask/dataset slots are untouched, 'Voice' included")

# THE CALLER, NOT ONLY THE RULE — the whole point of the suite. The slot scan has to carry
# each slot's heading, or the door has nothing to ask about.
if "FIELD_NAME(" in prof._FILL_SLOTS_BY_ACCEPT_JS:
    failures.append("the slot scan's FIELD_NAME( marker never expanded — it will throw in the "
                    "page and the scan will return nothing at all")
elif "__otoyFieldName" not in prof._FILL_SLOTS_BY_ACCEPT_JS:
    failures.append("the slot scan does not read each slot's heading, so the split door "
                    "cannot ask the schema about it — the rule would have no caller again")
else:
    print("   and the slot scan carries each slot's heading, so the door can ask")

# ALL THREE WAYS IN, NOT ONE. The split door was taught to ask, Qwen was re-run, and it failed
# with the identical sentence — because a PLATFORM roll never goes through that door. A file
# reaches a slot three ways, and a rule that guards one of them is indistinguishable from a
# rule that works right up until the roll comes out the other way.
_WAYS_IN = (("oa_profiles.py", "the split door, which fills empty slots from the local pool"),
            ("oa_platform_picks.py", "the platform picker, which opens the site's own Browse"),
            ("oa_upload.py", "place_file_in_slot, the floor every local upload lands on"))
for _fname, _what in _WAYS_IN:
    with open(os.path.join(BASE, _fname), encoding="utf-8") as _fh:
        if "a_slot_no_file_of_ours_belongs_in" not in _fh.read():
            failures.append(f"{_fname} never asks whether the slot takes media — {_what} can "
                            f"still put a recording into a safetensors slot")
if not any(w[0] in f for f in failures for w in _WAYS_IN):
    print("   and all three ways a file reaches a slot ask before filling it")

# AND THE SHARED PREDICATE ANSWERS BOTH HALVES. The label half alone left Qwen failing for
# three runs, because the page gives that slot no heading to resolve.
if not mk.a_slot_no_file_of_ours_belongs_in("Qwen 3 TTS : 0.6B (Speech)"):
    failures.append("with no label at all, Qwen is not refused — the model-level half is the "
                    "one that fires on the real form, where the slot has no heading")
elif mk.a_slot_no_file_of_ours_belongs_in("FLUX.1 Pro (Fill)", "Mask Url"):
    failures.append("an ordinary mask model is refused by the shared predicate")
else:
    print("   and the shared predicate refuses Qwen with no label, ordinary models never")

print("2. A LIST IS FOUND BY THE HEADING THE SITE ACTUALLY USES")
# ASKED OF THE RULE ITSELF, NOT OF THE SOURCE TEXT AROUND IT. The first version of this
# section searched _FILL_ROWS_JS for a regex and for the old message, and a mutation that
# reduced the loop to the schema's own wording — the exact defect — passed it. A check that
# reads code instead of running it is the shape that goes blind.
for field, must in (("image_urls", "image files"),
                    ("mask_urls", "mask files"),
                    ("video_urls", "video files")):
    heads = mk.headings_a_list_field_may_carry(field)
    wordy = field.replace("_", " ")
    if not heads or heads[0] != wordy:
        failures.append(f"{field}: the schema's own wording {wordy!r} is no longer tried "
                        f"first — got {heads[:3]}")
    elif must not in heads:
        failures.append(f"{field}: {must!r} is not among the headings tried ({heads}); this is "
                        f"the wording the site actually uses and the run reported "
                        f"'no group headed {wordy}' because of it")
    elif heads.index(wordy) > heads.index(must):
        failures.append(f"{field}: a looser heading is tried before the exact one ({heads})")
if not any("headings" in f for f in failures):
    print("   image_urls / mask_urls / video_urls also try 'files', 'file', 'url' and the stem")

# AND THE ROW FILLER USES THEM — the rule needs a caller here exactly as in section 1.
#
# WHAT THESE TWO CANNOT SEE, stated rather than left to be discovered: they prove the list is
# built, passed, and read by name. They cannot prove the JS then iterates it correctly, because
# that needs a page — a mutation that keeps the words `args.headings` while breaking the
# expression around them survives this suite. The browser tier is where that is caught.
if "args.headings" not in ff._FILL_ROWS_JS:
    failures.append("the row filler does not read the heading list it is handed, so the rule "
                    "above has no caller and the site's own wording is never tried")
elif '"headings": headings_a_list_field_may_carry' not in _FF_SOURCE:
    failures.append("nothing passes a heading list to the row filler — it will fall back to "
                    "the schema's wording alone, which is the original defect")
else:
    print("   and the row filler is handed that list rather than deriving one of its own")

print("3. THE IMAGE AND THE PROMPT COME FROM THE SAME PLACE")
_img, _prompt = mk.the_pair_the_site_publishes("Sam 3 (3d Objects)")
if not _img or not _prompt:
    failures.append(f"Sam 3 publishes no usable pair any more: {_img!r} / {_prompt!r}")
else:
    # THE PROPERTY, NOT THE LITERAL. Asserting prompt == 'car' would pass for the wrong
    # reason the day the site changes its default, and fail for no reason the day it renames
    # the picture. What must hold is that the two halves describe each other.
    _stem = re.sub(r"[^a-z]+", " ", _img.rsplit("/", 1)[-1].lower())
    if _prompt.strip().lower() not in _stem.split():
        failures.append(f"the published prompt {_prompt.strip()[:40]!r} does not name anything "
                        f"in the published image ({_img.rsplit('/', 1)[-1]}) — the halves have "
                        f"drifted apart again, which is the whole defect")
    elif len(_prompt.split()) > 4:
        failures.append(f"the prompt half is a sentence ({_prompt[:50]!r}), not the object "
                        f"word this field asks for — the reader took `examples` over `default`")
    else:
        print(f"   Sam 3's pair agrees: {_prompt.strip()!r} names what is in "
              f"{_img.rsplit('/', 1)[-1]}")

# AND THE PAIR REACHES THE SLOT. A pair nothing puts on the form is the original defect.
_order = mp.the_order_to_try_urls_in(["https://pool/a.jpg", "https://pool/b.jpg"],
                                     "image", "Sam 3 (3d Objects)")
if not _order or _order[0] != _img:
    failures.append(f"the published image is not asked for first — got {(_order or [None])[0]}; "
                    f"the prompt would name an object in a picture we never sent")
elif len(_order) < 3:
    failures.append("promoting the published image emptied the pool behind it; a rotted link "
                    "would then leave nothing to draw, which this project's pools never do")
else:
    print("   and it is drawn first, with the whole pool still behind it")

# ...and only for models that need it.
_plain = mp.the_order_to_try_urls_in(["https://pool/a.jpg", "https://pool/b.jpg"],
                                     "image", "FLUX.1 Pro (Fill)")
if sorted(_plain) != ["https://pool/a.jpg", "https://pool/b.jpg"]:
    failures.append(f"an ordinary model's image pool was rewritten too: {_plain}")
else:
    print("   while an ordinary model's pool is untouched")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: the rules have callers, and the published pair stays a pair")
