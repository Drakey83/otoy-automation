"""The same file is not read four times, and a pool is not re-listed on every pick.

B21 — FOUR LAZY BUILDERS, ONE 5.9MB FILE. Three of them in oa_model_knowledge each opened and
parsed the environment's catalogue for themselves, while oa_dashboard held the parsed dict in an
mtime-stamped cache the others could not reach: oa_dashboard imports oa_model_knowledge, so
importing the cache back would have made the module graph a cycle, which
tests/test_structural_budget.py forbids and rightly.

So the cache moved DOWN to the leaf both sides already depend on. That is the only version of
this that is one cache rather than two — and it is the same move `pid_is_alive` made for the
same reason.

B22 — A DIRECTORY LISTING PER PICK. Every media pick, for every slot of every model, did a
listdir plus an isfile stat for each entry, and the prefers-smallest path added a getsize stat
per candidate on top.

BOTH STAMPED ON MTIME, NOT HELD FOR THE PROCESS'S LIFE, and that is the part worth guarding.
Discovery rewrites the catalogue while the engine runs, and media_upload is the folder somebody
drops a new clip into. A cache that never noticed would be reasoning about a world that had
moved — which is a correctness bug wearing a performance fix's clothes.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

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


import environment_config as ec                                          # noqa: E402
import oa_media_pools as mp                                              # noqa: E402

print("1) THE CATALOGUE IS PARSED ONCE PER VERSION")
tmp = tempfile.mkdtemp(prefix="otoy_cat_")
try:
    cat = os.path.join(tmp, "models.json")
    io.open(cat, "w", encoding="utf-8").write(json.dumps({"models": [{"name": "A"}]}))
    first = ec.read_catalog(cat)
    again = ec.read_catalog(cat)
    chk("a second read returns the very same object", again is first,
        "a fresh dict means it parsed the file again")

    # AND IT NOTICES A CHANGE. Discovery rewrites this file while the engine is running; a
    # cache that never re-read would have the run reasoning about models that had changed.
    time.sleep(0.01)
    io.open(cat, "w", encoding="utf-8").write(json.dumps({"models": [{"name": "B"}]}))
    os.utime(cat, (time.time() + 2, time.time() + 2))
    fresh = ec.read_catalog(cat)
    chk("  and a rewritten file is re-read", fresh["models"][0]["name"] == "B",
        str(fresh)[:60])
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n2) AND EVERY BUILDER USES THAT ONE")
# PER FUNCTION, NOT PER FILE (B26, 2026-09-10). The check this replaces was an `or` whose second
# arm looked at the 200 characters before the FIRST `models_file_path()` in the file - a converted
# site - so it passed for weeks while _build_constraint_sets, 1,900 lines further down, still
# opened and json.load-ed the catalogue itself. A function that asks where the catalogue is must
# not also parse it; the same rule covers the scheduled runner, which had three of its own.
import ast                                                               # noqa: E402


def _private_parsers(module):
    """Functions that bind the catalogue's path (`x = ...models_file_path()`) and then `open(x`.

    The PATH VARIABLE is followed, not the words: a function that reads the catalogue through the
    shared reader and json.loads some OTHER file (the queue file, run_log.json) is not a private
    parser, and the coarse "both words appear" rule flagged two such functions the day it was
    written. Writers are exempt: a function that writes the catalogue back must parse its own copy,
    because mutating the shared cached dict would change what every other reader holds."""
    tree = ast.parse(io.open(os.path.join(BASE, module), encoding="utf-8").read())
    out = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = ast.unparse(fn)
        if "write_machine_json(" in body or "json.dump(" in body:
            continue            # a WRITER parses its own copy - mutating the shared dict would be wrong
        bound = set()
        for node in ast.walk(fn):
            if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                    and getattr(node.value.func, "attr", "") == "models_file_path"):
                bound |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        for node in ast.walk(fn):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "open" and node.args
                    and isinstance(node.args[0], ast.Name) and node.args[0].id in bound):
                out.append(f"{module}:{fn.name}")
                break
    return out


_private = _private_parsers("oa_model_knowledge.py") + _private_parsers("run_scheduled.py")
chk("no READER that asks where the catalogue is also parses it (oa_model_knowledge, run_scheduled)",
    not _private, f"{_private} - a private parse is 24ms and a full copy of the file, per process")
mk = "\n".join(ln for ln in io.open(os.path.join(BASE, "oa_model_knowledge.py"),
                                    encoding="utf-8").read().splitlines()
               if not ln.strip().startswith("#"))
chk("  they go through the shared reader", mk.count("_env_cfg.read_catalog(") >= 2,
    "one converted and one left behind is half the cost still paid")

dash = "\n".join(ln for ln in io.open(os.path.join(BASE, "oa_dashboard.py"),
                                      encoding="utf-8").read().splitlines()
                 if not ln.strip().startswith("#"))
chk("the dashboard delegates rather than keeping its own copy",
    "_read_catalog = _env_cfg.read_catalog" in dash,
    "two caches of one file drift the moment one of them is invalidated and the other is not")

# The DAG is why this lives where it does — if oa_model_knowledge ever imports oa_dashboard,
# the reason for the move has been undone.
chk("and the module graph is still a DAG here",
    "import oa_dashboard" not in mk,
    "oa_dashboard imports oa_model_knowledge; the reverse would be a cycle")


print("\n3) A POOL FOLDER IS LISTED ONCE PER VERSION")
tmp = tempfile.mkdtemp(prefix="otoy_pool_")
try:
    for n in ("a.mp4", "b.mp4"):
        io.open(os.path.join(tmp, n), "w").write("x" * 10)
    names, sizes = mp._pool_scan(tmp)
    chk("it lists the files", sorted(names) == ["a.mp4", "b.mp4"], str(names))
    chk("  and carries their sizes from the same scan", sizes.get("a.mp4") == 10, str(sizes))
    n2, _ = mp._pool_scan(tmp)
    chk("  and a second scan reuses it", n2 is names, "a fresh list means it re-listed")

    # A pool CAN change — this is the folder somebody drops a clip into.
    io.open(os.path.join(tmp, "c.mp4"), "w").write("y" * 20)
    os.utime(tmp, (time.time() + 2, time.time() + 2))
    n3, s3 = mp._pool_scan(tmp)
    chk("a new file in the pool is seen", "c.mp4" in n3, str(n3))
    chk("  with its size", s3.get("c.mp4") == 20, str(s3))

    # Hidden files stay excluded, and a missing folder answers empty rather than raising.
    io.open(os.path.join(tmp, ".hidden.mp4"), "w").write("z")
    os.utime(tmp, (time.time() + 4, time.time() + 4))
    n4, _ = mp._pool_scan(tmp)
    chk("dotfiles are still skipped", ".hidden.mp4" not in n4, str(n4))
    chk("a folder that does not exist answers empty",
        mp._pool_scan(os.path.join(tmp, "nope")) == ([], {}))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
