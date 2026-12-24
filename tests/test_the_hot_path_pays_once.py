"""The engine's hot path pays for a thing once — the four cheap-looking costs of 2026-09-10 (§B).

Each of these ran on every Create attempt or every press, on every one of ~1,150 models, and none
was a defect anybody would see: a 52 KB program re-expanded from constants (0.32 ms), a speculative
button press that waited three seconds for a button the form does not have (~20 presses a model),
a queue answer fetched twice within milliseconds for the same question, and 9,466 ledger rows
parsed to keep the one row that belonged to this run. Measured before and after; the numbers are in
OPEN_DEFECTS.md rows B24, B25, B27 and B29. This suite pins the four shapes, without a browser.

WHAT IS NOT PINNED HERE. The shared catalogue reader (B26) has its own pin in
tests/test_nothing_reparses_what_it_has.py, rewritten the same day because its old form could not
see the private parse it was written to catch.
"""
import asyncio
import io
import json
import os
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


import oa_slot_boundary as SB                                            # noqa: E402
import oa_widgets as W                                                   # noqa: E402
import otoy_automation as o                                              # noqa: E402
import qa_report                                                         # noqa: E402

print("1) A PROGRAM IS EXPANDED ONCE (B24)")
# Every marker with_slot_stop expands comes from a module constant, so the expansion of one program
# is the same string every time. Identity is the proof a cache is answering: a fresh expansion is
# an equal string but never the SAME object.
P = "() => { VIS_DECL; return SLOT_STOP(document.body) && FIELD_NAME(document.body) && HAS_FILE(x); }"
first = SB.with_slot_stop(P)
chk("the second expansion of the same program is the very same object", SB.with_slot_stop(P) is first,
    "a fresh string each call means the twelve replace passes ran again")
info = getattr(SB.with_slot_stop, "cache_info", None)
chk("  the cache is bounded (a label or a value interpolated into a program would grow it all run)",
    info is not None and info().maxsize is not None and 64 <= info().maxsize <= 1024,
    info() if info else "no cache_info: not an lru_cache")
chk("  and the wrapping still happens at the call site, not inside the cache (A9: wrap where used)",
    "with_slot_stop(_RANDOMIZE_REMAINING_JS)" in io.open(os.path.join(BASE, "oa_randomize.py"), encoding="utf-8").read(),
    "the randomize program is no longer passed through the expander at its call site")

print("\n2) A SPECULATIVE PRESS THAT MISSES COSTS NOTHING (B25)")
# click_button_by_text is called ~20 times a model for buttons the form may not have. Its miss path
# was a bare locator click with a 3 s auto-wait. On a page that has no such button: no click, and
# no wait was ever asked for.
waits, clicks = [], []


class _Loc:
    def __init__(self, n):
        self.n = n
        self.first = self

    async def count(self):
        return self.n

    async def is_visible(self):
        return self.n > 0

    async def click(self, timeout=None):
        clicks.append(timeout)


class _MissPage:
    """A form with no button by that name: both probes say no, the locator is empty."""
    def __init__(self, hits=0):
        self.hits = hits

    async def evaluate(self, js, *a):
        return None if "match_kind" in js or "roleOf" in js else False

    def get_by_role(self, *a, **k):
        return _Loc(0)

    def get_by_text(self, *a, **k):
        return _Loc(self.hits)

    async def wait_for_timeout(self, ms):
        waits.append(ms)


asyncio.run(W.click_button_by_text(_MissPage(0), "Jpeg"))
chk("a miss clicks nothing", clicks == [], clicks)
chk("  and asks for no wait at all", waits == [], f"waited {waits} ms - the miss path stood still")
del waits[:]
asyncio.run(W.click_button_by_text(_MissPage(1), "Jpeg"))
chk("  while a real text match still gets one trusted click", clicks == [3000], clicks)

print("\n3) THE LEDGER IS FILTERED BEFORE IT IS PARSED (B27)")
tmp = tempfile.mkdtemp(prefix="otoy_ledger_")
try:
    path = os.path.join(tmp, "submissions.jsonl")
    with io.open(path, "w", encoding="utf-8") as fh:
        for i in range(3000):
            fh.write(json.dumps({"t": f"2026-09-01T00:00:{i % 60:02d}.{i:03d}", "event": "old", "i": i}) + "\n")
        for i in range(20):
            fh.write(json.dumps({"t": f"2026-09-10T20:00:{i:02d}.000", "event": "new", "i": i}) + "\n")
    parsed = [0]
    _real = qa_report.json.loads

    def _spy(s, *a, **k):
        parsed[0] += 1
        return _real(s, *a, **k)
    qa_report.json.loads = _spy
    try:
        rows = qa_report.read_ledger_since("2026-09-10T19:59:00", path=path)
    finally:
        qa_report.json.loads = _real
    chk(f"the rows since the run started come back whole ({len(rows)})",
        len(rows) == 20 and all(r["event"] == "new" for r in rows), (len(rows), rows[:1]))
    chk(f"  and only they were parsed ({parsed[0]} json.loads for 3,020 rows)", parsed[0] <= 21, parsed[0])
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n4) THE QUEUE ANSWER THAT CONFIRMED A PRESS IS THE ONE THE DOUBLE-CHARGE SCAN READS (B29)")
# The loop polls the queue every fourth tick; when that poll is what ends the loop, the scan below
# it used to fetch the same queue again, milliseconds later. Now it reads the poll's answer. A
# press the DOM confirmed still fetches, as before - the scan must run on every press.
fetches, scans = [], []
QUEUE = {"inProgressJobs": [{"id": "j1"}], "notStartedJobs": [], "completedJobs": [], "failedJobs": []}


async def _fetch(page):
    fetches.append(1)
    return QUEUE


def _match(ident, jbs, seen):
    return ("inProgress", {"id": "j1"}) if jbs.get("inProgress") else (None, None)


def _scan(ident, jbs, matched_job=None, status=None):
    scans.append((status, matched_job, jbs))


class _Page:
    async def wait_for_timeout(self, ms):
        pass

    async def evaluate(self, js, *a):
        return 0


async def _no_named():
    return 0


_saved = {n: getattr(o, n) for n in ("_fetch_account_queue", "_match_queue_job", "_ledger_queue_scan", "_stop_requested")}
o._fetch_account_queue, o._match_queue_job, o._ledger_queue_scan = _fetch, _match, _scan
o._stop_requested = lambda: False
try:
    how = asyncio.run(o._watch_for_the_second_confirmation(_Page(), {"name": "Probe"}, 0, 0, _no_named))
    chk("the queue poll confirmed the press", how == "queue API (inProgress)", how)
    chk(f"  and the queue was asked exactly once ({len(fetches)})", len(fetches) == 1, len(fetches))
    chk("  and the scan ran once, on that same answer, with the matched job",
        len(scans) == 1 and scans[0][0] == "inProgress" and scans[0][1] == {"id": "j1"}
        and scans[0][2].get("inProgress") == QUEUE["inProgressJobs"], scans)

    # The DOM route wins: the queue says nothing at poll 0, a named row appears; the scan MUST still
    # ask the queue - it is the detector for the thing that costs money.
    del fetches[:]
    del scans[:]
    QUEUE_EMPTY = {"inProgressJobs": [], "notStartedJobs": [], "completedJobs": [], "failedJobs": []}

    async def _fetch_empty(page):
        fetches.append(1)
        return QUEUE_EMPTY

    async def _named_one():
        return 1
    o._fetch_account_queue = _fetch_empty
    how = asyncio.run(o._watch_for_the_second_confirmation(_Page(), {"name": "Probe"}, 0, 0, _named_one))
    chk("a press the DOM confirmed still runs the scan", len(scans) == 1 and how == "name-matched (category view)",
        (how, len(scans)))
    chk("  reusing the poll's answer when the poll had one, so still one fetch", len(fetches) == 1, len(fetches))
finally:
    for n, v in _saved.items():
        setattr(o, n, v)

print("\n5) THE HINTS LOADER SAYS ITS SUMMARY WHEN IT CHANGES, NOT ON EVERY MISS (B43)")
# load_hints is called per model, and both learn_from_failure and learn_from_success rewrite the
# file, so its mtime cache missed after essentially every verdict - and seven summary lines were
# printed for nearly every model of a long run.
import oa_learning as L                                                  # noqa: E402
_tmp5 = tempfile.mkdtemp(prefix="otoy_hints_")
_hints_path = os.path.join(_tmp5, "model_hints.json")
_saved5 = (L.HINTS_FILE, dict(L._HINTS_CACHE), L._HINTS_SAFE)
L.HINTS_FILE = _hints_path
L._HINTS_CACHE.clear()
L._HINTS_CACHE.update(stamp=None, hints=None)
try:
    io.open(_hints_path, "w", encoding="utf-8").write(json.dumps(
        {"Probe A": {"needs_face": True}, "Probe B": {"needs_body": True}}))
    _out, _real_out = io.StringIO(), sys.stdout
    sys.stdout = _out
    try:
        L.load_hints()
        first = _out.getvalue()
        _out.truncate(0); _out.seek(0)
        # the file is rewritten (a verdict landed) with the SAME counts - the cache misses, the
        # sets are rebuilt, and nothing new is there to say
        io.open(_hints_path, "w", encoding="utf-8").write(json.dumps(
            {"Probe A": {"needs_face": True}, "Probe B": {"needs_body": True, "x": 1}}))
        _st = os.stat(_hints_path)
        os.utime(_hints_path, ns=(_st.st_atime_ns, _st.st_mtime_ns + 5_000_000))
        L.load_hints()
        second = _out.getvalue()
        _out.truncate(0); _out.seek(0)
        # a count changes - it speaks again
        io.open(_hints_path, "w", encoding="utf-8").write(json.dumps(
            {"Probe A": {"needs_face": True}, "Probe B": {"needs_body": True}, "Probe C": {"needs_body": True}}))
        _st = os.stat(_hints_path)
        os.utime(_hints_path, ns=(_st.st_atime_ns, _st.st_mtime_ns + 10_000_000))
        L.load_hints()
        third = _out.getvalue()
    finally:
        sys.stdout = _real_out
    chk("the first load says what it learned", "needs-face" in first and "needs-body" in first, first[-120:])
    chk("  a rewrite with the same counts says nothing", second.strip() == "", second[-120:])
    chk("  and a changed count speaks again", "needs-body" in third and "2 model(s)" in third, third[-120:])
finally:
    L.HINTS_FILE, L._HINTS_SAFE = _saved5[0], _saved5[2]
    L._HINTS_CACHE.clear(); L._HINTS_CACHE.update(_saved5[1])
    L.load_hints()                                         # the real sets back in memory
    shutil.rmtree(_tmp5, ignore_errors=True)

print("\n6) NO STANDARD-LIBRARY IMPORT HIDES INSIDE A FUNCTION IN THE TWO MODULES THAT HAD NINE (B43)")
# `import re as _re` inside four functions of oa_model_knowledge - one of them on every label
# comparison - and `import subprocess` inside four of oa_media_pools, with both modules importing
# them at the top already. Sub-microsecond, and the shape that hides a real deferred import.
import ast                                                               # noqa: E402
_inner = []
for _mod in ("oa_model_knowledge.py", "oa_media_pools.py"):
    _tree = ast.parse(io.open(os.path.join(BASE, _mod), encoding="utf-8").read())
    for _fn in ast.walk(_tree):
        if isinstance(_fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for _n in ast.walk(_fn):
                if isinstance(_n, ast.Import) and any(a.name in ("re", "subprocess") for a in _n.names):
                    _inner.append(f"{_mod}:{_fn.name}")
chk(f"no function-scoped re or subprocess import in the two modules ({len(_inner)})", not _inner, _inner[:4])

print("\n7) A SECONDARY TEXT BOX IS FOUND, READ AND MARKED IN ONE ROUND TRIP (B47)")
# _set_text_field_value runs for every secondary box on every attempt. It found and marked the
# box in one evaluate, then went back to the same element for its tag, and - when blanking -
# once more for its current value: four or five round trips a field. The finder reports the tag
# and the value with the mark now, so a write is find, fill, unmark and nothing else.
import oa_text_fields as TF                                              # noqa: E402
_trips = []


class _Loc7:
    def __init__(self):
        self.first = self

    async def evaluate(self, js, *a):
        _trips.append(("loc.evaluate", js[:40]))
        return "INPUT"

    async def fill(self, v):
        _trips.append(("fill", v))


class _Page7:
    """One text box with `value` in it; the finder's program answers as the real one does."""
    def __init__(self, value=""):
        self.value = value

    async def evaluate(self, js, *a):
        _trips.append(("evaluate", js.strip()[:40]))
        if "data-otoy-smart" in js and "setAttribute" in js:
            return {"tag": "INPUT", "value": self.value}
        return None

    def locator(self, sel):
        return _Loc7()


_wrote = asyncio.run(TF._set_text_field_value(_Page7("old words"), "Seed", "", "42"))
chk(f"a write is three round trips - find-and-mark, fill, unmark ({len(_trips)})",
    _wrote is True and len(_trips) == 3 and _trips[1] == ("fill", "42"), _trips)
del _trips[:]
_wrote = asyncio.run(TF._set_text_field_value(_Page7("old words"), "Seed", "", ""))
chk(f"  and a blank, which must know what the box held, is still three ({len(_trips)})",
    _wrote is True and len(_trips) == 3 and _trips[1] == ("fill", ""), _trips)
del _trips[:]
_ours = TF.is_one_of_our_assets
TF.is_one_of_our_assets = lambda v: v == "ours.safetensors"
try:
    _wrote = asyncio.run(TF._set_text_field_value(_Page7("ours.safetensors"), "Weights", "", ""))
finally:
    TF.is_one_of_our_assets = _ours
chk("  and the never-blank guard still reads the value it was handed (refused, no fill)",
    _wrote is False and not any(t[0] == "fill" for t in _trips), _trips)

print("\n8) THE ARTIFACTS FOLDER IS NAMED ONCE, AND THE ROLLING DIAGNOSTICS LIVE UNDER IT (B48)")
# Two rolling diagnostics - the last sixty submits, the last fifty watcher looks - were written
# into the PROGRAM folder on every press and every look, "temporary" in their docstrings and
# permanent in PACKAGING.md. Five modules each spelled the artifacts folder out for themselves
# (the engine, the ledger, the server's state, the overnight trainer, and the server's video
# listing by another road). One name in environment_config now; the diagnostics sit beside the
# run videos. Prose that mentions the folder is not a spelling: only the quoted literal counts.
import re                                                                 # noqa: E402
import environment_config as _E                                           # noqa: E402
import oa_watcher as _W                                                   # noqa: E402
_spelled = []
for _f in sorted(os.listdir(BASE)):
    if _f.endswith(".py") and _f != "environment_config.py":
        for _i, _ln in enumerate(io.open(os.path.join(BASE, _f), encoding="utf-8", errors="replace"), 1):
            if re.search(r"""["']test-results["']""", _ln) and not _ln.strip().startswith("#"):
                _spelled.append(f"{_f}:{_i}")
chk(f"no module but environment_config spells the artifacts folder ({len(_spelled)})", not _spelled,
    _spelled[:4])
_root = os.path.normcase(_E.ARTIFACTS_DIR + os.sep)
chk("the submit diagnostic is under the artifacts root",
    os.path.normcase(o.SUBMIT_DEBUG_FILE).startswith(_root), o.SUBMIT_DEBUG_FILE)
chk("  and so is the watcher's", os.path.normcase(_W.WATCHER_DEBUG_FILE).startswith(_root),
    _W.WATCHER_DEBUG_FILE)
chk("  and neither is in the program folder any more",
    os.path.dirname(o.SUBMIT_DEBUG_FILE) != BASE and os.path.dirname(_W.WATCHER_DEBUG_FILE) != BASE,
    (o.SUBMIT_DEBUG_FILE, _W.WATCHER_DEBUG_FILE))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
