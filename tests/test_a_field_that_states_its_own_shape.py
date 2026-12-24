"""A field that publishes the shape of its own entries gets that shape, not prose.

Bria's two keypoint erasers were refused on every attempt of every run:

    "The key points you provided are not in a valid JSON format. Please ensure your key points
     are formatted correctly as a JSON string."

and their own schema says exactly what they want:

    keypoints  array   "Input keypoints [x,y] to erase or keep from the video.
                        Format like so: {'x':100, 'y':100, 'type':'positive/negative'}"

The app wrote a sentence of scene description into it. The owner settled it by showing fal's
playground for the same model, where two entries are filled in and the model runs:

    {'x': 765, 'y': 344, 'type': 'positive'}
    {'x': 200, 'y': 200, 'type': 'negative'}

Two things follow, and both are checked here. The entry is built by SUBSTITUTING into the
template the field published rather than by assembling a string of our own — the field stated
its format and reproducing it exactly is the whole point. And a point has to be INSIDE the
picture, so the frame's own size decides the numbers rather than the template's placeholder
100s.
"""
import io
import json as _json
import os
import re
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


import oa_form_fillers as FF                                             # noqa: E402
from oa_model_knowledge import the_shape_a_field_publishes               # noqa: E402

print("THE SHAPE IS READ FROM THE FIELD'S OWN DESCRIPTION")
_shapes = the_shape_a_field_publishes("Bria - Eraser (Keypoints)")
chk("the keypoints field states a shape", "keypoints" in _shapes, str(_shapes))
chk("  and the other keypoint model states the same one",
    the_shape_a_field_publishes("Bria Video (Erase : Keypoints)") == _shapes)
chk("  while a model with no such field states none",
    the_shape_a_field_publishes("Bria - Eraser (Mask)") == {})

print("\nBUT THE FIELD'S OWN EXAMPLES OUTRANK THE SENTENCE")
# The prose is a sketch and `examples` is the answer — and `examples` was sitting in the schema,
# unread, through six live runs spent re-deriving the same pair from the sentence beside it.
from oa_model_knowledge import the_entries_a_field_publishes                # noqa: E402
_pub = the_entries_a_field_publishes("Bria - Eraser (Keypoints)")
chk("the keypoints field publishes example entries", "keypoints" in _pub, str(_pub))
chk("  two of them, as the field wrote them", len(_pub.get("keypoints") or []) == 2)
chk("  and they are passed through UNCHANGED, quote style and all",
    _pub.get("keypoints") == ["{'x': 765, 'y': 344, 'type': 'positive'}",
                              "{'x': 200, 'y': 200, 'type': 'negative'}"],
    str(_pub.get("keypoints")))
chk("  a model with no examples publishes none",
    the_entries_a_field_publishes("Bria - Eraser (Mask)").get("keypoints") is None)
# ONLY THE COORDINATES ARE OURS TO MOVE. 765 fits a 1280-wide clip and hangs off a 640-wide one.
_big = FF._points_inside(_pub["keypoints"], 1280, 720)
chk("in a frame that fits them, nothing is touched", _big == _pub["keypoints"], str(_big))
_small = FF._points_inside(_pub["keypoints"], 640, 360)
chk("in a smaller frame, the outlying number is brought in: %s" % _small[0],
    all(int(_json.loads(e.replace("'", '"'))["x"]) < 640 and
        int(_json.loads(e.replace("'", '"'))["y"]) < 360 for e in _small))
chk("  and the quote style still survives the fit",
    all("'x'" in e and '"' not in e for e in _small), str(_small))

print("\nAND AN ENTRY IS THAT SHAPE, WITH REAL NUMBERS IN IT")
SHAPE = "{'x':100, 'y':100, 'type':'positive/negative'}"
rows = FF._entries_for_shape(SHAPE, 1280, 720)
chk("two entries are produced (fal's playground shows two)", len(rows) == 2, str(rows))
# DOUBLE QUOTES, NOT THE TEMPLATE'S. The schema writes its example the Python way, and
# reproducing that verbatim is what the site refused: "Please ensure 'keypoints' is a valid
# JSON string." The owner's own working row is {"x": 765, "y": 344, "type": "positive"}.
for r in rows:
    chk("  %s" % r, bool(re.fullmatch(
        r'\{"x": \d+, "y": \d+, "type": "(positive|negative)"\}', r)),
        "does not match the published shape, written as real JSON")
    chk("    and it parses as JSON", isinstance(_json.loads(r), dict))

print("\nAND WHAT GETS TYPED IS STRICT JSON, BUILT FROM THOSE VALUES")
# The site publishes its example the Python way and validates it the JSON way — its own
# refusal is "must be a valid JSON string", which single quotes are not. Both halves belong to
# the site: the values come from its example, the syntax from its validator. So the example is
# read for what it MEANS and written back out properly.
for _src, _want in (("{'x': 765, 'y': 344, 'type': 'positive'}",
                     '{"x": 765, "y": 344, "type": "positive"}'),
                    ('{"x": 200, "y": 200, "type": "negative"}',
                     '{"x": 200, "y": 200, "type": "negative"}')):
    chk("%s -> %s" % (_src, FF._as_real_json(_src)), FF._as_real_json(_src) == _want)
chk("  and every converted entry parses", all(
    isinstance(_json.loads(FF._as_real_json(e)), dict) for e in _pub["keypoints"]))
# A SHAPE NOBODY ANTICIPATED IS SENT AS PUBLISHED rather than mangled — a converter that
# rewrites what it cannot read is worse than one that declines.
chk("  something that is neither is passed through untouched",
    FF._as_real_json("not a structure at all") == "not a structure at all")

print("\nEVERY POINT IS INSIDE THE PICTURE")
# The placeholder in the template is 100,100 — fine for a big frame, off the edge of a small
# one. The numbers have to come from the frame, which is why the form's own size caption is
# read before this is called.
for w, h in ((1280, 720), (512, 512), (3840, 2160), (864, 480)):
    pts = [(int(_json.loads(e)["x"]), int(_json.loads(e)["y"]))
           for e in FF._entries_for_shape(SHAPE, w, h)]
    chk("in a %dx%d frame: %s" % (w, h, pts),
        all(0 < x < w and 0 < y < h for x, y in pts))
chk("  and two entries are never the same point",
    len({(_json.loads(e)["x"], _json.loads(e)["y"])
         for e in FF._entries_for_shape(SHAPE, 1280, 720)}) == 2)

print("\nAND BOTH KINDS OF POINT ARE EXERCISED")
kinds = {_json.loads(e)["type"] for e in FF._entries_for_shape(SHAPE, 1280, 720)}
chk("one positive and one negative", kinds == {"positive", "negative"}, str(kinds))

print("\nTHE ROWS ARE OPENED BEFORE THEY ARE FILLED")
# A repeating group has NO input until its Add button is pressed — the LoRA group taught this
# the same way, with a required field nothing could fill because no control existed yet.
_src = io.open(os.path.join(BASE, "oa_form_fillers.py"), encoding="utf-8").read()
_js = _src[_src.index("_FILL_ROWS_JS"):]
chk("it presses Add until there are enough rows",
    "ADD_BUTTON(b)" in _js and "fresh().length < want" in _js,
    "and never a Remove button, which would empty the group instead of growing it")
# THE RULE ITSELF LIVES ONCE, shared with the scan that only notes these buttons — see
# tests/test_a_list_you_can_add_a_row_to_is_recorded.py. It used to be written out here.
chk("  using the one shared definition of an add button",
    "remove|delete|clear" in io.open(
        os.path.join(BASE, "oa_slot_boundary.py"), encoding="utf-8").read(),
    "the Remove guard belongs with the rule, not in each caller")
# TYPED, NOT ASSIGNED. The rows held exactly the right JSON and the site still refused them —
# a repeating group's rows are React state that a synthetic event on the element never reaches.
chk("  and the rows are tagged for Playwright to type into",
    "data-otoy-shape-row" in _js and 'data-otoy-shape-row=\"%d\"' in _src,
    "setting .value is invisible to React for these rows")
chk("  with a real click, select-all and keystrokes",
    '.type(entries[' in _src and 'press("Control+a")' in _src)
# THE PAGE MUST BE ALLOWED TO DRAW THE ROW. The whole add-loop ran inside one javascript task,
# so re-counting straight after a click could only ever see what was there before it: four
# presses, rows: 0, and the field went out EMPTY for six runs while the log blamed the format.
chk("  the add-loop is async and waits after each press",
    "async (args)" in _src and "await new Promise(r => setTimeout" in _js,
    "nothing a page draws can appear between two synchronous statements")
chk("  and a row is identified by APPEARING, not by which box it sits in",
    "const before = new Set(rowsOf(document))" in _js and "fresh()" in _js,
    "the container holding the Add button did not hold the rows")
# AND THE ROW IS COMMITTED. A repeating group hands its value to the array when the row is
# left, not while it is being typed into.
chk("  and each row is left before the next one starts",
    'press("Tab")' in _src)
# THE ROWS THAT WERE ALREADY THERE. This is what actually broke it, and it survived every other
# fix: a row is found by APPEARING when Add is pressed, which by construction excludes the ones
# the form opened with. Two filled, two blank, and the site was sent ["{…}", "{…}", "", ""] —
# an empty string is not JSON, which is exactly what the refusal kept saying.
chk("every row in the group is filled, not only the ones we made",
    "const allRows = " in _js and "if (here.length > best.length) best = here" in _js,
    "a blank row left behind is an invalid entry in a required array")
chk("  and the climb stops before it swallows the form",
    "querySelectorAll('input[type=file]').length) break" in _js)
chk("  every tagged row gets an entry, cycling if there are more rows than examples",
    "entries[i % len(entries)]" in _src)
chk("  and the tag count is the row count, not what we intended to make",
    "tagged: boxes.length" in _js,
    "capping at `want` is what left the extra rows unfilled")
# AND THE FRAME IS MEASURED, NOT ASSUMED — a point outside the picture is not a point, and a
# clip picked from the site's own library cannot be measured on disk.
chk("the frame size is read from the media element itself",
    "v.videoWidth > 1" in _src and "naturalWidth > 200" in _src,
    "a caption is a thing the site may or may not print")
chk("  and the fill says which it was",
    "nothing on the page said — assumed" in _src,
    "measured and assumed must not look the same in the output")
# AND THE FILL CHECKS ITSELF. "typed 2 of 2" only ever meant two keystroke sequences were sent.
chk("  and what the boxes hold is read back and compared",
    "WHAT THE BOXES ACTUALLY HOLD IS DIFFERENT" in _src,
    "a fill that cannot fail is a fill that cannot be trusted")
chk("  and the fill pass calls it",
    "_fill_a_published_entry_shape(page)" in
    io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
