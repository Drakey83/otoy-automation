"""The app's expensive files must never be left half-written.

WHAT WAS WRONG. Eight files that hold months of accumulated work were written with a plain
truncating `open(path, "w")` — the target file is emptied first, then refilled. Anything that
interrupts the process in between (Cancel, the app closing, the machine sleeping, a power cut)
leaves it truncated:

  models_discovered.json + the three per-environment catalogs — rewritten ONCE PER MODEL for
  the whole of a scan, so a multi-megabyte file sat truncated hundreds of times per scan
  learned_constraints.json — every numeric field limit the system paid for with failed
  generations, shared across all three environments
  credentials.json — the Dev sign-in
  the scheduled run's queue file — the list that IS the run
  window_prefs.json

And the damage is SILENT: every reader swallows the parse error and degrades to an empty
catalog or an empty constraint set, so it presents as "the app has forgotten everything it
learned", not as a corrupt file. There is no backup of any of them.

Write-then-rename means the real path only ever holds a complete file. This suite is
BEHAVIOURAL — it runs the real helper — plus a source check that the known-dangerous call
sites do not come back, since a future edit could reintroduce a plain write anywhere.
"""
import json
import os
import re
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


import environment_config as ec

print("1) BEHAVIOUR — the shared helper")
tmp = tempfile.mkdtemp(prefix="otoy_atomic_")
try:
    p = os.path.join(tmp, "cat.json")
    ec.atomic_write_json(p, {"models": [{"name": "a"}]})
    chk("it writes valid JSON", json.load(open(p, encoding="utf-8")) == {"models": [{"name": "a"}]})
    chk("and leaves no .tmp litter", os.listdir(tmp) == ["cat.json"], f"{os.listdir(tmp)}")

    big = {"models": [{"name": f"m{i}", "pad": "y" * 200} for i in range(500)]}
    ec.atomic_write_json(p, big)
    chk("a large rewrite parses afterwards",
        len(json.load(open(p, encoding="utf-8"))["models"]) == 500)

    # THE POINT OF THE WHOLE EXERCISE: a write that fails must leave the previous file
    # completely intact, not a truncated one.
    #
    # THIS SECTION USED TO PROVE NOTHING. It staged the failure with a value JSON cannot
    # serialise — which fails while writing the TEMP file, before the swap has been attempted,
    # so the original was never in danger and both checks below passed without the dangerous
    # moment ever happening. You could have changed the helper to blank the real file first
    # and refill it — the exact thing it forbids — and this suite would still have printed
    # all-pass.
    #
    # The dangerous instant is the SWAP: os.replace, the moment the old file stops being the
    # file. So the failure is staged there now.
    before = open(p, encoding="utf-8").read()

    # (a) it cannot even serialise — fails before anything is touched. Kept, because "a bad
    #     value raises instead of pretending to save" is still worth asserting.
    raised = None
    try:
        ec.atomic_write_json(p, {"bad": object()})
    except Exception as e:
        raised = e
    chk("an unserialisable value raises rather than pretending", raised is not None)
    chk("and the original survives that", open(p, encoding="utf-8").read() == before)
    chk("with no leftover temp file", os.listdir(tmp) == ["cat.json"], f"{os.listdir(tmp)}")

    # (b) THE REAL CASE: it dies AT THE SWAP, the instant the old file would be replaced.
    _real_replace = os.replace
    os.replace = lambda *a, **k: (_ for _ in ()).throw(OSError("power cut mid-swap"))
    raised = None
    try:
        ec.atomic_write_json(p, {"models": [{"name": "REPLACED"}]}, attempts=1)
    except Exception as e:
        raised = e
    finally:
        os.replace = _real_replace
    chk("a failure AT THE SWAP raises", raised is not None,
        "silently returning would tell the caller a save happened when it did not")
    chk("and the ORIGINAL FILE IS COMPLETELY INTACT",
        open(p, encoding="utf-8").read() == before,
        "this is the whole promise: 500 models still there, not a truncated file")
    chk("its content is still parseable and complete",
        len(json.load(open(p, encoding="utf-8"))["models"]) == 500)
    chk("and no half-written temp file is left behind", os.listdir(tmp) == ["cat.json"],
        f"{os.listdir(tmp)} — a stray .tmp beside the catalog is litter that accumulates "
        f"once per model per scan")

    # (c) A LOCK THAT CLEARS: the swap fails twice, then works. This is the Windows case the
    #     retry exists for — the dashboard polls these files over HTTP, so a save can collide
    #     with a read handle. Proves the retry both happens AND lands the new content.
    _calls = {"n": 0}

    def _flaky(src, dst):
        _calls["n"] += 1
        if _calls["n"] < 3:
            raise PermissionError("file is locked by another process")
        return _real_replace(src, dst)

    os.replace = _flaky
    try:
        ec.atomic_write_json(p, {"models": [{"name": "AFTER RETRY"}]}, attempts=5, delay=0.01)
    finally:
        os.replace = _real_replace
    chk("a transient lock is retried, not given up on", _calls["n"] == 3, _calls)
    chk("and the new content really landed",
        json.load(open(p, encoding="utf-8"))["models"][0]["name"] == "AFTER RETRY",
        "retrying and then not writing would be the worst of both")
    chk("still no temp file left over", os.listdir(tmp) == ["cat.json"], f"{os.listdir(tmp)}")

    # The temp file must live beside the target: os.replace is only atomic within one volume,
    # and %TEMP% can be on a different drive.
    src = read("environment_config.py")
    fn = src[src.index("def atomic_write_json"):]
    fn = fn[:fn.index("\nBASE_DIR")]
    chk("the temp file is created in the target's own directory", "dir=dir_name" in fn,
        "a temp file on another drive makes the rename non-atomic")
    chk("a Windows file lock is retried, not treated as corruption", "PermissionError" in fn)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n2) the dangerous call sites are gone")
# Each of these wrote directly to a load-bearing file. Pinned individually, because a
# regression would be a one-line edit in a file nobody was looking at.
DANGEROUS = [
    ("discover_models.py", r'open\(OUT_FILE,\s*["\']w["\']', "the per-environment catalog"),
    ("discover_models.py", r'open\(master_path,\s*["\']w["\']', "the master catalog"),
    ("discover_models.py", r'open\(_WINDOW_PREFS,\s*["\']w["\']', "window prefs"),
    ("otoy_automation.py", r'open\(_learned_constraints_path\(\),\s*["\']w["\']', "learned constraints"),
    ("environment_config.py", r'open\(CREDENTIALS_FILE,\s*["\']w["\']', "credentials"),
    ("profile_classifier.py", r"open\(discovered_path,\s*['\"]w['\"]", "the catalog (reclassifier)"),
    ("sync_popular_favorites.py", r'open\(OUT_FILE,\s*["\']w["\']', "the catalog (sync)"),
    ("run_scheduled.py", r'open\(queue_file,\s*["\']w["\']', "the scheduled run's model list"),
]
for path, pattern, what in DANGEROUS:
    chk(f"{what} is not written in place ({path})",
        re.search(pattern, read(path)) is None,
        "a plain truncating write here can destroy the file on any interruption")

print("\n3) EVERY json write is atomic — checked by what it DOES, not by a name")
# This used to assert the string "atomic_write_json" appeared in each file. That is a proxy,
# and it broke honestly the moment the two functions using it in the engine moved to
# oa_model_knowledge — the engine's OWN writes were still perfectly safe (they write a temp
# file and os.replace it, which is what atomicity means) but the file no longer mentioned the
# helper, so a green check went red for no real reason.
#
# So ask the actual question: for every json.dump in the engine family, does its function
# either call the shared helper or do temp-then-replace itself? A plain truncating write to
# the live path is the only failure — that is what loses a catalog when the power goes.
#
# AND ASK IT PER WRITE, NOT PER FUNCTION. Asking per function is what let a real bug through:
# _write_sync_results saved the catalog with the shared helper AND, four lines later, wrote
# sync_result.json with a plain truncating open. The function mentioned the helper, so the
# whole function passed. sync_result.json is a one-shot — the server reads it once and deletes
# it in the same breath — so a torn write there loses a finished multi-hour sweep's only
# report, with nothing to retry. One safe write in a function says nothing about the next one.
import ast as _ast

# DERIVED, NOT TYPED. This was a hand-maintained list of file names, and a hand-maintained list
# of what to check is a list of what somebody remembered — it works exactly until the next file
# is added. It has now failed that way twice. The two scanners were missing, so scan_models.py's
# truncating checkpoint write was never asked about at all; and run_scan_pipeline.py was missing,
# so a plain truncating write of the 3.8 MB requirements cheat-sheet — the file the run engine
# reads to know what every model needs — sat unguarded for as long as it has existed.
#
# The second time is the argument for changing the shape rather than adding a third name. Every
# .py that ships at the top of this repo is scanned now, and a new file is covered the day it
# lands rather than the day somebody thinks of it. Test files and the measurement harnesses are
# not in the root, so nothing needs excluding.
FAMILY = tuple(sorted(f for f in os.listdir(BASE) if f.endswith(".py")))
# EXEMPT, with a reason rather than by omission: the scan progress file is written many times a
# second while a scan runs, and the interface polls it every two seconds and re-reads it moments
# later. A torn read there costs one glitched frame on a progress bar and self-corrects; making
# it atomic would add a disk sync to every tick of a four-hour scan, against a project rule that
# the automation must stay fast. Nothing else is exempt.
TRANSIENT = {"_write_progress"}


def _writes_that_can_truncate(src_f):
    """Every truncating write of JSON to a live path.

    TWO SHAPES, because checking one is how a real one hid. This asked only about
    `open(path, 'w')` + json.dump, and scan_models.py saved its checkpoint with
    `OUTPUT_FILE.write_text(json.dumps(...))` — a pathlib write, invisible to the
    check, on the file that holds a multi-hour scan's progress and is rewritten
    after every single model.

    THREE SHAPES now. The third arrived the same way as the second: this asked whether the
    body of a truncating `with open(...)` serialised JSON, and auto_trainer's catalogue saver
    finished by byte-copying its temp file into the live path — `_dst.write(_src.read())`, no
    json.dump anywhere in it. So the check walked straight past a truncating write of the
    1,147-model catalogue, on the fallback path taken when the file is ALREADY contended.
    What truncates a file is the mode, not what gets written into it afterwards, so the
    json.dump gate is gone: any `open(<a .json path>, "w")` counts, whatever the body does.

    A temp path is fine when the same function goes on to os.replace it — that IS
    write-then-rename. Anything else is emptying the real file first."""
    tree_f = _ast.parse(src_f)
    # NAME -> the source of what it was assigned, for module-level path constants. A truncating
    # write almost never names its file inline; it writes `open(DISCOVERED_FILE, "w")`, and the
    # ".json" is thirty lines away in the assignment. Module level only, deliberately: a local
    # rebinding is not a stable fact about which file this is.
    json_paths = {t.id: (_ast.get_source_segment(src_f, n.value) or "")
                  for n in tree_f.body if isinstance(n, _ast.Assign)
                  for t in n.targets if isinstance(t, _ast.Name)}
    bad_pathlib = []
    for node in _ast.walk(tree_f):
        # <path>.write_text(json.dumps(...)) / .write_bytes(...) — truncates, no rename.
        if (isinstance(node, _ast.Call) and isinstance(node.func, _ast.Attribute)
                and node.func.attr in ("write_text", "write_bytes")):
            seg = _ast.get_source_segment(src_f, node) or ""
            if "json.dumps" in seg or "json.dump" in seg:
                target = _ast.get_source_segment(src_f, node.func.value) or ""
                if "tmp" not in target.lower() and "temp" not in target.lower():
                    bad_pathlib.append(f"{target}.{node.func.attr}(json…)")
    owner = {}          # node -> innermost enclosing function
    for fn in _ast.walk(tree_f):
        if isinstance(fn, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
            for kid in _ast.walk(fn):
                owner[kid] = fn      # walk order is outer-to-inner, so inner wins
    bad = list(bad_pathlib)
    for node in _ast.walk(tree_f):
        if not isinstance(node, _ast.With):
            continue
        fn = owner.get(node)
        if fn is None or fn.name in TRANSIENT:
            continue
        # NO GATE ON THE BODY. There used to be one — the body had to mention `json.dump(` or
        # `json.dumps(`, and even that pair was a correction, because "json.dumps(" does not
        # contain the substring "json.dump(" and the original single spelling skipped every
        # `f.write(json.dumps(data))` in the app. Widening it from one spelling to two fixed
        # the instance and left the class: the next miss wrote no JSON at all, it copied bytes
        # into the live catalogue. Truncation is a property of the mode. Which JSON path is
        # being truncated is decided below, from the TARGET.
        renames = any(s in ("\n".join(src_f.splitlines()[fn.lineno - 1:fn.end_lineno]))
                      for s in ("os.replace", "_os.replace"))
        for item in node.items:
            call = item.context_expr
            if not isinstance(call, _ast.Call):
                continue
            name = (call.func.attr if isinstance(call.func, _ast.Attribute)
                    else getattr(call.func, "id", ""))
            if name not in ("open", "fdopen"):
                continue
            mode = next((str(a.value) for a in call.args[1:2]
                         if isinstance(a, _ast.Constant)), "")
            # 'w' ONLY. Append was in here too, and append is the one mode that CANNOT do the
            # thing this file exists to prevent: it never empties the target. It flagged
            # oa_ledger, whose entire design is that it is append-only and survives upgrades
            # and uninstalls — the check was asking it to stop being safe in the way it is safe.
            if "w" not in mode:
                continue
            target = _ast.get_source_segment(src_f, call.args[0]) if call.args else ""
            if ("tmp" in target.lower() or "temp" in target.lower() or name == "fdopen") and renames:
                continue        # temp file + os.replace in the same function = atomic
            # A JSON DATA PATH, decided from the target rather than from what gets written.
            # This is what replaced the json.dump gate. The same modules truncate logs, flag
            # files, .bat launchers and an XML task definition on purpose — those are meant to
            # start empty, and the whole point of a flag file is that it holds nothing. So the
            # question is which FILE, and the answer comes from the name: either written inline
            # or resolved through the module constant the path was bound to.
            resolved = target + " " + json_paths.get(target.strip(), "")
            if ".json" not in resolved.lower():
                continue
            bad.append(f"{fn.name}: open({target}, {mode!r})")
    return bad


for path in FAMILY:
    bad = _writes_that_can_truncate(read(path))
    chk(f"{path}: every json.dump is temp-then-replace or the shared helper", not bad,
        f"{bad} — a truncating write to the live path loses the file on any interruption")
chk("the shared helper still exists where everything can import it",
    "def atomic_write_json" in read("environment_config.py"),
    "a copy per module is how two of them drifted apart in the first place")

print("\nAND THE RENAME IS RETRIED, WHICH IS THE PART THAT MAKES IT SAFE")
# TEMP-THEN-REPLACE SURVIVES A CRASH. It does not survive a LOCK. On Windows the virus scanner,
# the search indexer and this app's own dashboard poll all take read handles on these files, so a
# rename can fail with PermissionError for a fraction of a second on a machine that is working
# perfectly.
#
# The check above asks only "temp file, then rename?" — which two very different spellings both
# satisfied. save_pending_confirmations retried six times and raised on the last, with a comment
# explaining why that mattered; save_delayed_failures, thirty lines below it, did a bare rename.
# A lock there raised into a watcher pass wrapped in `except Exception`, and the retry note for
# those models vanished with no trace. delayed_failures.json is what decides whether a model gets
# attempts two and three, and it was the one WITHOUT the careful handling. save_hints — every
# accepted format, timeout override and failure count the engine has learned — was the same.
#
# So: the files whose loss costs real work must go through the one writer that retries.
RETRY_REQUIRED = [
    ("oa_watcher.py", "save_pending_confirmations", "what has been submitted and is awaiting the site"),
    ("oa_watcher.py", "save_delayed_failures", "which models still get another attempt"),
    ("oa_learning.py", "save_hints", "everything the engine has learned about every model"),
]
for mod, func, what in RETRY_REQUIRED:
    with open(os.path.join(BASE, mod), encoding="utf-8") as _f:
        src = _f.read()
    i = src.find(f"def {func}(")
    # The UPPER bound was unguarded: find answers -1 for the last function in a file, and
    # `src[i:-1]` then silently drops its final character. The lower bound was already handled.
    _next = src.find("\ndef ", i + 1) if i != -1 else -1
    body = src[i:_next if _next > 0 else len(src)] if i != -1 else ""
    body = re.sub(r'""".*?"""', "", body, flags=re.S)      # the docstring may name it too
    chk(f"{func} — {what}", "atomic_write_json" in body,
        "writes with a bare rename; a locked file loses this silently")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
