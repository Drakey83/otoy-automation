"""A value quoted in an error message is not a value that will work.

The site refused Recraft v4 (Style) with "...please ensure it is a valid UUID version 4", and
that sentence carries the specimen UUID every such sentence carries. The options reader, which
is right to harvest values out of the site's own prose and does so usefully all over the
catalogue, filed it:

    "Recraft v4 (Style)":        {"style": {"accepts": ["123e4567-e89b-12d3-a456-426614174000"]}}
    "Recraft v4 (Vector : Style)": {"style": {"accepts": ["123e4567-e89b-12d3-a456-426614174000"]}}

Both were on disk, learned, and would have been submitted from then on. That UUID is not a
style on this account and never will be, so the lesson guaranteed the same refusal forever —
the exact opposite of what learning is for.

The distinction is one the code already draws for a different purpose: a field whose value must
NAME SOMETHING THAT ALREADY EXISTS cannot be satisfied by any value read out of prose. For
those fields, and only those, an accepts list is dropped.

WHAT MUST SURVIVE is the ordinary case: "Please ensure it's a simple text string, like 'blue'
or 'warm tones'" (Bria - Fibo Gen v1.5) offers two values that really do work, and a rule that
threw those away to be safe would cost more than it saved.
"""
import json
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_model_knowledge as MK                                          # noqa: E402

print("THE FIELD IS RECOGNISED THROUGH THE NAME THE FORM USES, NOT THE SCHEMA'S")
# The two sides never match: the schema says style_id, the form heads it "Style". A rule that
# demanded they match would never fire, which is indistinguishable from not existing.
f = MK._field_must_name_something_that_exists
chk("'style' matches Recraft's style_id", f("Recraft v4 (Style)", "style") is True)
chk("  and so does the fuller heading", f("Recraft v4 (Style)", "Style ID") is True)

print("\nAND ORDINARY FIELDS ARE LEFT ALONE")
chk("a prompt is not a reference", f("Recraft v4 (Style)", "prompt") is False)
chk("Bria's colour scheme is not a reference", f("Bria - Fibo Gen v1.5", "color scheme") is False,
    "'blue' and 'warm tones' are real answers and must keep being learned")
chk("Meshy's model type is not a reference", f("Meshy v7", "model type") is False)
chk("a one-letter label never matches anything", f("Recraft v4 (Style)", "x") is False)

print("\nTHE SAVER DROPS THE EXAMPLES AND KEEPS EVERYTHING ELSE")
_src = io.open(os.path.join(BASE, "oa_model_knowledge.py"), encoding="utf-8").read()
_i = _src.index("def _save_learned_constraint")
_body = _src[_i:_i + 3000]
chk("it is checked where every lesson is written",
    "_field_must_name_something_that_exists" in _body,
    "one chokepoint, or the next parser that learns an accepts list bypasses it")
chk("  and only the accepts list is dropped",
    'k != "accepts"' in _body,
    "a length or a bound learned about the same field is still worth keeping")

print("\nAND NO SPECIMEN IS LEFT ON DISK FROM BEFORE THE RULE EXISTED")
_SPECIMENS = {"123e4567-e89b-12d3-a456-426614174000",
              "00000000-0000-0000-0000-000000000000"}
_found = []
for _p in (os.path.join(BASE, "learned_constraints.json"),
           os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs",
                        "OTOY Automation", "learned_constraints.json")):
    if not os.path.exists(_p):
        continue
    try:
        _d = json.load(io.open(_p, encoding="utf-8"))
    except Exception:
        continue
    for _m, _fields in (_d or {}).items():
        for _lab, _rule in (_fields or {}).items():
            for _v in ((_rule or {}).get("accepts") or ()):
                if str(_v).lower() in _SPECIMENS:
                    _found.append(f"{os.path.basename(_p)}: {_m} / {_lab} = {_v}")
chk("no learned value is a documentation specimen", not _found, "; ".join(_found[:3]))

print()
print("AND A SLOT THAT TAKES A FILE HAS NO LIST OF WORDS IT ACCEPTS")
# THE SAME DEFECT AS THE SPECIMEN UUID ABOVE, one field over. The options reader pulls values
# out of a rejection and files them against the nearest label it can find — which for a message
# about resolutions is sometimes the picture those resolutions describe. Three were in the live
# store, and a learned lesson is permanent:
#
#   Hi3D                  "image": ["1024", "1536", "1536pro", "1536fast", "1536profast"]
#   Hi3D (Multi-view)     "image": the same list again
#   Krea v2 Turbo (Style) "image": ["smaller"]          <- scraped from "use a smaller image"
#
# An image slot takes a file. Nothing in that list can go in one, so the lesson could only ever
# make the model worse — Hi3D was refused on '1536profast', a value we had taught ourselves.
from oa_model_knowledge import _FILE_FIELD_LABEL as _FFL                # noqa: E402

for _k in ("image", "imagefile", "videourl", "audio", "mask", "voice"):
    chk("a lesson about %r is refused" % _k, bool(_FFL.match(_k)),
        "there is no world in which a word belongs in a file slot")
# AND A SETTING KEEPS EVERY LESSON IT EARNS. The guard has to be narrow or it eats the real
# ones: "Image Size" and "Resolution" are exactly the fields whose option lists we want.
for _k in ("imagesize", "imagestrength", "resolution", "aspectratio", "numimages",
           "outputformat"):
    chk("  but %r keeps its options" % _k, not _FFL.match(_k),
        "this is a setting, and its value list is the lesson worth having")

_src_mk = io.open(os.path.join(BASE, "oa_model_knowledge.py"), encoding="utf-8").read()
chk("the writer consults it before storing values",
    'constraint.get("accepts") and _FILE_FIELD_LABEL.match(key)' in _src_mk,
    "the guard exists and nothing calls it")
chk("  and drops only the value list, not the whole lesson",
    'k != "accepts"' in _src_mk,
    "a bound or a length learned about the same field is still worth keeping")

print()
print("AND A FILE ANOTHER ENDPOINT HAS TO MAKE FIRST IS THE SAME SITUATION")
# Qwen 3 TTS (Speech) publishes speaker_voice_embedding_file_url as "URL to a speaker embedding
# file in safetensors format, from `otoy-studio/qwen-3-tts/clone-voice/0.6b` endpoint". It is
# OPTIONAL and the model runs on its text plus one of nine named voices -- but the field's name
# carries the word "voice", so the file-type reader called it an AUDIO slot and the app uploaded
# a recording into it. The site answered exactly that: "Failed to load the speaker embedding.
# Please ensure the file is in safetensors format." Four Qwen models, every attempt of every run.
#
# No audio clip could ever be right; the value has to be another model's OUTPUT. Blank is the
# only honest answer, which is the same conclusion style_id reached by a different road.
from oa_model_knowledge import fields_that_must_reference_something_real as _FMR  # noqa: E402

for _m in ("Qwen 3 TTS : 0.6B (Speech)", "Qwen 3 TTS : 1.7B (Speech)"):
    chk("%s leaves its embedding field empty" % _m,
        "speaker_voice_embedding_file_url" in (_FMR(_m) or []),
        "an audio recording is uploaded into a field wanting a safetensors embedding")
chk("  and the models that taught the rule still match",
    "style_id" in (_FMR("Recraft v4 (Style)") or []))
# NOT EVERY FIELD WITH A URL IN ITS NAME. A rule that catches everything empties the form.
for _m in ("Minimax Music", "Bytedance - Seed Speech TTS v2"):
    chk("  and %s keeps its fields" % _m, not _FMR(_m),
        "this model has no such field and must be untouched")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
