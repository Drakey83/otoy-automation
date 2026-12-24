"""A required field whose shape the site never publishes is named, not left as a mystery.

WHAT WAS FOUND. 363 of the 1168 model schemas contain a reference like

    "loras": {"items": {"$ref": "#/components/schemas/LoRAInput"}, "type": "array"}

and not one of them carries the definitions section that reference points into — checked
across the whole catalogue on 2026-09-04. So for nearly a third of the models the app is told
a field's NAME and nothing whatever about its SHAPE.

IT CANNOT BE BORROWED FROM A NEIGHBOUR. The obvious repair — take the same field's definition
from a model that publishes it inline — is wrong, and the catalogue says so plainly: 223
models publish `resolution` inline and they disagree with each other. Hi3D's is
'512'/'1024'/'1536pro'; Seedance's is '480p'/'1080p'. The same name means different things per
model, so copying one onto another would send a value that model never offered.

WHAT IS DONE ABOUT IT, THEREFORE, IS TO SAY SO. Four models were failing with

    Could not click Create button (a required field is likely missing or invalid)

and no name attached, because the sweep that names empty required fields can only report a
control it can FIND — and these are not controls at all, they are nested objects and lists of
objects. Naming them separates "we could not know" from "we forgot", which want completely
different responses: one is a report for the site's team, the other is a bug here.
"""

import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
failures = []

import oa_form_prefill as fp                                             # noqa: E402
import oa_model_knowledge as mk                                          # noqa: E402

print("1. A REFERENCE IS RECOGNISED WHEREVER THE SCHEMA PUTS IT")
CASES = (
    ({"$ref": "#/components/schemas/ImageSize"}, "ImageSize", "on the field itself"),
    ({"type": "array", "items": {"$ref": "#/components/schemas/LoRAInput"}},
     "LoRAInput", "inside an array's items"),
    ({"anyOf": [{"$ref": "#/components/schemas/Shadow"}, {"type": "null"}]},
     "Shadow", "on an anyOf member, which is how a nullable one is written"),
    ({"type": "string", "enum": ["a", "b"]}, None, "an ordinary published enum"),
    ({"type": "integer", "default": 4}, None, "an ordinary number"),
    ({}, None, "an empty spec"),
    ("not a dict", None, "something that is not a spec at all"),
)
for spec, want, why in CASES:
    got = fp._the_shape_this_field_refers_to(spec)
    if got != want:
        failures.append(f"{why}: read as {got!r}, expected {want!r}")
if not failures:
    print(f"   all {len(CASES)} shapes read correctly, including the two that refer to nothing")

print("2. AND IT IS THE REAL CATALOGUE THIS IS ABOUT, NOT A FIXTURE")
with open(os.path.join(BASE, "model_schemas.json"), encoding="utf-8") as fh:
    store = json.load(fh)
affected = {n for n, s in store.items()
            if any(fp._the_shape_this_field_refers_to(v)
                   for v in ((s or {}).get("properties") or {}).values()
                   if isinstance(v, dict))}
if len(store) < 500:
    failures.append(f"only {len(store)} schemas on disk — this proves nothing about breadth")
elif not (200 <= len(affected) <= 700):
    failures.append(f"{len(affected)} of {len(store)} models read as having an unpublished "
                    f"shape; it was 363 when this was written. A large move either way means "
                    f"the reader changed meaning, not that the site did")
else:
    print(f"   {len(affected)} of {len(store)} models refer to a shape the site does not publish")

# AND NONE OF THEM CARRIES THE DEFINITIONS — the fact the whole suite rests on. If this ever
# stops being true, the right response is to RESOLVE the references, not to keep naming them.
_blob = json.dumps(store)
if any(w in _blob for w in ('"components"', '"$defs"', '"definitions"')):
    failures.append("the catalogue now carries a definitions section — the shapes can be "
                    "RESOLVED rather than merely reported, and this suite is out of date")
else:
    print("   and none of them carries the definitions those references point into")

print("3. THE ONE FIELD THAT STARTED IT")
_ltx = (mk.schema_for("LTX v2.3 - [Quality] Inpaint LoRA") or {}).get("properties") or {}
if fp._the_shape_this_field_refers_to(_ltx.get("loras")) != "LoRAInput":
    failures.append("LTX's `loras` no longer reads as a LoRAInput — this is the field whose "
                    "shape the site's own downloader rejected our value for")
else:
    print("   LTX v2.3 Inpaint LoRA's `loras` is a LoRAInput, and we cannot see what that is")

# THE NAMING REACHES THE FAILURE MESSAGE. A reader with no caller is this project's most
# repeated defect — four separate fill paths had to be found for one slot rule the same week.
with open(os.path.join(BASE, "oa_form_prefill.py"), encoding="utf-8") as fh:
    src = fh.read()
_where = src.find("async def _describe_unfilled_required")
_body = src[_where:src.find("\nasync def ", _where + 10)] if _where > 0 else ""
if "_the_shape_this_field_refers_to" not in _body:
    failures.append("the failure describer never asks whether a required field's shape is "
                    "unpublished, so those fields stay unnamed — which is the whole point")
elif "the site publishes" not in _body:
    failures.append("the describer no longer says WHY the field could not be filled; "
                    "'missing' and 'unknowable' want different responses from a reader")
else:
    print("   and the describer names such a field, saying it could not be known rather than "
          "that it was missed")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: an unpublishable shape is reported as one")
