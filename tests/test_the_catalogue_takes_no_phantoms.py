"""The catalogue takes no phantoms, and a gate that is off says so.

TWO SMALL THINGS THAT COST A WHOLE DISCOVERY AND A WHOLE RUN'S PROTECTION.

1. Toggling a name the catalogue did not hold appended a row with nothing but a name and an
   active flag — no type, no platform name, no profile. Discovery reads every row's type when it
   starts, so one such row crashed every discovery until somebody found and deleted it. The only
   caller toggles from its own list, which can be a few seconds stale after a delete, a rewrite or
   an environment switch; that is exactly when a stale name arrives. It gets a clear error now.

2. The retired-image gate — the fingerprints that stop a platform pick from re-sending a picture
   the owner retired — swallowed every failure in silence and printed only on success. A missing
   folder or a missing ffmpeg meant the gate did not exist for the run, and nothing said so. It
   says what disarmed it, and says when it is not armed.

Proven on the source and live: a loopback server refuses a phantom toggle and leaves the file
byte-for-byte as it was, while a real name still toggles; the gate, pointed at a folder that does
not exist, prints that it is not armed rather than nothing.
"""
import contextlib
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


import server                                                            # noqa: E402
import server_routes_models as routes                                    # noqa: E402
import oa_retired_pictures as picks                                      # noqa: E402  (the gate's own leaf since A24)

ROUTES = io.open(os.path.join(BASE, "server_routes_models.py"), encoding="utf-8").read()
PICKS = io.open(os.path.join(BASE, "oa_retired_pictures.py"), encoding="utf-8").read()

print("1) ON THE SOURCE")
tog = ROUTES[ROUTES.index("def _toggle_model(self):"):]
tog = tog[:tog.index("\n    def ", 10)]
tog_code = re.sub(r"^\s*#.*$", "", tog, flags=re.M)
chk("the toggle route never appends a row for a name it did not find",
    '.append({"name": name, "active": active})' not in tog_code and "if not found:" in tog_code)
chk("  it answers with an error instead", "self._error(" in tog_code[tog_code.index("if not found:"):])
gate = PICKS[PICKS.index("def _retired_image_hashes():"):]
gate = gate[:gate.index("\n# In-page", 10)]
gate_code = re.sub(r"^\s*#.*$", "", gate, flags=re.M)
chk("the retired-image gate no longer swallows its failures in silence",
    "except Exception:\n            pass" not in gate_code and "NOT armed" in gate_code)

print("\n2) LIVE: A PHANTOM IS REFUSED AND THE FILE IS UNTOUCHED; A REAL NAME STILL TOGGLES")
sandbox = tempfile.mkdtemp(prefix="otoy_phantom_")
catalogue = os.path.join(sandbox, "models_discovered.json")
MODELS = [{"name": "Probe Real [T2V]", "platform_name": "Probe Real", "type": "T2V", "active": False}]
io.open(catalogue, "w", encoding="utf-8").write(json.dumps({"models": MODELS}))
before = io.open(catalogue, "rb").read()
PORT = 8845
_real_disc, _real_forget = routes._discovered_file, routes._forget_results_for
httpd = None
try:
    routes._discovered_file = lambda: catalogue
    routes._forget_results_for = lambda *a, **k: None
    httpd = server.ThreadedHTTPServer(("127.0.0.1", PORT), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    time.sleep(0.3)

    def toggle(name, active=True):
        body = json.dumps({"name": name, "active": active}).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        conn.request("POST", "/api/toggle-model", body=body,
                     headers={"Content-Type": "application/json", "Content-Length": str(len(body))})
        r = conn.getresponse()
        payload = r.read()
        conn.close()
        return r.status, payload

    status, payload = toggle("Ghost Model [I2V]")
    chk("a name the catalogue lacks is refused (not a 200)", status != 200, (status, payload[:100]))
    chk("  and the catalogue is byte-for-byte as it was", io.open(catalogue, "rb").read() == before)
    data = json.load(io.open(catalogue, encoding="utf-8"))
    chk("  no typeless row was added", all("type" in m for m in data["models"]) and len(data["models"]) == 1, data)
    status, payload = toggle("Probe Real [T2V]")
    data = json.load(io.open(catalogue, encoding="utf-8"))
    chk("a real name still toggles", status == 200 and data["models"][0]["active"] is True, (status, data))
except Exception as e:                                                   # noqa: BLE001
    chk("the live toggle probe ran", False, repr(e))
finally:
    if httpd:
        httpd.shutdown()
    routes._discovered_file, routes._forget_results_for = _real_disc, _real_forget
    shutil.rmtree(sandbox, ignore_errors=True)

print("\n3) LIVE: THE GATE SAYS WHEN IT IS NOT ARMED")
_real_dir, _real_hashes = picks._RETIRED_DIR, picks._RETIRED_HASHES
buf = io.StringIO()
try:
    picks._RETIRED_DIR = os.path.join(tempfile.gettempdir(), "otoy_no_such_retired_dir_" + str(os.getpid()))
    picks._RETIRED_HASHES = None
    with contextlib.redirect_stdout(buf):
        got = picks._retired_image_hashes()
    said = buf.getvalue()
    chk("a missing folder yields no fingerprints", got == [], got)
    chk("  and the run is TOLD the gate is not armed, and why", "NOT armed" in said and "FileNotFoundError" in said,
        said.strip()[:160] or "(nothing printed)")
finally:
    picks._RETIRED_DIR, picks._RETIRED_HASHES = _real_dir, _real_hashes

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
