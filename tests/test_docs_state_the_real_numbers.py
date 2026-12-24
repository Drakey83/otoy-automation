"""Every number and path in the docs, checked against the thing it describes.

WHY THIS EXISTS. A documentation review found twenty-odd factual errors, and almost none of them
were mechanisms — the prose about how the app WORKS held up under symbol-level checking. What had
rotted was every number and every path: the engine's line count, how many modules there are, how
often the watcher looks, how many models get a face photo, how many portraits there are, the app's
version, and — worst, because it is the one document written for someone who is not a programmer —
two of the three Windows paths in WHEN_A_MODEL_FAILS.md pointed at a folder that does not exist.

WHY THE EXISTING DOC SUITES DID NOT CATCH IT. test_docs_are_honest.py and test_docs_match_code.py
are good, and they were both green throughout. They check prompts, styles, dependencies, the
timeout table, the skip switch, and the .bat files. They check no path, no module count, no line
count, no set size and no interval. So the whole error class sat in the gap between them.

THE RULE HERE. A number in prose is a copy of something the code already knows, and a copy decays.
Every claim below is DERIVED from the source at test time and then looked for in the document. If
you change the code, this suite tells you which sentence now lies. That is the point: the failure
message is a to-do list, not a puzzle.

TWO THINGS THIS DELIBERATELY DOES NOT DO. It does not check prose — only figures and paths, which
are the things that can be derived. And it does not accept "the doc says something bigger/smaller
but close": a documented count must MATCH, the same rule the structural budget uses, because a
ceiling is not a fact.
"""
import io
import os
import re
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


def read(rel):
    with io.open(os.path.join(BASE, rel), encoding="utf-8", errors="replace") as f:
        return f.read()


def says(rel, *needles):
    """Every needle must appear in the document."""
    text = read(rel)
    return all(n in text for n in needles), text


# --------------------------------------------------------------------------------------------
print("1) THE ENGINE'S OWN SIZE AND SHAPE")

engine_lines = len(read("otoy_automation.py").splitlines())
oa_modules = sorted(f for f in os.listdir(BASE) if re.match(r"^oa_.*\.py$", f))
server_modules = sorted(f for f in os.listdir(BASE) if re.match(r"^server.*\.py$", f))

bp = read("AUTOMATION_BLUEPRINT.md")
chk(f"blueprint states the engine's real line count ({engine_lines:,})",
    f"{engine_lines:,}" in bp,
    "AUTOMATION_BLUEPRINT.md quotes a stale line count for otoy_automation.py")

# The count appears as a numeral in the blueprint and as a word in CLAUDE.md, so both spellings
# are checked. This is the claim that was wrong in four places at once.
WORDS = {6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten", 20: "twenty",
         21: "twenty-one", 22: "twenty-two", 23: "twenty-three",
         # Kept ahead of the real count on purpose: a missing entry made this suite CRASH
         # with a KeyError rather than fail with a message, and a crashing check is a
         # check nobody can read.
         24: "twenty-four", 25: "twenty-five", 26: "twenty-six", 27: "twenty-seven",
         28: "twenty-eight", 29: "twenty-nine", 30: "thirty", 31: "thirty-one",
         32: "thirty-two", 33: "thirty-three"}
n_oa = len(oa_modules)
chk(f"blueprint says {n_oa} oa_*.py modules, twice",
    bp.count(f"{n_oa} `oa_*.py`") + bp.count(f"The {n_oa} modules") >= 2,
    f"blueprint should say {n_oa}; it has {n_oa} in "
    f"{bp.count(f'{n_oa} `oa_*.py`') + bp.count(f'The {n_oa} modules')} of the 2 places")
chk(f"README says {n_oa} oa_*.py files", f"`oa_*.py` ({n_oa} files)" in read("README.md"))
chk(f"CLAUDE.md says '{WORDS.get(n_oa, n_oa)}'", WORDS.get(n_oa, "?") in read("CLAUDE.md"),
    f"CLAUDE.md's DAG rule counts the modules in words; it should say {WORDS.get(n_oa)}")
chk(f"README says {len(server_modules)} server files",
    f"({len(server_modules)} files)" in read("README.md"),
    f"the server is {len(server_modules)} modules and the README's parts table should say so")
chk(f"the test helper knows the server is {len(server_modules)} modules",
    WORDS.get(len(server_modules), "!!") in read("tests/_server_source.py"),
    "tests/_server_source.py's header counts them in words")

# Every oa_ module the README's parts table names must exist. A renamed module leaves a sentence
# pointing at nothing, which reads as authoritative.
readme = read("README.md")
for mod in re.findall(r"`(oa_[a-z0-9_]+)`", readme):
    chk(f"README's `{mod}` is a real module", f"{mod}.py" in oa_modules,
        f"README names {mod} but there is no {mod}.py")

# --------------------------------------------------------------------------------------------
print("\n2) HOW OFTEN THE WATCHER LOOKS — the figure was 3x wrong in two places")

m = re.search(r"^\s*CHECK_INTERVAL_S\s*=\s*(\d+)", read("oa_watcher.py"), re.M)
chk("oa_watcher declares CHECK_INTERVAL_S", bool(m))
if m:
    interval = int(m.group(1))
    chk(f"blueprint states the real interval ({interval}s)", f"every {interval}s" in bp.lower(),
        f"the loop runs every {interval}s")
    # The two-consecutive-observation rule is TWO intervals, and the doc quotes that number too.
    chk(f"blueprint's confirmation latency is two cycles (~{interval * 2}s)",
        f"~{interval * 2}s apart" in bp,
        f"two consecutive checks {interval}s apart is ~{interval * 2}s, not whatever is written")
    chk("oa_watcher's own comments do not still say ~40s",
        "~40s" not in read("oa_watcher.py"),
        "a stale comment inside the module the doc was copied from")

# --------------------------------------------------------------------------------------------
print("\n3) THE MODEL SETS, BUILT LIVE FROM THE CATALOGUE")

sys.argv.append("--no-browser")
import oa_model_knowledge as K                                          # noqa: E402

K._build_field_intel_sets()
# THE PREDICATE, NOT THE SET INSIDE IT. This measured `len(_SPEECH_AUDIO_MODELS)` and so
# required the blueprint to say 15 — and the blueprint duly said 15 for months while the
# thing it describes, `_model_needs_speech_audio()`, routed 43. The set is one clause of
# that predicate; the name matching wrapped around it later and this check never noticed,
# because it was asserting agreement with the wrong measurement. A doc check that enforces
# a wrong number is worse than no check: it keeps the number wrong on purpose.
import environment_config as _ec                                        # noqa: E402
import oa_media_pools as _mp                                            # noqa: E402
_catalogue = (_ec.read_catalog(_ec.models_file_path()) or {}).get("models") or []
n_face = sum(1 for m in _catalogue if _mp._model_needs_face_image(m.get("name") or ""))
n_speech = sum(1 for m in _catalogue if _mp._model_needs_speech_audio(m.get("name") or ""))
if not _catalogue:
    print("  SECTION SKIPPED: no catalogue on this machine")
else:
    chk(f"blueprint says {n_face} face models, in both places it claims a number",
        bp.count(f"{n_face} models") + bp.count(f"routes {n_face} avatar") >= 2,
        f"_model_needs_face_image() routes {n_face} of the catalogue")
    chk(f"blueprint says {n_speech} speech-audio models",
        f"routes **{n_speech}**" in bp or f"routes {n_speech}" in bp,
        f"_model_needs_speech_audio() routes {n_speech} of the catalogue")

# --------------------------------------------------------------------------------------------
print("\n4) THE MEDIA POOLS — gitignored, so the docs are the only record of what should be there")

pools = {}
for d in sorted(os.listdir(os.path.join(BASE, "media_upload"))):
    p = os.path.join(BASE, "media_upload", d)
    if os.path.isdir(p) and not d.startswith("_"):
        pools[d] = len([f for f in os.listdir(p) if not f.lower().endswith(".md")])

pk = read("PACKAGING.md")
for name, count in sorted(pools.items()):
    chk(f"PACKAGING.md's manifest has `{name}/` at {count}",
        re.search(rf"`{re.escape(name)}/`\s*\|\s*{count}\b", pk) is not None,
        f"{name}/ holds {count} files; the manifest row disagrees or is missing")

refs = os.path.join(BASE, "reference_images")
subjects = sorted(d for d in os.listdir(refs) if os.path.isdir(os.path.join(refs, d)))
angles = sorted(f for f in os.listdir(os.path.join(refs, subjects[0]))
                if not f.lower().endswith(".md"))
n_ref = sum(len([f for f in os.listdir(os.path.join(refs, s))
                 if not f.lower().endswith(".md")]) for s in subjects)
chk(f"PACKAGING.md says {n_ref} reference images", f"{n_ref} files" in pk)
chk(f"PACKAGING.md says {len(subjects)} subjects x {len(angles)} angles",
    f"{len(subjects)} subjects" in pk.replace("ten ", "10 ") or "ten subjects" in pk,
    f"{len(subjects)} subject folders on disk")

# SETUP.md is the ONLY way back if the folder is lost — every filename in it must be real, and
# every real filename must be in it. This is the check that would have caught `front_top.jpg`,
# a name listed for years that no set has ever contained.
setup = read("reference_images/SETUP.md")
for a in angles:
    chk(f"SETUP.md lists `{a}`", a in setup, "an angle exists on disk but is undocumented")
for named in sorted(set(re.findall(r"`([a-z_]+\.jpg)`", setup))):
    chk(f"SETUP.md's `{named}` is a real file", named in angles,
        f"SETUP.md tells you to save {named}; no subject folder has one")

# --------------------------------------------------------------------------------------------
print("\n5) THE WINDOWS PATHS IN THE OPERATOR'S DOCUMENT")
# THIS IS THE ONE THAT MATTERS MOST. WHEN_A_MODEL_FAILS.md is written for someone who is not a
# programmer and whose next step is "open this folder". Two of its three paths were wrong: the
# install folder is %LOCALAPPDATA%\Programs\OTOY Automation (installer.nsi's InstallDir), and only
# credentials and the ledger live in %LOCALAPPDATA%\OTOY Automation. Rather than trusting either
# doc, both roots are resolved here from the code that defines them.

nsi = read("installer.nsi")
app_name = re.search(r'!define APP_NAME\s+"([^"]+)"', nsi).group(1)
install_dir = re.search(r'InstallDir\s+"([^"]+)"', nsi).group(1)
install_root = install_dir.replace("${APP_NAME}", app_name).replace("$LOCALAPPDATA",
                                                                   "%LOCALAPPDATA%")
config_root = rf"%LOCALAPPDATA%\{app_name}"
chk("installer.nsi puts the app under Programs\\",
    install_root == rf"%LOCALAPPDATA%\Programs\{app_name}", install_root)

fails = read("WHEN_A_MODEL_FAILS.md")

# Each documented file, and which of the two roots the CODE actually puts it under.
#   BASE_DIR   -> the install folder (the app's own directory)
#   CONFIG_DIR -> the per-user folder that survives uninstall
for doc_path, root, why in (
        (r"model_hints.json", install_root,
         "environment_config.hints_file_path() joins BASE_DIR"),
        (r"test-results\videos", install_root,
         "otoy_automation._VIDEO_DIR is built from dirname(__file__)"),
        (r"logs\submissions.jsonl", config_root,
         "oa_ledger writes under environment_config.CONFIG_DIR"),
):
    want = os.path.join(root, doc_path)
    chk(f"WHEN_A_MODEL_FAILS.md points at {want}", want in fails, why)
    # And the WRONG root must not appear against this file — the failure mode was a correct
    # filename under a plausible-but-wrong folder, which reads as authoritative.
    wrong = os.path.join(config_root if root == install_root else install_root, doc_path)
    chk(f"  ...and not at {wrong}", wrong not in fails, "the other root, which has no such file")

# All three hints files, not just dev's. Editing model_hints.json on Beta-Prod does nothing, and
# the doc named only one of the three for a long time.
import environment_config as ec                                          # noqa: E402
for key in ec.ENVIRONMENT_KEYS:
    hints = os.path.basename(ec.hints_file_path(key))
    chk(f"WHEN_A_MODEL_FAILS.md names `{hints}` ({key})", hints in fails,
        "each environment has its own hints file and the run only reads its own")

# --------------------------------------------------------------------------------------------
print("\n6) THE VERSION, WHICH THREE FILES USED TO DISAGREE ABOUT")

import json                                                             # noqa: E402
version = json.loads(read("frontend/package.json"))["version"]
nsi_ver = re.search(r'!define APP_VER\s+"([^"]+)"', nsi)
chk(f"installer.nsi agrees the app is {version}", bool(nsi_ver) and nsi_ver.group(1) == version,
    f"installer.nsi says {nsi_ver.group(1) if nsi_ver else 'nothing'}")
for doc in ("PACKAGING_PROMPT.md", "frontend/src-tauri/README.md"):
    # A struck-through version is a CORRECTION, not a claim — these files are history and say so,
    # and deleting the old number would lose the record of what was believed at the time. Only
    # text that still asserts something counts.
    text = re.sub(r"~~.*?~~", "", read(doc), flags=re.S)
    stale = [v for v in re.findall(r"\bv?(\d+\.\d+\.\d+)\b", text)
             if v != version and v.split(".")[0] == version.split(".")[0]]
    chk(f"{doc} asserts no stale app version", not stale,
        f"found {sorted(set(stale))}, app is {version}")

# --------------------------------------------------------------------------------------------
print("\n7) THE INTERFACE COUNTS THE FRONTEND README CLAIMS")

src = os.path.join(BASE, "frontend", "src")
dialog_files, dialog_sites = set(), 0
for root, _dirs, files in os.walk(src):
    for f in files:
        if f.endswith(".tsx"):
            body = io.open(os.path.join(root, f), encoding="utf-8", errors="replace").read()
            n = len(re.findall(r"<Modal[\s>]", body))
            if n:
                dialog_files.add(f)
                dialog_sites += n
fr = read("frontend/README.md")
NUM = {14: "fourteen", 15: "fifteen", 16: "sixteen", 17: "seventeen", 18: "eighteen",
       19: "nineteen", 20: "twenty", 21: "twenty-one", 22: "twenty-two"}
chk(f"frontend/README says {NUM.get(dialog_sites, dialog_sites)} dialogs",
    NUM.get(dialog_sites, "!!") in fr,
    f"{dialog_sites} <Modal> render sites across {len(dialog_files)} files")

# CLAUDE.md's rules are numbered, and the frontend README summarises them. It said "three" while
# CLAUDE.md carried six — for long enough that the README apologised for it in a parenthesis
# instead of anyone fixing the file.
claude = read("CLAUDE.md")
# Count only the OVERRIDE rules. The styling guide above them is also a numbered list of bolded
# items, so an unscoped count says ten and is confidently wrong — which is the same mistake the
# documents themselves keep making.
overrides = claude[claude.index("rules that override"):]
n_rules = len(re.findall(r"^\d+\.\s+\*\*", overrides, re.M))
chk(f"CLAUDE.md carries {n_rules} override rules, numbered 1-{n_rules}",
    [int(x) for x in re.findall(r"^(\d+)\.\s+\*\*", overrides, re.M)] == list(range(1, n_rules + 1)),
    "they are split across two headings and must still read as one run")
fr_rules = len(re.findall(r"^\d+\.\s+\*\*", fr, re.M))
chk(f"frontend/README.md lists all {n_rules}", fr_rules == n_rules,
    f"the frontend README lists {fr_rules} of {n_rules} — it said three for months while "
    f"the README apologised for it in a parenthesis instead of anyone fixing the file")

# --------------------------------------------------------------------------------------------
print("\n8) DOCUMENTS THAT DESCRIBE OTHER DOCUMENTS")
# README's index is the map. It was wrong about one of the two files it described in prose, and
# self-contradictory about a third four lines apart.

chk("README does not still claim CLAUDE.md has three rules",
    "plus those three rules" not in readme,
    "it says six now, and the two sentences were four lines apart")
q = read("QUESTIONS_FOR_YOU.md")
q_closed = "ANSWERED" in q[:400] or "history" in q[:400].lower()
chk("QUESTIONS_FOR_YOU.md declares its own status in its first lines", q_closed)
if q_closed:
    chk("README agrees it is closed rather than 'waiting on a decision'",
        "waiting on a decision" not in readme,
        "the file's own first line says nothing in it is open")

# Every markdown file the README's index names must exist, or the map sends you nowhere.
for named in sorted(set(re.findall(r"`([A-Za-z_/]+\.md)`", readme))):
    chk(f"README's `{named}` exists", os.path.exists(os.path.join(BASE, named)),
        "the documentation index points at a file that is not there")

# --------------------------------------------------------------------------------------------
print("\n5) EVERY HISTORY DOCUMENT SAYS SO, AND NO LIVE ONE DOES (F18)")
LIVE = {"README.md", "CLAUDE.md", "OPEN_DEFECTS.md", "FINISH_IT.md", "AUTOMATION_BLUEPRINT.md",
        "API.md", "PACKAGING.md", "WHEN_A_MODEL_FAILS.md"}
for _f in sorted(f for f in os.listdir(BASE) if f.endswith(".md")):
    _head = read(_f)[:600]
    if _f in LIVE:
        chk(f"{_f} is live and carries no history banner", "STATUS: HISTORY" not in _head)
    else:
        chk(f"{_f} carries the history banner", "STATUS: HISTORY" in _head,
            "a history document without the banner reads as current at a glance")

print("\n6) THE POOL COUNT AND THE RETRY CONSTANTS ARE THE CODE'S (F20, F26)")
import importlib.util as _il                                              # noqa: E402
_spec = _il.spec_from_file_location("_vbp", os.path.join(BASE, "tools", "verify_build_payload.py"))
_vbp = _il.module_from_spec(_spec)
_spec.loader.exec_module(_vbp)
n_pools = len(_vbp.pools_from_source(BASE))
_SMALL = {9: "nine", 10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen"}
_pools_word = _SMALL.get(n_pools, str(n_pools))
chk(f"README says the engine reads {_pools_word} pools",
    f"{_pools_word} pools the engine reads" in readme, "re-derive, do not copy")
chk(f"PACKAGING says {_pools_word.capitalize()} pools the engine reads",
    f"{_pools_word.capitalize()} pools the engine reads" in pk)
for _pool in sorted(_vbp.pools_from_source(BASE)):
    chk(f"  PACKAGING's manifest has a row for `{_pool}/`", f"`{_pool}/` |" in pk,
        "a pool the engine reads with no manifest row is a pool a clean build ships empty")
chk(f"PACKAGING says {n_oa} oa_*.py modules", f"the {n_oa} `oa_*.py` modules" in pk)
for _const, _mod in (("SUBMIT_ATTEMPTS", "otoy_automation.py"), ("MAX_MODEL_ATTEMPTS", "oa_learning.py"),
                     ("TERMINAL_STREAK_REQUIRED", "oa_watcher.py"), ("MAX_TRANSIENT_REQUEUES", "oa_watcher.py"),
                     ("_A_JOB_THIS_LATE_IS_NOT_OURS_MS", "oa_watcher.py")):
    _m = re.search(rf"^{_const}\s*=\s*([^#\n]+)", read(_mod), re.M)
    chk(f"{_mod} still declares {_const}", bool(_m))
    if _m:
        _val = _m.group(1).strip()
        chk(f"  the blueprint quotes `{_const} = {_val}`", f"`{_const} = {_val}`" in bp,
            "a retry constant quoted with a stale value is the drift this section exists to stop")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
