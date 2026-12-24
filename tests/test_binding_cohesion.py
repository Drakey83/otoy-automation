"""The gate that makes splitting the big file safe. It must pass BEFORE the first cut.

THE FAILURE THIS EXISTS TO CATCH, and it is the worst kind: silent.

Python's `global` binds within the module that DEFINES the name. Move a function that reads a
run-varying global into a new file and it keeps working, keeps passing every test, and quietly
reads a stale value in one of the two run phases. Nothing raises. Nothing goes red. The
automation just does the wrong thing — and the two phases are exactly where this project's bugs
have already lived.

Worse for the two phase flags. `_IS_EDIT_TEST_RUN` and `_QUEUE_FILE_OVERRIDE` are assigned at
module level inside `if __name__ == "__main__":`. When the file runs as a script it IS
`sys.modules["__main__"]`; anything doing `import otoy_automation` gets a SECOND module object
where that block never ran, so the flag stays False forever. A moved reader would see its own
copy — and those two flags decide whether a run reports to Slack at all.

So: every mutable module global must have its definition, its `global` writers and its readers
in ONE file. Today that is trivially true because there is one file. That is the point — this
lands first, so the first cut that breaks cohesion fails here by name instead of producing a
run that silently misbehaves.
"""
import ast
import builtins
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# Files that make up the automation engine. As cuts happen, extracted modules are added here —
# and that is the moment this suite starts doing real work.
#
# oa_text_banks.py (cut 1) is pure data: styles, prompts, phrase banks. It holds no mutable
# global and no function, which is precisely why it went first — there was nothing for the
# binding problem below to get hold of.
# oa_ledger.py (cut 2a) is the ledger WRITER alone — a leaf both the engine and the window
# code can depend on, which is what let the window code move without importing the engine back.
# oa_windows.py (cut 2b) took three mutable globals WITH it, and every reader of all three,
# which is the whole point of the check below.
ENGINE_FILES = ["otoy_automation.py", "oa_text_banks.py", "oa_ledger.py", "oa_windows.py",
                "oa_current_model.py", "oa_phase.py", "oa_model_knowledge.py", "oa_learning.py",
                "oa_cancel.py", "oa_navigation.py", "oa_media_pools.py", "oa_upload.py", "oa_widgets.py", "oa_profiles.py", "oa_dashboard.py", "oa_randomize.py", "oa_form_prefill.py", "oa_form_fillers.py", "oa_text_fields.py", "oa_create.py", "oa_watcher.py", "oa_timing.py"]

# The five modules that already import otoy_automation. Allowlisted BY NAME because each was
# checked: none of them reads a phase global. Anything new importing it must be a deliberate
# decision, not a habit — the dependency arrow points one way.
IMPORT_ALLOWLIST = {
    "discover_models.py", "sync_popular_favorites.py", "rescan_tooltips.py",
    "backfill_model_costs.py", "auto_trainer.py",
    # NOT oa_edit_round.py, AND THAT IS THE POINT. The extracted edit-verification phase was
    # listed here for about an hour, on the reasoning that its import back into the engine was a
    # deliberate decision. It was deliberate and it was wrong: a circular import that every test
    # survived and the app did not, because a test IMPORTS the engine and the server RUNS it.
    #
    # Run as a program the engine's module is named __main__, so importing it by name did not find
    # the module already running — it began loading a second copy, which asked for the phase back
    # while the phase was half-built. The child died instantly and the app sat on "Starting…".
    #
    # It now looks the engine up in sys.modules instead, so there is no import, no cycle and no
    # second copy of the run's state. The allowlist is for importers that must exist; this one
    # must not, which is why the entry coming off is the fix rather than bookkeeping.
}


def parse(path):
    src = io.open(os.path.join(BASE, path), encoding="utf-8").read()
    return src, ast.parse(src)


def mutable_globals(path):
    """(names rebound via `global` in this file, names defined at module level in this file).

    RETURNS `declared`, NOT `declared & top`, and that one character was a real bug.

    The caller asks "is every name this file rebinds also DEFINED here?" — which is the whole
    cohesion rule. Intersecting with `top` first threw away precisely the dangerous case: a
    file that rebinds a name it does not define. The subtraction downstream was then
    (declared & top) - top, which is empty by construction, so section 1 COULD NOT FAIL. It
    passed on every commit for the same reason a broken smoke alarm is always quiet.

    Caught when _LEARNED_CONSTRAINTS was left behind in the engine while every function that
    writes it moved to oa_model_knowledge — a genuine split, sitting right under a green check
    whose entire job was to catch it.
    """
    src, tree = parse(path)
    declared = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Global):
            declared.update(n.names)
    top = set()
    for n in tree.body:
        if isinstance(n, ast.Assign):
            top.update(t.id for t in n.targets if isinstance(t, ast.Name))
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            top.add(n.target.id)
    return declared, top


print("1) every mutable global is defined in the same file that rebinds it")
_all_mutable = {}
for f in ENGINE_FILES:
    rebound, defined = mutable_globals(f)
    for name in rebound:
        _all_mutable.setdefault(name, []).append(f)
    missing = sorted(rebound - defined)
    chk(f"{f}: every `global` name is also defined here", not missing,
        f"rebound but not defined in this file: {missing} — a moved writer binds its own copy")

split = {n: fs for n, fs in _all_mutable.items() if len(fs) > 1}
chk("no mutable global is rebound from more than one file", not split,
    f"{split} — Python's `global` binds per module, so these are separate variables")
print(f"  note  {len(_all_mutable)} mutable module global(s) tracked across "
      f"{len(ENGINE_FILES)} engine file(s)")

print("\n2) readers live with the definition")
# A reader in another file would import the NAME, taking a snapshot of whatever it held at
# import time — the classic stale-binding bug, and invisible.
for f in ENGINE_FILES:
    src, _ = parse(f)
    for name, owners in _all_mutable.items():
        if f in owners:
            continue
        # WHOLE NAMES ONLY. `name not in src` is a substring test, and the moment a second
        # global's name CONTAINS a watched one it fails on a file that never mentions the
        # watched global at all: _NEEDS_FACE_MODELS (oa_learning's learned face routing,
        # 2026-08-25) reads as _FACE_MODELS to a substring search, so two files were
        # accused of a stale binding they do not have. A word-boundary search asks the
        # question that was meant.
        chk(f"{f} does not read {name}", not re.search(rf"\b{re.escape(name)}\b", src),
            "reading another file's run-varying global takes a snapshot, not the live value")
if len(ENGINE_FILES) == 1:
    print("  note  one engine file today, so this is trivially true — it becomes the real "
          "check at the first cut")

print("\n3) THE PHASE FLAGS — the ones that decide whether a run reports at all")
# REWRITTEN WHEN THEY MOVED, AND IT HAD TO BE. The old version asserted these were module
# globals assigned under `if __name__ == "__main__":` — the very shape that made an importing
# process read False forever. Both of its anchors were `in src` / `.index()` tests against the
# engine, and one was wrapped in `if flag in src else True`, so the moment the flags moved it
# would have gone VACUOUSLY GREEN: passing while checking nothing, which is worse than failing.
src, tree = parse("otoy_automation.py")
phase_src, _ = parse("oa_phase.py")
FLAG_FIELDS = ("is_edit_test", "queue_file_override", "slack_report_posted")
for field in FLAG_FIELDS:
    chk(f"PHASE.{field} is defined in oa_phase, with a starting value",
        f"self.{field} = " in phase_src)
chk("PHASE lives in a leaf module that imports nothing of ours",
    not any(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.parse(phase_src).body),
    "an import here could pull the engine back in and recreate the cycle")

# The whole point of the move: __main__ sets a FIELD on one shared object, so a second module
# object cannot exist for it. Assert the assignment really is an attribute store under
# __main__, not a name rebind that would bring the old bug straight back.
_main_at = src.index('if __name__ == "__main__":')
for field in ("is_edit_test", "queue_file_override"):
    i = src.find(f"PHASE.{field} = ", _main_at)
    chk(f"__main__ sets PHASE.{field} on the shared object", i != -1,
        "this is what --edit-test and --queue-file actually switch on")

for f in sorted(set(os.listdir(BASE))):
    if not f.endswith(".py") or f in ("otoy_automation.py",) or f.startswith("test"):
        continue
    body = io.open(os.path.join(BASE, f), encoding="utf-8", errors="replace").read()
    if "import otoy_automation" not in body:
        continue
    for flag in ("_IS_EDIT_TEST_RUN", "_QUEUE_FILE_OVERRIDE", "_SLACK_REPORT_POSTED"):
        chk(f"{f} does not read the retired {flag}", flag not in body,
            "an importer got a second module object where __main__ never ran, so this read "
            "False forever — that is why it is a field on PHASE now")

print("\n4) the dependency arrow points one way")
# Asked of the SYNTAX TREE, not of the text. Reading the text finds the phrase inside a
# docstring that explains the rule — oa_windows.py says "It must never import
# otoy_automation" and was reported as importing it. A comment cannot create a cycle; only
# an import statement can.
def imports_engine(path):
    try:
        t = ast.parse(io.open(path, encoding="utf-8", errors="replace").read())
    except SyntaxError:
        return False
    for n in ast.walk(t):
        if isinstance(n, ast.Import):
            if any(a.name.split(".")[0] == "otoy_automation" for a in n.names):
                return True
        elif isinstance(n, ast.ImportFrom):
            if (n.module or "").split(".")[0] == "otoy_automation":
                return True
    return False


importers = set()
for f in sorted(os.listdir(BASE)):
    if not f.endswith(".py") or f == "otoy_automation.py":
        continue
    if imports_engine(os.path.join(BASE, f)):
        importers.add(f)
unexpected = sorted(importers - IMPORT_ALLOWLIST)
chk("no new module imports the engine", not unexpected,
    f"{unexpected} — each importer must be a deliberate decision; an extracted module that "
    f"imports back into the engine recreates the circular binding this prevents")
chk("the allowlist has not gone stale", not sorted(IMPORT_ALLOWLIST - importers - {""}),
    f"listed but no longer importing: {sorted(IMPORT_ALLOWLIST - importers)}")

print("\n5) every engine file is actually SHIPPED")
# The failure this catches is silent in the worst possible place: split a file out, and every
# test here passes because the tests import from the source tree — while the packaged build
# ships an engine that cannot import its own halves and dies on launch at a teammate's desk.
# The payload list is hand-maintained, so it is the one that forgets.
_bat = io.open(os.path.join(BASE, "build_windows.bat"), encoding="utf-8",
               errors="replace").read()
for f in ENGINE_FILES:
    chk(f"build_windows.bat ships {f}", f"\n    {f}\n" in _bat,
        "an engine file missing from the payload breaks the installed app, not the tests")

print("\n6) THE MIGRATED STATE STAYS MIGRATED")
# The eight names below moved onto RUN precisely because `global` made them unmovable. Nothing
# stops someone reintroducing one — it would look completely ordinary, and everything would
# keep passing until the next cut moved a reader into another file. So the old spellings are
# banned by name, in code, across every engine file.
MIGRATED = ("_current_model_name", "_current_platform_name", "_current_model_type",
            "_current_text_fields", "_current_help_tooltips", "_CURRENT_STEP",
            "_LAST_OBSERVED_SUBMIT_AT", "_MODEL_WORK_STARTED_AT",
            "_IS_EDIT_TEST_RUN", "_QUEUE_FILE_OVERRIDE", "_SLACK_REPORT_POSTED")
for f in ENGINE_FILES:
    src_f, tree_f = parse(f)
    names = {n.id for n in ast.walk(tree_f) if isinstance(n, ast.Name)}
    back = sorted(set(MIGRATED) & names)
    chk(f"{f} does not resurrect a migrated global", not back,
        f"{back} — these are fields on RUN now; a module global here is the exact binding "
        f"problem this file exists to prevent")

# RUN ITSELF MUST NEVER BE REASSIGNED. That is the one rule the whole mechanism rests on: an
# object read by identity is safe only while there is one object. `RUN = something` anywhere
# outside its own module gives two modules two different objects and restores the bug in full,
# silently.
for f in ENGINE_FILES:
    if f in ("oa_current_model.py", "oa_phase.py"):
        continue
    _s, _t = parse(f)
    # BOTH names, and it only checked RUN. The label said "RUN or PHASE" while the comparison
    # was `t.id == "RUN"`, so half of a guard whose entire subject is those two objects was
    # decorative — and the untested half would have failed exactly the way this file exists to
    # prevent: silently. PHASE carries the flags that decide whether a run reports to Slack at
    # all, so it is not the half you would choose to leave uncovered.
    rebinds = [(t.id, n.lineno) for n in ast.walk(_t) if isinstance(n, ast.Assign)
               for t in n.targets if isinstance(t, ast.Name) and t.id in ("RUN", "PHASE")]
    chk(f"{f} never rebinds RUN or PHASE", not rebinds,
        f"{rebinds} — reassigning either gives each module its own copy")

print("\n7) a new mutable global is noticed rather than absorbed")
# Not a limit — a tripwire. Every one of these is a thing that cannot be moved without care,
# so the number growing silently is itself information. It went DOWN by eight when the current
# model became an object; if it climbs back, someone is rebuilding what was just removed.
# 15 -> 17, deliberately: _MODEL_COSTS_SAFE and _LEARNED_CONSTRAINTS_SAFE. Each is a companion
# to a cache that already existed, recording whether the load actually READ the file or fell back
# to an empty default because it would not parse. Without them, the saver cannot tell the two
# apart, and the paired save atomically writes the empty default over the real file — which is
# how a torn read destroyed months of learned field limits and every measured credit cost.
#
# They deliberately live beside the caches they describe rather than in a registry: `global` binds
# in the module that defines the name, and separating the flag from its cache is the exact split
# this file exists to prevent.
# 17 -> 18: the list of files the Slack report's pointer leads to. It is filled in when the
# report is written and read when the report is posted — two steps far enough apart in a run
# that a local cannot carry it between them.
# 23 -> 24, deliberately (2026-09-10, A19): _HINTS_SAFE, the THIRD corrupt-read companion, beside
# _HINTS_CACHE for the same reason the first two sit beside theirs. model_hints.json was the one
# cache-and-save file still read with a bare `except Exception: hints = {}` — and it is rewritten
# more often than any other, so a torn read became {} and the next save durably wrote one model's
# entry over every learned timeout, format list, latch and failure count. Reproduced live before
# the fix. The tripwire fired on it, as it should; this line is the notice being taken.
chk("the count is what the last audit recorded", len(_all_mutable) <= 24,
    f"{len(_all_mutable)} mutable globals now; 24 after the hints file's corrupt-read companion (_HINTS_SAFE — the third, beside its cache, A19); 23 after the retired-content gate (_RETIRED_HASHES, computed once per run) — the batch-stem set rides the same audit; 22 after the per-run local quota "
    "(_LOCAL_ROLL_QUOTA: the count the owner sees stops being a coin flip), 21 after the Claude build-out "
    "(the prompt-pool cache in oa_widgets and the healer's one-ask-per-model set — the "
    "transport's own ask counters live outside the engine), 20 after the cross-run pick memory "
    "(_RECENT_PICKS_CACHE: the last 300 picked names, persisted so back-to-back runs "
    "stop re-picking the same files — 'I am seeing local files over and over again'), "
    "19 after the pool-name cache "
    "(_LOCAL_POOL_NAMES_CACHE: built once from disk, read by every platform pick — "
    "the our-own-files exclusion), 18 after the Slack report's file list, "
    f"17 after the corrupt-read guards "
    f"(15 after the phase-flag migration, 26 before this work started). "
    f"If this is deliberate, raise the number here and say why in the commit.")

print("\n8) every name a module uses actually exists in that module")
# THE HOLE THIS SUITE HAD, and it cost a whole run.
#
# A cut moves a function. The function's own body comes across intact, so the file parses, the
# app imports, and all 63 suites pass. But a helper it referenced — `_re_btn`, `json`,
# `_load_model_schemas` — was resolved from the ENGINE's module namespace and nothing imported
# it into the new one. There is no error until that exact line runs, and then it is a
# NameError, live, mid-run.
#
# Fourteen of these shipped at once. Two were in oa_navigation's name-matching helpers, which
# is how the app finds a model on the site at all: every model in a 123-model run failed with
# "name '_re_btn' is not defined", and the app could not find a single model on the website.
# Sections 1-7 above all passed, because every one of them asks about state and imports — none
# of them asked the blunt question "does this name exist".
#
# Cheap to ask, and it is total: walk every Name the module LOADS and check it against
# everything the module defines, imports, binds, or takes as an argument. Anything left is a
# guaranteed NameError the moment control reaches it. There is no judgement here and no way to
# be almost-right.
_PROVIDED = {"__file__", "__name__", "__doc__", "__spec__", "__package__", "__loader__",
             "__builtins__", "__debug__"}


def _resolvable_names(tree):
    """Every name that can be resolved inside this module: defs, classes, imports,
    assignments, comprehension targets, arguments, except-as, global/nonlocal."""
    out = set(_PROVIDED)
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                out.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)
        elif isinstance(n, ast.arg):
            out.add(n.arg)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            out.add(n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            out.update(n.names)
    return out


# Deliberately wider than ENGINE_FILES: the scanners and the server were cut from the same
# cloth and can lose a helper the same way. Every .py the app actually runs.
_RUNTIME_FILES = sorted(set(ENGINE_FILES) | {
    f for f in os.listdir(BASE)
    if f.endswith(".py") and not f.startswith("_")
    and f not in ("conftest.py",)})
_unresolved = []
for f in _RUNTIME_FILES:
    p = os.path.join(BASE, f)
    if not os.path.exists(p):
        continue
    try:
        t = ast.parse(io.open(p, encoding="utf-8", errors="replace").read())
    except SyntaxError:
        continue
    have = _resolvable_names(t)
    for n in ast.walk(t):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            if n.id not in have and not hasattr(builtins, n.id):
                _unresolved.append(f"{f}:{n.lineno} {n.id}")

chk(f"no module references a name it does not have ({len(_RUNTIME_FILES)} files checked)",
    not _unresolved,
    f"{_unresolved[:14]}{'...' if len(_unresolved) > 14 else ''} — each of these is a NameError "
    f"the moment that line runs. A cut left the helper behind in the file it came from. Import "
    f"it from whichever module now OWNS it (never back from otoy_automation).")

print("\n9) a half-built package cannot be shipped as if it were whole")
# build_windows.bat stages the app into dist/OTOY-Automation/ and installer.nsi packages
# THAT FOLDER literally. The folder survives between builds, so it can sit on disk holding a
# pre-split copy: one 1.1MB otoy_automation.py and none of the oa_* modules. Compile the
# installer without re-running the build and teammates get a silently pre-refactor app, under
# the same filename and the same version number, with nothing on screen to reveal it.
#
# Not an error if the folder is absent — that just means nothing has been staged. It is only
# an error for it to exist and be INCOMPLETE, which is the state that ships something wrong.
_STAGE = os.path.join(BASE, "dist", "OTOY-Automation")
if os.path.isdir(_STAGE):
    _missing_stage = [f for f in ENGINE_FILES if not os.path.exists(os.path.join(_STAGE, f))]
    chk("the staged package carries every engine file", not _missing_stage,
        f"{_missing_stage} — dist/OTOY-Automation/ is stale. Re-run build_windows.bat before "
        f"compiling the installer; installer.nsi packages that folder as it finds it.")
else:
    print("  note  nothing staged in dist/OTOY-Automation — nothing to ship half-built")

print("\nA DATA FILE HAS ONE NAME, OR IT HAS NONE — never both")
# HALF-CENTRALISED IS THE WORST OF THE THREE STATES, and it is the one that ships, because it is
# what you get by adding a constant and updating the call sites you happened to be looking at.
#
# WHAT IT COST. run_log.json was rebuilt inline from BASE_DIR at six call sites and had no name,
# so the only way to isolate it in a test was to move BASE_DIR — relocating the whole
# installation to redirect one file. Two suites did exactly that. Giving the file its own name
# and computing it once at import broke both of them silently: moving BASE_DIR no longer moved
# the run log, so the assertions carried on running against the REAL one. They did not error.
# They passed for a while and then reported failures that had nothing to do with what they test.
#
# Had the constant been introduced without updating all six sites, it would have been worse still
# — some readers on the sandbox copy, some on the real file, in the same test.
#
# So: for every data file that HAS a name here, that name must be the only way the path is built.
# Checked against the code with comments removed, since several of these constants are discussed
# at length in the comments right above them.
# BOTH FILES, because the names moved and the rule did not. The paths are DECLARED in
# server_state.py now — that is the module whose subject is where state lives — and USED
# throughout server.py. Reading only one of them made this check find zero named files and pass
# its own >= 3 floor... by failing it loudly, which is the only reason the move was caught here
# rather than shipping a second way to build the same path.
srv = "\n".join(io.open(os.path.join(BASE, f), encoding="utf-8").read()
                for f in ("server_state.py", "server.py"))
srv_code = re.sub(r"#.*$", "", re.sub(r'"""[\s\S]*?"""', "", srv), flags=re.M)

named = dict(re.findall(r"^(_[A-Z_]+)\s*=\s*os\.path\.join\(BASE_DIR,\s*[\"']([^\"']+)[\"']\)",
                        srv_code, re.M))
print(f"   {len(named)} named data file(s): {', '.join(sorted(named.values()))}")
chk("server.py names its data files", len(named) >= 3, str(named))

rebuilt = []
for const, filename in sorted(named.items()):
    # The declaration itself is the one legitimate join. Anything past that is a second way to
    # say the same path, and the two can drift.
    hits = re.findall(rf"os\.path\.join\(BASE_DIR,\s*[\"']{re.escape(filename)}[\"']\)",
                      srv_code)
    if len(hits) > 1:
        rebuilt.append(f"{filename} is built inline {len(hits) - 1}x besides {const}")
chk("and nothing rebuilds a named path a second way", not rebuilt,
    "; ".join(rebuilt) + " — a test that redirects the name will silently miss those call sites")



print("\n9) EVERY self._X() IN THE SERVER LAYER RESOLVES TO A REAL METHOD")
# THE BUG THIS EXISTS FOR SHIPPED, AND WAS FOUND TWICE BEFORE IT WAS FIXED.
# `server_routes_models.py:116` called `self._send_json(...)`. That method is defined nowhere in
# this codebase and is not on SimpleHTTPRequestHandler or BaseHTTPRequestHandler either. The line
# above it wrote the file, this line raised AttributeError, and the bare `except` turned it into
# an HTTP 500 — so starring a model SUCCEEDED and reported failure. It was invisible because the
# frontend caller ends in `.catch(() => {})`.
#
# It is a specific consequence of how the server is split: `Handler` composes RunRoutes,
# DiscoveryRoutes and ModelRoutes, and those mixins call back into `_ok`/`_error`/`_body`/
# `_cors_origin`/`_file_etag`/`_answered_not_modified`, which exist only in server.py. Nothing
# declares that contract — no ABC, no Protocol — so a mixin can name anything it likes and
# Python will not complain until the line runs.
#
# Section 8 above catches this class for bare NAMES. It cannot see attributes, which is exactly
# what a mixin's calls are. Ruff cannot see them either.
import http.server                                                       # noqa: E402
import socketserver                                                      # noqa: E402

SERVER_FILES = sorted(f for f in os.listdir(BASE)
                      if re.match(r"^server.*\.py$", f))
chk(f"the server layer was found ({len(SERVER_FILES)} modules)", len(SERVER_FILES) >= 5,
    str(SERVER_FILES))

_defined, _calls = set(), []
for _fn in SERVER_FILES:
    _src = io.open(os.path.join(BASE, _fn), encoding="utf-8").read()
    for _n in ast.walk(ast.parse(_src)):
        if isinstance(_n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _defined.add(_n.name)
        if isinstance(_n, ast.Call) and isinstance(_n.func, ast.Attribute) \
           and isinstance(_n.func.value, ast.Name) and _n.func.value.id == "self":
            _calls.append((_fn, _n.lineno, _n.func.attr))

# Inherited from the stdlib request handler, so legitimately not defined here.
_inherited = set()
for _cls in (http.server.SimpleHTTPRequestHandler, http.server.BaseHTTPRequestHandler,
             socketserver.BaseRequestHandler):
    _inherited |= set(dir(_cls))

_missing = [(f, ln, a) for f, ln, a in _calls if a not in _defined and a not in _inherited]
print(f"     {len(_calls)} self.X() calls across {len(SERVER_FILES)} modules, "
      f"{len(_defined)} methods defined")
chk(f"every one resolves ({len(_calls)} checked)", not _missing,
    "; ".join(f"{f}:{ln} self.{a}()" for f, ln, a in _missing[:6])
    + " — defined in no server module and not inherited from the stdlib handler, so this raises "
      "AttributeError the first time the line runs")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
