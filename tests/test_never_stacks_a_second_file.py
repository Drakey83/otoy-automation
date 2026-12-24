"""A slot we already filled is never given a second file.

QWEN IMAGE (EDIT PLUS : LORA MULTI-ANGLE): three attempts, three identical rejections —
"We couldn't process your image. Please use a JPG or PNG file and try again" — on a run whose
image pool contains nothing but JPGs and PNGs. The file was never the problem.

The run log says what actually happened:

    image upload (file chooser + crop-OK) -> slot#1 ✓ stored
    local upload -> slot#1 [image] 7.png          <-- the main fill put a file here
    image upload (file chooser + crop-OK) -> slot#1 ✓ stored
    create-truth: added optional image slot#1 (9.png)   <-- and this put another on top

The "add an optional file for thoroughness" pass looked at slot 1, decided it was empty, and
uploaded a second image onto it. _upload_image_smart's own docstring says it must be called on
a CLEAN slot — "a leftover blob preview blocks the label from opening a chooser" — so stacking
produced something the site could not process, and did it identically on every retry, which is
why three attempts died the same way.

WHY THE EMPTINESS TEST COULD NOT SEE IT, and why this cannot be fixed by improving that test:
when the site's own chooser + crop dialog stores an image, the <input type="file"> element
stays empty (the site uploads through its own dialog, not by setting the input) and the widget
keeps its "click to upload" placeholder. A filled slot therefore reads as empty on BOTH the
checks that pass used. The DOM simply does not carry the answer.

_SLOT_LOADED does. Every slot we fill is recorded at the moment of upload, precisely because
the page cannot be trusted for this — it already exists for this class of bug.
"""
import ast
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import oa_create as create  # noqa: E402
import oa_upload as up  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) THE RECORD EXISTS AND IS THE ONE BEING CONSULTED")
src = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("the optional-slot pass imports the ground truth", "_SLOT_LOADED" in src)
chk("and hands it to the page", "_already = sorted(_SLOT_LOADED.keys())" in src)
chk("which skips those slots", "taken.indexOf(idx) !== -1" in src,
    "the DOM check cannot see a chooser-uploaded file, so this is the only thing that can")
# ASKED OF THE PARSE TREE, NOT THE TEXT. This was `'}""", _already)' in src`, which asserted the
# closing quotes and the argument sat next to each other on one line. Wrapping the script in
# with_slot_stop() put a bracket between them and the check went red while the behaviour it cares
# about — the list crossing as an ARGUMENT rather than being built into the JavaScript — was
# untouched. A check tied to the shape of a line fails when the shape improves; this one asks
# whether _already is an argument of the evaluate call, and whether the script mentions it.
_passed_as_arg = False
_interpolated = False
for _node in ast.walk(ast.parse(src)):
    if not (isinstance(_node, ast.Call) and isinstance(_node.func, ast.Attribute)
            and _node.func.attr == "evaluate"):
        continue
    for _arg in _node.args[1:]:
        if isinstance(_arg, ast.Name) and _arg.id == "_already":
            _passed_as_arg = True
    for _sub in ast.walk(_node.args[0]) if _node.args else []:
        # An f-string part, or a literal that names the variable, means it was built into the
        # script rather than handed over — the quoting bug this exists to prevent.
        if isinstance(_sub, ast.FormattedValue):
            _interpolated = True
        if isinstance(_sub, ast.Constant) and isinstance(_sub.value, str) \
           and "_already" in _sub.value:
            _interpolated = True

chk("and it is passed as an argument", _passed_as_arg,
    "the evaluate call should take _already as a parameter")
chk("  rather than built into the script", not _interpolated,
    "string-building a list into JS is how a quoting bug becomes a wrong slot")

print("\n2) THE RECORD IS WRITTEN WHERE THE UPLOADS HAPPEN")
upsrc = io.open(os.path.join(BASE, "oa_upload.py"), encoding="utf-8").read()
chk("uploads record the slot they filled", "def record_slot_upload(" in upsrc)
chk("and it is cleared per model", "_SLOT_LOADED.clear()" in upsrc,
    "carrying one model's filled slots into the next would block legitimate uploads")

print("\n3) THE SKIP LIST IS REAL, not empty by construction")
up.reset_slot_record()
chk("a fresh model starts with nothing filled", sorted(up._SLOT_LOADED.keys()) == [])
up.record_slot_upload(0, "image")
up.record_slot_upload(1, "image")
chk("filling two slots records both", sorted(up._SLOT_LOADED.keys()) == [0, 1],
    str(up._SLOT_LOADED))
chk("the indices are ints, matching what the page compares against",
    all(isinstance(k, int) for k in up._SLOT_LOADED),
    "indexOf on a list of strings never matches a numeric index — the skip would silently "
    "do nothing")
up.reset_slot_record()
chk("and the next model starts clean again", sorted(up._SLOT_LOADED.keys()) == [])

print("\n4) THE UPLOADER STILL DEMANDS A CLEAN SLOT")
# If this promise ever changes, the fix above is no longer necessary — and equally, nobody
# should "fix" a stacking bug by making the uploader tolerate a dirty slot.
chk("_upload_image_smart documents the requirement",
    "clean slot" in upsrc.lower(),
    "this is the contract the create-truth pass was breaking")

print("\n5) IT IS RECORDED WHERE THE FILE LANDS, not at one caller")
# THE BUG THIS SECTION EXISTS FOR. Section 2 above asked only whether record_slot_upload is
# DEFINED, and it was — so every check passed while the record was empty for most models.
# It was CALLED from exactly one place in the whole app (one branch of one profile handler),
# while files reach a slot through several paths. So _SLOT_LOADED, described two modules away
# as "the ground truth — every slot WE filled for this model", was usually {} — and both
# things that read it are therefore inert:
#   * this suite's own subject: the fill loop skips slots in the record. No keys, no skips,
#     and a chooser+crop upload reads as an EMPTY slot in the DOM, so it stacks a second file.
#   * the wrong-type failsafe compares each slot to what we put there; nothing recorded,
#     nothing compared.
import ast as _ast  # noqa: E402

# Every place a file is actually put into an indexed slot must go through the recorder.
_unrecorded = []
for _f in ("oa_upload.py", "oa_create.py", "oa_profiles.py"):
    _src = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    _t = _ast.parse(_src)
    for _n in _ast.walk(_t):
        if not (isinstance(_n, _ast.Call) and isinstance(_n.func, _ast.Attribute)
                # BOTH SHAPES. Playwright has two ways to hand a file to the page:
                # set_input_files on an <input>, and set_files on a FileChooser. This check
                # looked only at the first, so it never examined the chooser paths at all —
                # and those are exactly the invisible ones the record exists for, since a
                # chooser+crop upload leaves the <input> empty. It reported full coverage while
                # inspecting three of the five landings. Third time this session a check has
                # matched one shape of a two-shape thing (see also the atomic-write guard,
                # which missed pathlib writes for the same reason).
                and _n.func.attr in ("set_input_files", "set_files")):
            continue
        _seg = _ast.get_source_segment(_src, _n) or ""
        if "[]" in _seg:
            continue                       # clearing a slot — handled below
        # inside place_file_in_slot itself is the one legitimate raw call
        _owner = None
        for _fn in _ast.walk(_t):
            if (isinstance(_fn, (_ast.FunctionDef, _ast.AsyncFunctionDef))
                    and _fn.lineno <= _n.lineno <= _fn.end_lineno):
                if _owner is None or _fn.lineno > _owner.lineno:
                    _owner = _fn
        if _owner is not None and _owner.name == "place_file_in_slot":
            continue
        # ASK PER PATH, NOT PER FUNCTION. A function-level check passes as soon as the function
        # records ANYWHERE, and that hid a real gap: upload_reference_image_to_slot records on
        # its indexed path and returns True from a chooser fallback that did not. Same mistake
        # in the same shape as the atomic-write guard, which also had to move from per-function
        # to per-write. So: from the landing, walk forward to the next `return` and require the
        # record (or an explicit written reason there is none) before it.
        _after = _src.splitlines()[_n.lineno:_owner.end_lineno] if _owner else []
        _upto = []
        for _l in _after:
            _upto.append(_l)
            if _l.strip().startswith("return"):
                break
        _window = "\n".join(_upto)
        # ONE legitimate exception, named rather than pattern-matched:
        # _upload_image_via_label_chooser has a single caller, _upload_image_smart, which
        # records on success. If it ever gains a second caller this must be revisited.
        if _owner is not None and _owner.name == "_upload_image_via_label_chooser":
            _callers = [g for g in ("oa_upload.py", "oa_create.py", "oa_profiles.py",
                                    "otoy_automation.py")
                        if "_upload_image_via_label_chooser(" in
                        io.open(os.path.join(BASE, g), encoding="utf-8").read()
                        .replace("async def _upload_image_via_label_chooser(", "")]
            chk("the label-chooser path still has exactly one recording caller",
                _callers == ["oa_upload.py"], f"{_callers} — its caller records for it; a new "
                f"caller elsewhere would upload without recording")
            continue
        if not ("record_slot_upload" in _window or "place_file_in_slot" in _window
                or "NOTHING IS RECORDED HERE" in _window):
            _unrecorded.append(f"{_f}:{_n.lineno} in {_owner.name if _owner else '?'}()")
chk("every indexed file placement records the slot", not _unrecorded,
    f"{_unrecorded} — an unrecorded upload reads as an empty slot and gets a second file "
    f"stacked on it")

# THE INVISIBLE PATH is the one that must not be missed: the site's own chooser + crop dialog
# leaves the <input> empty and the placeholder text in place, so the DOM cannot see it at all.
_smart = upsrc[upsrc.index("async def _upload_image_smart"):]
_smart = _smart[:_smart.index("\nasync def ", 10)]
chk("the chooser+crop branch records its upload",
    "record_slot_upload(input_index" in _smart,
    "this is the ONE path the DOM genuinely cannot see — the entire reason the record exists")
chk("and so does the plain-input fallback", "place_file_in_slot(page, input_index" in _smart)

# AND THE MIRROR. A record that outlives its file is worse than none: the fill loop treats the
# slot as taken and skips it forever, so a genuinely empty slot never gets filled and Create
# stays disabled. Nothing forgot the record when a slot was cleared.
chk("clearing a slot forgets the record", "def forget_slot_upload(" in upsrc)
_clears = []
for _f in ("oa_upload.py", "oa_create.py"):
    _src = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    # CODE ONLY. forget_slot_upload's own docstring explains the bug by quoting
    # set_input_files([]), and a plain line scan reported that docstring as an unfixed clear
    # site. Fourth time this session a check has read its own prose as evidence of the bug it
    # describes — the better the comment, the more certain the false failure.
    _spans = []
    for _n in _ast.walk(_ast.parse(_src)):
        if (isinstance(_n, _ast.Expr) and isinstance(_n.value, _ast.Constant)
                and isinstance(_n.value.value, str)):
            _spans.append((_n.lineno, getattr(_n, "end_lineno", _n.lineno)))
    for _i, _l in enumerate(_src.splitlines(), 1):
        if "set_input_files([])" not in _l:
            continue
        if _l.strip().startswith("#") or any(lo <= _i <= hi for lo, hi in _spans):
            continue
        _near = "\n".join(_src.splitlines()[_i - 1:_i + 2])
        if "forget_slot_upload" not in _near:
            _clears.append(f"{_f}:{_i}")
chk("every slot-clear forgets it", not _clears,
    f"{_clears} — the record would vouch for a file that is no longer there")

# BEHAVIOUR: record, forget, and the type that gets recorded.
up.reset_slot_record()
up.record_slot_upload(2, "video")
chk("a recorded slot is remembered", up._SLOT_LOADED.get(2) == "video")
up.forget_slot_upload(2)
chk("and forgetting really removes it", 2 not in up._SLOT_LOADED, str(up._SLOT_LOADED))
up.forget_slot_upload(99)
chk("forgetting a slot that was never recorded is harmless", up._SLOT_LOADED == {})
chk("the media type comes from the file's own extension, not the page",
    (up._media_type_of("a/b/c.mp4"), up._media_type_of("x.PNG"),
     up._media_type_of("y.wav"), up._media_type_of("z.txt"),
     # A LIST, because the multi-view 3D profile drops several angles into one dropzone.
     # Without handling it, str(list) is parsed as a filename and the type is lost.
     up._media_type_of(["v1.png", "v2.png"]), up._media_type_of([]))
    == ("video", "image", "audio", None, "image", None),
    "asking the page is what deleted correct files 44 times in one run — a video slot shows "
    "an <img> poster frame for a moment")
up.reset_slot_record()

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
