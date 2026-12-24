"""Each shared thing has one owner — the first Section E pass of 2026-09-11 (rows E12–E16).

Structure is judged by one question: can a change land in one place? Five things here could
not. ffmpeg was located five ways, one of which only worked with it on PATH; a schema's enum was
read six ways, four of which missed the nullable form the one reader exists for; an atomic JSON
write was hand-rolled eleven times around one shared writer; the React value setter kept three
hand-written copies beside the shared one; and four names were defined, tested, and read by
nothing. This suite holds the count of each at what it is now, so the next copy fails a commit
instead of landing.

Read from the source: every root module, comments stripped, the way the structure suite does.
"""
import ast
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


def root_modules():
    for f in sorted(os.listdir(BASE)):
        if f.endswith(".py"):
            yield f, io.open(os.path.join(BASE, f), encoding="utf-8", errors="replace").read()


def code_lines(text):
    """The text with comment-only lines blanked - blanked, not removed, so a line number counted
    here is a line number in the file. A docstring still counts: a docstring that quotes the old
    shape is exactly the kind of thing this must not be fooled by, so anchors below are on call
    shapes, which prose does not contain."""
    return "\n".join("" if ln.strip().startswith("#") else ln for ln in text.splitlines())


MODULES = dict(root_modules())

print("1) FFMPEG AND FFPROBE ARE LOCATED IN ONE PLACE (E12)")
import oa_tools                                                          # noqa: E402
tree = ast.parse(MODULES["oa_tools.py"])
ours = [n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import)
        if n.names[0].name in MODULES or n.names[0].name + ".py" in MODULES]
ours += [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
         if n.module and n.module + ".py" in MODULES]
chk("oa_tools is a leaf - it imports nothing of ours", not ours, ours)
locators = []
for f, text in MODULES.items():
    if f == "oa_tools.py":
        continue
    body = code_lines(text)
    if re.search(r"""which\(\s*['"]ff(?:mpeg|probe)['"]""", body):
        locators.append(f"{f}: shutil.which")
    if re.search(r"""subprocess\.run\(\s*\[\s*['"]ff(?:mpeg|probe)['"]""", body):
        locators.append(f"{f}: a bare tool name as argv[0]")
    if "Gyan.FFmpeg" in body:
        locators.append(f"{f}: its own winget glob")
chk(f"no other module locates the tools for itself ({len(locators)})", not locators, locators)
chk("  the locator is cached for the process",
    hasattr(oa_tools.find_tool, "cache_info"),
    "one of the old copies re-globbed the whole winget tree on every call")
found = oa_tools.find_tool("ffmpeg")
chk("  and it answers with a path or None, never a bare name",
    found is None or (os.path.isabs(found) and os.path.exists(found)), found)
readers = sorted(f for f, text in MODULES.items()
                 if f != "oa_tools.py" and re.search(r"\bfind_tool\b", code_lines(text)))
chk(f"  the five former locators read it ({len(readers)})",
    {"oa_dashboard.py", "oa_masks.py", "oa_media_pools.py", "oa_model_knowledge.py", "oa_bug_clip.py"} <= set(readers),
    readers)

print("\n2) A SCHEMA'S ENUM IS READ BY THE ONE READER (E13)")
# the_enum_a_field_publishes exists because 287 fields across 273 models publish their values
# inside anyOf, and every reader that asked spec['enum'] believed those fields had none.
direct = []
for f, text in MODULES.items():
    body = code_lines(text)
    for m in re.finditer(r"""(?:\.get\(\s*['"]enum['"]|\[\s*['"]enum['"]\s*\])""", body):
        line = body[:m.start()].count("\n") + 1
        direct.append(f"{f}:{line}")
# the reader's own body is the one place allowed to spell it
reader = MODULES["oa_model_knowledge.py"]
r0 = reader.index("def the_enum_a_field_publishes")
r1 = reader.index("\ndef ", r0 + 10)
inside = reader[r0:r1]
first_line, last_line = reader[:r0].count("\n") + 1, reader[:r1].count("\n") + 1
outside = [d for d in direct
           if not (d.startswith("oa_model_knowledge.py:") and first_line <= int(d.split(":")[1]) <= last_line)]
chk(f"no module reads spec['enum'] except the reader itself ({len(outside)} outside it)", not outside, outside)
chk("  and the reader still walks anyOf and oneOf", "anyOf" in inside and "oneOf" in inside)
callers = sum(code_lines(text).count("the_enum_a_field_publishes(") for f, text in MODULES.items()
              if f != "oa_model_knowledge.py") \
    + code_lines(reader).count("the_enum_a_field_publishes(") - 1
chk(f"  the reader is called from at least eight places ({callers})", callers >= 8,
    "the four bypasses of 2026-09-11 were routed through it; fewer callers means one came back")

print("\n3) ONE ATOMIC JSON WRITER (E14)")
# environment_config.atomic_write_json: write a temp file in the same folder, fsync, replace,
# retry a Windows lock. Eighteen hand-rolled copies in fourteen modules did some of that (the
# brief counted eleven). Three keep their own, named here with the reason: the two run-log
# writers in oa_dashboard are the money path's ledger with their own documented backoff, left
# for a pass that can run a live model; qa_report's bug write-up is a TEXT file written with a
# byte-order mark, which the JSON writer cannot produce.
hand_rolled = []
for f, text in MODULES.items():
    if f == "environment_config.py":
        continue
    body = code_lines(text)
    for m in re.finditer(r"""\+\s*['"]\.tmp['"]""", body):
        line = body[:m.start()].count("\n") + 1
        hand_rolled.append(f"{f}:{line}")
KEPT = {"oa_dashboard.py": 2, "qa_report.py": 1}
strays = [h for h in hand_rolled if h.split(":")[0] not in KEPT]
chk(f"no module builds its own .tmp path outside the three named writers ({len(strays)})",
    not strays, strays)
kept_counts = {f: sum(1 for h in hand_rolled if h.startswith(f + ":")) for f in KEPT}
chk("  and the named ones are still exactly as many as named", kept_counts == KEPT, hand_rolled)
import environment_config as _E                                          # noqa: E402
import inspect                                                           # noqa: E402
chk("  the shared writer takes a `default` for values json cannot serialise",
    "default" in inspect.signature(_E.atomic_write_json).parameters,
    "the two rolling diagnostics carry datetimes; without it they could not be routed here")

print("\n4) THE REACT VALUE SETTER: THE HAND-WRITTEN COPIES ARE COUNTED, AND NOT ONE MORE (E15, refused)")
# oa_slot_boundary.REACT_SET_VALUE_JS blurs after setting; the hand-written copies mostly do
# not, and no record says whether that is deliberate (a blur can fire a site's own re-write -
# the HeyGen style box is the documented case). Unifying them without the reason is exactly the
# landmine the structure pass names, so they stay - counted per module, exactly, so the next
# copy fails here instead of landing. The brief said twenty-two; this is what the tree holds.
SETTER_COPIES = {
    "build_object_masks.py": 1, "oa_create.py": 3, "oa_edit_round.py": 2, "oa_form_fillers.py": 9,
    "oa_form_prefill.py": 7, "oa_profiles.py": 2, "oa_randomize.py": 1, "oa_selfheal.py": 6,
    "oa_text_fields.py": 2, "oa_widgets.py": 3,
}
copies = {}
for f, text in MODULES.items():
    if f == "oa_slot_boundary.py":
        continue
    n = code_lines(text).count("getOwnPropertyDescriptor(")
    if n:
        copies[f] = n
chk(f"the hand-written setters are exactly the {sum(SETTER_COPIES.values())} recorded, per module",
    copies == SETTER_COPIES,
    {k: (copies.get(k), SETTER_COPIES.get(k)) for k in set(copies) | set(SETTER_COPIES) if copies.get(k) != SETTER_COPIES.get(k)})

print("\n5) WHAT WAS DEAD IS GONE, AND WHAT THE BRIEF CALLED DEAD BUT IS NOT STAYS (E16)")
eng = MODULES["otoy_automation.py"]
chk("the engine's unread prefs alias is gone", "_UI_PREFS_FILE" not in eng)
chk("  and the unread Create test-id constant", "_CREATE_BTN_TESTID" not in eng)
heal = MODULES["oa_selfheal.py"]
chk("the multiplier pattern the test proves is the one the page runs",
    "json.dumps(_A_MULTIPLIER.pattern)" in heal and "/upscal(e|ing)|scal(e|ing)" not in heal,
    "a second, looser copy of the regex lived inside the in-page program")
disc = code_lines(MODULES["discover_models.py"])
chk("discovery no longer prints a hidden-models report that could never fire",
    "Hid {len(newly_hidden)}" not in disc and "newly_hidden.append" not in disc)
chk("refresh_balance_only stays - the favourites sync calls it",
    "def refresh_balance_only" in eng and "refresh_balance_only(" in MODULES["sync_popular_favorites.py"])
chk("mark_profile_clean stays - open_generation calls it",
    "def mark_profile_clean" in MODULES["browser_session.py"]
    and "mark_profile_clean(" in MODULES["open_generation.py"])

print("\n6) THE WATCHER RECORDS A VERDICT ONE WAY, AND REQUEUES ONE WAY (E18)")
# Thirteen terminal branches each chose the dashboard table for themselves (the edit round's
# or the main run's) and four each opened, appended to and saved the delayed-failures file.
watcher = code_lines(MODULES["oa_watcher.py"])
chk("only _mark touches the dashboard's two tables",
    watcher.count("dashboard.update(") == 0 and watcher.count("dashboard.update_edit(") == 0
    and watcher.count('dashboard.update_edit if phase == "edit" else dashboard.update') == 1,
    (watcher.count("dashboard.update("), watcher.count("dashboard.update_edit(")))
# the definition line carries the same text as a call, so thirteen callers read as fourteen.
# COUNTED WITHOUT THE TRAILING SPACE (G8, 2026-09-11): two of these calls wrap after `phase,`
# and the pinned string ended in a space, so the count answered "thirteen" the moment a wrapped
# line was reflowed — a number that moves when nothing about the code's meaning did.
chk("  and it is asked from every terminal branch (13 callers + the definition)",
    watcher.count("_mark(dashboard, phase") == 14, watcher.count("_mark(dashboard, phase"))
# COUNTED BY THE CALL, NOT BY ITS ARGUMENT SPELLING (G8, 2026-09-11). This matched the exact
# text `_requeue_later(name, err, phase)`, so the fifth caller — the completed-but-failed branch,
# which passes the site's own words as `_said` rather than `err` — did not register at all and
# the pinned number stayed right by accident. A count that a new caller can slip past is not a
# count. `save_delayed_failures(` is still the real claim: one writer, and it is this one.
chk("only _requeue_later writes the delayed-failures file (5 callers + the definition)",
    watcher.count("save_delayed_failures(") == 2 and watcher.count("_requeue_later(") == 6,
    (watcher.count("save_delayed_failures("), watcher.count("_requeue_later(")))

print("\n7) ONE ACCEPTS-IMAGE PREDICATE (E19)")
# Four copies, not the brief's three: the healer's image-slot finder had one as well.
inline = [f for f, text in MODULES.items() if f != "oa_slot_boundary.py"
          and "const acceptsImage = inp =>" in code_lines(text)]
chk("no module writes its own accepts-image test", not inline, inline)
splices = {f: code_lines(text).count("ACCEPTS_IMAGE_JS") for f, text in MODULES.items()
           if f != "oa_slot_boundary.py" and "ACCEPTS_IMAGE_JS" in text}
chk("  the four former copies splice the shared one",
    splices == {"oa_form_fillers.py": 3, "oa_upload.py": 2, "oa_selfheal.py": 2}, splices)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
