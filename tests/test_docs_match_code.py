"""What the documentation says a number is, and what the code actually does.

WHY THIS EXISTS. Three statements in the docs were false at the same time, and every one of them
was false in the same way: a constant moved and the prose did not.

  - The timeout table said video models get 150 seconds. They get 180, and have for a long time.
    The table also had no row at all for audio and 3D, which get 210 — a whole third of the
    catalogue's model types had no documented ceiling.
  - Two files said a model that fails three times in a row is skipped on later runs, and one of
    them told you which file to edit to un-skip it. Nothing is skipped: the switch exists but is
    set to 999, deliberately, so that everything is attempted every run and the web team keeps
    hearing about what is broken. A reader following those instructions would have been debugging
    a mechanism that never runs.

None of these look wrong. Prose does not fail a build, does not throw, and reads perfectly well
while being untrue — which is why it is the part of a project that rots first and quietest. The
reader who is hurt is the one who trusts it: a teammate deciding whether a silent model is being
skipped, or how long to wait before calling something hung.

HOW IT CHECKS. By running the code, not by matching two strings. The timeout rows are compared
against what `_get_model_timeout` actually returns for a model of that type, so the table cannot
drift from the function even if somebody rewrites the function entirely. The skip claim is
checked against whether the mechanism is reachable at all.

WHAT IT DELIBERATELY DOES NOT DO. It does not check that the docs are complete, well written, or
that every constant is documented — that is a judgement, not an assertion. It checks the specific
claims that are load-bearing enough that a reader would act on them, and it fails loudly when a
number in the code and a number in the prose disagree about the same thing.
"""
import io
import json
import subprocess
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


def doc(name):
    return io.open(os.path.join(BASE, name), encoding="utf-8").read()


import oa_learning          # noqa: E402
import otoy_automation      # noqa: E402

README = doc("README.md")
FAILS = doc("WHEN_A_MODEL_FAILS.md")


print("1) THE TIMEOUT TABLE SAYS WHAT THE CODE DOES")
# The rows are found by their model-type label and compared against what the function returns for
# a model of that type. A row that quotes a number the function would never produce is the exact
# defect this suite was written for: the video row said 150 for months after the code said 180.
TABLE = re.search(r"## TIMEOUTS.*?(?=\n---)", README, re.S)
chk("the README still has a timeout table", TABLE is not None)
table = TABLE.group(0) if TABLE else ""

# (what the row is about, a model the engine would classify that way, the row's own text)
ROWS = [
    ("LoRA", {"name": "Some Model LoRA", "type": "T2I"}, "LoRA"),
    ("video", {"name": "Some Video Model", "type": "T2V"}, "T2V"),
    ("audio and 3D", {"name": "Some Audio Model", "type": "T2A"}, "T2A"),
    ("everything else", {"name": "Some Plain Model", "type": "T2I"}, "Everything else"),
]
for what, model, row_label in ROWS:
    real = otoy_automation._get_model_timeout(model)
    row = next((ln for ln in table.splitlines() if row_label in ln and ln.startswith("|")), "")
    chk(f"  the {what} row exists", bool(row), f"no row mentioning {row_label!r}")
    chk(f"  and quotes {real}s, which is what the code returns",
        f"{real}s" in row,
        f"the code gives {real}s for {model['type']}; the row says {row.strip()!r}")

# EVERY TYPE THE FUNCTION TREATS SPECIALLY HAS A ROW. Without this, adding a fifth ceiling to the
# function and no row to the table would pass everything above — the check would only ever be as
# complete as the list it was written with, which is how the audio row went missing in the first
# place.
special = set()
for ln in io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read().splitlines():
    m = re.search(r"model_type in \(([^)]*)\)", ln)
    if m:
        special.update(re.findall(r"'(\w+)'", m.group(1)))
missing = sorted(t for t in special if t not in table)
chk(f"every specially-timed model type is in the table ({len(special)} of them)", not missing,
    f"{missing} get their own ceiling in _get_model_timeout and are not mentioned in the table")


print("\n2) NOTHING CLAIMS A MODEL GETS SKIPPED, BECAUSE NOTHING IS")
# The skip is switched off on purpose and that is the owner's call, so this does not assert the
# value. It asserts that the docs agree with whatever the value is — if the switch is ever turned
# back on, this check starts demanding the docs say so.
cap = otoy_automation.MAX_CONSECUTIVE_FAILURES
reachable = cap <= oa_learning.MAX_MODEL_ATTEMPTS * 20   # 60 runs of failing is a real ceiling
print(f"   MAX_CONSECUTIVE_FAILURES = {cap} → auto-skip is "
      f"{'reachable' if reachable else 'switched off'}")

SKIP_CLAIMS = [
    ("README.md", README, "3+ times in a row | Model is skipped"),
    ("README.md", README, "failed 3+ times in a row. Open"),
    ("WHEN_A_MODEL_FAILS.md", FAILS, "failed three times in a row is skipped"),
]
for fname, body, claim in SKIP_CLAIMS:
    chk(f"  {fname} does not promise a skip that cannot happen", reachable or claim not in body,
        f"it says {claim!r}, and no model can reach {cap} consecutive failures")

chk("  and the README explains that nothing is skipped",
    reachable or "MAX_CONSECUTIVE_FAILURES" in README,
    "a reader watching a model fail every night needs to be told this is on purpose")

# AND THE SAME CHECK POINTING THE OTHER WAY, which the first version of this suite did not have.
# Every assertion above is of the form "reachable OR the docs don't promise a skip", so turning the
# switch back ON satisfied all of them for free — while leaving the docs insisting that nothing is
# ever skipped, which would then be exactly as false as the claim they replaced. A one-directional
# check on a two-directional drift is not a check; it is a check-shaped comment. Found by mutating
# the constant and watching the suite stay green.
NO_SKIP_CLAIMS = ["**Nothing is ever auto-skipped.**", "is **not** skipped"]
for claim in NO_SKIP_CLAIMS:
    where = README if claim in README else FAILS
    chk(f"  no document insists on no-skip while the switch is on ({claim[:28]}…)",
        not reachable or claim not in where,
        f"MAX_CONSECUTIVE_FAILURES is {cap}, which models do reach, so a skip really can happen "
        f"— the docs say the opposite")


print("\n3) THE PER-RUN ATTEMPT COUNT IS QUOTED CORRECTLY")
# This one was already right, and is asserted so it stays right — it is the number a teammate uses
# to decide whether what they are watching is a retry or a new failure.
attempts = oa_learning.MAX_MODEL_ATTEMPTS
WORDS = {2: "two", 3: "three", 4: "four", 5: "five"}
chk(f"WHEN_A_MODEL_FAILS says {attempts} attempts",
    f"{WORDS.get(attempts, attempts)} attempts" in FAILS or f"{attempts} attempts" in FAILS,
    f"MAX_MODEL_ATTEMPTS is {attempts} and the guide does not say so")


print("\n4) THE DOCUMENTED SETUP CAN ACTUALLY BRING A CLEAN CHECKOUT UP")
# The README's five steps ended at step 5 on a fresh clone: run.bat refused to start without a
# gitignored executable that needs the Rust toolchain to produce. The prose had been corrected
# twice and stayed wrong both times, because correcting prose cannot fix a script.
runbat = io.open(os.path.join(BASE, "run.bat"), encoding="utf-8").read()
chk("run.bat does not dead-end when the native shell is missing",
    "ERROR: shell exe not found" not in runbat,
    "a fresh clone has no otoy-automation-shell.exe and cannot build one without Rust")
chk("  it falls back to serving the interface itself",
    "server.py" in runbat and "if exist" in runbat,
    "the server opens the dashboard in the default browser whenever --no-browser is absent; that "
    "is the fallback, and it costs nothing")

# EVERY STEP THE README PROMISES IS A FILE THAT EXISTS. A renamed script leaves the instructions
# pointing at nothing, and the reader finds out one step at a time.
setup = re.search(r"```text\n(1\..*?)```", README, re.S)
chk("the setup block is still there", setup is not None)
for script in re.findall(r"(\w[\w-]*\.bat)", setup.group(1) if setup else ""):
    chk(f"  {script} exists", os.path.exists(os.path.join(BASE, script)),
        "the README tells a new developer to run it")

# AND NO LAUNCHER QUOTES A VERSION OF ITS OWN. run.bat printed "v1.3" in its banner while the
# project was on 1.12.0 — nine minor versions of drift in the first thing a developer sees, and
# invisible to the version suite, which only knows about the four files it was told about. The
# fix was to stop printing a number that has no reason to live in a launcher.
app_version = json.loads(io.open(os.path.join(BASE, "frontend", "package.json"),
                                 encoding="utf-8").read()).get("version")
for bat in sorted(f for f in os.listdir(BASE) if f.endswith(".bat")):
    quoted = re.findall(r"(?i)\bv\s?(\d+\.\d+(?:\.\d+)?)\b",
                        io.open(os.path.join(BASE, bat), encoding="utf-8").read())
    stale = [v for v in quoted if not app_version.startswith(v)]
    # The explanation is built only when it is needed. Written inline it indexed stale[0]
    # unconditionally, and Python evaluates an argument whether or not the check will use it —
    # so the passing case crashed.
    chk(f"  {bat} quotes no stale version", not stale,
        f"it prints v{stale[0]} and the project is on {app_version} — drop it or keep it in sync"
        if stale else "")


print("\n5) AND EVERY BATCH FILE STILL HAS WINDOWS LINE ENDINGS")
# A .bat saved with Unix endings has broken this project before, and the failure is bewildering
# rather than obvious: cmd.exe reads the trailing carriage return as part of the last token, so a
# label is not found, a path has an invisible character glued to the end, or a line silently does
# nothing. Nothing in the file looks wrong in any editor.
#
# It happens by accident, from a tool rather than a person: anything that reads a file in Python's
# default text mode gets CRLF turned into LF for free, and writing it back saves the Unix version.
# That is precisely how it happened again while this very suite was being written — the mutation
# runner restored run.bat with the endings stripped. So it is asserted here rather than remembered.
for bat in sorted(f for f in os.listdir(BASE) if f.endswith(".bat")):
    raw = io.open(os.path.join(BASE, bat), "rb").read()
    bare = raw.count(b"\n") - raw.count(b"\r\n")
    chk(f"  {bat} is CRLF", bare == 0,
        f"{bare} line(s) end in a bare newline — cmd.exe will misread the last token on them")


print("\n6) THE CURATED-POOL ODDS, WHICH THE BLUEPRINT QUOTED WRONG THREE TIMES")
# It said 80% in three separate places. The code says 1.0 — those models take their media from
# the curated local pool every time, and oa_upload's own comment beside the line says "100%
# LOCAL". Both numbers are read OUT OF THE CODE here rather than compared against a literal, so
# the prose cannot drift from them again.
pools = io.open(os.path.join(BASE, "oa_media_pools.py"), encoding="utf-8").read()
# the roll and its short-circuit moved to oa_platform_picks at the E5 cut (2026-08-24)
upload = io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
blueprint = doc("AUTOMATION_BLUEPRINT.md")

_general = re.search(r"_LOCAL_MEDIA_ODDS\s*=\s*([\d.]+)", pools)
chk("the general odds are readable from the code", _general is not None)
_pct = int(round(float(_general.group(1)) * 100)) if _general else -1
chk(f"  the blueprint says {_pct}% for general models", f"{_pct}%" in blueprint,
    f"the code says {_pct}% and the document does not")

# The curated override is STRUCTURAL now, not a number: `go_local = needs_specific_pool
# or ...` short-circuits before any dice (2026-08-22, the one-roll-per-model rework), so
# a curated model goes local every single time — which is what "100%" always meant. The
# readable fact is the short-circuit itself.
# The short-circuit is one shared predicate now rather than three copies of one line
# (2026-09-03), so it is looked for where it lives rather than at the three call sites.
_curated = re.search(r"return bool\(needs_specific_pool", upload)
chk("the curated-pool override is readable from the code", _curated is not None)
_cpct = 100 if _curated else -1
_wrong = [ln.strip()[:80] for ln in blueprint.splitlines()
          if "odds" in ln.lower() and "%" in ln
          and f"{_cpct}%" not in ln and f"{_pct}%" not in ln]
chk(f"  every curated-pool mention says {_cpct}% ({len(_wrong)} wrong)", not _wrong,
    f"{_wrong[:2]} — the code sends these models to the local pool every single time")


print("\n7) NO DOCUMENT TELLS YOU NOT TO RUN THE THING THAT SHIPS")
# PACKAGING.md carried a bolded, present-tense "Do not run build_windows.bat as-is" — and that
# script is what builds the installer teammates actually receive. A status banner higher up does
# not neutralise an imperative further down: somebody following the document would not build.
packaging = doc("PACKAGING.md")
chk("the packaging guide does not forbid the shipping build",
    "**Do not run `build_windows.bat` as-is**" not in packaging,
    "that script builds the installer that ships, and it works")
chk("  and its fault list reads as history, not as outstanding work",
    # The tell is the PRESENT TENSE, not the punctuation. Requiring the closing bracket made
    # this miss a mutation that reintroduced the phrase without it.
    "gets wrong today" not in packaging,
    "a heading in the present tense reads as a to-do however it is framed above")


print("\n8) THE README CAN COUNT ITS OWN NEIGHBOURS")
# The index exists precisely to say which documents are current, and it could not count: it said
# "Fourteen" beside sixteen files, and "These four are live" directly above a table of five.
#
# COUNTED AS A CLEAN CHECKOUT SEES IT, not as this working directory does. Listing the folder
# counts gitignored files too — `overnight_training_report.md` is one — so the number the reader
# is told did not match the number the reader would have. A check that reads the working
# directory is structurally unable to notice that, which is why it agreed with the wrong figure.
try:
    _tracked = subprocess.run(["git", "ls-files", "*.md"], cwd=BASE, capture_output=True,
                              text=True, timeout=30).stdout.split()
    _md = sorted(f for f in _tracked if "/" not in f and f != "README.md")
except (OSError, subprocess.SubprocessError):
    _md = sorted(f for f in os.listdir(BASE) if f.endswith(".md") and f != "README.md")
WORDS = {12: "Twelve", 13: "Thirteen", 14: "Fourteen", 15: "Fifteen", 16: "Sixteen",
         17: "Seventeen", 18: "Eighteen", 19: "Nineteen", 20: "Twenty"}
chk(f"the README says how many documents a clean checkout has beside it ({len(_md)})",
    f"{WORDS.get(len(_md), len(_md))} markdown files sit beside this one" in README,
    f"there are {len(_md)} tracked and the sentence names a different number")

# THE TABLE THAT FOLLOWS THE SENTENCE, and only that one. The first attempt searched for the
# separator row as "|---", which is not how this file writes it ("| --- |"), so it found a
# different table much further down and counted eight rows for a list of five.
_tail = README[README.index("are finished history."):]
_end = _tail.find(chr(10) + chr(10), _tail.index("| Document |"))
_rows = _tail[:_end].count(chr(10) + "| `")
NUM = {3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight"}
chk(f"  and how many of them are live ({_rows} rows)",
    f"These {NUM.get(_rows, _rows)} are live" in README,
    f"the table has {_rows} rows and the sentence above it claims a different number")


print("\n9) THE GATES THE DOCS PROMISE (D17, 2026-09-10)")
# The two attempt counters are one number in the owner's head and in the guide ("three attempts");
# they were two constants in two modules with nothing keeping them equal.
chk("the submit attempts and the per-model attempts are the same number",
    otoy_automation.SUBMIT_ATTEMPTS == oa_learning.MAX_MODEL_ATTEMPTS,
    (otoy_automation.SUBMIT_ATTEMPTS, oa_learning.MAX_MODEL_ATTEMPTS))
_bp = doc("AUTOMATION_BLUEPRINT.md")
chk("the blueprint names the concurrency cap by its constant",
    "MAX_CONCURRENT_SUBMISSIONS" in _bp)
# No document quotes the cap as a number (checked 2026-09-10: zero matches for "N concurrent",
# "N at a time", "N in flight" in the blueprint and the README), so "every quoted number is the
# real one" would pass over nothing. The number IS quoted in one place: the note beside the
# constant itself ("The site's own cap ... is 10"). That note and the constant must agree.
_eng = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
_at = _eng.index("MAX_CONCURRENT_SUBMISSIONS = ")          # the assignment; unique in the engine
_note = re.findall(r"\bis (\d+)\b", _eng[_eng.rfind("\n\n", 0, _at):_at])
chk("  and the note beside the constant quotes the number the constant holds",
    bool(_note) and all(int(n) == otoy_automation.MAX_CONCURRENT_SUBMISSIONS for n in _note),
    (_note, otoy_automation.MAX_CONCURRENT_SUBMISSIONS))
chk("  and the throttle line the blueprint quotes from the engine is really there",
    "No fixed throttle between models (speed-first)" in _bp
    and "No fixed throttle between models (speed-first)" in _eng)

# The media-capable profile set is a hand-kept safety net; nothing tied it to the handlers it
# guards. Every listed profile must name a real handler, and every handler whose body reaches a
# media helper (platform pick, reference upload, browse-button upload, smart upload) must be listed.
import ast as _ast                                                       # noqa: E402
import profile_classifier as _pc                                         # noqa: E402
_handlers = set(otoy_automation._PROFILE_HANDLERS)
_stray = sorted(p for p in _pc._MEDIA_CAPABLE_PROFILES if p != "generic" and p not in _handlers)
chk(f"every media-capable profile names a real handler ({len(_pc._MEDIA_CAPABLE_PROFILES)} listed)",
    not _stray, _stray)
_MEDIA_HELPERS = {"upload_image_from_platform", "select_video_from_platform", "select_audio_from_platform",
                  "_upload_ref_image_by_idx", "upload_reference_image_to_slot", "_upload_to_browse_button_nth",
                  "_upload_local_matching_slot", "_upload_local_file", "_upload_image_smart"}
_by_fn = {}
for _key, _fn in otoy_automation._PROFILE_HANDLERS.items():
    _by_fn.setdefault(getattr(_fn, "__name__", None), []).append(_key)
_reaching = set()
for _mod in sorted({getattr(f, "__module__", "") for f in otoy_automation._PROFILE_HANDLERS.values()}):
    _tree = _ast.parse(io.open(os.path.join(BASE, _mod + ".py"), encoding="utf-8").read())
    for _node in _ast.walk(_tree):
        if isinstance(_node, (_ast.FunctionDef, _ast.AsyncFunctionDef)) and _node.name in _by_fn:
            _calls = {getattr(c.func, "id", getattr(c.func, "attr", ""))
                      for c in _ast.walk(_node) if isinstance(c, _ast.Call)}
            if _calls & _MEDIA_HELPERS:
                _reaching.update(_by_fn[_node.name])
_missing = sorted(_reaching - set(_pc._MEDIA_CAPABLE_PROFILES))
chk(f"every handler that reaches a media helper is in the media-capable set ({len(_reaching)} reach one)",
    bool(_reaching) and not _missing, _missing or "no handler reaches a media helper - the helper names are stale")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
