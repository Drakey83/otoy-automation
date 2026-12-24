"""The submission ledger must record every Create press and catch a double submit.

Why this exists: a real double-charge on XAI - Grok Imagine could only be proven by
querying the site's generations API afterwards and decoding epoch milliseconds out of
queue job ids — job_1785706529996 and job_1785706528372, 1.6s apart, from one requested
run. Our own logs said nothing about a second press, so there was nothing to read.

So the ledger has two jobs, and this checks both:
  1. record every press, and shout when a second one lands soon after the first
  2. detect the double from the SITE's queue (authoritative), not from our bookkeeping

The ledger must also never break a run — it is a diagnostic, so a failure to write must
stay silent rather than raise into the submit path.
"""
import json, os, sys
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import otoy_automation as oa
# The WRITER lives in oa_ledger now — both the engine and the window/tray code append lines,
# so it had to be a leaf module neither imports the other through. That means redirecting the
# ledger has to be done ON THAT MODULE: patching oa._ledger_path leaves _ledger resolving its
# own module's copy and writing to the real file. Which is the whole binding hazard the cuts
# are careful about, showing up in a test rather than in a run — as intended.
import oa_ledger

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# Captured BEFORE the override below, or restoring it in step 8 puts the throwaway
# lambda back instead of the real function.
_REAL_LEDGER_PATH = oa_ledger._ledger_path

# Redirect the ledger to a throwaway file — never touch the real one.
TMP = os.path.join(BASE, "test-results", "_ledger_probe.jsonl")
os.makedirs(os.path.dirname(TMP), exist_ok=True)
if os.path.exists(TMP):
    os.remove(TMP)
oa_ledger._ledger_path = lambda: TMP


def lines():
    if not os.path.exists(TMP):
        return []
    with open(TMP, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


print("1) every press is recorded")
oa._SUBMIT_PRESSES.clear()
oa._ledger_press("Model A", "main", "run_model")
recs = lines()
chk("one press writes one create_press line",
    len(recs) == 1 and recs[0]["event"] == "create_press", recs)
chk("it records the model, phase and caller",
    recs[0].get("model") == "Model A" and recs[0].get("phase") == "main"
    and recs[0].get("caller") == "run_model", recs[0])
chk("press number starts at 1", recs[0].get("press") == 1)

print("\n2) a second press for the same model is flagged")
oa._ledger_press("Model A", "main", "resubmit_guard")
recs = lines()
warn = [r for r in recs if r["event"] == "DOUBLE_PRESS_WARNING"]
chk("a DOUBLE_PRESS_WARNING is written", len(warn) == 1, recs)
chk("it names the code path that pressed again",
    warn and warn[0].get("caller") == "resubmit_guard", warn)
chk("it records the gap between presses",
    warn and isinstance(warn[0].get("gap_seconds"), (int, float)), warn)
chk("press number increments", warn and warn[0].get("press") == 2)

print("\n3) a different model is not implicated")
before = len([r for r in lines() if r["event"] == "DOUBLE_PRESS_WARNING"])
oa._ledger_press("Model B", "main", "run_model")
chk("first press of another model raises no warning",
    len([r for r in lines() if r["event"] == "DOUBLE_PRESS_WARNING"]) == before)

print("\n4) the site's queue is what proves a double submit")
oa._DOUBLE_REPORTED.clear()
now = datetime.now()
sub = now.isoformat()
sub_ms = now.timestamp() * 1000
ident = {"name": "XAI - Grok Imagine", "search_name": "XAI - Grok Imagine",
         "category": "", "submitted_at": sub}
# the real shape, with the real 1.6s gap that was charged twice
jobs = {"inProgress": [
            {"id": "job_1785706528372_y679jywcr", "model": "XAI - Grok Imagine",
             "timestamps": {"queuedAt": sub_ms}},
            {"id": "job_1785706529996_bl7ebe27z", "model": "XAI - Grok Imagine",
             "timestamps": {"queuedAt": sub_ms + 1624}}],
        "notStarted": [], "completed": [], "failed": []}
oa._ledger_queue_scan(ident, jobs, matched_job=jobs["inProgress"][0], status="inProgress")
recs = lines()
dbl = [r for r in recs if r["event"] == "DOUBLE_SUBMIT"]
chk("DOUBLE_SUBMIT is written", len(dbl) == 1, [r["event"] for r in recs])
chk("both job ids are recorded",
    dbl and set(dbl[0].get("job_ids") or []) ==
    {"job_1785706528372_y679jywcr", "job_1785706529996_bl7ebe27z"}, dbl)
chk("the measured gap is right (1.624s)",
    dbl and abs(dbl[0].get("gap_seconds", 0) - 1.624) < 0.01, dbl)
chk("the matched job is recorded too",
    any(r["event"] == "queue_job" and r.get("job_id") == "job_1785706528372_y679jywcr"
        for r in recs))

print("\n5) it does not cry wolf")
oa._DOUBLE_REPORTED.clear()
solo = {"inProgress": [{"id": "job_x", "model": "XAI - Grok Imagine",
                        "timestamps": {"queuedAt": sub_ms}}],
        "notStarted": [], "completed": [], "failed": []}
n_before = len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"])
oa._ledger_queue_scan(ident, solo, matched_job=solo["inProgress"][0], status="inProgress")
chk("one job for one submission is not a double",
    len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == n_before)

# yesterday's same-named job must not count
oa._DOUBLE_REPORTED.clear()
old = {"inProgress": [
           {"id": "job_now", "model": "XAI - Grok Imagine",
            "timestamps": {"queuedAt": sub_ms}},
           {"id": "job_yesterday", "model": "XAI - Grok Imagine",
            "timestamps": {"queuedAt": (now - timedelta(days=1)).timestamp() * 1000}}],
       "notStarted": [], "completed": [], "failed": []}
n_before = len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"])
oa._ledger_queue_scan(ident, old, matched_job=old["inProgress"][0], status="inProgress")
chk("an old same-named job is outside the window and ignored",
    len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == n_before)

print("\n6) repeated polls report the finding once")
oa._DOUBLE_REPORTED.clear()
for _ in range(5):
    oa._ledger_queue_scan(ident, jobs, matched_job=jobs["inProgress"][0], status="inProgress")
chk("five polls of the same double write one DOUBLE_SUBMIT",
    len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == 2, "1 from step 4 + 1 here")

print("\n7) a broken ledger can never break a run")
oa_ledger._ledger_path = lambda: os.path.join(BASE, "no", "such", "dir", "x.jsonl")
try:
    oa._ledger_press("Model C", "main", "run_model")
    oa._ledger("anything", model="Model C")
    oa._ledger_queue_scan(ident, jobs)
    chk("an unwritable ledger stays silent instead of raising", True)
except Exception as e:
    chk("an unwritable ledger stays silent instead of raising", False, e)

print("\n8) the ledger lives with the run logs, so it survives a reinstall")
oa_ledger._ledger_path = _REAL_LEDGER_PATH
# No reload — just re-derive the real path from environment_config below.
# ASKED OF PRODUCTION, not rebuilt here. This used to do its own os.path.join of CONFIG_DIR,
# "logs" and the file name, and then assert that "logs" was in the result — a check on
# os.path.join, dressed as a check on where the ledger lives. It would have gone on passing if
# the real path had moved into the install folder, which is the single thing it names.
#
# The override is cleared for this one question, because the whole point is the DEFAULT
# location. It is put back immediately: the rest of this suite depends on it.
import environment_config as ec                                          # noqa: E402
_saved_override = os.environ.pop("OTOY_LEDGER_DIR", None)
try:
    real = oa_ledger._ledger_path()
finally:
    if _saved_override is not None:
        os.environ["OTOY_LEDGER_DIR"] = _saved_override

chk("production answers with a path at all", bool(real), repr(real))
chk("  under the persistent config dir, not the install folder",
    bool(real) and os.path.abspath(real).startswith(os.path.abspath(ec.CONFIG_DIR)),
    f"{real} is not inside {ec.CONFIG_DIR} — a reinstall would delete it")
chk("  and beside the run logs", bool(real) and os.path.basename(os.path.dirname(real)) == "logs",
    real)
# "NOT IN THE INSTALL FOLDER" IS NOT CHECKABLE FROM HERE, and saying so is more useful than a
# check that only passes on one machine. In a dev checkout CONFIG_DIR deliberately IS the
# checkout, so the ledger correctly lands inside it; the surviving-a-reinstall guarantee comes
# from CONFIG_DIR being %LOCALAPPDATA%\OTOY Automation in a PACKAGED install, which is
# environment_config's promise and has its own coverage. What this file can honestly assert is
# the part that is ours: that the path is DERIVED from CONFIG_DIR rather than from the module's
# own location, so it follows that promise wherever it points.
_ledger_src = open(os.path.join(BASE, "oa_ledger.py"), encoding="utf-8").read()
_fn = _ledger_src[_ledger_src.index("def _ledger_path"):]
_fn = _fn[:_fn.find("\ndef ", 1)]
chk("  and the path is derived from CONFIG_DIR, not from where the module happens to sit",
    "_env_cfg.CONFIG_DIR" in _fn,
    "built from __file__ or BASE_DIR, so a packaged install would keep it in the program "
    "folder and an upgrade would delete every submission ever recorded")

try: os.remove(TMP)
except OSError: pass

print("\n9) two VARIANTS of one model are not a double charge")
# 128 platform names in the catalog are shared by 2-4 entries — "XAI - Grok Imagine (Edit)" is
# both an I2I and an I2V model, and our "[I2V]" suffix never appears on the site. Queue both
# and the site's queue legitimately shows two jobs with the same name in the same window. This
# used to declare that a double charge, in the PERMANENT forensic ledger — the one file whose
# whole purpose is to be trusted days later.
# Section 8 restored the REAL ledger path, so lines() has been reading a file nothing writes
# to any more — every count below would be frozen and both checks would pass on nothing.
oa_ledger._ledger_path = lambda: TMP
oa._DOUBLE_REPORTED.clear()
# _ledger_queue_scan moved to oa_create and resolves load_pending_confirmations in ITS module.
import oa_create as _oc
_real_pending = _oc.load_pending_confirmations
try:
    # Two of OUR OWN submissions outstanding under that one site name.
    _oc.load_pending_confirmations = lambda: [
        # Two catalog entries, ONE site-side name — the "[I2V]" suffix is ours and never
        # appears on the site. This is the real shape: 128 platform names are shared by 2-4
        # entries, so queueing both variants legitimately puts two same-named jobs in the queue.
        {"name": "XAI - Grok Imagine", "search_name": "XAI - Grok Imagine"},
        {"name": "XAI - Grok Imagine [I2V]", "search_name": "XAI - Grok Imagine"},
    ]
    _n = len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"])
    oa._ledger_queue_scan(ident, jobs, matched_job=jobs["inProgress"][0], status="inProgress")
    chk("two jobs explained by two requests is NOT reported",
        len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == _n,
        "crying wolf in the forensic ledger is worse than no detector")

    # One outstanding submission, two jobs — still a genuine double, still reported.
    oa._DOUBLE_REPORTED.clear()
    _oc.load_pending_confirmations = lambda: [
        {"name": "XAI - Grok Imagine", "search_name": "XAI - Grok Imagine"},
    ]
    _n = len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"])
    oa._ledger_queue_scan(ident, jobs, matched_job=jobs["inProgress"][0], status="inProgress")
    chk("two jobs against ONE request is still reported",
        len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == _n + 1,
        "the detector must not be weakened by the fix to its false positive")
finally:
    _oc.load_pending_confirmations = _real_pending

print("\n10) the ledger does not overstate the cost")
# The engine is several files now. Read them all, so a rule this suite enforces cannot be
# satisfied merely by the code having moved — and so no single move silently empties the check.
src = ""
for _f in ("otoy_automation.py", "oa_create.py", "oa_text_fields.py", "oa_upload.py",
           "oa_widgets.py", "oa_profiles.py", "oa_navigation.py", "oa_form_prefill.py",
           "oa_randomize.py", "oa_dashboard.py"):
    with open(os.path.join(BASE, _f), encoding="utf-8") as _fh:
        src += _fh.read() + chr(10)
_msg_start = src.index("LEDGER: the site has")
_msg = src[_msg_start:src.index('")', _msg_start)]
chk("it says it GENERATED twice, not that it was charged twice",
    "it generated" in _msg and "charged twice" not in _msg,
    "the site does not charge unless a generation succeeds, so 'charged twice' asserts more "
    "than the evidence shows")

print("\n10) ONE VARIANT'S REPORT MUST NOT SILENCE ITS SIBLINGS")
# THE BUG. The "already reported" memory was keyed on the SITE name, and 128 site names in the
# catalog are shared by 2-4 entries (our "[I2V]" suffix never appears on the site). The set is
# process-lifetime and never cleared. So the first DOUBLE_SUBMIT written under one variant
# permanently silenced the genuine double submits of every sibling for the rest of the run —
# and the same model's own later submissions (its retry, its edit-phase press) as well.
#
# What was suppressed is not a console line: it is the record in the permanent forensic ledger
# that a generation ran twice and will be charged for each one that succeeds.
oa_ledger._ledger_path = lambda: TMP
oa._DOUBLE_REPORTED.clear()
_oc.load_pending_confirmations = lambda: [
    {"name": "XAI - Grok Imagine", "search_name": "XAI - Grok Imagine"},
]
try:
    def _double_for(submitted_at):
        """A genuine double submit for one submission, at a given submitted_at."""
        t = datetime.fromisoformat(submitted_at).timestamp() * 1000
        return ({"name": "XAI - Grok Imagine", "search_name": "XAI - Grok Imagine",
                 "category": "", "submitted_at": submitted_at},
                {"inProgress": [
                    {"id": f"job_a_{submitted_at}", "model": "XAI - Grok Imagine",
                     "timestamps": {"queuedAt": t}},
                    {"id": f"job_b_{submitted_at}", "model": "XAI - Grok Imagine",
                     "timestamps": {"queuedAt": t + 1500}}],
                 "notStarted": [], "completed": [], "failed": []})

    _n0 = len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"])

    # The I2V variant double-submits first.
    _id1, _jobs1 = _double_for(datetime.now().isoformat())
    oa._ledger_queue_scan(_id1, _jobs1, matched_job=_jobs1["inProgress"][0], status="inProgress")
    chk("the first variant's double is reported",
        len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == _n0 + 1)

    # A SIBLING with the same site name double-submits a minute later. This is the one that
    # used to be swallowed — the memory already held "xai - grok imagine".
    _id2, _jobs2 = _double_for((datetime.now() + timedelta(minutes=1)).isoformat())
    oa._ledger_queue_scan(_id2, _jobs2, matched_job=_jobs2["inProgress"][0], status="inProgress")
    chk("A SIBLING VARIANT'S DOUBLE IS STILL REPORTED",
        len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == _n0 + 2,
        "keyed by model, the first report silenced every sibling — and every later submission "
        "of the same model — for the rest of the process")

    # And the same model's own LATER submission (its retry) must be reported too.
    _id3, _jobs3 = _double_for((datetime.now() + timedelta(minutes=2)).isoformat())
    oa._ledger_queue_scan(_id3, _jobs3, matched_job=_jobs3["inProgress"][0], status="inProgress")
    chk("so is the same model's later submission (a retry, or the edit phase)",
        len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == _n0 + 3)

    # ...while repeated POLLS of one submission still write exactly one record. That is the
    # property the per-model key was providing, and it must survive the narrower key.
    _n1 = len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"])
    for _ in range(6):
        oa._ledger_queue_scan(_id3, _jobs3, matched_job=_jobs3["inProgress"][0], status="inProgress")
    chk("six more polls of that same submission add nothing",
        len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == _n1,
        "one real event, one record — a ledger that repeats itself is a ledger nobody trusts")

    # The key is the submission, not the job ids: ids drift between polls as jobs move
    # between queue buckets, which would mint a new key and write a second record.
    _jobs3b = {"completed": _jobs3["inProgress"][:1], "inProgress": _jobs3["inProgress"][1:],
               "notStarted": [], "failed": []}
    oa._ledger_queue_scan(_id3, _jobs3b, matched_job=None, status=None)
    chk("and the same jobs seen in DIFFERENT queue buckets add nothing either",
        len([r for r in lines() if r["event"] == "DOUBLE_SUBMIT"]) == _n1,
        "keying on the job-id set would mint a new key every time a job changed bucket")
finally:
    _oc.load_pending_confirmations = _real_pending
    oa._DOUBLE_REPORTED.clear()
    oa_ledger._ledger_path = _REAL_LEDGER_PATH
    try: os.remove(TMP)
    except OSError: pass

_cre = open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("the dedupe key is the submission, not the model",
    'report_key = (name, str(ident.get("submitted_at") or ""))' in _cre)
chk("and the name used for queue MATCHING is untouched",
    '(j.get("model") or j.get("label") or "").strip().lower() != name' in _cre,
    "making `name` unique with our [I2V] suffix would empty `mine` and leave a dead detector "
    "that still looks wired — the site never shows that suffix")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
