"""--queue-file names THE run. A missing file is a refusal, never a different run.

MEASURED, 22 AUGUST: a four-model audio/video verification was launched with
--queue-file _split_av_queue.json, the step that wrote that file had died earlier in a
short-circuited shell chain, and the loader's fallback quietly ran the ACTIVE FLAGS instead —
all twenty-five active models, at two in the morning, as "the verification". On dev with Slack
muted that cost nothing but confusion. On prod, a typo in a queue-file path would start a full
catalogue run and the bill that goes with it, while claiming to be a targeted one.

The rule this suite holds: whoever names a queue means that queue. Existing-but-empty and
existing-but-unresolvable already degrade with printed reasons (kept — those are cases where
the file was CONSULTED); only the named-and-absent case refuses outright.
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


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


from oa_phase import PHASE                                             # noqa: E402
import oa_dashboard as D                                               # noqa: E402

print("1) A NAMED-AND-MISSING QUEUE FILE REFUSES THE RUN")
_prev = PHASE.queue_file_override
try:
    PHASE.queue_file_override = os.path.join(tempfile.gettempdir(), "no_such_queue_9f3.json")
    got = D.load_models()
    chk("load_models returns None — the run does not start", got is None,
        "it returned %s models — the active flags ran under a targeted run's name"
        % (len(got) if got else got))

    print()
    print("2) AND THE ENGINE TREATS None AS NOT-A-RUN")
    src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
    i = src.index("async def main(")
    body = src[i:src.index("\nasync def ", i + 10) if "\nasync def " in src[i + 10:] else len(src)]
    chk("main() checks for a refused queue before anything else",
        "if models is None:" in body and body.index("if models is None:") < 600,
        "a None queue must end the run before a browser is launched")

    print()
    print("3) A REAL QUEUE FILE STILL WINS OVER THE ACTIVE FLAGS")
    qf = os.path.join(tempfile.gettempdir(), "real_queue_9f3.json")
    io.open(qf, "w", encoding="utf-8").write(json.dumps({"models": ["Hunyuan I2V"]}))
    PHASE.queue_file_override = qf
    got = D.load_models()
    names = [m.get("name") for m in (got or [])]
    chk("exactly the named model runs", names == ["Hunyuan I2V"], names)
    os.remove(qf)
finally:
    PHASE.queue_file_override = _prev

print("\nAND WHAT WAS ASKED FOR AND NOT FOUND IS SAID AT THE END")
# A queue file naming models this environment does not have falls back to the active queue and
# carries on — the owner's decision (2026-09-02), taken after a request for four models ran a
# hundred and fifty-four. The fallback is fine; being told about it only in the first screen of
# output, hours before the run ends, is not. The names are kept and the SUMMARY names them.
import contextlib                                                       # noqa: E402
from datetime import datetime                                           # noqa: E402

_d = D.Dashboard.__new__(D.Dashboard)
_d.results = {"A": {"status": "success"}}
_d.start_time = datetime.now()

PHASE.queue_file_missing = ["Recraft v4 (Style)", "Recraft v4 (Vector : Style)"]
_buf = io.StringIO()
with contextlib.redirect_stdout(_buf):
    _d.print_summary()
_out = _buf.getvalue()
chk("the summary says how many were not found", "2 model(s) you asked for" in _out, _out[-300:])
chk("  and names them", "Recraft v4 (Style)" in _out and "Recraft v4 (Vector : Style)" in _out)
chk("  and says what it ran instead", "used the active queue instead" in _out)

# AND SAYS NOTHING WHEN THERE IS NOTHING TO SAY — a note on every ordinary run is a note nobody
# reads, which is the failure this is fixing rather than a second copy of it.
PHASE.queue_file_missing = []
_buf2 = io.StringIO()
with contextlib.redirect_stdout(_buf2):
    _d.print_summary()
chk("an ordinary run carries no such note", "you asked for" not in _buf2.getvalue())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
