"""A model parked for the end-of-run retry learns from the failure that parked it.

REPORTED TWICE IN ONE DAY, on two different Kling models:

    Kling Video v3 [Pro] [I2V] · 32.5s · Unsupported file type.
                                 Supported formats: JPG, JPEG, PNG, GIF, WEBP.

    "why didnt it self heal an learn permanently?"

IT NEVER HAD THE CHANCE, and every other part of the machinery was correct. `classify_error`
recognises that message and returns FILE_FORMAT. `record_failure` knows exactly what to do with
it: force local uploads for this model, and narrow its future picks to the formats the error
named. Both were right the whole time.

What was wrong is that nothing called them. When a first attempt fails, the model is parked for
the end-of-run drain — deliberate, so one bad model cannot hold thirty healthy ones behind it —
and that path dropped straight to the retry queue. `record_failure` was called from exactly two
places: the final-failure branch, and the drain. So a model learned nothing unless it exhausted
every attempt.

WORSE THAN MERELY LATE. If the drain attempt then happened to pick a valid format at random —
which it often would, since most of the pool is JPG and PNG — `record_success` cleared the slate
and the model went into the next run knowing nothing. The same rejection, every run, for a fault
the app diagnosed correctly every single time and then threw away.

So the learning happens at the park, BEFORE the retry, which also means the retry is the first
thing to benefit rather than a repeat of the attempt that just failed.
"""
import ast
import io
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


import oa_learning as L                                                  # noqa: E402

REAL = "Unsupported file type. Supported formats: JPG, JPEG, PNG, GIF, WEBP."
MODEL = "Kling Video v3 [Pro] [I2V]"


print("1) THE MESSAGE THE SITE ACTUALLY SENDS IS UNDERSTOOD")
# Verbatim from the run log, punctuation included. A classifier tested only against a paraphrase
# is a classifier tested against itself.
chk("the real rejection is classified as a format problem",
    L.classify_error(REAL) == "FILE_FORMAT", L.classify_error(REAL))

print("\n2) AND ACTING ON IT PRODUCES THE RIGHT LESSON")
L._FORCE_LOCAL_MODELS.discard(MODEL)
L._LEARNED_FORMATS.pop(MODEL, None)
# "The platform picker is what fed it the bad format" is now ENFORCED, not assumed
# (2026-08-22): the latch requires platform provenance, so this suite records the
# platform pick the scenario has always described.
L.note_upload_source("image", "platform")
try:
    hints = L.record_failure({}, MODEL, REAL, 0)
finally:
    L.reset_upload_sources()
entry = hints.get(MODEL, {})
chk("the model is switched to local uploads", entry.get("force_local") is True,
    "the platform picker is what fed it the bad format")
chk("  and it is remembered outside the hint file too", MODEL in L._FORCE_LOCAL_MODELS,
    "the in-memory set is what the next upload actually reads")
chk("the formats the error named are learned",
    entry.get("allowed_formats", {}).get("image") == ["gif", "jpeg", "jpg", "png", "webp"],
    str(entry.get("allowed_formats")))
chk("  and are readable by the picker", L._LEARNED_FORMATS.get(MODEL, {}).get("image"),
    "learned into the hint and not into the lookup would be learning nothing")

# TIGHTENING ONLY. A second, narrower rejection must not widen the first — that would undo the
# lesson and let the rejected format back into the pool.
hints = L.record_failure(hints, MODEL, "Unsupported file type. Supported formats: PNG.", 0)
chk("a later, narrower rejection tightens rather than replaces",
    hints[MODEL]["allowed_formats"]["image"] == ["png"],
    str(hints[MODEL]["allowed_formats"]))
L._FORCE_LOCAL_MODELS.discard(MODEL)
L._LEARNED_FORMATS.pop(MODEL, None)


print("\n3) THE PARK PATH CALLS IT — which is the whole defect")
src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
tree = ast.parse(src)

# Located from the retry queue rather than by line number, so this keeps pointing at the right
# code if it moves.
owner = {}
for f in ast.walk(tree):
    if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for k in ast.walk(f):
            owner[k] = f
park = next((n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "append"
             and "timeout_retry_queue" in (ast.get_source_segment(src, n) or "")), None)
chk("the park was found", park is not None)

if park:
    holder = owner.get(park)
    body = "\n".join(src.splitlines()[holder.lineno - 1:holder.end_lineno])
    # The park is a `break`, so everything between the append and that break is what runs on the
    # way out. record_failure has to be inside that window or it never happens on this path.
    after = body[body.index("timeout_retry_queue.append("):]
    window = after[:after.index("break")]
    chk(f"the parked model records its failure before it leaves ({holder.name})",
        "learn_from_failure(" in window,
        "this is where a first-attempt failure actually goes; without this the model learns "
        "nothing unless it exhausts every attempt, and learns nothing at all if the end-of-run "
        "retry happens to pick a good file")
    chk("  and keeps what it learned", "hints = learn_from_failure(" in window,
        "the learning writers return the dict and every caller threads that return — dropping "
        "it breaks the contract (they mutate in place today, whatever the older comment here "
        "said about rebinding), which is a mistake this project has already made once")
    # AND PERSISTS IT. This was the ONE record_failure in the repo with no save_hints beside it,
    # and the drain's pre-emptive healer reads the hints from DISK — so the lesson recorded here
    # never reached the retry it was recorded for. The chokepoint records and writes together; a
    # bare record_failure in this window would mean the pairing had been undone by hand.
    chk("  and PERSISTS it — through the chokepoint, not a bare record_failure",
        "record_failure(" not in window and "save_hints(" not in window,
        "record_failure without save_hints is how a first failure's lesson stayed in memory while "
        "the retry read the file")


print("\n4) IT LEARNS BEFORE THE RETRY, NOT AFTER")
# The drain is the first thing that benefits: force_local and the learned formats are read on the
# next upload, so the retry is a genuinely different attempt rather than a repeat of the one that
# just failed for a known reason.
if park:
    order_ok = window.index("learn_from_failure(") > 0
    chk("the lesson is recorded on the way out of the failing attempt", order_ok)
    drain = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "learn_from_failure"]
    chk(f"and the other recorders are still there ({len(drain)} in this file)", len(drain) >= 4,
        "the final-failure branch and the end-of-run drain must keep recording too")

print("\n5) RECORDING AND PERSISTING CANNOT BE SEPARATED ANYWHERE")
# Fourteen sites paired record_* with save_hints by hand and the fifteenth did not. One writer
# that does both (oa_learning.learn_from_failure / learn_from_success) is only a fix if nothing
# goes around it — so no engine module may call the bare writers. The two bare names still exist
# for the module that owns them and for the suites that drive them against a temp dict; the
# rule is about every OTHER root module. Comments and docstrings are stripped first: this file's
# own prose names record_failure a dozen times, and a check that reads its own documentation is
# this project's most repeated blind spot.
import io as _io                                                          # noqa: E402
import os as _os                                                          # noqa: E402
import re as _re                                                          # noqa: E402
_bare = []
for _f in sorted(_os.listdir(BASE)):
    if not _f.endswith(".py") or _f == "oa_learning.py":
        continue
    _s = _io.open(_os.path.join(BASE, _f), encoding="utf-8", errors="replace").read()
    _code = _re.sub(r'"""[\s\S]*?"""', "", "\n".join(l.split("#", 1)[0] for l in _s.splitlines()))
    for _m in _re.finditer(r"(?<![\w.])(?:_oa\.)?(record_failure|record_success|save_hints)\s*\(", _code):
        _bare.append(f"{_f}:{_code[:_m.start()].count(chr(10)) + 1} {_m.group(1)}")
chk(f"no engine module records without persisting ({len(_bare)} bare calls)", not _bare,
    "; ".join(_bare[:6]) + " — use learn_from_failure / learn_from_success")
chk("  and the chokepoint exists where the learning lives",
    "def learn_from_failure(" in _io.open(_os.path.join(BASE, "oa_learning.py"), encoding="utf-8").read()
    and "def learn_from_success(" in _io.open(_os.path.join(BASE, "oa_learning.py"), encoding="utf-8").read())

print("\n6) AND THE CHOKEPOINT REALLY WRITES THE FILE")
# Section 5 proves nobody goes around it; this proves it does what it says. Driven against a
# temporary hints file, never the real one — the real model_hints.json holds months of learning.
import tempfile as _tempfile                                              # noqa: E402
_tmpd = _tempfile.mkdtemp(prefix="otoy_learn_")
_real_file, _real_cache = L.HINTS_FILE, dict(L._HINTS_CACHE)
try:
    L.HINTS_FILE = _os.path.join(_tmpd, "model_hints.json")
    _h = L.learn_from_failure({}, "Probe Model", "Unsupported file type. Supported formats: PNG.", 0)
    chk("learn_from_failure returns the dict, with the recorder's count in it",
        isinstance(_h, dict) and _h.get("Probe Model", {}).get("consecutive_failures") == 1)
    _on_disk = {}
    if _os.path.exists(L.HINTS_FILE):
        import json as _json                                              # noqa: E402
        _on_disk = _json.load(_io.open(L.HINTS_FILE, encoding="utf-8"))
    # Asks for the count the RECORDER computed (a first failure is 1), not for the name the test
    # itself wrote — a check that finds its own input on disk would pass against a writer that
    # dumps the model name and nothing else.
    chk("  and the lesson is ON DISK the moment it is recorded",
        _on_disk.get("Probe Model", {}).get("consecutive_failures") == 1,
        f"file holds {_on_disk.get('Probe Model')!r} — recording without persisting is the whole defect")
    _h2 = L.learn_from_success(_h, "Probe Model")
    _on_disk2 = _json.load(_io.open(L.HINTS_FILE, encoding="utf-8"))
    chk("  the success twin persists too",
        _on_disk2.get("Probe Model", {}).get("consecutive_failures") == 0, _on_disk2.get("Probe Model"))
    # A locked file must be LOUD, not fatal: the first-failure site sits inside the submit loop.
    _orig_save = L.save_hints
    L.save_hints = lambda h: (_ for _ in ()).throw(OSError("locked"))
    try:
        _buf = _io.StringIO()
        import contextlib as _cl                                          # noqa: E402
        with _cl.redirect_stdout(_buf):
            _h3 = L.learn_from_failure(_h2, "Probe Model", "x", 0)
        chk("a save that fails is printed, not raised into the caller",
            isinstance(_h3, dict) and "could NOT write" in _buf.getvalue(), repr(_buf.getvalue())[:160])
    finally:
        L.save_hints = _orig_save
finally:
    L.HINTS_FILE = _real_file
    L._HINTS_CACHE.clear(); L._HINTS_CACHE.update(_real_cache)
    import shutil as _shutil                                              # noqa: E402
    _shutil.rmtree(_tmpd, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
