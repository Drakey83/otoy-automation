"""The Claude escalation heals ONLY the app's own mistakes — and never loses a lesson.

THE OWNER'S BOUNDARY, verbatim (2026-08-23): "we are only trying to fix errors that are the
apps fault, not the websites. the whole point of this app is to catch legitimate website side
errors." And the ask it bounds: "generations errors should be opportunities to learn/heal in
real time and not make the same mistakes twice no matter if it on the local version of the app
or the installer version that is connected to Claude."

What this proves, offline:
  1. the form inventory the question is built from is harvested from a REAL page;
  2. an "app" verdict sets the named field through the one shared setter and records the
     lesson so future runs need no Claude;
  3. a "site" verdict touches NOTHING — the failure stays visible (the ownership gate is
     mutation-proven: the fake setter records any call, so a broken gate cannot pass);
  4. site-owned error classes (credits, caps, timeouts…) never even build a question;
  5. an unreachable Claude queues the QUESTION to disk instead of dropping it, and the
     drain answers it later — applying only app verdicts, using the form's own displayed
     choices as the referee when no schema snapshot exists;
  6. one ask per model per run, and unusable answers are refused loudly.
"""

import asyncio
import io
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import claude_help as C                                                 # noqa: E402
import oa_selfheal as H                                                 # noqa: E402
import oa_selflearn as L                                                # noqa: E402
from oa_current_model import RUN                                        # noqa: E402

# Everything Claude-adjacent is pointed at a sandbox so no real store is touched
# and no real ask can happen.
_TMP = tempfile.mkdtemp()
C.CLAUDE_QUEUE_FILE = os.path.join(_TMP, 'queue.json')
C.CLAUDE_LAST_FILE = os.path.join(_TMP, 'last.json')

PAGE = """
<!doctype html><html><body>
  <div class="field">
    <div class="generation-field-label">Prompt</div>
    <textarea placeholder="Enter your prompt here...">a scenic vista</textarea>
  </div>
  <div class="field">
    <div class="generation-field-label">Duration</div>
    <div><button>5</button><button>8</button></div>
  </div>
  <div class="field">
    <div class="generation-field-label">Resolution</div>
    <div><button>720p</button><button>1080p</button></div>
  </div>
</body></html>
"""


class Recorder:
    def __init__(self, result=True):
        self.calls = []
        self.result = result

    async def set_field(self, page, field, values):
        self.calls.append((field, list(values)))
        return self.result

    def remember(self, model, field, options):
        self.calls.append(('remember', model, field, list(options)))


async def drive():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(PAGE)

        inv = await page.evaluate(H._FORM_INVENTORY_JS)
        names = [f['name'] for f in inv]
        chk("the inventory harvests the real form", 'Duration' in names and 'Prompt' in names,
            repr(names))
        dur = next(f for f in inv if f['name'] == 'Duration')
        chk("  with each field's own choices", dur['options'] == ['5', '8'], repr(dur))

        # ---- an APP verdict heals through the shared setter and is remembered ----
        rec = Recorder()
        H._set_enum_field, _real_set = rec.set_field, H._set_enum_field
        H.remember_accepted_options, _real_rem = rec.remember, H.remember_accepted_options
        C.may_a_run_ask, _real_may = (lambda: True), C.may_a_run_ask
        C.is_available, _real_avail = (lambda: True), C.is_available
        try:
            RUN.model_name = 'Heal Fixture Model A'
            H._CLAUDE_HEAL_ASKED.clear()
            C.ask = lambda *a, **k: json.dumps(
                {"whose": "app", "field": "Duration", "value": "8", "why": "5 was refused"})
            got = await H._ask_claude_to_heal(page, "Duration value is invalid for this model")
            chk("an app verdict heals: the setter is called with the named field",
                got is True and ('Duration', ['8']) in rec.calls, repr(rec.calls))
            chk("  and the lesson is recorded for Claude-free future runs",
                ('remember', 'Heal Fixture Model A', 'Duration', ['8']) in rec.calls,
                repr(rec.calls))

            # ---- one ask per model per run ----
            asked = {'n': 0}
            def counting_ask(*a, **k):
                asked['n'] += 1
                return None
            C.ask = counting_ask
            got = await H._ask_claude_to_heal(page, "Duration value is invalid")
            chk("the same model is never asked twice in one run",
                got is False and asked['n'] == 0)

            # ---- a SITE verdict touches nothing (the mutation-proof of the gate) ----
            RUN.model_name = 'Heal Fixture Model B'
            rec.calls.clear()
            C.ask = lambda *a, **k: json.dumps(
                {"whose": "site", "why": "the site's own processing failed"})
            got = await H._ask_claude_to_heal(page, "something entirely unrecognisable happened")
            chk("a site verdict touches NOTHING — the failure stays visible",
                got is False and rec.calls == [], repr(rec.calls))

            # ---- site-owned classes never build a question ----
            RUN.model_name = 'Heal Fixture Model C'
            C.ask = lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not be asked"))
            got = await H._ask_claude_to_heal(page, "Insufficient credits to run this generation")
            chk("a credits error never even builds a question", got is False)

            # ---- an invalid field or value is refused ----
            RUN.model_name = 'Heal Fixture Model D'
            rec.calls.clear()
            C.ask = lambda *a, **k: json.dumps(
                {"whose": "app", "field": "Duration", "value": "11", "why": "guess"})
            got = await H._ask_claude_to_heal(page, "Duration value is invalid")
            chk("a value outside the field's own choices is refused",
                got is False and rec.calls == [], repr(rec.calls))

            # ---- unreachable Claude queues the question ----
            C.is_available = lambda: False
            RUN.model_name = 'Heal Fixture Model E'
            got = await H._ask_claude_to_heal(page, "a novel rejection nobody has seen")
            q = C.pending_questions('selfheal')
            chk("an unreachable Claude queues the question instead of dropping it",
                got is False and len(q) == 1
                and q[0]['payload']['model'] == 'Heal Fixture Model E'
                and q[0]['payload']['fields'], repr(q)[:120])

            # ---- a file or link box never takes a phrase, whatever the verdict says ----
            # XAI - Grok Imagine (Edit) [V2V], 2026-09-28: the verdict named 'Video File'
            # with the value "a video file (.mp4)"; the setter wrote those WORDS into the
            # video URL box and the site answered "Failed to construct 'URL': Invalid URL".
            # The learner already refused to remember a value for such a field; the writer
            # now refuses too — before anything is typed, so the attempt is not spent.
            C.is_available = lambda: True
            await page.set_content("""<!doctype html><html><body>
  <div class="field"><div class="generation-field-label">Prompt</div>
    <textarea placeholder="Enter your prompt here..."></textarea></div>
  <div class="field"><div class="generation-field-label">Video Url</div>
    <textarea placeholder="https://example.com/clip.mp4"></textarea></div>
</body></html>""")
            RUN.model_name = 'Heal Fixture Model F'
            rec.calls.clear()
            C.ask = lambda *a, **k: json.dumps(
                {"whose": "app", "field": "Video Url", "value": "a video file (.mp4)",
                 "why": "the app uploaded a PNG where a video belongs"})
            got = await H._ask_claude_to_heal(
                page, "Invalid content type: image/png. Expected: video/")
            chk("a verdict aimed at a file or link box is refused before anything is typed",
                got is False and rec.calls == [], repr(rec.calls))

            # ---- and the log says what the store actually did ----
            # The closing line claimed "remembered for future runs" whether or not the store
            # took the lesson; a log that says a lesson stuck when it did not is how the same
            # failure gets investigated twice.
            import contextlib, io
            await page.set_content(PAGE)
            RUN.model_name = 'Heal Fixture Model G'
            rec.calls.clear()
            H.remember_accepted_options = lambda *a, **k: False       # the store refuses
            C.ask = lambda *a, **k: json.dumps(
                {"whose": "app", "field": "Duration", "value": "8", "why": "5 was refused"})
            _buf = io.StringIO()
            with contextlib.redirect_stdout(_buf):
                got = await H._ask_claude_to_heal(page, "Duration value is invalid for this model")
            _said = _buf.getvalue()
            chk("when the store refuses the lesson, the log does not claim it was remembered",
                got is True and "not remembered" in _said
                and "remembered for future runs" not in _said, _said[-220:])
            H.remember_accepted_options = rec.remember
        finally:
            H._set_enum_field = _real_set
            H.remember_accepted_options = _real_rem
            C.may_a_run_ask = _real_may
            C.is_available = _real_avail
        await browser.close()


asyncio.run(drive())

# ---- the drain: a saved question becomes a lesson, ownership still gating ----
applied = []
_real_apply, L.apply_fix = L.apply_fix, lambda fix: (applied.append(fix), True)[1]
_real_saveledger, L._save_ledger = L._save_ledger, lambda ledger: None
_real_loadledger, L.load_ledger = L.load_ledger, lambda: {}
try:
    # the queue holds Model E's question from the fixture above; answer it as APP
    ans = {"whose": "app", "lever": "accepted_options",
           "args": {"field": "Duration", "options": ["8"]}, "why": "the form shows 5|8"}
    said = L.answer_queued_questions(ask=lambda p: json.dumps(ans), known_models=None,
                                     schemas=None)
    chk("the drain turns a saved offline failure into a lesson",
        any('lesson' in s for s in said) and applied
        and applied[0]['lever'] == 'accepted_options', repr(said))
    chk("  the form's own displayed choices stood referee (no schema existed)",
        applied[0]['args']['options'] == ['8'])
    chk("  and the queue is empty afterwards", C.pending_questions('selfheal') == [])

    # a site verdict drains WITHOUT applying
    C.queue_question('selfheal', {'model': 'M2', 'error': 'weird', 'fields': []})
    applied.clear()
    said = L.answer_queued_questions(
        ask=lambda p: json.dumps({"whose": "site", "why": "site-side"}))
    chk("a drained site verdict applies nothing and stays visible in the report lines",
        not applied and any('WEBSITE' in s for s in said)
        and C.pending_questions('selfheal') == [], repr(said))
finally:
    L.apply_fix = _real_apply
    L._save_ledger = _real_saveledger
    L.load_ledger = _real_loadledger

# ---- structural rings ----
src_heal = io.open(os.path.join(BASE, 'oa_selfheal.py'), encoding='utf-8').read()
src_main = io.open(os.path.join(BASE, 'otoy_automation.py'), encoding='utf-8').read()
chk("the escalation is wired at the healer's fall-off",
    "await _ask_claude_to_heal(page, error_text)" in src_heal)
chk("the drain is wired into the post-run learning pass",
    "answer_queued_questions(" in src_main)
chk("all three run asks carry heartbeat purposes",
    "purpose='run write-up'" in src_main and "purpose='failure learning'" in src_main
    and "purpose='saved questions'" in src_main)
chk("the heartbeat is printed at the end of the learning pass",
    "heartbeat_line()" in src_main)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
