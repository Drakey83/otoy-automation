"""A generation the site has finished gets confirmed even when the hidden browser is dead.

REPORTED LIVE, pointing at a card: "why is this not considered 'confirmed' as I can see that it
was successfully generated" — and then, exactly right: "this needs to be way more robust."

WHAT HAD HAPPENED. A card has two stages: the site ACCEPTED the job and started it, and then a
second, hidden browser went back to the site's own records and saw it FINISH. Only the second
stage says Confirmed. That hidden browser died at 15:57, and every rebuild afterwards ran out of
its two-minute budget:

    15:57:31  hidden page declared dead
    15:59:31  relaunch failed        error: ""      4 waiting
    16:01:43  relaunch failed        error: ""      4 waiting
    16:03:55  relaunch failed        error: ""      4 waiting

Three generations the site had already produced sat unconfirmed for a quarter of an hour, and
the log could not even say what had timed out — an asyncio timeout carries no message.

THREE THINGS WERE WRONG, and this suite is one section per fix:

  the question needed a browser   /api/account/queue is one authenticated GET returning JSON.
                                  Nothing about it needs a rendered page, and asking it through
                                  one made a browser crash into a confirmation outage.
  the rebuild needed the run      its first act was exporting cookies from the RUN's browser, so
                                  recovering required the run's browser to answer promptly —
                                  during the one situation where that is least likely.
  the failure said nothing        four identical empty errors, no indication of which step ran
                                  out of time.

NO NETWORK AND NO BROWSER HERE. The site is a stub, so the suite is fast and cannot be flaky —
and the one thing a stub cannot fake is whether a real session would be accepted, which is why
the cookie rules get their own section rather than being taken on trust.
"""

import asyncio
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
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import browser_session as BS                                             # noqa: E402
import oa_watcher as W                                                   # noqa: E402

SANDBOX = tempfile.mkdtemp(prefix="otoy_confirm_")
# ITS OWN EVERYTHING. The session file is a real signed-in identity and the debug log belongs to
# whatever run is going; a suite that wrote either would be interfering with the live app.
_real = {"session": BS.SESSION_FILE, "debug": W.WATCHER_DEBUG_FILE}
BS.SESSION_FILE = os.path.join(SANDBOX, "browser_session.json")
W.WATCHER_DEBUG_FILE = os.path.join(SANDBOX, "watcher_debug.json")

import time                                                              # noqa: E402
io.open(BS.SESSION_FILE, "w", encoding="utf-8").write(json.dumps({
    "saved_at": time.time(),
    "cookies": [
        {"name": "session", "value": "abc", "domain": ".dev.example.com", "secure": True},
        {"name": "plain", "value": "def", "domain": ".dev.example.com", "secure": False},
        {"name": "elsewhere", "value": "no", "domain": ".elsewhere.test", "secure": False},
        {"name": "exact", "value": "yes", "domain": "account.example.com", "secure": False},
    ]}))

try:
    print("1) THE SESSION IS HANDED OUT BY THE COOKIE RULES, NOT BY GUESSWORK")
    hdr = BS.cookies_for("https://dev.example.com/api/account/queue")
    chk("the site's own cookies are offered", "session=abc" in hdr and "plain=def" in hdr, hdr)
    chk("  and another host's are NOT", "elsewhere" not in hdr,
        "sending one site's session to another is how a credential leaks: %r" % hdr)
    chk("  a host-only cookie is not sent to a different host",
        "exact=yes" not in hdr,
        "account.example.com's cookie has no business on dev.example.com: %r" % hdr)
    chk("  and it IS sent to its own host",
        "exact=yes" in BS.cookies_for("https://account.example.com/x"))
    plain = BS.cookies_for("http://dev.example.com/x")
    chk("  a Secure cookie is withheld from an unencrypted request",
        "session=abc" not in plain and "plain=def" in plain, plain)
    chk("  and a host nothing is known about gets nothing at all",
        BS.cookies_for("https://nowhere.invalid/x") == "")

    print()
    print("2) THE QUEUE CAN BE ASKED WITH NO BROWSER AT ALL")
    QUEUE = {"completedJobs": [{"id": "1"}], "inProgressJobs": [], "notStartedJobs": [],
             "failedJobs": []}
    asked = []

    class Reply:
        status = 200

        def read(self):
            return json.dumps(QUEUE).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    import urllib.request as UR
    _real_open = UR.urlopen

    def fake_open(req, timeout=None):
        asked.append({"url": req.full_url, "headers": dict(req.header_items())})
        return Reply()

    UR.urlopen = fake_open
    try:
        got = W._site_json_over_plain_http("/api/account/queue")
        chk("it answers without a page", got == QUEUE, repr(got)[:120])
        chk("  and it signed the request with the session",
            bool(asked) and "session=abc" in (asked[0]["headers"].get("Cookie") or ""),
            "an unauthenticated request gets somebody else's empty queue, or a 401")
        chk("  asking the ACTIVE environment", bool(asked) and "/api/account/queue"
            in asked[0]["url"] and asked[0]["url"].startswith("http"), asked and asked[0]["url"])

        # AND THE SHARED ENTRY POINT PREFERS IT WHEN THERE IS NO PAGE — which is the whole
        # point: every caller of _fetch_account_queue gets the no-browser route for free.
        asked.clear()
        got = asyncio.run(W._fetch_account_queue(None))
        chk("the watcher's own fetch works with page=None", got == QUEUE, repr(got)[:120])

        # A PAGE THAT CANNOT ANSWER IS NOT A DEAD END EITHER. This is the wedged-but-open case,
        # which is how it actually failed: the page object existed and every request through it
        # raised.
        class WedgedPage:
            class request:
                @staticmethod
                async def get(*a, **k):
                    raise RuntimeError("Target closed")

        asked.clear()
        got = asyncio.run(W._fetch_account_queue(WedgedPage()))
        chk("  and a wedged page falls through to it", got == QUEUE, repr(got)[:120])
        chk("    having actually gone out over HTTP", bool(asked))
    finally:
        UR.urlopen = _real_open

    print()
    print("3) A PASS WITH NO PAGE STILL RESOLVES, AND NEVER TOUCHES THE PAGE")
    resolved = []

    async def fake_api(page, dashboard, hints):
        resolved.append(page)
        return True

    _real_api = W._resolve_pending_via_queue_api
    _real_view = W.ensure_history_list_view
    touched = []

    async def must_not_run(page):
        touched.append(page)

    W._resolve_pending_via_queue_api = fake_api
    W.ensure_history_list_view = must_not_run
    _real_pending = W.load_pending_confirmations
    W.load_pending_confirmations = lambda: [{"name": "Some Model", "category": "audio-to-audio"}]
    try:
        asyncio.run(W._check_pending_confirmations_once(None, None, {}))
        chk("the authoritative pass ran with no page", resolved == [None], repr(resolved))
        chk("  and nothing tried to read a page that is not there", not touched,
            "the DOM fallback ran against None, which is an AttributeError inside the one loop "
            "that is meant to be recovering")

        # AND WHEN THE API CANNOT ANSWER EITHER, it gives up cleanly rather than crashing.
        async def api_says_no(page, dashboard, hints):
            return False

        W._resolve_pending_via_queue_api = api_says_no
        touched.clear()
        asyncio.run(W._check_pending_confirmations_once(None, None, {}))
        chk("  an unanswerable pass ends quietly", not touched,
            "it walked into the DOM fallback with no page")
    finally:
        W._resolve_pending_via_queue_api = _real_api
        W.ensure_history_list_view = _real_view
        W.load_pending_confirmations = _real_pending

    print()
    print("4) AND THE LOOP KEEPS CONFIRMING WHILE THE BROWSER IS BEING REBUILT")
    # THE FAILURE ITSELF: page dead, rebuild failing, and — until now — not one confirmation
    # attempt in between.
    passes = []

    async def record_pass(page, dashboard, hints):
        passes.append(page)

    async def rebuild_that_fails():
        raise ValueError()          # an exception with NO message, like the timeout that hid

    _real_once = W._check_pending_confirmations_once
    W._check_pending_confirmations_once = record_pass
    W.load_pending_confirmations = lambda: [{"name": "Some Model"}]
    try:
        async def drive():
            stop = asyncio.Event()
            task = asyncio.ensure_future(W.watch_pending_confirmations(
                None, None, stop, {}, relaunch=rebuild_that_fails))
            await asyncio.sleep(1.0)
            stop.set()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        asyncio.run(drive())
        chk("a dead browser still gets confirmation passes (%d)" % len(passes), bool(passes),
            "this is the outage exactly as it happened: nothing asked the site anything for "
            "fifteen minutes because the browser was down")
        chk("  and they run without a page", all(p is None for p in passes))

        entries = json.load(io.open(W.WATCHER_DEBUG_FILE, encoding="utf-8"))
        fails = [e for e in entries if e.get("tag") == "relaunch_failed"]
        chk("a failed rebuild says what went wrong (%d recorded)" % len(fails),
            bool(fails) and all(e.get("error") for e in fails),
            "four rebuilds in a row logged error:\"\" — the diagnosis was unreadable, which is "
            "why this took a quarter of an hour to see: %s" % json.dumps(fails[:2]))
        chk("  and names the reason it was rebuilding",
            bool(fails) and all(e.get("why") for e in fails), json.dumps(fails[:1]))
    finally:
        W._check_pending_confirmations_once = _real_once
        W.load_pending_confirmations = _real_pending

    print()
    print("5) A REBUILD DOES NOT DEPEND ON THE RUN'S BROWSER ANSWERING")

    class SlowContext:
        """The run's browser, too busy to hand over its cookies."""

        async def storage_state(self):
            await asyncio.sleep(60)

    class QuickContext:
        async def storage_state(self):
            return {"cookies": [{"name": "fresh"}]}

    async def exercise():
        W._LAST_STORAGE_STATE = None
        # With nothing cached, a browser that will not answer has to be reported rather than
        # waited on forever — and the message has to say what happened.
        try:
            await asyncio.wait_for(
                W._storage_state_for_the_watcher(SlowContext()), timeout=25)
            said = ""
        except Exception as e:
            said = str(e)
        first = said
        # Once a session HAS been exported, a busy browser is no longer fatal.
        good = await W._storage_state_for_the_watcher(QuickContext())
        again = await W._storage_state_for_the_watcher(SlowContext())
        return first, good, again

    first, good, again = asyncio.run(exercise())
    chk("with no session ever exported, it says so plainly",
        "session" in first.lower() and "fall back" in first.lower(), repr(first))
    chk("  a working export is used", good == {"cookies": [{"name": "fresh"}]})
    chk("  and afterwards a busy browser reuses the last good session",
        again == {"cookies": [{"name": "fresh"}]},
        "the rebuild still waits on the run's browser, which is the thing that made every "
        "relaunch time out")

    print()
    print("6) A JOB THE QUEUE CALLS COMPLETED IS NOT ASSUMED TO HAVE SUCCEEDED")
    # REPORTED WITH THE SITE'S OWN PANEL OPEN BESIDE THE APP: "this generation failed yet the
    # app is saying it was successful". The record below is the real one — the id, the queue id
    # and the message are copied from the generation the app had marked Confirmed (2 of 2).
    REAL_RECORD = {"data": [
        {"id": "f197c0c0-ffe2-4ec2-8aaa-e541afa3df08",
         "attributes": {"failureMessage": "We're sorry, your request took too long to process. "
                                          "Please try again with a simpler prompt or fewer "
                                          "details."},
         "meta": {"generation_history": {"queue_id": "job_ours"}}},
        # A DIFFERENT generation of the same model, which is why the match has to be exact:
        # several catalogue entries share one site name.
        {"id": "another-one", "attributes": {"failureMessage": None},
         "meta": {"generation_history": {"queue_id": "job_someone_elses"}}},
    ]}
    served = {"body": REAL_RECORD}

    class Rec:
        status = 200

        def read(self):
            return json.dumps(served["body"]).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    UR = __import__("urllib.request", fromlist=["urlopen"])
    _was = UR.urlopen
    UR.urlopen = lambda req, timeout=None: Rec()
    try:
        said = asyncio.run(W._the_site_says_it_failed(None, "Tada 3B", "job_ours"))
        chk("the site's own words are found for our exact job",
            bool(said) and "took too long" in said, repr(said))
        other = asyncio.run(W._the_site_says_it_failed(None, "Tada 3B", "job_someone_elses"))
        chk("  and another generation's verdict is not read onto ours", other is None,
            "matched by name rather than by id, so one card wears another's failure: %r" % other)
        missing = asyncio.run(W._the_site_says_it_failed(None, "Tada 3B", "job_not_there_yet"))
        chk("  a record that has not appeared yet means 'cannot tell', not 'failed'",
            missing is None,
            "a poster still rendering would be reported to the web team as a broken model")
        chk("  and no id to match on means 'cannot tell' too",
            asyncio.run(W._the_site_says_it_failed(None, "Tada 3B", None)) is None)
        served["body"] = {"error": "nope"}
        chk("  an unusable answer means 'cannot tell'",
            asyncio.run(W._the_site_says_it_failed(None, "Tada 3B", "job_ours")) is None,
            "a login page or an error envelope must never read as a verdict")
    finally:
        UR.urlopen = _was

    # AND THE CHECK IS ON THE PATH THAT MARKS A CARD CONFIRMED, before the marking.
    src = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
    done = src.index('if status == "completed":')
    asked = src.index("_the_site_says_it_failed(watcher_page", done)
    marked = src.index("'success', duration=dur", done)
    chk("it is asked on the completed path", asked > done)
    chk("  BEFORE the card is marked a success", asked < marked,
        "asked afterwards, so the card says Confirmed and is corrected later — or not at all")
finally:
    BS.SESSION_FILE = _real["session"]
    W.WATCHER_DEBUG_FILE = _real["debug"]
    W._LAST_STORAGE_STATE = None
    import shutil
    shutil.rmtree(SANDBOX, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
