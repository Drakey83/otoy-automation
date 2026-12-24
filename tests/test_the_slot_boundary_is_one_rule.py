"""The slot-boundary rule and the slot-type detector, RUN — not grepped, not re-typed.

WHY THIS SUITE EXISTS. A review broke the slot-type detector — made `_slot_media_type_at` always
answer "I don't know", which is the whole file-type FAILSAFE — and ran the entire 96-suite gate
against it. Nothing went red. The only thing that objected was the structural budget, complaining
that oa_upload.py had grown by one line.

Two suites were supposed to cover this and could not:

  test_the_guards_actually_guard.py   greps _upload_image_smart for four literal strings. Neuter
                                      the function they call and every string is still there.
  test_file_type_scope.py             hand-writes its own JavaScript copy of the boundary rule and
                                      asserts against that. It was the SIXTEENTH copy — the engine
                                      had fifteen, pasted inline, byte-identical.

The fifteen are now one shared constant in oa_slot_boundary.py, which is what makes this suite
possible: there is a single string to import, so a test can run the real rule instead of agreeing
with its own copy of it.

HOW IT RUNS WITHOUT A BROWSER. The rule is JavaScript, so it needs a JS engine — but not a DOM
the size of Chromium. Node plus about sixty lines of stub elements is enough for a predicate whose
whole vocabulary is querySelectorAll, tagName, parentElement, textContent, getAttribute and
getBoundingClientRect. That matters more than elegance: it means the money-path failsafe is
checked on every commit rather than in the browser tier that only runs when someone remembers.

WHAT IT WOULD CATCH. Changing the tag list, changing the 0.6, dropping the multi-input clause,
reordering video/audio/image so a generic "image" wins an MP3 slot, or gutting the detector.
Each of those is a real failure that reached production once.
"""
import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_slot_boundary as SB                                            # noqa: E402

NODE = shutil.which("node")
if not NODE:
    print("SUITE SKIPPED — node is not on PATH, and this suite runs real JavaScript")
    sys.exit(0)


# --------------------------------------------------------------------------------------------
print("1) THERE IS EXACTLY ONE COPY OF THE RULE")
# A ratchet, in the project's usual sense: this must MATCH, not merely not-exceed. Fifteen copies
# is how the rule became untestable, and one new inline copy is how it would happen again.

inline = 0
offenders = []
for fn in sorted(os.listdir(BASE)):
    if not fn.endswith(".py") or fn == "oa_slot_boundary.py":
        continue
    src = io.open(os.path.join(BASE, fn), encoding="utf-8").read()
    n = src.count("window.__otoySlotStop=")
    if n:
        inline += n
        offenders.append(f"{fn} x{n}")
chk("no module carries its own copy of the predicate", inline == 0,
    f"inline copies found in {offenders} — write SLOT_STOP( and wrap with with_slot_stop()")

users = [fn for fn in os.listdir(BASE)
         if fn.endswith(".py") and "SLOT_STOP(" in io.open(os.path.join(BASE, fn),
                                                           encoding="utf-8").read()
         and fn != "oa_slot_boundary.py"]
chk(f"the shared rule has real users ({len(users)})", len(users) >= 4, str(sorted(users)))
chk("expanding the marker produces the predicate",
    SB.with_slot_stop("if (SLOT_STOP(el))") == f"if ({SB.SLOT_STOP_JS}(el))")


print("\n1b) AND ONE COPY OF WHICH WORDS MEAN WHICH KIND OF FILE")
# The keyword table was pasted into five scripts and all five had DRIFTED — they disagreed about
# .heic, .avi, .mkv and .aac, so the detector and the wrong-file-clearing pass could look at one
# slot and classify it differently. Found by mutation-testing this suite, not by reading.
tables = 0
for fn in sorted(os.listdir(BASE)):
    if not fn.endswith(".py") or fn == "oa_slot_boundary.py":
        continue
    body = io.open(os.path.join(BASE, fn), encoding="utf-8").read()
    tables += len(re.findall(r"image\s*:\s*\[\s*'jpg'", body))
chk("no script carries its own keyword table", tables == 0,
    f"{tables} inline table(s) — write MEDIA_KW or MEDIA_KW_WORDS instead")

fmt = SB.with_slot_stop("MEDIA_KW")
words = SB.with_slot_stop("MEDIA_KW_WORDS")
for ext, kind in (("heic", "image"), ("avif", "image"), ("bmp", "image"),
                  ("mkv", "video"), ("avi", "video"), ("m4v", "video"),
                  ("aac", "audio"), ("aiff", "audio")):
    chk(f"  every script now knows .{ext} is {kind}", f"'{ext}'" in fmt,
        "this one was recognised by a single copy and unknown to the rest")

# The two tables are NOT the same, and that separation is the reason unifying was safe: a script
# reading a machine-written `accept` attribute must not match the word "voice", or a slot
# described as wanting "a still image of the speaker" flips from audio to image.
chk("the prose words are opt-in, not in the format table",
    "voice" not in fmt and "footage" not in fmt,
    "format matching must not pick up words from a slot's description")
chk("...and present when a script asks for them",
    "'voice'" in words and "'footage'" in words and "'speech'" in words)
chk("both tables agree about actual formats",
    all(f"'{e}'" in words for e in ("heic", "mkv", "aac")))


# --------------------------------------------------------------------------------------------
# The detector's JavaScript, lifted out of the engine rather than retyped. If someone rewrites
# _slot_media_type_at this test reads the rewrite.
up = io.open(os.path.join(BASE, "oa_upload.py"), encoding="utf-8").read()
tree = ast.parse(up)
detector_js = None
for node in ast.walk(tree):
    if isinstance(node, ast.AsyncFunctionDef) and node.name == "_slot_media_type_at":
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str) \
               and "querySelectorAll" in sub.value:
                detector_js = SB.with_slot_stop(sub.value)
chk("the detector's script was found in oa_upload", detector_js is not None,
    "_slot_media_type_at no longer contains a page.evaluate script")
if detector_js is None:
    print("\nFAILURES ABOVE")
    sys.exit(1)


DOM = r"""
// A DOM only as big as the rule's vocabulary. Elements are plain objects; the tree is explicit.
// `window` first: the predicate caches itself on it, which is what makes it survive a navigation
// in the real browser, and is the one global Node does not already have.
globalThis.window = globalThis;
let VW = 1000, VH = 800;
class El {
  constructor(tag, opts = {}) {
    this.tagName = tag.toUpperCase();
    this.attrs = opts.attrs || {};
    this.own = opts.text || '';
    this.w = opts.w === undefined ? 100 : opts.w;
    this.h = opts.h === undefined ? 100 : opts.h;
    this.children = [];
    this.parentElement = null;
  }
  add(c) { c.parentElement = this; this.children.push(c); return this; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  getBoundingClientRect() { return { width: this.w, height: this.h }; }
  get textContent() {
    return this.own + this.children.map(c => c.textContent).join(' ');
  }
  descendants() { return this.children.flatMap(c => [c, ...c.descendants()]); }
  querySelectorAll(sel) {
    const all = this.descendants();
    if (/input\[type=("|')?file/.test(sel)) {
      return all.filter(e => e.tagName === 'INPUT' && e.attrs.type === 'file');
    }
    return all;
  }
}
globalThis.El = El;
globalThis.setViewport = (w, h) => { VW = w; VH = h; };
Object.defineProperty(globalThis, 'innerWidth',  { get: () => VW });
Object.defineProperty(globalThis, 'innerHeight', { get: () => VH });
globalThis.mount = (root) => { globalThis.document = {
  querySelectorAll: (sel) => root.querySelectorAll(sel),
}; };
"""


def run_js(script):
    """Run a snippet with the stub DOM and the engine's real rule available."""
    proc = subprocess.run(
        [NODE, "--input-type=module", "-e", DOM + script],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if proc.returncode != 0:
        return {"error": (proc.stderr or "").strip()[-400:]}
    return json.loads(proc.stdout.strip() or "null")


def detect(build_js, idx=0, viewport=None):
    """Build a tree in JS, then ask the ENGINE'S detector what the slot accepts."""
    vp = f"setViewport({viewport[0]}, {viewport[1]});" if viewport else ""
    return run_js(f"""
{vp}
const root = (() => {{ {build_js} }})();
mount(root);
const fn = {detector_js};
console.log(JSON.stringify(fn({idx})));
""")


# --------------------------------------------------------------------------------------------
print("\n2) THE DETECTOR READS WHAT A SLOT ACTUALLY ACCEPTS")

cases = [
    ("an audio-only slot is audio, from its accept attribute", "audio", """
        const box = new El('div');
        box.add(new El('input', {attrs: {type: 'file', accept: '.mp3,.wav'}}));
        return box;"""),
    ("an image slot is image", "image", """
        const box = new El('div');
        box.add(new El('input', {attrs: {type: 'file', accept: 'image/png,image/jpeg'}}));
        return box;"""),
    ("a video slot is video", "video", """
        const box = new El('div');
        box.add(new El('input', {attrs: {type: 'file', accept: 'video/mp4'}}));
        return box;"""),
    ("with no accept, the slot's own Supported Formats line decides", "audio", """
        const box = new El('div', {text: 'Supported Formats: MP3, WAV.'});
        box.add(new El('input', {attrs: {type: 'file'}}));
        return box;"""),
    ("a slot that says nothing at all is left unknown", None, """
        const box = new El('div', {text: 'Upload a file'});
        box.add(new El('input', {attrs: {type: 'file'}}));
        return box;"""),
]
for label, want, build in cases:
    got = detect(build)
    chk(label, got == want, f"expected {want!r}, got {got!r}")


print("\n3) VIDEO AND AUDIO BEAT A STRAY 'IMAGE' — the ordering is load-bearing")
# 'image' appearing anywhere in the blob must not win a slot whose formats are clearly mp4/mp3,
# which is why the loop tries video and audio first.
#
# THE WORDING HERE IS DELIBERATE, and my first attempt at it was worthless. I wrote
# "Supported Formats: MP4. Use a still image as the cover." — but the format-line regex is
# `supported formats?:\s*([^.]*)`, which stops dead at the first full stop, so "image" never
# reached the blob and the case passed whichever order the loop used. Mutation testing is what
# said so: flipping the loop to image-first left this green. The distractor has to be INSIDE the
# captured run of text to test anything.
got = detect("""
    const box = new El('div', {text: 'Supported Formats: MP4, MOV (a still image will not work)'});
    box.add(new El('input', {attrs: {type: 'file'}}));
    return box;""")
chk("an mp4 slot that mentions the word 'image' is still video", got == "video",
    f"got {got!r} — a picture would be uploaded into a video slot")

got = detect("""
    const box = new El('div', {text: 'Supported Formats: WAV, MP3 (not an image)'});
    box.add(new El('input', {attrs: {type: 'file'}}));
    return box;""")
chk("and an mp3 slot that mentions it is still audio", got == "audio",
    f"got {got!r} — this is the PNG-into-an-MP3-slot shape exactly")


print("\n4) THE BOUNDARY — the Wan v2.6 bug, which is the reason any of this exists")
# A model with a SINGLE file input, an audio slot, and the form's own text elsewhere describing
# pictures. The walk must stop before it reaches that text. If it climbs, the slot reads as
# 'image' and a PNG goes into an MP3-only slot — a wasted generation on every run.
got = detect("""
    const form = new El('form', {text: 'Supported Formats: PNG, JPG for the preview thumbnail.'});
    const slot = new El('div', {text: 'Reference audio'});
    slot.add(new El('input', {attrs: {type: 'file', accept: '.mp3'}}));
    form.add(slot);
    return form;""")
chk("the form's picture text cannot reach a single audio slot", got == "audio",
    f"got {got!r} — this is the live Wan v2.6 [T2V] failure")

got = detect("""
    const form = new El('form', {text: 'Supported Formats: PNG, JPG.'});
    const slot = new El('div');
    slot.add(new El('input', {attrs: {type: 'file'}}));
    form.add(slot);
    return form;""")
chk("and with no signal of its own it stays unknown rather than guessing from the form",
    got is None, f"got {got!r} — the walk climbed to FORM, which describes everything")

got = detect("""
    const outer = new El('div', {text: 'Supported Formats: WAV'});
    const many  = new El('div');
    const a = new El('div'); a.add(new El('input', {attrs: {type: 'file'}}));
    const b = new El('div'); b.add(new El('input', {attrs: {type: 'file'}}));
    many.add(a); many.add(b);
    outer.add(many);
    return outer;""")
chk("a wrapper holding two slots stops the walk — its text describes both, so neither",
    got is None, f"got {got!r} — one slot claimed text belonging to a pair")

got = detect("""
    const panel = new El('div', {text: 'Supported Formats: WAV', w: 900, h: 700});
    const slot  = new El('div');
    slot.add(new El('input', {attrs: {type: 'file'}}));
    panel.add(slot);
    return panel;""", viewport=(1000, 800))
chk("an element covering most of the window is furniture, not a slot label",
    got is None, f"got {got!r} — 900x700 of a 1000x800 window is 78%")

got = detect("""
    const panel = new El('div', {text: 'Supported Formats: WAV', w: 400, h: 300});
    const slot  = new El('div');
    slot.add(new El('input', {attrs: {type: 'file'}}));
    panel.add(slot);
    return panel;""", viewport=(1000, 800))
chk("...but a modest panel one level up IS the slot's label", got == "audio",
    f"got {got!r} — 400x300 is 15%, well inside the boundary; stopping here loses real labels")


print("\n5) THE SECOND SLOT IS READ AS ITSELF, NOT AS THE FIRST")
# Indexing is by document order across every file input on the page. Getting this wrong fills the
# right slot with the wrong file and reports success.
build = """
    const form = new El('form');
    const one = new El('div', {text: 'Supported Formats: PNG'});
    one.add(new El('input', {attrs: {type: 'file'}}));
    const two = new El('div', {text: 'Supported Formats: MP3'});
    two.add(new El('input', {attrs: {type: 'file'}}));
    form.add(one); form.add(two);
    return form;"""
chk("slot 0 is the image one", detect(build, idx=0) == "image", str(detect(build, idx=0)))
chk("slot 1 is the audio one", detect(build, idx=1) == "audio", str(detect(build, idx=1)))
chk("a slot that does not exist is unknown, not a crash", detect(build, idx=9) is None)


print("\n6) THE CHOKEPOINT STILL ASKS, AND STILL DIVERTS")
# These read the source, which is weaker — but the answer they depend on is now genuinely tested
# above, so the pair together is a real check rather than two greps agreeing with each other.
start = up.index("async def _upload_image_smart")
body = up[start:up.index("\nasync def ", start + 10)]
_pool_start = up.index("def _pool_for(media_type):")
_pool_src = up[_pool_start:up.index(chr(10) + "def ", _pool_start + 10)]
chk("the chokepoint asks the slot what it accepts",
    "_slot_media_type_at(page, input_index)" in body,
    "without asking, it cannot know the slot is audio-only")
chk("  and supplies the right kind rather than leaving the slot empty",
    "_slot_type in ('video', 'audio')" in body and "_pool_for(_slot_type)" in body)
chk("  through a lookup that knows this model's own pools",
    "_video_pool_for_model" in _pool_src and "_audio_pool_for_model" in _pool_src
    and "_image_pool_for_model" in _pool_src)
chk("  an image is only remembered as the card's picture when it went into an image slot",
    "_slot_type not in ('video', 'audio')" in body and "record_uploaded_image" in body,
    "remembering a picture that was never uploaded puts a wrong thumbnail on the card")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
