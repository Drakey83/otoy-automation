"""The file input names the extensions it accepts, in the page, before anything is sent.

DISCOVERY HAS BEEN CAPTURING THIS FOR MONTHS AND NOTHING READ IT:

    Otoy Studio Ltx 2 Extend Video   file_slots[0].accept_attr = ".mp4,.mov"
    Veed - Subtitles                 the same
    Workflow Utilities (Auto-subtitle)   the same — and refused ".mp4 or .mov" by the site

Our video pools hold webm: three of twenty-five local files and one of ninety-seven links. So
roughly one pick in eight handed those slots a file the input itself does not accept, and 183
models in the catalogue declare exactly that restriction.

IT ALSO EXPLAINS "NO MATCHING JOB EVER APPEARED", which had been the most opaque failure on the
board. A file the input refuses never attaches; the required slot stays empty; Create is a
no-op. There is no job to find because none was ever created — which is a very different thing
from a job that failed, and reads as a mystery until you know which.

WHY THIS SOURCE RANKS LAST. A rejection is the server's answer about a file we really sent, and
a schema description is the model's own published rule; both outrank a DOM attribute, which
describes the widget rather than the model. It is consulted only when neither of the other two
has anything to say — which, for these models, was always.

AND WHY TWO DISAGREEING SLOTS ANSWER NOTHING. formats_allowed_for is per model and per media
kind. A model with two video slots that accept different extensions cannot be described by one
list, and narrowing one slot by the other's rule is how a working model breaks.
"""
import io
import json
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


import oa_learning as L                                                  # noqa: E402
import oa_media_pools as mp                                              # noqa: E402

print("THE MODELS THAT WERE BEING HANDED A FILE THEIR OWN INPUT REFUSES")
for name in ("Otoy Studio Ltx 2 Extend Video", "Veed - Subtitles", "Runway Gen-4 - Aleph",
             "Workflow Utilities (Auto-subtitle)", "Workflow Utilities (Blend Video)"):
    got = L.formats_allowed_for(name, "video")
    chk(f"{name[:34]}: narrowed to what the slot accepts",
        sorted(got) == ["mov", "mp4"], f"got {got}")

print("\n...and the webm in our pools is what that excludes")
_pool = [u for u in (mp.url_pool_for("video") or [])]
_webm = [u for u in _pool if u.lower().split("?")[0].endswith(".webm")]
chk("the hosted video pool really does contain webm", bool(_webm),
    "if this ever becomes false the fix still holds, but the failure it prevents is gone")
_kept = mp._allowed_exts_for("Veed - Subtitles", "video", {".mp4", ".mov", ".webm"})
chk("  and the local narrowing drops it", ".webm" not in {e.lower() for e in _kept},
    f"kept {_kept}")

print("\nA MODEL WHOSE SLOT SAYS NOTHING IS UNCHANGED")
for name in ("LTX v2", "Rife"):
    chk(f"{name}: still unconstrained", L._formats_the_slot_accepts(name, "video") == [],
        "inventing a restriction here would narrow a pool for no reason")

print("\nTWO SLOTS THAT DISAGREE ANSWER NOTHING")
# One list cannot describe two different restrictions, and narrowing one slot by the other's
# rule is how a model that works today stops working.
import oa_model_knowledge as mk                                          # noqa: E402

_real = mk.requirements_for
try:
    mk.requirements_for = lambda _n: {"file_slots": [
        {"label": "A", "accepts": ["video"], "accept_attr": ".mp4,.mov"},
        {"label": "B", "accepts": ["video"], "accept_attr": ".webm"},
    ]}
    chk("disagreeing slots give no answer", L._formats_the_slot_accepts("X", "video") == [])
    mk.requirements_for = lambda _n: {"file_slots": [
        {"label": "A", "accepts": ["video"], "accept_attr": ".mp4,.mov"},
        {"label": "B", "accepts": ["audio"], "accept_attr": ".mp3"},
    ]}
    chk("  but a slot of a DIFFERENT kind is not a disagreement",
        L._formats_the_slot_accepts("X", "video") == ["mov", "mp4"],
        f"got {L._formats_the_slot_accepts('X', 'video')}")
    # A MIME-typed accept names no extensions, and reading "video" out of "video/mp4" as an
    # extension would narrow every pool to nothing.
    mk.requirements_for = lambda _n: {"file_slots": [
        {"label": "A", "accepts": ["video"], "accept_attr": "video/*"}]}
    chk("  and a MIME accept yields no extensions",
        L._formats_the_slot_accepts("X", "video") == [],
        f"got {L._formats_the_slot_accepts('X', 'video')}")
finally:
    mk.requirements_for = _real

print("\nAND IT RANKS BELOW WHAT THE SERVER AND THE SCHEMA SAY")
_realf = L._LEARNED_FORMATS.get("Veed - Subtitles")
try:
    L._LEARNED_FORMATS["Veed - Subtitles"] = {"video": ["mkv"]}
    chk("a rejection outranks the slot attribute",
        L.formats_allowed_for("Veed - Subtitles", "video") == ["mkv"],
        "the server's answer is about a file we really sent")
finally:
    if _realf is None:
        L._LEARNED_FORMATS.pop("Veed - Subtitles", None)
    else:
        L._LEARNED_FORMATS["Veed - Subtitles"] = _realf

print("\nHOW MANY MODELS THIS SPEAKS FOR")
_req = os.path.join(BASE, "model_requirements.json")
if os.path.exists(_req):
    _all = json.load(io.open(_req, encoding="utf-8"))
    _vid = sum(1 for n in _all if L._formats_the_slot_accepts(n, "video"))
    print(f"   {_vid} model(s) declare which video extensions they take")
    chk("this is a catalogue-wide rule, not a patch for three models", _vid >= 50,
        f"only {_vid} — the reader may have stopped matching the captured shape")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
