"""The site says which fields cannot both be set, before anything is submitted. Read it.

THE DEFECT, and it is the second half of a sentence the app already reads. `conditional_
requirements_for` learned "this field becomes REQUIRED when that one is set" out of a schema
description. The very same descriptions also say when two fields must NOT both be set, and that
half was never read — so the app filled both and the site refused the whole submission:

    Bytedance - Seed Audio v1.0   image_url:     "…Cannot be combined with audio references."
        the run saw: "I can only process either an image or audio at a time, not both together."
    Luma Agent - Ray v3.2 [V2V]   auto_controls: "…Cannot be combined with edit_strength."
        the run saw: "You can't use 'auto_controls' and 'edit_strength' at the same time."
    Kling Video o3, six variants  prompt:        "Either prompt or multi_prompt … but not both."

Each rejection reads like a discovery about the model. All three were written down in advance.

AND THE OTHER ONE HERE: a field naming something that must ALREADY EXIST. Four Recraft v4 models
failed every attempt on "The style ID provided is incorrect. Please use a valid 36-character..."
because a word was written into `style_id`, whose schema says `"format": "uuid4"` and whose
description says "The ID of an existing V4 custom style". No invented value can be right — not
even a well-formed UUID, which names nothing. Empty is what a person without a saved style sends.

WHAT THIS DELIBERATELY DOES NOT DO, and it is the line that keeps the app useful: it never blanks
a REQUIRED field. A model that genuinely cannot run without an ID we do not have must fail loudly
and be reported, because that is a real finding about the site. Quietly emptying it would turn
that finding into a silent pass.
"""
import ast
import io
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import atexit                           # noqa: E402
import shutil                           # noqa: E402

import oa_model_knowledge as mk         # noqa: E402

# THE APP'S OWN SCHEMA CACHE IS NOT THIS SUITE'S SCRATCH SPACE. `_apply_loaded_schemas` writes
# what it is given to model_schemas.json — so driving the readers with a one-model schema, as
# every check below does, rewrote the real 1,170-model cache down to one entry. It restored
# itself by luck at the end here; a crash in the middle would have left the installed app with a
# single schema and every schema-driven rule silently doing nothing, which is precisely the kind
# of quiet breakage this project keeps having to hunt. Same lesson as the Claude verdict store.
_CACHE = os.path.join(BASE, "model_schemas.json")
_BACKUP = _CACHE + ".suite-backup"
if os.path.exists(_CACHE):
    shutil.copy2(_CACHE, _BACKUP)


@atexit.register
def _put_the_cache_back():
    try:
        if os.path.exists(_BACKUP):
            shutil.move(_BACKUP, _CACHE)
    except OSError:
        pass


def _with(props, required=None):
    """Drive the real readers against a schema shaped like the site's own."""
    mk._apply_loaded_schemas({"A Model": {"properties": props, "required": required or []}})
    return "A Model"


print("1) THE WORDINGS THE SITE ACTUALLY USES")
cases = [
    ("cannot be combined with",
     {"image_url": {"title": "Image URL", "description": "A reference image. Cannot be combined with audio_urls."},
      "audio_urls": {"title": "Audio URLs", "description": "Up to 3 clips."}},
     ("image_url", "audio_urls")),
    ("cannot be used with",
     {"font_name_h1": {"title": "Font", "description": "Name of the font. Cannot be used with font_file_h1_url."},
      "font_file_h1_url": {"title": "Font File", "description": "A .ttf URL."}},
     ("font_name_h1", "font_file_h1_url")),
    ("mutually exclusive with",
     {"prompt": {"title": "Prompt", "description": "Text prompt. Mutually exclusive with `multi_prompt`."},
      "multi_prompt": {"title": "Multi Prompt", "description": "Segments."}},
     ("prompt", "multi_prompt")),
    ("either A or B ... but not both",
     {"prompt": {"title": "Prompt", "description": "Either prompt or multi_prompt must be provided, but not both."},
      "multi_prompt": {"title": "Multi Prompt", "description": "Segments."}},
     ("prompt", "multi_prompt")),
]
for label, props, expected in cases:
    got = mk.fields_that_cannot_be_combined(_with(props))
    chk(f'"{label}" is understood', got == [expected], f"{got!r} (wanted [{expected!r}])")

# THE ONE THAT MUST NOT MATCH, and it sits in the same descriptions. ElevenLabs Dubbing says
# "Either audio_url or video_url must be provided" and then "If both are provided, video_url
# takes priority" — filling both is LEGAL there. An at-least-one rule is not an exclusion, and
# treating it as one would clear a field the model was happy to have.
got = mk.fields_that_cannot_be_combined(_with({
    "audio_url": {"title": "Audio URL", "description": "Either audio_url or video_url must be provided."},
    "video_url": {"title": "Video URL", "description": "Either audio_url or video_url must be provided. "
                                                       "If both are provided, video_url takes priority."}}))
chk('"either A or B must be provided" is NOT treated as an exclusion', got == [], str(got))


print("\n2) A NAME IT CANNOT PIN DOWN IS LEFT ALONE")
# "Cannot be combined with audio references" names no field at all. One property contains
# "audio", so that one is meant. Prose matching ONLY when the answer is unambiguous.
got = mk.fields_that_cannot_be_combined(_with({
    "image_url": {"title": "Image URL", "description": "Cannot be combined with audio references."},
    "audio_urls": {"title": "Audio URLs", "description": "Clips."}}))
chk("prose resolves when exactly one field can be meant", got == [("image_url", "audio_urls")], str(got))

got = mk.fields_that_cannot_be_combined(_with({
    "ultra_mode": {"title": "Ultra", "description": "Cannot be combined with smart topology or lowpoly."},
    "topology": {"title": "Topology", "description": ""},
    "topology_mode": {"title": "Topology Mode", "description": ""}}))
chk("  and is dropped when two fields could be", got == [], str(got))
# A wrong guess here CLEARS A FIELD THE MODEL NEEDED, which is worse than the original bug.

print("\n3) THE PAIR IS ORDERED, SO THE SAME MODEL BEHAVES THE SAME WAY TWICE")
props = {"auto_controls": {"title": "Auto Controls", "description": "Cannot be combined with edit_strength."},
         "edit_strength": {"title": "Edit Strength", "description": "Cannot be combined with auto_controls."}}
runs = {tuple(mk.fields_that_cannot_be_combined(_with(props))) for _ in range(5)}
chk("both directions collapse to ONE pair", len(runs) == 1 and len(list(runs)[0]) == 1, str(runs))


print("\n4) AN ID THAT MUST ALREADY EXIST IS LEFT EMPTY — UNLESS IT IS REQUIRED")
m = _with({"style_id": {"title": "Style ID", "anyOf": [{"type": "string", "format": "uuid4"}, {"type": "null"}],
                        "description": "The ID of an existing V4 custom style."},
           "prompt": {"title": "Prompt", "description": "What to draw."}})
chk("a uuid-format optional field is named", mk.fields_that_must_reference_something_real(m) == ["style_id"],
    str(mk.fields_that_must_reference_something_real(m)))
chk("  and its on-page label comes from the schema, not from the field name",
    mk.the_label_the_site_shows_for(m, "style_id") == "Style ID",
    "deriving it gives 'Style Id' and the site writes 'Style ID'")

m = _with({"style_id": {"title": "Style ID", "anyOf": [{"type": "string", "format": "uuid4"}, {"type": "null"}],
                        "description": "The ID of an existing V4 custom style."}},
          required=["style_id"])
chk("a REQUIRED one is left alone, so the model still fails visibly",
    mk.fields_that_must_reference_something_real(m) == [],
    "blanking a required field turns a real finding into a silent skip")


print("\n4b) AND NOTHING IS LEARNED ABOUT IT — AN EXAMPLE IS NOT A VALUE")
# THE ONE THAT SURVIVED THREE FIXES. Recraft v4 (Style) failed twelve times in a row because of
# a line in learned_constraints.json:
#     "Recraft v4 (Style)": {"style": {"accepts": ["123e4567-e89b-12d3-a456-426614174000"]}}
# — the site's own illustration of the FORMAT, "(e.g., 123e4567-...)", captured from a rejection
# and stored as though it were a style the account owns. Every later attempt filled it in
# confidently and was refused, and because the lesson is on disk it outlived every restart and
# every fix aimed at the filling code. The learner did exactly what it was built to do; what it
# learned was a fiction.
m = _with({"style_id": {"title": "Style ID", "anyOf": [{"type": "string", "format": "uuid4"}, {"type": "null"}],
                        "description": "The ID of an existing V4 custom style."},
           "speed": {"title": "Speed", "enum": ["fast", "slow"], "description": "How fast."}})
chk("a value for an already-exists field is refused",
    mk.remember_accepted_options(m, "Style ID", ["123e4567-e89b-12d3-a456-426614174000"]) is False,
    "the site's format example gets stored as a real value and re-sent forever")
# AND THE ORDINARY CASE STILL WORKS, which is the half that must not be broken: the enum
# rejection this learner exists for (FLASH advertised, refused) has to keep being remembered.
chk("  but an ordinary field is still learned from",
    mk.remember_accepted_options(m, "Speed", ["fast"]) is True,
    "guarding too widely would switch off the learning this file is for")


print("\n5) AGAINST THE REAL CATALOGUE, NOT ONLY INVENTED SCHEMAS")
live = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation",
                    "model_schemas.json")
if os.path.exists(live):
    mk._apply_loaded_schemas(json.load(io.open(live, encoding="utf-8")))
    pairs = {n: mk.fields_that_cannot_be_combined(n) for n in mk.all_schemas()}
    hits = {n: p for n, p in pairs.items() if p}
    chk(f"real models publishing an exclusion are found ({len(hits)})", len(hits) >= 10,
        "the readers work on invented schemas and find nothing in the real ones")
    chk("  Bytedance - Seed Audio v1.0 among them",
        mk.fields_that_cannot_be_combined("Bytedance - Seed Audio v1.0") == [("image_url", "audio_urls")],
        str(mk.fields_that_cannot_be_combined("Bytedance - Seed Audio v1.0")))
    chk("  Luma Agent - Ray v3.2 among them",
        mk.fields_that_cannot_be_combined("Luma Agent - Ray v3.2") == [("auto_controls", "edit_strength")],
        str(mk.fields_that_cannot_be_combined("Luma Agent - Ray v3.2")))
    # A CHOICE CANNOT BE EMPTIED, SO IT IS NOT THE SIDE TO CLEAR. Mirage - Avatar X
    # (Reference) says its `avatar` "can be used instead of an image or video reference", which
    # reads as keep-the-reference / clear-the-avatar — and the avatar is a dropdown of
    # twenty-five stock actors with no blank member, so nothing could clear it and the model
    # went on sending an avatar AND two references, refused every attempt. Either side
    # satisfies the site; only one of them is reachable.
    chk("  a pair is ordered so the clearable side is the one cleared",
        mk.fields_that_cannot_be_combined("Mirage - Avatar X (Reference)")
        == [("avatar", "image_reference_url"), ("avatar", "video_reference_url")],
        str(mk.fields_that_cannot_be_combined("Mirage - Avatar X (Reference)")))
    # AND ONLY WHERE THE KEPT SIDE IS A FILE OR A LINK. Luma's edit_strength is an enum too,
    # but its partner is a SWITCH, which turns off perfectly well — flipping that pair would
    # change a model that works, so the rule is deliberately narrow.
    chk("  and a pair whose other side is a switch is left alone",
        mk.fields_that_cannot_be_combined("Luma Agent - Ray v3.2") == [("auto_controls", "edit_strength")],
        str(mk.fields_that_cannot_be_combined("Luma Agent - Ray v3.2")))
    chk("  and Recraft's invented style ID",
        mk.fields_that_must_reference_something_real("Recraft v4 (Style)") == ["style_id"],
        str(mk.fields_that_must_reference_something_real("Recraft v4 (Style)")))
else:
    print("  SKIP  no installed catalogue on this machine to check against")


print("\n6) BOTH RULES ARE APPLIED BEFORE CREATE IS JUDGED")
src = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
tree = ast.parse(src)
fn = next((f for f in ast.walk(tree)
           if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
           and f.name == "_finalize_form_against_create"), None)
chk("the pre-Create pass is still where it was", fn is not None)
if fn:
    called = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Name)
              and n.id in ("_resolve_fields_that_cannot_coexist", "_empty_any_invented_reference")]
    judged = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Name)
              and n.id == "_create_is_enabled"]
    chk("both rules run there", len(called) == 2, f"found {len(called)}")
    # ORDER, not merely presence: clearing a forbidden pair can turn Create green, so reading
    # Create's state first would decide the branch on a form that is about to change.
    chk("  and before Create's state is read", bool(called) and bool(judged)
        and max(called) < min(judged), f"{called} vs {judged}")

# AND THEY ONLY ACT WHEN BOTH SIDES ARE FILLED. Asked of the script the page runs, because a
# rule that clears on one-sided evidence throws away values the model needed.
js = getattr(__import__("oa_create"), "_CLEAR_THE_SECOND_JS", "")
chk("nothing is cleared unless BOTH fields are filled",
    "mine.keep.some(filled)" in js and "mine.clear.some(filled)" in js,
    "a one-sided check would empty a field whose partner was never set")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
