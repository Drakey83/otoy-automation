"""A poll never keeps a stale body, a command never undoes a click, and a delete never inflates.

FOUR THINGS ONE ROUTE FILE DID BETWEEN TWO LOOKS AT THE SAME FILE.

1. The costs endpoint computed its ETag twice with the read in between. A rewrite between the read
   and the second stat sent the NEW tag with the OLD body; the browser cached that pairing, every
   later poll answered 304, and the stale costs stayed on screen until the file changed again.
2. The catalogue endpoint stat'ed once for the tag and again inside its cache — two looks that
   can disagree the same way.
3. The plain-English queue command released the catalogue lock between its read and its write and
   applied an active set computed from the FIRST read over the SECOND: a card toggled while
   Claude was thinking was silently undone.
4. Deleting a model re-wrote every catalogue with indent=2 where the five sibling writers write
   compact (3.4 MB -> 5.4 MB, every later write slower — undoing B3) and parsed each with a bare
   json.load inside the lock, so a torn catalogue would have been replaced by an empty one.

Proven on the source and then live: the shared "read a body AT its tag" helper re-reads when the
file moved under it and hands back no tag rather than a wrong one; the command applies its plan to
the catalogue as it is at write time, so a toggle made while the plan was being worked out
survives; a deleted model leaves compact files behind and a torn one untouched.
"""
import http.client
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
os.environ["OTOY_NO_TASK_SYNC"] = "1"

ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


import environment_config as env_cfg                                     # noqa: E402
import server                                                            # noqa: E402
import server_routes_models as routes                                    # noqa: E402

ROUTES = io.open(os.path.join(BASE, "server_routes_models.py"), encoding="utf-8").read()
SERVER = io.open(os.path.join(BASE, "server.py"), encoding="utf-8").read()

# ── 1. on the source ─────────────────────────────────────────────────────────────────────
print("1) ON THE SOURCE: ONE LOOK, ONE TAG")
costs = ROUTES[ROUTES.index("def _get_model_costs(self):"):]
costs = costs[:costs.index("\n    def ", 10)]
costs_code = re.sub(r"^\s*#.*$", "", costs, flags=re.M)
chk("the costs endpoint reads the body AT its tag (one snapshot)",
    "_json_at_its_etag(" in costs_code and costs_code.count("_file_etag(") == 1,
    f"_file_etag calls: {costs_code.count('_file_etag(')} — a second one after the read is the race")
cat = ROUTES[ROUTES.index("def _catalog_for_ui(path):"):]
cat = cat[:cat.index("\nclass ", 10)]
chk("the catalogue cache hands the tag back WITH the body, from the stat it keyed on",
    "return trimmed, " in cat and "etag_for_stat(st)" in cat)
chk("  and the catalogue endpoint sends THAT tag",
    "data, etag = _catalog_for_ui(path)" in ROUTES and "data = _catalog_for_ui(path)" not in ROUTES)
chk("the tag format lives in one place (environment_config.etag_for_stat), used by both files",
    hasattr(env_cfg, "etag_for_stat") and "etag_for_stat(" in SERVER and "etag_for_stat(" in ROUTES
    and 'st_mtime_ns}-{st.st_size}' not in SERVER.replace("etag_for_stat", ""))
cmd = ROUTES[ROUTES.index("def _claude_command(self):"):]
cmd = cmd[:cmd.index("\n    def ", 10)]
cmd_code = re.sub(r"^\s*#.*$", "", cmd, flags=re.M)
i_lock = cmd_code.rfind("with _models_lock:")
chk("the queue command applies its plan INSIDE the lock, to the fresh catalogue",
    i_lock > 0 and "_apply_command_plan(plan, fresh)" in cmd_code[i_lock:]
    and "_apply_command_plan(plan, models)" not in cmd_code)
dele = ROUTES[ROUTES.index("def _delete_names_everywhere(self, names):"):]
dele = dele[:dele.index("\n    def ", 10)]
dele_code = re.sub(r"^\s*#.*$", "", dele, flags=re.M)
# _write_catalogue IS the compact writer for the routes since B34 (2026-09-10): it calls _write_machine_json
# and seeds the poll cache with what it wrote; every catalogue write in this module goes through it.
chk("deleting writes compact, like the sibling writers", "_write_catalogue(path, data)" in dele_code
    and "_atomic_write_json(path, data)" not in dele_code)
chk("  and reads through the shared reader, skipping a file that will not parse",
    "read_json(" in dele_code and "json.load(" not in dele_code and "continue" in dele_code)

# ── 2. the helper, driven ────────────────────────────────────────────────────────────────
print("\n2) THE HELPER RE-READS WHEN THE FILE MOVES UNDER IT, AND NEVER PAIRS A TAG WITH THE WRONG BODY")
tmp = tempfile.mkdtemp(prefix="otoy_etag_")
target = os.path.join(tmp, "costs.json")
io.open(target, "w", encoding="utf-8").write(json.dumps({"v": 1}))
h = server.Handler.__new__(server.Handler)             # the method needs no live request
data, etag = h._json_at_its_etag(target, {})
chk("a quiet file gives its body and a tag", data == {"v": 1} and etag and etag.startswith('"'), (data, etag))
_real_open = io.open
_real_builtin_open = open
state = {"opens": 0}


def _open_that_rewrites_after_the_first_read(path, *a, **k):
    """The FIRST read hands back the OLD bytes while the file on disk is rewritten underneath it —
    the exact shape of the race: a body from before the rewrite, a stat from after it. The helper's
    second stat must notice and read again; a helper that does not will pair the old body with
    the new tag."""
    fh = _real_builtin_open(path, *a, **k)
    state["opens"] += 1
    if state["opens"] == 1:
        old_bytes = fh.read()
        fh.close()
        st = os.stat(path)
        _real_open(path, "w", encoding="utf-8").write(json.dumps({"v": 2, "pad": "x" * 10}))
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000))
        return io.StringIO(old_bytes)
    return fh


server.open = _open_that_rewrites_after_the_first_read
try:
    data, etag = h._json_at_its_etag(target, {})
finally:
    server.open = _real_builtin_open
chk("when the file moves during the read, the body handed back is the NEW one",
    data == {"v": 2, "pad": "x" * 10}, data)
chk("  read twice, not once", state["opens"] >= 2, state["opens"])
final_tag = h._file_etag(target)
chk("  and the tag matches the body handed back (or is absent), never the old file",
    etag in (None, final_tag), (etag, final_tag))
chk("  the OLD body is never handed back under the NEW tag — the pairing the browser would keep for ever",
    not (data == {"v": 1} and etag == final_tag), (data, etag, final_tag))
chk("a missing file gives the default and no tag", h._json_at_its_etag(os.path.join(tmp, "nope.json"), {}) == ({}, None))
io.open(target, "w", encoding="utf-8").write('{"torn": ')
chk("a torn file gives the default and no tag (nothing gets cached under a tag)",
    h._json_at_its_etag(target, {}) == ({}, None))
shutil.rmtree(tmp, ignore_errors=True)

# ── 3. live: a toggle made while the plan was being worked out survives ─────────────────
print("\n3) LIVE: A QUEUE COMMAND DOES NOT UNDO A CLICK MADE WHILE IT WAS THINKING")
sandbox = tempfile.mkdtemp(prefix="otoy_cmd_")
catalogue = os.path.join(sandbox, "models_discovered.json")
MODELS = [{"name": f"Probe {t} {i} [T2V]", "platform_name": f"Probe {t} {i}", "type": t, "active": False}
          for t in ("T2V", "I2V") for i in range(3)]
io.open(catalogue, "w", encoding="utf-8").write(json.dumps({"models": MODELS}))
PORT = 8844
_real_disc = routes._discovered_file
_real_claude = routes.ModelRoutes._command_plan_from_claude
_real_grammar = routes.ModelRoutes._command_plan_from_grammar
_real_forget = routes._forget_results_for


def _toggle_while_thinking(self, text, models):
    """Claude's turn: while the plan is being worked out, the user clicks a card ON."""
    data = json.load(io.open(catalogue, encoding="utf-8"))
    for m in data["models"]:
        if m["name"] == "Probe I2V 2 [T2V]":
            m["active"] = True
    io.open(catalogue, "w", encoding="utf-8").write(json.dumps(data))
    return {"action": "add", "type": "T2V", "count": 3}, "understood by the stand-in"


httpd = None
try:
    routes._discovered_file = lambda: catalogue
    routes.ModelRoutes._command_plan_from_grammar = lambda self, text: (None, "")
    routes.ModelRoutes._command_plan_from_claude = _toggle_while_thinking
    routes._forget_results_for = lambda *a, **k: None
    httpd = server.ThreadedHTTPServer(("127.0.0.1", PORT), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    time.sleep(0.3)
    body = json.dumps({"text": "queue three text to video models"}).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=15)
    conn.request("POST", "/api/claude-command", body=body,
                 headers={"Content-Type": "application/json", "Content-Length": str(len(body))})
    r = conn.getresponse()
    answer = json.loads(r.read() or b"{}")
    conn.close()
    after = {m["name"]: m["active"] for m in json.load(io.open(catalogue, encoding="utf-8"))["models"]}
    chk("the command was applied", r.status == 200 and answer.get("queued") == 4, (r.status, answer))
    chk("  the three text-to-video models are queued",
        all(after[f"Probe T2V {i} [T2V]"] for i in range(3)), after)
    chk("  and the card clicked while the plan was being worked out is STILL on",
        after.get("Probe I2V 2 [T2V]") is True, after)
except Exception as e:                                                   # noqa: BLE001
    chk("the live command probe ran", False, repr(e))
finally:
    if httpd:
        httpd.shutdown()
    routes._discovered_file = _real_disc
    routes.ModelRoutes._command_plan_from_claude = _real_claude
    routes.ModelRoutes._command_plan_from_grammar = _real_grammar
    routes._forget_results_for = _real_forget

# ── 4. a delete leaves compact files and a torn one untouched ───────────────────────────
print("\n4) A DELETE WRITES COMPACT AND LEAVES A TORN CATALOGUE ALONE")
env_files = [os.path.join(sandbox, f"models_{k}.json") for k in ("a", "b")]
master = os.path.join(sandbox, "models_master.json")
for pth in env_files[:1] + [master]:
    io.open(pth, "w", encoding="utf-8").write(json.dumps({"models": MODELS}, indent=2))
TORN = '{"models": [{"name": "Probe T2V 0 [T2V]"'
io.open(env_files[1], "w", encoding="utf-8").write(TORN)
_real_master_fn, _real_env_fn, _real_keys = (env_cfg.master_models_file_path, env_cfg.models_file_path,
                                             env_cfg.ENVIRONMENT_KEYS)
try:
    env_cfg.master_models_file_path = lambda: master
    env_cfg.models_file_path = lambda k: env_files[0] if k == "a" else env_files[1]
    env_cfg.ENVIRONMENT_KEYS = ("a", "b")
    routes._forget_results_for = lambda *a, **k: None
    h2 = server.Handler.__new__(server.Handler)
    removed = h2._delete_names_everywhere({"Probe T2V 0 [T2V]"})
    good = io.open(env_files[0], encoding="utf-8").read()
    chk("the name is gone from the readable catalogues", removed == 2
        and "Probe T2V 0 [T2V]" not in good and "Probe T2V 0 [T2V]" not in io.open(master, encoding="utf-8").read(),
        removed)
    chk("  which are written compact (no indentation)", "\n  " not in good and '": ' not in good, good[:60])
    chk("  while the torn catalogue is left exactly as it was",
        io.open(env_files[1], encoding="utf-8").read() == TORN,
        io.open(env_files[1], encoding="utf-8").read()[:60])
except Exception as e:                                                   # noqa: BLE001
    chk("the delete probe ran", False, repr(e))
finally:
    env_cfg.master_models_file_path, env_cfg.models_file_path, env_cfg.ENVIRONMENT_KEYS = (
        _real_master_fn, _real_env_fn, _real_keys)
    routes._forget_results_for = _real_forget
    shutil.rmtree(sandbox, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
