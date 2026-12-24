"""When the site submits a generation by itself, we must not press Create as well.

Two live double-charges, same shape, different models:

  XAI - Grok Imagine   two /api/generate calls ~2s apart, same prompt, num_images 1 then 3
  Veo 3.1              11:01:26 for 360 credits, 11:01:28 for 240, same prompt

Both are the site starting a generation the moment a setting changes, before Create is
pressed at all. Pressing Create afterwards can only ever add a second generation and a
second charge.

The first guard asked the account QUEUE whether a job already existed. That caught Grok but
missed Veo, because the queue had not listed the job within the two seconds before Create —
it is second-hand information and it lags.

The guard that cannot lag watches the browser's own network traffic: the submit recorder sees
the real /api/generate leave. This test pins the ordering that makes that work, and the
queue-based check is kept as a second line of defence.
"""
import os, sys, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import otoy_automation as oa
# The four cases below CALL the engine's own guard rather than re-deriving its comparison in
# the test body. They used to set the two module attributes and then evaluate
# `oa.RUN.last_observed_submit_at > oa.RUN.work_started_at > 0` here — which would have passed
# identically with the guard deleted from the engine outright. Migrating the most fragile
# binding in the file with that as its only coverage would have been migrating blind.

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# The engine is several files now. Read them all, so a rule this suite enforces cannot be
# satisfied merely by the code having moved — and so no single move silently empties the check.
src = ""
# THE ENGINE IS TWO FILES. The edit-verification round moved into oa_edit_round.py on 13
# August; the behaviour checked below spans both, so both are read. A check that reads
# only the file the code used to be in reports a clean pass about nothing.
for _f in ("otoy_automation.py", "oa_edit_round.py", "oa_create.py", "oa_text_fields.py", "oa_upload.py",
           "oa_widgets.py", "oa_profiles.py", "oa_navigation.py", "oa_form_prefill.py",
           "oa_randomize.py", "oa_dashboard.py"):
    with open(os.path.join(BASE, _f), encoding="utf-8") as _fh:
        src += _fh.read() + chr(10)

print("1) the recorder timestamps every real generation request")
i = src.index("def _install_submit_recorder")
rec = src[i:src.index("\ndef ", i + 10)]
chk("it records when a submission was seen", "RUN.last_observed_submit_at = time.time()" in rec)
# It must not fire on the price checker, which looks identical but costs nothing.
chk("cost estimates are excluded", "cost-estimate" in rec)
chk("only POST/PUT count", 'req.method not in ("POST", "PUT")' in rec)

print("\n2) both phases mark when a model's work begins")
for fn in ("run_model", "run_edit_test"):
    k = src.index(f"async def {fn}(")
    body = src[k:src.index("\nasync def ", k + 10)]
    # The marker is set as part of RUN.begin_model(...) now — the single moment a model
    # becomes "the current model" — rather than as a loose assignment a few lines later.
    # Asserting the call AND the argument, so neither can be dropped on its own.
    chk(f"{fn} sets the marker", "RUN.begin_model(" in body
        and "started_at=time.time()" in body)

print("\n2b) and BOTH phases actually install the recorder that feeds the guard")
# THE GUARD WAS INERT FOR THE WHOLE EDIT ROUND. _LAST_OBSERVED_SUBMIT_AT is set in exactly
# one place — the recorder's request handler — so a phase that never installs the recorder
# leaves the marker at 0 and the comparison below can never be true. main() installed it;
# main_edit_test did not. The edit round RANDOMISES every control on every form, which is
# precisely what made the site self-submit and double-charge in the first place, so the phase
# most likely to trigger it was the one with no protection.
import re as _re
_lines = src.split("\n")
_defs = [(i + 1, l) for i, l in enumerate(_lines) if _re.match(r"(async )?def \w+\(", l)]


def _owner(n):
    prior = [d for d in _defs if d[0] < n]
    return _re.search(r"def (\w+)", prior[-1][1]).group(1) if prior else "?"


_installs = {_owner(i) for i, l in enumerate(_lines, 1)
             if "_install_submit_recorder(" in l and not l.strip().startswith("def ")}
# ONE BRING-UP INSTALLS IT FOR BOTH (E17, 2026-09-11): open_a_browser_for is the shared launch, and
# main() and main_edit_test() each open their browser through it - so the property is that the
# shared function installs the recorder and that both rounds launch through the shared function.
chk("the shared browser bring-up installs it", "open_a_browser_for" in _installs, _installs)
_launchers = {_owner(i) for i, l in enumerate(_lines, 1)
              if "open_a_browser_for(" in l and not l.lstrip().startswith(("def ", "async def "))}
chk("main() launches through it", "main" in _launchers, _launchers)
chk("main_edit_test() launches through it too", "main_edit_test" in _launchers,
    "without it the double-charge guard is silently inert for the entire round")
chk("the marker is set nowhere else",
    src.count("RUN.last_observed_submit_at = time.time()") == 1,
    "a second setter would make this test meaningless")

print("\n3) the network check runs BEFORE Create is pressed")
c = src.index("THE SIGNAL THAT CANNOT LAG")
first_press = src.index('caller="first_press"')
chk("guard precedes the first press", c < first_press)
guard = src[c:first_press]
chk("it compares the observed submit to this model's start",
    "_site_submitted_before_create()" in guard)
chk("it refuses to press Create", "return " in guard)
chk("it still registers the generation for confirmation", "on_submitted()" in guard,
    "the site's own job is this model's result and must still be tracked")
chk("it says plainly that this is a SITE bug", "SITE BUG" in guard,
    "the standing rule is that site bugs stay visible")
chk("it is recorded permanently", "SITE_SUBMITTED_WITHOUT_CREATE" in guard)

print("\n4) the marker logic itself")
# Fresh model, nothing seen yet -> press normally.
oa.RUN.work_started_at = time.time()
oa.RUN.last_observed_submit_at = 0.0
chk("no observed submit -> Create is pressed",
    not oa._site_submitted_before_create())

# The Veo case: the site submits 2s into the model's work.
oa.RUN.work_started_at = time.time() - 5
oa.RUN.last_observed_submit_at = time.time() - 3
chk("a submit seen DURING this model -> Create is skipped",
    oa._site_submitted_before_create(),
    "this is the 2-second Veo 3.1 gap")

# A submission from the PREVIOUS model must never suppress this one's press.
oa.RUN.last_observed_submit_at = time.time() - 60
oa.RUN.work_started_at = time.time() - 5
chk("an earlier model's submit does NOT suppress this one",
    not oa._site_submitted_before_create(),
    "suppressing here would silently skip a model")

# Never armed (marker at 0) must not suppress anything.
oa.RUN.work_started_at = 0.0
oa.RUN.last_observed_submit_at = time.time()
chk("an unset marker never suppresses a press",
    not oa._site_submitted_before_create())

print("\n5) the queue check is still there as a second line of defence")
chk("queue-based pre-existing check retained", "_pre_existing" in src)
chk("it bounds itself to a recent window", "45000" in src,
    "an old job must not suppress a real press")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
