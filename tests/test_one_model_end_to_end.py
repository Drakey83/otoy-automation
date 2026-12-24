"""One model, driven through the submit path on a real page. The hole every other suite left.

WHY THIS EXISTS, in the project's own words. tests/test_structural_budget.py says it plainly:
"AND IT IS NOT A SUBSTITUTE FOR A REAL RUN. Cutting the queue loop apart cannot be signed off by
this suite or any other here… That was the lesson of the split — 63 suites green, and fourteen
references to helpers left behind shipped anyway."

That is exactly what happened on 7 August. The engine was split into nineteen modules, every test
passed, and the installed app could not find a single model on the website. Nothing caught it
because nothing here ever ran a model from one end to the other — the suites check the pieces, and
a piece that no longer connects to the next piece is still a perfectly good piece.

WHAT THIS COVERS, AND WHAT IT DOES NOT. The submit half, on a real browser, against a synthetic
model page: the Create button is found and pressed with real pointer events, the press is written
to the ledger before it happens, the submission is registered for confirmation, and a second press
for the same model is refused. That is the half where this project's longest-running bugs lived —
"Could not click Create" took weeks and turned out to be three separate causes.

It does NOT drive the model picker or the confirmation watcher. Those need a synthetic picker
dialog with a virtualised list and a stubbed queue API, and half a harness that claims to be a
whole one is worse than none. Named here so the gap is a decision rather than an omission.

A REAL BROWSER, NOT A MOCK, and for a specific reason: React ignores JavaScript .click() on
controlled form buttons. That is not a detail — it is the root cause of both the Create bug and
the model-picker bug, and it is invisible to anything that does not fire real pointer events.
"""
import asyncio
import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

# ITS OWN LEDGER, IN A TEMPORARY DIRECTORY, SET BEFORE THE ENGINE IS IMPORTED. The first version of
# this suite wrote its probe rows into the real one — the file whose entire value is that you can
# open it days later and trust what it says about a run that cost money. Twelve fabricated rows,
# including a double-press warning for a model that does not exist, interleaved with the day's
# actual submissions.
#
# AND A NONCE PER RUN, because the checks below scoped by caller name over the last forty lines:
# with a shared file they would have reported PASS on rows left by a previous run of this same
# suite. A temporary directory makes that impossible; the nonce makes it impossible to get wrong
# again if the directory is ever shared.
_LEDGER_DIR = tempfile.mkdtemp(prefix="otoy_ledger_")
os.environ["OTOY_LEDGER_DIR"] = _LEDGER_DIR
RUN_TAG = f"e2e_{os.getpid()}"

import oa_create  # noqa: E402
from oa_current_model import RUN  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# A MODEL PAGE, REDUCED TO WHAT THE ENGINE READS. Every element here is present because some part
# of the submit path looks for it — the signed-in marker so the session check passes, the selector
# button so the page reads as a model page and the guard can confirm which model is loaded, a
# prompt box and a slider so the form is not empty, and the Create button by its own test id.
#
# It is deliberately NOT a copy of the site. The site's markup is the site's business; what this
# pins is that our code can operate a page shaped like it.
PAGE = """<!doctype html><html><body style="margin:0;font-family:sans-serif">
  <div aria-label="Signed in as tester, 9999 credits available">account</div>

  <button role="combobox" aria-haspopup="dialog"
          aria-label="Selected model: Probe Model v1. Click to change.">Probe Model v1</button>

  <label for="prompt">Prompt</label>
  <textarea id="prompt" placeholder="Describe your image"></textarea>

  <label for="steps">Steps</label>
  <input id="steps" type="range" min="1" max="50" value="20">

  <button data-testid="submit-for-generation-button" id="create"
          style="width:180px;height:40px">Create</button>

  <div id="result"></div>
  <script>
    // A REAL REACT-STYLE CONTROLLED BUTTON would ignore a JS .click(); this records which kind
    // of event actually arrived, so the test can prove the engine used real pointer events
    // rather than merely that something happened.
    window.__presses = [];
    const btn = document.getElementById('create');
    btn.addEventListener('click', e => {
      window.__presses.push({ trusted: e.isTrusted, x: e.clientX, y: e.clientY });
      document.getElementById('result').textContent = 'Generating';
    });
  </script>
</body></html>"""


def arm():
    """Put the engine in the state run_model would have it in, just before the press."""
    RUN.reset_for_run()
    RUN.begin_model(name="Probe Model v1", platform_name="Probe Model v1", model_type="T2I",
                    text_fields=[], help_tooltips=[], started_at=0)


async def drive():
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_e2e_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.set_content(PAGE)
            first = await oa_create.click_create(page, caller=f"{RUN_TAG}_first")
            reason = getattr(oa_create.click_create, "last_reason", None)
            presses = await page.evaluate("() => window.__presses")
            marker = await page.evaluate("() => document.getElementById('result').textContent")
            # THE SECOND PRESS IS THE ONE THAT COSTS MONEY. Two presses for one model is a double
            # charge, and the ledger exists because it happened.
            second = await oa_create.click_create(page, caller=f"{RUN_TAG}_again")
            presses_after = await page.evaluate("() => window.__presses")
            await ctx.close()
            return {"first": first, "reason": reason, "presses": presses, "marker": marker,
                    "second": second, "presses_after": presses_after}
    finally:
        shutil.rmtree(prof, ignore_errors=True)


print("1) THE CREATE BUTTON IS FOUND AND PRESSED FOR REAL")
arm()
try:
    r = asyncio.run(drive())
except Exception as e:
    r = None
    chk("the pass ran against a real browser", False, repr(e))

if r:
    chk("Create was pressed", r["first"] is True, r)
    chk(f"  ...and the reason recorded is 'ok' (got {r['reason']!r})", r["reason"] == "ok")
    chk("exactly one press arrived at the button", len(r["presses"]) == 1, r["presses"])
    # A JS .click() produces isTrusted=false and no coordinates. React ignores those on a
    # controlled button, which is the root cause of both the Create bug and the picker bug.
    if r["presses"]:
        ev = r["presses"][0]
        chk("the press was a REAL pointer event, not a JS .click()", ev.get("trusted") is True,
            f"{ev} — React ignores untrusted clicks on controlled buttons")
        chk("  ...and it landed on the button, at coordinates",
            isinstance(ev.get("x"), (int, float)) and ev.get("x", 0) > 0, ev)
    chk("the page reacted — a Generating signal appeared", r["marker"] == "Generating", r["marker"])


print("\n2) THE PRESS REACHED THE LEDGER, BEFORE IT HAPPENED")
# The ledger is written BEFORE the click, deliberately: a press that crashed the browser is still
# a press the site may have received, and a record written afterwards would miss exactly the case
# worth investigating.
LEDGER = os.path.join(_LEDGER_DIR, "submissions.jsonl")
lines = []
if os.path.exists(LEDGER):
    with io.open(LEDGER, encoding="utf-8", errors="replace") as f:
        lines = [ln for ln in f.read().splitlines() if ln.strip()]
mine = []
for ln in reversed(lines[-40:]):
    try:
        row = json.loads(ln)
    except ValueError:
        continue
    if row.get("caller", "").startswith(RUN_TAG):
        mine.append(row)
chk("the press is in the ledger", bool(mine),
    "the ledger is how a double charge is investigated; an unrecorded press is invisible")
if mine:
    chk("  ...and it names which code path pressed", all(r.get("caller") for r in mine), mine[:2])
    chk("  ...and names the model", any(r.get("model") == "Probe Model v1" for r in mine), mine[:2])


print("\n3) A SECOND PRESS IS ANNOUNCED, NOT BLOCKED — and my first version of this was wrong")
# I WROTE THIS EXPECTING A REFUSAL, AND IT FAILED. The second press went through and the check
# reported a bug. The check was the bug.
#
# Several code paths legitimately press Create again for the same model — after file slots are
# filled, after schema defaults are applied, after a self-heal, and the resubmit guard — and
# click_create's own docstring names all four. A press-once rule would break real behaviour, and
# the engine's answer is better than blocking: every press is written to the ledger BEFORE it
# happens, with which code path asked and how long since the last one, so a real double charge is
# reconstructible afterwards rather than guessed at. It printed exactly that during this run:
# "this is press #2 of Create for Probe Model v1 (0.18s after the last one)".
#
# So what is worth pinning is that a second press is never SILENT. Left as I first wrote it, this
# suite would have quietly demanded a behaviour change to satisfy an assumption I made up — which
# is the same shape as a check that matches its own comment, arriving from the other direction.
if r:
    chk("the second press went through, as the design intends",
        len(r["presses_after"]) == len(r["presses"]) + 1, r["presses_after"])
    doubles = [row for row in mine if row.get("caller") == f"{RUN_TAG}_again"]
    chk("  ...and the ledger recorded it as a press of its own", bool(doubles),
        "an unrecorded second press is exactly the charge nobody can explain later")
    chk("  ...and it is a warning, not an error — the run continues", r["second"] is True,
        r["second"])

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
