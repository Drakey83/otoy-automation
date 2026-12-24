"""A failure is judged by its own facts — its own uploads, a real cancel, and a file that was read.

THREE WAYS THE LEARNING LAYER JUDGED ONE THING BY ANOTHER.

1. ANOTHER MODEL'S UPLOADS. The week-long force-local latch asks "did a platform pick feed this
   model?" by reading a module-level record that the main loop clears per model. But the
   confirmation watcher records failures MINUTES later, for models the loop finished with long
   ago — so model A's rejection was judged against model B's provenance. The 2026-08-22 guard fixed
   provenance existence, not ownership; oa_learning's own comment counts 16 wrongly-latched models.
   Now the provenance travels WITH the submission (RUN.upload_sources, written at submit into the
   pending item beside enum_choices, the same journey the chosen options already make) and
   record_failure judges by the snapshot it is handed, falling back to the live record only for
   the main loop, whose record IS this model's.

2. A CANCEL THAT WAS AN ERROR. Two navigation sites and the re-login wait raised a plain
   Exception("Stop requested…") in a codebase whose cancel invariant is a BaseException
   (RunCancelled) precisely so the hundreds of `except Exception` blocks cannot swallow or record
   it. At least 9 of those 16 latches were recorded against "Stop requested" — the operator's
   click, filed as the model's fault. The three sites now raise the real cancel.

3. A FILE THAT WAS NEVER READ. load_hints fell back to {} on any exception and save_hints wrote
   unconditionally — the exact shape environment_config.read_json's (value, safe) contract closes,
   and closes for learned_constraints, model_costs, media_durations and the catalogue, but not for
   the hints file, which is rewritten many times per run. One torn read became {} and the next
   save durably wrote one model over every timeout override, accepted-format list, force-local
   latch and failure count on the machine. The hints loader now uses the shared reader and the
   saver refuses when the read was not safe — the same shape as _MODEL_COSTS_SAFE.
"""
import ast
import io
import json
import os
import re
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


import oa_learning as L                                                  # noqa: E402
from oa_current_model import RUN                                         # noqa: E402

WATCH = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
ENGINE = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
NAV = io.open(os.path.join(BASE, "oa_navigation.py"), encoding="utf-8").read()
CM = io.open(os.path.join(BASE, "oa_current_model.py"), encoding="utf-8").read()
LEARN = io.open(os.path.join(BASE, "oa_learning.py"), encoding="utf-8").read()

# ── 1. provenance travels with the submission ─────────────────────────────────────────────
print("1) THE UPLOAD PROVENANCE TRAVELS WITH THE SUBMISSION")
slots = CM[CM.index("__slots__ = ("):CM.index("def __init__")]
chk("RUN declares upload_sources (a real field, not a typo that does nothing)", "upload_sources" in slots)
chk("  and clears it per model, as it does enum_choices",
    CM.count("self.upload_sources = {}") >= 2, CM.count("self.upload_sources = {}"))
chk("the pending item records it at submit, beside the chosen options",
    '"upload_sources": dict(RUN.upload_sources or {})' in ENGINE
    and ENGINE.index('"enum_choices"') < ENGINE.index('"upload_sources"'))
sig = re.search(r"def record_failure\(([^)]*)\)", LEARN)
chk("record_failure can be handed the snapshot (upload_sources=None)",
    sig is not None and "upload_sources=None" in sig.group(1), sig.group(1) if sig else "no def")
sig2 = re.search(r"def learn_from_failure\(([^)]*)\)", LEARN)
chk("  and so can the chokepoint that persists it",
    sig2 is not None and "upload_sources=None" in sig2.group(1), sig2.group(1) if sig2 else "no def")
body = LEARN[LEARN.index("def record_failure("):]
body = body[:body.index("\ndef ", 10)]
chk("  the latch reads the snapshot, never the live record directly",
    "_UPLOAD_SOURCES.values()" not in body and "_sources.values()" in body,
    "a read of the module-level record inside record_failure is another model's uploads")

sites = [m for m in re.finditer(r"learn_from_failure\(hints, name, [^\n]*\)", WATCH)]
without = [m.group(0) for m in sites if 'upload_sources=item.get("upload_sources")' not in m.group(0)]
chk(f"every watcher site hands over the item's own provenance ({len(sites)} sites)",
    sites and not without, without[:3])

print("\n  live: the latch is judged by the snapshot, not by whichever model is current")
tmpd = tempfile.mkdtemp(prefix="otoy_prov_")
_real_hints = L.HINTS_FILE
_real_force = set(L._FORCE_LOCAL_MODELS)
_real_sources = dict(L._UPLOAD_SOURCES)
try:
    L.HINTS_FILE = os.path.join(tmpd, "model_hints.json")
    FORMAT_ERR = "Unsupported file type. Supported formats: PNG, JPG."

    def judged(model, **kw):
        """record_failure, with a recorder that cannot take the snapshot reported as a failed
        check rather than a stack trace (the pre-fix signature has no such parameter)."""
        try:
            return L.record_failure({}, model, FORMAT_ERR, 0, **kw).get(model, {})
        except TypeError as e:
            return {"force_local": f"NOT JUDGEABLE: {e}"}

    # the LIVE record says the current model used a platform pick...
    L.reset_upload_sources()
    L.note_upload_source("image", "platform")
    # ...but the failure being recorded belongs to an EARLIER model whose files were all ours
    h = judged("Earlier Model", upload_sources={})
    chk("a snapshot with no platform pick does not latch, whatever the live record says",
        not h.get("force_local"), h)
    # and the other way round: the live record is empty, the snapshot says platform
    L.reset_upload_sources()
    h = judged("Platform Model", upload_sources={"image": "platform"})
    chk("a snapshot with a platform pick latches, whatever the live record says",
        h.get("force_local") is True, h)
    # the main loop passes nothing and is judged by the live record, as before
    L.note_upload_source("image", "platform")
    h = L.record_failure({}, "Current Model", FORMAT_ERR, 0)
    chk("with no snapshot (the main loop) the live record still decides",
        h["Current Model"].get("force_local") is True, h["Current Model"])
    L.reset_upload_sources()
    _run_rec = lambda: getattr(RUN, "upload_sources", "NO SUCH FIELD")   # noqa: E731
    chk("  and RUN carries the same record the module does",
        _run_rec() == {} and L._UPLOAD_SOURCES == {}, _run_rec())
    L.note_upload_source("audio", "platform")
    chk("  written on both when a platform pick is noted", _run_rec() == {"audio": "platform"}, _run_rec())
    L.reset_upload_sources()
    chk("  and cleared on both when the form is reset", _run_rec() == {}, _run_rec())
finally:
    L.HINTS_FILE = _real_hints
    L._FORCE_LOCAL_MODELS.clear(); L._FORCE_LOCAL_MODELS.update(_real_force)
    L._UPLOAD_SOURCES.clear(); L._UPLOAD_SOURCES.update(_real_sources)
    if hasattr(RUN, "upload_sources"):
        RUN.upload_sources = dict(_real_sources)
    shutil.rmtree(tmpd, ignore_errors=True)

# ── 2. a cancel is a cancel ───────────────────────────────────────────────────────────────
print("\n2) A CANCEL IS RAISED AS THE REAL CANCEL, NEVER AS A PLAIN EXCEPTION")


def plain_stop_raises(src):
    out = []
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call) and getattr(n.exc.func, "id", "") == "Exception":
            args = n.exc.args
            if args and isinstance(args[0], ast.Constant) and "Stop requested" in str(args[0].value):
                out.append(n.lineno)
    return out


nav_plain, eng_plain = plain_stop_raises(NAV), plain_stop_raises(ENGINE)
chk("oa_navigation raises no plain Exception('Stop requested…')", not nav_plain, nav_plain)
chk("otoy_automation raises no plain Exception('Stop requested…')", not eng_plain, eng_plain)
chk("  the navigation retry asks the cancel helper instead",
    NAV.count("_raise_if_cancelled()") >= 2 and "_raise_if_cancelled" in NAV[:NAV.index("\ndef ")],
    f"{NAV.count('_raise_if_cancelled()')} calls; imported: {'_raise_if_cancelled' in NAV[:NAV.index(chr(10) + 'def ')]}")
import oa_cancel as C                                                    # noqa: E402
chk("  and the helper raises a BaseException, which no `except Exception` can swallow or record",
    issubclass(C.RunCancelled, BaseException) and not issubclass(C.RunCancelled, Exception))

# ── 3. the hints file behind the safe reader ─────────────────────────────────────────────
print("\n3) THE HINTS FILE IS READ THROUGH THE SHARED READER, AND NEVER WRITTEN OVER A TORN READ")
loader = LEARN[LEARN.index("def load_hints("):]
loader = loader[:loader.index("\ndef ", 10)]
chk("load_hints reads through environment_config.read_json", "read_json(" in loader and "json.load(" not in loader)
chk("  and remembers whether the read was safe", "_HINTS_SAFE" in loader)
saver = LEARN[LEARN.index("def save_hints("):]
saver = saver[:saver.index("\ndef ", 10)]
chk("save_hints refuses when it was not", "_HINTS_SAFE" in saver and "return" in saver)

TORN = '{"Real Model": {"timeout_override": 900, "allowed_formats": {"image": ["png"]}}, "Another"'
tmpd = tempfile.mkdtemp(prefix="otoy_torn_hints_")
_real_hints, _real_cache, _real_safe = L.HINTS_FILE, dict(L._HINTS_CACHE), getattr(L, "_HINTS_SAFE", True)
try:
    L.HINTS_FILE = os.path.join(tmpd, "model_hints.json")
    io.open(L.HINTS_FILE, "w", encoding="utf-8").write(TORN)
    L._HINTS_CACHE.update(stamp=None, hints=None)
    got = L.load_hints()
    chk("live: a torn hints file loads as an empty default so the run can continue", got == {}, str(got)[:80])
    chk("  and the damaged bytes are kept beside it", os.path.exists(L.HINTS_FILE + ".corrupt"))
    L.learn_from_failure(got, "Probe Model", "Unsupported file type. Supported formats: PNG.", 0)
    after = io.open(L.HINTS_FILE, encoding="utf-8").read()
    chk("  and recording a lesson does NOT replace the file with a one-model file",
        after == TORN, f"on disk now: {after[:70]!r}")
    # a healthy file is still written, as always
    good = os.path.join(tmpd, "good_hints.json")
    io.open(good, "w", encoding="utf-8").write(json.dumps({"Real Model": {"timeout_override": 900}}))
    L.HINTS_FILE = good
    L._HINTS_CACHE.update(stamp=None, hints=None)
    got = L.load_hints()
    L.learn_from_failure(got, "Probe Model", "Unsupported file type. Supported formats: PNG.", 0)
    on_disk = json.load(io.open(good, encoding="utf-8"))
    chk("  while a readable file takes the lesson and keeps what it had",
        "Real Model" in on_disk and on_disk.get("Probe Model", {}).get("consecutive_failures") == 1,
        list(on_disk))
finally:
    L.HINTS_FILE = _real_hints
    L._HINTS_CACHE.clear(); L._HINTS_CACHE.update(_real_cache)
    if hasattr(L, "_HINTS_SAFE"):
        L._HINTS_SAFE = _real_safe
    shutil.rmtree(tmpd, ignore_errors=True)

print("\n3) THE FORM CENSUS IS READ UNDER THE NAME IT WAS WRITTEN UNDER (A27, 2026-09-10)")
# click_create records what the form held under RUN.platform_name - the site's name for the model.
# The watcher's failure line read it under the pending item's catalogue name, which carries the
# "[TYPE]" suffix the site never shows, so for every disambiguated model (172 of 1,207 on dev) the
# census was silently absent from the one failure line it exists for.
import oa_watcher as W                                                   # noqa: E402
from oa_current_model import FORM_AT_SUBMIT                              # noqa: E402
_saved_census = dict(FORM_AT_SUBMIT)
FORM_AT_SUBMIT.clear()
FORM_AT_SUBMIT["Kling Image v3"] = [{"field": "Resolution", "kind": "enum", "value": "1536pro"}]
_buf, _real_out = io.StringIO(), sys.stdout
sys.stdout = _buf
try:
    W._report_the_failure("Kling Image v3 [I2I]", "please select a valid image size", "attempt 1/3",
                          search_name="Kling Image v3")
finally:
    sys.stdout = _real_out
    FORM_AT_SUBMIT.clear()
    FORM_AT_SUBMIT.update(_saved_census)
_said = _buf.getvalue()
chk("a failure under the suffixed catalogue name still prints the census recorded under the site name",
    "1536pro" in _said and "Resolution" in _said, _said.strip()[-160:] or "(nothing printed)")
chk("  and the failure line itself names the model", "Kling Image v3 [I2I]" in _said and "FAILED" in _said)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
