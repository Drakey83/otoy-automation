"""The master catalogue is never smaller than the environment file it is the reference for.

WHAT WAS FOUND (2026-09-10, while re-scanning the 70 blank models). The trainer reads the MASTER
catalogue by design — "this scanner builds the master reference" — and the requirements pipeline and
the chat read it too. On this machine the master held 115 models: 43 dated 2026-08-06 (an install
seed) plus whatever discovery had added since; the dev catalogue held 1,217. So `--resume` had
nothing to train, the cheat sheet was rebuilt from a tenth of the catalogue, and the chat reasoned
about a tenth of it. An install treated as fresh had replaced the master with a seed, and nothing
anywhere grew it back from the environment files it exists to reconcile against.

Proven here, on temporary files: at scan start, every model the environment's file holds that the
master lacks is added to the master and written once (a torn master is left alone and said; a second
pass adds nothing); the call sits right after the master is loaded; and the chat asks for the
environment's own file by the app's own naming.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import contextlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


import discover_models as dm                                             # noqa: E402
import claude_chat as cc                                                 # noqa: E402

SRC = io.open(os.path.join(BASE, "discover_models.py"), encoding="utf-8").read()

print("1) ON THE SOURCE")
chk("discovery has the grower", "def _grow_the_master_from_our_catalogue(" in SRC)
i_load = SRC.find("    master_data = _load_master_catalog()\n")
chk("  and calls it right after the master is loaded for a scan",
    i_load > 0 and SRC[i_load:i_load + 200].count("_grow_the_master_from_our_catalogue(master_data, discovered)") == 1,
    SRC[i_load:i_load + 160])

print("\n2) ON TEMPORARY FILES: THE MASTER GROWS, ONCE, AND NEVER OVER A TORN FILE")
tmp = tempfile.mkdtemp(prefix="otoy_master_")
master = os.path.join(tmp, "models_discovered.json")
_real_master_fn = dm._env_cfg.master_models_file_path
try:
    dm._env_cfg.master_models_file_path = lambda: master
    seed = {"last_scan": None, "models": [
        {"name": "Seed A [T2V]", "platform_name": "Seed A", "type": "T2V", "active": True},
        {"name": "Seed B [I2V]", "platform_name": "Seed B", "type": "I2V", "active": False}]}
    io.open(master, "w", encoding="utf-8").write(json.dumps(seed))
    ours = {"models": [
        {"name": "Seed A [T2V]", "platform_name": "Seed A", "type": "T2V", "active": True, "has_prompt": True},
        {"name": "New C [T2V]", "platform_name": "New C", "type": "T2V", "active": True, "has_prompt": True},
        {"name": "New D [I2V]", "platform_name": "New D", "type": "I2V", "active": False},
        {"name": "New E [T2I]", "platform_name": "New E", "type": "T2I", "active": True},
        {"name": "Seed A [I2V]", "platform_name": "Seed A", "type": "I2V", "active": False}]}
    in_memory = json.load(io.open(master, encoding="utf-8"))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        added = dm._grow_the_master_from_our_catalogue(in_memory, ours)
    on_disk = json.load(io.open(master, encoding="utf-8"))
    names = {(m.get("platform_name"), m.get("type")) for m in on_disk["models"]}
    chk("the four models the environment knew and the master did not are added (same name, other type counts)",
        added == 4 and len(on_disk["models"]) == 6, (added, len(on_disk["models"])))
    chk("  the master keeps what it had", ("Seed B", "I2V") in names)
    chk("  and nothing is added twice (Seed A / T2V was already there)",
        sum(1 for m in on_disk["models"] if m["name"] == "Seed A [T2V]") == 1)
    chk("  the added rows are INACTIVE in the master (the master holds no queue)",
        all(m["active"] is False for m in on_disk["models"] if m["name"].startswith("New")))
    chk("  the in-memory master the scan goes on with was grown too", len(in_memory["models"]) == 6)
    chk("  and it says what it did", "grown by 4" in buf.getvalue(), buf.getvalue()[:120])
    with contextlib.redirect_stdout(io.StringIO()):
        again = dm._grow_the_master_from_our_catalogue(in_memory, ours)
    chk("a second pass adds nothing", again == 0 and len(json.load(io.open(master, encoding="utf-8"))["models"]) == 6)
    io.open(master, "w", encoding="utf-8").write('{"last_scan": null, "models": [{"name": "Torn')
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        torn_added = dm._grow_the_master_from_our_catalogue({"models": []}, ours)
    chk("a master that will not parse is left exactly as it was — and said",
        torn_added == 0 and io.open(master, encoding="utf-8").read().startswith('{"last_scan": null, "models": [{"name": "Torn')
        and "not growing" in buf.getvalue(), buf.getvalue()[:120])
finally:
    dm._env_cfg.master_models_file_path = _real_master_fn
    shutil.rmtree(tmp, ignore_errors=True)

print("\n3) THE CHAT READS THE ENVIRONMENT'S OWN FILE")
tmp = tempfile.mkdtemp(prefix="otoy_chatcat_")
_real_base = cc.BASE_DIR
try:
    cc.BASE_DIR = tmp
    io.open(os.path.join(tmp, "models_discovered.json"), "w", encoding="utf-8").write('{"models": []}')
    io.open(os.path.join(tmp, "models_discovered_dev.json"), "w", encoding="utf-8").write('{"models": []}')
    got = cc._catalogue_file("dev")
    chk("for dev it prefers models_discovered_dev.json over the master's legacy name",
        got and os.path.basename(got) == "models_discovered_dev.json", got)
    os.remove(os.path.join(tmp, "models_discovered_dev.json"))
    got = cc._catalogue_file("dev")
    chk("  and falls back to the master only when the environment's file is absent",
        got and os.path.basename(got) == "models_discovered.json", got)
finally:
    cc.BASE_DIR = _real_base
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
