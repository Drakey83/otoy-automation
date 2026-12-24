"""Robustness: a run finishes reporting even when the browser is wedged, a stray dialog
can't stop it, a silent Create is pressed again, and the avatar failure is avoided up front.

All four came out of one real run:
  - clicking Create by hand left a dialog on the page; Playwright blocked on the next page
    call, and the summary and Slack post never ran even though every result was recorded
  - the model's second attempt filled the form correctly but the Create click never
    submitted; pressing Create by hand submitted the same form and it succeeded
  - a retry that failed during the confirmation wait said "will retry" and never did
  - the spoken text was too short for the frames requested, which was knowable in advance
"""
import asyncio, json, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import otoy_automation as o
import oa_selfheal as _selfheal
# _resubmit_if_queue_says_nothing_started moved to oa_watcher and resolves its helpers
# in THAT module — stubbing them on the engine would set names nothing reads.
import oa_watcher as _ow  # noqa: E402
# These caches live in oa_model_knowledge now, and patching them on the ENGINE would
# silently set a dead attribute — the engine no longer holds them, so the real function
# would read the real (empty) cache and quietly answer wrong. Patch the owner.
import oa_model_knowledge as _mk

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


async def run():
    from playwright.async_api import async_playwright

    print("1) a hung tidy-up step can't swallow the end of the run")
    async def never_returns():
        await asyncio.sleep(30)
        return "should never get here"
    import time as _t
    t0 = _t.time()
    got = await o._finishing_step(never_returns(), 1, "do something that hangs")
    took = _t.time() - t0
    chk("it gives up instead of hanging", got is None, got)
    chk("and does so promptly", took < 4, f"{took:.1f}s")
    good = await o._finishing_step(asyncio.sleep(0, result="done"), 5, "do something quick")
    chk("a step that works still returns its value", good == "done", good)

    print("\n2) the spoken text is long enough BEFORE the first submit")
    _mk._MODEL_SCHEMAS = json.load(open('model_schemas.json', encoding='utf-8'))
    o.RUN.model_name = 'AI Avatar (single-text)'
    o.RUN.platform_name = 'AI Avatar (single-text)'
    chk("this model is recognised as speaking its text", o._model_speaks_its_text() is True)
    short = 'Add the ambient motion of fireflies appearing.'
    padded = o._pad_if_spoken_aloud('Text Input', 'Spend more time with people', short)
    chk("the spoken field is padded", len(padded) >= 140, f"{len(padded)} chars")
    chk("and keeps what was there to begin with", padded.startswith(short[:40]), padded[:60])
    # 140 chars is ~10s of speech; the frames now top out at 129 (5.16s at 25fps).
    chk("that covers the longest video the frames allow",
        len(padded) / _selfheal._TTS_CHARS_PER_SECOND > 129 / 25,
        f"{len(padded) / _selfheal._TTS_CHARS_PER_SECOND:.1f}s of speech vs {129/25:.2f}s of video")

    print("\n   and it leaves everything else alone")
    chk("a non-spoken field is untouched",
        o._pad_if_spoken_aloud('Style Id', '', 'abc') == 'abc')
    o.RUN.model_name = 'Kling Video v1'
    o.RUN.platform_name = 'Kling Video v1'
    chk("a model that doesn't speak its text is untouched",
        o._pad_if_spoken_aloud('Text Input', '', short) == short)
    chk("an already-long value is untouched",
        o._pad_if_spoken_aloud('Text Input', '', 'x' * 200) == 'x' * 200)

    print("\n3) the site's own stated range is honoured, so frames land valid")
    _mk._MODEL_CONSTRAINTS = None
    o._merge_schema_numeric_constraints()
    nf = ((_mk._MODEL_CONSTRAINTS or {}).get('AI Avatar (single-text)') or {}).get('number of frames') or {}
    chk("num_frames narrowed to the described 81-129",
        (nf.get('min'), nf.get('max')) == (81, 129), nf)
    picked = [o._snap_to_step(__import__('random').uniform(81, 129), 81, 129, 1) for _ in range(200)]
    chk("every random pick is inside it, and whole",
        all(isinstance(v, int) and 81 <= v <= 129 for v in picked),
        (min(picked), max(picked)))

    async with async_playwright() as p:
        b = await p.chromium.launch()

        print("\n4) a stray dialog no longer wedges the page")
        ctx = await b.new_context()
        o._install_dialog_autodismiss(ctx)
        pg = await ctx.new_page()
        await pg.set_content("<button onclick=\"window.confirm('Submit this?')\">Create</button>")
        await pg.click("button")                      # opens a native confirm
        # With no handler this next call blocks forever; the run died exactly here.
        try:
            await asyncio.wait_for(pg.title(), timeout=8)
            chk("the page is still usable after a dialog", True)
        except asyncio.TimeoutError:
            chk("the page is still usable after a dialog", False, "still blocked")
        try:
            await asyncio.wait_for(pg.evaluate("1 + 1"), timeout=8)
            chk("and so is running script on it", True)
        except asyncio.TimeoutError:
            chk("and so is running script on it", False, "still blocked")
        await ctx.close()

        print("\n5) Create is pressed again ONLY when the queue says nothing started")
        # click_create legitimately refuses to press anything while a stop has been
        # requested, so a stop flag left on disk by REAL use silently turns this section
        # red with no code change behind it. That happened: a run was cancelled, the app
        # was closed with the X, and stop_automation.flag sat there for hours afterwards.
        # The server now clears these at startup, but this section calls click_create
        # directly and never starts a server, so it clears the flag for its own scope.
        _stop_flag = os.path.join(BASE, "stop_automation.flag")
        _stop_was_there = os.path.exists(_stop_flag)
        if _stop_was_there:
            print(f"  note: cleared a leftover {os.path.basename(_stop_flag)} first")
            os.remove(_stop_flag)
        ctx2 = await b.new_context()
        pg2 = await ctx2.new_page()
        await pg2.set_content(
            "<button data-testid='submit-for-generation-button'>Create</button>"
            "<script>window.__clicks = 0;"
            "document.querySelector('button').addEventListener('click', () => window.__clicks++)"
            "</script>")
        ident = {"name": "X", "search_name": "X", "category": "c",
                 "submitted_at": "2026-07-30T13:41:02"}

        # (a) the API can't be reached → never click blind
        _ow._fetch_account_queue = lambda page: asyncio.sleep(0, result=None)
        did = await _ow._resubmit_if_queue_says_nothing_started(pg2, ident, tries=1)
        clicks = await pg2.evaluate("window.__clicks")
        chk("no API answer → does not resubmit", did is False and clicks == 0, (did, clicks))

        # (b) the job IS there → nothing to do
        _ow._fetch_account_queue = lambda page: asyncio.sleep(0, result={"inProgressJobs": [{}]})
        _ow._match_queue_job = lambda i, j, s: ("inProgress", {})
        did = await _ow._resubmit_if_queue_says_nothing_started(pg2, ident, tries=1)
        clicks = await pg2.evaluate("window.__clicks")
        chk("job already queued → does not resubmit", did is False and clicks == 0, (did, clicks))

        # (c) the API answers and our job is genuinely absent → press Create again
        _ow._fetch_account_queue = lambda page: asyncio.sleep(0, result={"notStartedJobs": []})
        state = {"seen": 0}
        def _match(i, j, s):
            state["seen"] += 1
            return (None, None) if state["seen"] <= 1 else ("notStarted", {})
        _ow._match_queue_job = _match
        did = await _ow._resubmit_if_queue_says_nothing_started(pg2, ident, tries=1)
        clicks = await pg2.evaluate("window.__clicks")
        chk("nothing queued → presses Create again", clicks >= 1, (did, clicks))
        chk("and reports that the second press worked", did is True, did)
        await ctx2.close()
        await b.close()


asyncio.run(run())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
