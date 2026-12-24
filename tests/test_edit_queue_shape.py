"""A scheduled run's edit-verification queue must be shaped the way the edit run reads it.

The bug this pins, verbatim from a real scheduled run's log:

    TypeError: string indices must be integers, not 'str'
      name = model['name']

main_edit_test iterates the queue and reads model['name'] and model['type'] off each entry,
i.e. objects. run_scheduled.py wrote plain NAMES. So the edit round launched, opened a
browser, died on its first model and exited — and because it produced no results, the Slack
report had no edit section to add, which read as the feature never having run at all. Two
symptoms, one cause, and neither pointed at the queue file.

Nothing about the shape is enforced by either side, and the two writers (this one and
/api/run-edit-test) are in different files, so this checks they agree.
"""
import json, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) the loader normalises whatever shape it is handed")
sys.argv.append("--no-browser")
import otoy_automation as oa

tmp = os.path.join(BASE, "test-results", "_edit_queue_shape_probe.json")
os.makedirs(os.path.dirname(tmp), exist_ok=True)
real = oa.EDIT_TEST_QUEUE_FILE
try:
    oa.EDIT_TEST_QUEUE_FILE = tmp
    # the shape that crashed production
    json.dump({"models": ["A", "B"]}, open(tmp, "w", encoding="utf-8"))
    got = oa.load_edit_test_queue()
    chk("bare name strings survive as objects", got == [{"name": "A", "type": "T2I"},
                                                       {"name": "B", "type": "T2I"}], got)
    chk("and every entry reads model['name'] without raising",
        all(m["name"] for m in got))
    # the shape the API writes
    full = [{"name": "A", "type": "V2V", "platform_name": "A x", "generation_id": "g1"}]
    json.dump({"models": full}, open(tmp, "w", encoding="utf-8"))
    chk("full objects pass through untouched", oa.load_edit_test_queue() == full)
    # junk
    json.dump({"models": [{"type": "T2I"}, None, 7]}, open(tmp, "w", encoding="utf-8"))
    chk("nameless/garbage entries are dropped, not crashed on",
        oa.load_edit_test_queue() == [])
finally:
    oa.EDIT_TEST_QUEUE_FILE = real
    try: os.remove(tmp)
    except OSError: pass

print("\n2) run_scheduled writes objects, not names")
rs = open(os.path.join(BASE, "run_scheduled.py"), encoding="utf-8").read()
j = rs.index("edit verification: re-running")
block = rs[j:j + 2500]
chk("it builds entries with a name key", '"name": _n' in block, block[:200])
chk("and a type key", '"type": _m.get("type"' in block)
chk("it does NOT dump the bare name list",
    'json.dump({"models": _ok_names}' not in rs,
    "that is the exact line that produced the TypeError")

print("\n3) both writers agree on the shape")
# THE WRITER MOVED, so this reads wherever it lives rather than one hard-coded file. The
# server's half of this pair is now in server_children (starting and supervising the app's child
# processes); pinning the search to server.py made the check disappear silently the moment it
# did, which is the failure mode this suite exists to prevent in the CODE.
sv = "\n".join(open(os.path.join(BASE, f), encoding="utf-8").read()
               for f in ("server.py", "server_children.py"))
# the WRITER, not the docstring that also names the file
# Either spelling: a constant read by more than one module is read through server_state so
# there is a single binding to redirect, and an anchor pinned to one spelling forbids that
# change rather than guarding anything.
_anchor = next(a for a in
               ('_atomic_write_json(os.path.join(_state.BASE_DIR, "edit_test_queue.json")',
                '_atomic_write_json(os.path.join(BASE_DIR, "edit_test_queue.json")')
               if a in sv)
k = sv.index(_anchor)
svblock = sv[max(0, k - 1500):k]
for key in ('"name"', '"type"'):
    chk(f"server's writer includes {key}", key in svblock)
chk("both mention generation_id, so the Edit form opens the right generation",
    "generation_id" in svblock and "generation_id" in block)

print("\n4) THE READER GOES THROUGH THE LOADER — which is what makes section 1 mean anything")
# THIS SECTION USED TO TEST PYTHON. It built a dict literal, iterated it, then iterated a list
# of strings and confirmed that indexing a string with 'name' raises TypeError. Both are facts
# about the language, true on any machine with or without this app installed, and neither could
# have gone red if every queue writer in the project started emitting bare names again.
#
# What it was reaching for is real, and it is the other half of the original crash. Section 1
# proves load_edit_test_queue normalises the shape that killed a scheduled run. That only
# protects anything if the edit round actually CALLS it — reading the file directly, or
# iterating some other list, walks straight back into `model['name']` on a string. So: the
# reader is asked, not assumed.
_er = open(os.path.join(BASE, "oa_edit_round.py"), encoding="utf-8").read()
_main = _er[_er.index("async def main_edit_test"):]
_end = _main.find("\nasync def ", 1)
_main = _main[:_end if _end > 0 else len(_main)]

chk("main_edit_test gets its queue from the loader",
    "load_edit_test_queue()" in _main,
    "reading the file itself skips the normalisation entirely, and `model['name']` on a bare "
    "string is the exact TypeError that killed a scheduled run")
# THE LOADER IS THE ONLY READER. A second place that opens the queue file is a second chance to
# get the shape wrong, and it would not be covered by section 1 at all.
_loader = _er[_er.index("def load_edit_test_queue"):]
_loader_end = _loader.find("\ndef ", 1)
_loader = _loader[:_loader_end if _loader_end > 0 else len(_loader)]
_elsewhere = [ln.strip() for ln in _er.splitlines()
              if "EDIT_TEST_QUEUE_FILE" in ln and ln.strip() not in _loader
              and not ln.strip().startswith("#")]
chk(f"the loader is the only thing that opens the queue file ({len(_elsewhere)} elsewhere)",
    not _elsewhere, "; ".join(_elsewhere)
    + " — a second reader is a second chance to get the shape wrong, and section 1 does not "
      "cover it")
chk("  and it still reads model['name'], so the shape genuinely matters",
    "model['name']" in _er,
    "if this stopped being true the whole suite would be guarding nothing")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
