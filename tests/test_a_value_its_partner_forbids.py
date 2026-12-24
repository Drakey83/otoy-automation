"""A published enum can be only HALF the rule: another field decides which of it is legal.

THE DEFECT. Hi3D and Hi3D (Multi-view) both failed every attempt of the run of 28 August with

    "To ensure your request is processed correctly, please select a valid image size:
     512, 1024, 1536, 1536pro, 1536fast, or 1536profast."

— the site listing the field's entire published enum back at us while refusing the member of it
we had just sent. Nothing was wrong with the value on its own. `resolution` enumerates all six,
`model` defaults to hitem3dv2.1, and the description says v2.1 accepts only 1536fast and 1536pro.
Picking uniformly from the published list is therefore wrong two times in three.

The mapping is written out in the field's own description, one clause per model version, and the
clause subjects are SUFFIXES of the partner's enum members — 'v2.1' of 'hitem3dv2.1'. So the
longest subject that is a substring of a partner value is the clause that governs it, and that
resolution is load-bearing rather than cosmetic: 'v1.5' is inside 'scene-portraitv1.5' too, and
the shorter match hands scene-portraitv1.5 four resolutions when it accepts exactly one.

AND THE PARTNER IS FOUND BY MATCHING, NOT BY BEING NAMED. Hi3D and Hi3D (Multi-view) introduce
the rule with "Supported values depend on the model:"; Hi3D (Texture) carries the identical
mapping and never says "depend". Keying on the phrase would have fixed two of three siblings and
left the third failing in exactly the same way.

BOTH HALVES ARE PINNED OR NEITHER. The two controls are filled independently by a sweep with no
idea they are related, so narrowing the dependent field alone still loses whenever the partner
lands on a value that disagrees. The partner's own DEFAULT is the one to pin to, because it is
what the site uses when the control is not on the page at all.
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

# THE APP'S OWN SCHEMA CACHE IS NOT THIS SUITE'S SCRATCH SPACE — the same lesson
# test_two_fields_the_site_forbids_together records, and this suite paid for it again the first
# time it ran: `_apply_loaded_schemas` WRITES what it is handed to model_schemas.json, so driving
# the readers with three invented schemas cut the real 1,170-model cache down to three entries.
# The installed app would have gone on running with every schema-driven rule silently finding
# nothing. Back it up before the first call and put it back however this process exits.
_CACHE = os.path.join(BASE, "model_schemas.json")
_BACKUP = _CACHE + ".suite-backup"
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


import oa_field_pairs as fp     # noqa: E402
import oa_model_knowledge as mk  # noqa: E402

# The Hi3D shape, written out here rather than read from the live catalogue so the check keeps
# meaning after the site edits its own wording.
HI3D = {
    "properties": {
        "model": {
            "title": "Model", "type": "string", "default": "hitem3dv2.1",
            "enum": ["hitem3dv1.5", "hitem3dv2.0", "hitem3dv2.1",
                     "scene-portraitv1.5", "scene-portraitv2.0", "scene-portraitv2.1"],
            "description": "Model version used for generation.",
        },
        "resolution": {
            "title": "Resolution",
            "anyOf": [{"enum": ["512", "1024", "1536", "1536pro", "1536fast", "1536profast"]},
                      {"type": "null"}],
            "description": (
                "Generation resolution. Supported values depend on the model: v1.5/v2.0 accept "
                "512, 1024, 1536 and 1536pro; v2.1 accepts 1536fast and 1536pro; "
                "scene-portraitv1.5 accepts 1536; scene-portraitv2.0 accepts 1536pro; "
                "scene-portraitv2.1 accepts 1536profast and 1536pro."),
        },
    }
}
# The same mapping with the introducing phrase removed — Hi3D (Texture)'s actual shape.
UNNAMED = json.loads(json.dumps(HI3D))
UNNAMED["properties"]["resolution"]["description"] = (
    "Texture generation resolution. hitem3dv1.5 accepts 512, 1024, 1536 and 1536pro; "
    "scene-portraitv1.5 accepts 1536.")
# A field with a published enum and prose that decides nothing.
PLAIN = {
    "properties": {
        "model": {"title": "Model", "type": "string", "default": "a",
                  "enum": ["a", "b"], "description": "Which model to run."},
        "export_format": {"title": "Export Format", "type": "string",
                          "enum": ["glb", "obj", "stl"],
                          "description": "File format of the generated model."},
    }
}

mk._apply_loaded_schemas({"Hi3D": HI3D, "Hi3D (Texture)": UNNAMED, "Plain": PLAIN})

print("1) THE MAPPING IS READ OFF THE DESCRIPTION")
pair = fp.a_pair_that_agrees("Hi3D", "resolution")
chk("the partner field is identified", pair and pair[0] == "model", f"got {pair}")
chk("it pins the partner to the site's own default",
    pair and pair[1] == "hitem3dv2.1", f"got {pair and pair[1]}")
chk("and offers only what that default accepts",
    pair and sorted(pair[2]) == ["1536pro"], f"got {pair and pair[2]}")
# v2.1 is documented as accepting 1536fast too, and the site refuses it — see _the_least_exotic.
chk("  narrowed to the value the whole mapping leans on, not the one-off",
    pair and pair[2] == ["1536pro"], f"got {pair and pair[2]}")

print("\n2) THE LONGEST SUBJECT WINS — the check that stops a plausible near-miss")
rule = fp._partner_rule("Hi3D", "resolution")
allowed = rule[1] if rule else {}
chk("scene-portraitv1.5 gets its one resolution, not v1.5's four",
    allowed.get("scene-portraitv1.5") == ["1536"], f"got {allowed.get('scene-portraitv1.5')}")
chk("scene-portraitv2.1 is not confused with v2.1",
    sorted(allowed.get("scene-portraitv2.1") or []) == ["1536pro", "1536profast"],
    f"got {allowed.get('scene-portraitv2.1')}")
chk("a plain hitem3d version still reads correctly",
    sorted(allowed.get("hitem3dv1.5") or []) == ["1024", "1536", "1536pro", "512"],
    f"got {allowed.get('hitem3dv1.5')}")

print("\n3) THE PARTNER IS FOUND WITHOUT BEING NAMED (Hi3D (Texture))")
tex = fp.a_pair_that_agrees("Hi3D (Texture)", "resolution")
chk("a description that never says 'depend' is still read",
    tex and tex[0] == "model", f"got {tex}")
chk("and it pins a partner value the mapping actually covers",
    tex and tex[1] == "hitem3dv1.5", f"got {tex and tex[1]}")

print("\n4) IT STAYS QUIET WHERE THERE IS NO SUCH RULE")
chk("an ordinary enum is left alone", fp.a_pair_that_agrees("Plain", "export_format") is None)
chk("the partner field itself is not narrowed",
    fp.a_pair_that_agrees("Hi3D", "model") is None)

print("\n4b) BOTH PASSES THAT CHOOSE A VALUE GET THE SAME ANSWER")
# The sweep pins the pair; the schema-driven enum pass picks independently from what the site
# has accepted before. Whichever ran last won, and on Hi3D (Multi-view) that was the enum pass —
# narrowing honestly, from a list the site really had given it, straight onto a value refused for
# the model version the sweep had pinned. So the narrowing reader answers for BOTH sides.
chk("the dependent field is offered what its partner allows",
    sorted(fp.the_values_to_offer("Hi3D", "resolution") or []) == ["1536pro"],
    f"got {fp.the_values_to_offer('Hi3D', 'resolution')}")
chk("  and the partner is offered only the value the pair agreed on",
    fp.the_values_to_offer("Hi3D", "model") == ["hitem3dv2.1"],
    f"got {fp.the_values_to_offer('Hi3D', 'model')}")
chk("  and a field no rule governs is left entirely alone",
    fp.the_values_to_offer("Plain", "export_format") is None)

print("\n4c) HOWEVER THE REFUSAL HAPPENS TO NAME THE FIELD")
# A refusal calls a field whatever its sentence needed. Hi3D's says "please select a valid image
# size"; the page heads that control "Resolution" and the schema calls it `resolution`. Matching
# on the heading and the key alone missed it, so the repair set 1536fast — documented for this
# model version and refused by the site. The model still passed, because a later attempt named
# the field differently and WAS filtered; a fix that works only when the site phrases it one way
# is not a fix, and the passing run hides that completely.
_SIX = ["512", "1024", "1536", "1536pro", "1536fast", "1536profast"]
for _said in ("image size", "Resolution", "resolution", "following resolutions", "image"):
    chk(f"the site calling it {_said!r} still finds the rule",
        fp.values_a_partner_allows("Hi3D", _said, _SIX) == ["1536pro"],
        f"got {fp.values_a_partner_allows('Hi3D', _said, _SIX)}")
chk("  and a field no rule governs is still left alone",
    fp.values_a_partner_allows("Hi3D", "Export Format", ["glb", "obj"]) is None,
    "filtering a field nothing governs would narrow it to nothing on a guess")
chk("  and a name that matches nothing at all is not forced onto some field",
    fp.values_a_partner_allows("Hi3D", "kerning", ["nonsense", "values"]) is None)

print("\n5) BOTH HALVES REACH THE FORM FILL")
import oa_randomize as rz          # noqa: E402
from oa_current_model import RUN   # noqa: E402

RUN.reset_for_run()
RUN.model_name = RUN.platform_name = "Hi3D"
by_label = rz._values_the_model_publishes_by_label()
chk("the dependent control is offered only legal values",
    sorted(by_label.get("Resolution") or []) == ["1536pro"],
    f"got {by_label.get('Resolution')}")
chk("and the partner control is pinned to the value they belong to",
    by_label.get("Model") == ["hitem3dv2.1"], f"got {by_label.get('Model')}")

print("\n6) MUTATION PROOF — the check fails when the narrowing is removed")
_real = fp.a_pair_that_agrees
try:
    fp.a_pair_that_agrees = lambda *a, **k: None      # simulate the fix not being there
    rz.a_pair_that_agrees = fp.a_pair_that_agrees
    RUN.reset_for_run()
    RUN.model_name = RUN.platform_name = "Hi3D"
    unpinned = rz._values_the_model_publishes_by_label()
    chk("without it, all six resolutions are offered again",
        len(unpinned.get("Resolution") or []) == 6, f"got {unpinned.get('Resolution')}")
    chk("without it, the partner is not pinned",
        len(unpinned.get("Model") or []) == 6, f"got {unpinned.get('Model')}")
finally:
    fp.a_pair_that_agrees = _real
    rz.a_pair_that_agrees = _real

print("\n7) THE REAL CATALOGUE — precision, on every model the site publishes")
# The INSTALLED catalogue, not the repo copy: this suite overwrites the repo copy by design (see
# the backup above), so reading it here would measure the three invented schemas and call that a
# clean sweep — a check that passes precisely because it is looking at nothing.
_live = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation",
                     "model_schemas.json")
try:
    with io.open(_live if os.path.exists(_live) else _BACKUP, encoding="utf-8") as fh:
        real = json.load(fh)
except OSError:
    real = {}
if real:
    mk._apply_loaded_schemas(real)
    hits = []
    for name, sc in real.items():
        props = (sc.get("inputSchema") or sc).get("properties") or {}
        if not isinstance(props, dict):
            continue
        for f in props:
            if fp.a_pair_that_agrees(name, f):
                hits.append((name, f))
    named = {n for n, _ in hits}
    chk(f"it fires on the Hi3D family and nothing else ({len(hits)} field(s))",
        named and all("hi3d" in n.lower() for n in named), f"also fired on {named}")
    chk("and it does fire on all three siblings that carry the rule",
        len(named) >= 3, f"only {named}")
else:
    print("  SKIP  no model_schemas.json on disk")

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
