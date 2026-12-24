"""The two files nobody reads are written compact; the ones people read are not.

WHAT THIS COSTS, measured on the real catalogue rather than estimated:

    models_discovered_dev.json    indent=2   88.5ms  5.44MB
                                  compact    17.5ms  3.42MB     80% faster, 37% smaller

That file is rewritten on every queue change, so the cost lands on a card click — the defect
list clocked one toggle at ~130ms of blocking. The run log is the same shape from the other end:
the engine rewrites it about once a second for the length of a run, and the interface downloads
it every two seconds, so the padding was paid for on both sides and read by nobody.

THE LIST IS SHORT ON PURPOSE, and that is the part worth guarding. `environments.json` exists in
an editable shape specifically so hostnames can be changed by hand; `ui_prefs.json`,
`schedules.json` and `credentials.json` are all opened by people when something needs checking.
Compacting those would save nothing measurable and make them unreadable at the moment somebody
needs to read them. So this suite checks BOTH directions: the two machine files are compact, and
the human ones are still indented.
"""
import io
import json
import os
import sys
import tempfile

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

SAMPLE = {"models": [{"name": f"m{i}", "active": i % 2 == 0, "settings": {"a": 1}}
                     for i in range(40)]}

print("1) THE COMPACT WRITER IS ACTUALLY COMPACT — and still valid JSON")
tmp = tempfile.mkdtemp(prefix="otoy_fmt_")
try:
    machine = os.path.join(tmp, "catalogue.json")
    human = os.path.join(tmp, "settings.json")
    ec.write_machine_json(machine, SAMPLE)
    ec.atomic_write_json(human, SAMPLE)

    m = io.open(machine, encoding="utf-8").read()
    h = io.open(human, encoding="utf-8").read()

    chk("it round-trips", json.loads(m) == SAMPLE, "compact must not mean lossy")
    chk("  with no newlines", "\n" not in m.strip(), f"{m.count(chr(10))} newlines")
    chk("  and no padding after separators", '", "' not in m and '": "' not in m,
        "default separators still spend a byte per key and per element")
    chk("  and it is genuinely smaller", len(m) < len(h) * 0.8,
        f"compact {len(m)}B vs indented {len(h)}B — under a fifth saved is not worth the "
        f"unreadability")

    print("\n2) AND THE INDENTED WRITER IS UNCHANGED")
    chk("a human file keeps its indentation", "\n  " in h,
        "environments.json exists in an editable shape on purpose")
    chk("  and round-trips too", json.loads(h) == SAMPLE)
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)


print("\n3) THE RIGHT FILES USE IT — and only those")
def code(path):
    return "\n".join(ln for ln in io.open(path, encoding="utf-8").read().splitlines()
                     if not ln.strip().startswith("#"))

MACHINE = {
    "discover_models.py": "the catalogue, rewritten once per scanned model",
    "auto_trainer.py": "the same catalogue, from the other scanner",
    "server_routes_models.py": "the catalogue, rewritten on every queue change",
}
for path, why in sorted(MACHINE.items()):
    chk(f"{path} writes the catalogue compact — {why}",
        "write_machine_json(" in code(path),
        "this is the write that lands on a card click")

dash = code("oa_dashboard.py")
chk("the run log is written compact",
    "separators=(',', ':')" in dash.replace('"', "'"),
    "the interface downloads it every two seconds for the length of a run")
chk("the cost cache is written compact (B33, 2026-09-10)",
    "write_machine_json(COSTS_FILE" in code("oa_model_knowledge.py"),
    "686 KB and 12.7 ms per write at indent=2, about 2,300 times a run, for a file only code reads")

# THE OTHER DIRECTION, and this is what stops it spreading to files people open. Asked of the
# CALL rather than of the text around it: the first version searched a window of characters near
# each filename, and a mutation that compacted the prefs file sailed straight through, because
# the call names the CONSTANT (UI_PREFS_FILE) and not the filename. Every write_machine_json in
# the project is found and its target checked against a named allow-list.
import ast                                                               # noqa: E402

ALLOWED_TARGETS = {
    "OUT_FILE",            # the per-environment catalogue, written once per scanned model
    "master_path",         # the master catalogue
    "DISCOVERED_FILE",     # the same catalogue, from the second scanner
    "_discovered_file()",  # the same again, from the queue-change route
    "env_cfg.models_file_path()",  # the same again, from the scheduled runner's queue sync (B26)
    "_MEDIA_DUR_FILE",     # measured media durations; a lookup table, never read by a person
    "COSTS_FILE",          # the per-model cost cache: ~2,300 writes a run, read only by code (B33)
}
HUMAN_CONSTANTS = {"UI_PREFS_FILE", "ENVIRONMENTS_FILE", "CREDENTIALS_FILE", "_SCHEDULES",
                   "_DASHBOARD_PREFS"}

stray = []
for f in sorted(os.listdir(BASE)):
    if not f.endswith(".py"):
        continue
    try:
        tree = ast.parse(io.open(os.path.join(BASE, f), encoding="utf-8").read())
    except SyntaxError:
        continue
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and n.args):
            continue
        name = getattr(n.func, "attr", getattr(n.func, "id", ""))
        if name != "write_machine_json":
            continue
        target = ast.unparse(n.args[0])
        if target in HUMAN_CONSTANTS or target not in ALLOWED_TARGETS:
            stray.append(f"{f}:{n.lineno} -> {target}")
chk(f"only the catalogue, the run log and the cost cache are written compact ({len(stray)} stray)",
    not stray, "; ".join(stray)
    + " — a file somebody opens by hand must stay readable; add it to ALLOWED_TARGETS here "
      "only if nothing ever reads it but code")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
