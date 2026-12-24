"""The in-flight upload count can never drift upward and slow every later model.

REPORTED LIVE as "why are these generations taking so long, they keep stalling and only one at a
time are getting generated". Measured from that run's OWN recorded timings, which is the only
reason it was findable at all:

    1,010.7s slept  x2,962 calls   oa_upload.py:1649

Seventeen minutes of sleeping across 63 models, from a single line — 71% of every second that
run spent waiting. The stage totals said the same thing from the other side: `create` was ~22.5s
on almost every model regardless of what it was generating, and a fixed cost that does not vary
with the work is a timeout being hit, not work being done.

THE LEAK. `_wait_uploads_idle` drains before Create so the backend never fetches a half-finished
upload — correct, and it has its own list of models that proved it necessary. It waited on a
counter that went UP on `request` and DOWN on `requestfinished` / `requestfailed`. A request the
browser abandons on navigation fires NEITHER, and this run navigates between every model, so
each one could leave phantoms behind. The counter was never reset either: `_ensure_upload_tracker`
only clears it when the page OBJECT changes, and the run keeps one page for its whole length.

So the phantoms accumulated. Every model after the first paid a little more of the 20-second
ceiling waiting for uploads that had finished long ago, and the run got slower the longer it
ran — which is exactly what "it keeps stalling" describes, and why it looked like a regression
of something already fixed rather than a constant cost.

THREE THINGS WERE WRONG AND ALL THREE ARE FIXED HERE. The count is keyed on the request rather
than being a bare number, so one completion cannot cancel a different start. Anything older than
any plausible upload ages out. And it is cleared per model, beside the slot record, for the same
reason that one is.

AND THE POLL ITSELF WAS PAYING A BROWSER ROUND TRIP to sleep — `page.wait_for_timeout` — while
watching a Python dictionary this process owns. Measured at ~340ms per 250ms sleep: about 90ms
of pure overhead on each of those 2,962 polls, four and a half minutes a run, spent asking the
browser to do nothing while an upload was trying to finish on the same message loop.
"""
import asyncio
import io
import os
import re
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_upload as up                                                   # noqa: E402


class FakeReq:
    """Just the two fields the tracker reads."""

    def __init__(self, url, method="POST"):
        self.url = url
        self.method = method


UPLOAD_URL = "https://dev.example.com/api/account/files/upload"


def handlers():
    """The real _on_req / _on_done, captured by driving _ensure_upload_tracker against a page
    stub that records what it was asked to listen to. Testing the real closures matters: the
    leak was IN them, and a reimplementation here would have been written already correct."""
    got = {}

    class FakePage:
        def on(self, event, fn):
            got[event] = fn

    up._UPLOAD_TRACKER['page_id'] = None
    up._ensure_upload_tracker(FakePage())
    return got


print("1) A REQUEST THAT NEVER REPORTS BACK CANNOT BLOCK FOREVER")
h = handlers()
up.reset_slot_record()
chk("nothing in flight to begin with", up._uploads_in_flight() == 0)

abandoned = FakeReq(UPLOAD_URL)
h['request'](abandoned)
chk("a started upload counts", up._uploads_in_flight() == 1, up._uploads_in_flight())

# The browser abandons it on navigation: no requestfinished, no requestfailed, ever.
# Backdate it rather than waiting twelve real seconds — the age is the whole mechanism.
key = next(iter(up._UPLOAD_TRACKER['pending']))
up._UPLOAD_TRACKER['pending'][key] = time.time() - (up._UPLOAD_STALE_S + 1)
chk("  and one older than any real upload stops counting", up._uploads_in_flight() == 0,
    "this is the phantom that made every later model wait out the full ceiling")

print("\n2) ONE COMPLETION CANNOT CANCEL A DIFFERENT START")
up.reset_slot_record()
a, b = FakeReq(UPLOAD_URL), FakeReq(UPLOAD_URL)
h['request'](a)
h['request'](b)
chk("two uploads count as two", up._uploads_in_flight() == 2, up._uploads_in_flight())
h['requestfinished'](a)
chk("  finishing one leaves one", up._uploads_in_flight() == 1, up._uploads_in_flight())
h['requestfinished'](a)
chk("  and reporting the SAME one twice does not go negative or double-count",
    up._uploads_in_flight() == 1, up._uploads_in_flight())
h['requestfailed'](b)
chk("  a failed upload is finished too", up._uploads_in_flight() == 0, up._uploads_in_flight())

print("\n3) IT IS CLEARED PER MODEL, BESIDE THE SLOT RECORD")
# The form reset already forgets what is in the slots. The in-flight count is the same kind of
# fact — true of one model's upload sequence and meaningless to the next — and it was the one
# that carried over, all run, on a page object that never changes.
h['request'](FakeReq(UPLOAD_URL))
h['request'](FakeReq(UPLOAD_URL))
chk("uploads are in flight", up._uploads_in_flight() == 2)
up.reset_slot_record()
chk("  and the next model starts from nothing", up._uploads_in_flight() == 0,
    "a phantom carried into the next model makes it pay the drain ceiling for an upload that "
    "was never its own")

print("\n4) A NON-UPLOAD REQUEST IS NOT COUNTED AT ALL")
up.reset_slot_record()
h['request'](FakeReq("https://dev.example.com/api/queue", "GET"))
chk("browsing the queue is not an upload", up._uploads_in_flight() == 0,
    "counting ordinary traffic would make the drain wait on requests that never end")

print("\n5) THE DRAIN SLEEPS IN PYTHON, NOT THROUGH THE BROWSER")
src = io.open(os.path.join(BASE, "oa_upload.py"), encoding="utf-8").read()
drain = src[src.index("async def _wait_uploads_idle"):]
drain = drain[:drain.index("\nasync def ", 1)]
# COMMENTS STRIPPED FIRST. Without that this matched the note IN the fix, which names the call
# it replaced — a check agreeing with its own documentation, which is the fault
# tests/test_no_assertion_is_hollow exists to catch and the third time it has turned up today.
drain_code = "\n".join(ln for ln in drain.splitlines() if not ln.strip().startswith("#"))
chk("the drain loop does not ask the browser to sleep",
    "page.wait_for_timeout" not in drain_code,
    "it is polling a Python dict this process owns; a CDP round trip per poll cost ~90ms each "
    "across 2,962 polls in one run")
chk("  it sleeps in-process instead", "_asyncio_mod.sleep" in drain)
chk("  and it says so when it gives up rather than falling out silently",
    "did not finish within" in drain,
    "a model that waited the full ceiling looked identical to one that waited nothing")

print("\n6) AND THE DRAIN IS STILL THERE")
# The point of this pass is that it is FAST, not that it is gone: it exists because generations
# failed with "couldn't access the file from the URL you provided" when Create beat the upload's
# server-side finalize. Making it cheap must not turn into making it absent.
chk("_wait_uploads_idle still waits on real uploads",
    re.search(r"for _ in range\(drain_tries\)", drain) is not None)
chk("  and still settles afterwards for the server-side finalize",
    re.search(r"sleep\(0\.5\)", drain) is not None,
    "the on-screen preview can resolve before the finalize lands — that is why this exists")


print("\n7) DRIVEN: A FULL DRAIN OF PHANTOMS IS FAST, NOT TWENTY SECONDS")
class SleeplessPage:
    """A page that would fail loudly if the drain still went through the browser."""

    async def wait_for_timeout(self, ms):
        raise AssertionError("the drain asked the BROWSER to sleep")

    def on(self, *a, **k):
        pass


up._UPLOAD_TRACKER['page_id'] = id(SleeplessPage)     # pretend it is already attached
up.reset_slot_record()
for _ in range(3):
    h['request'](FakeReq(UPLOAD_URL))
for k in list(up._UPLOAD_TRACKER['pending']):
    up._UPLOAD_TRACKER['pending'][k] = time.time() - (up._UPLOAD_STALE_S + 1)

page = SleeplessPage()
up._UPLOAD_TRACKER['page_id'] = id(page)
t0 = time.time()
asyncio.run(up._wait_uploads_idle(page))
took = time.time() - t0
chk(f"three abandoned uploads drain in under a second ({took:.2f}s)", took < 1.5,
    "before this they would have held every model for the full twenty-second ceiling")
chk("  and nothing is left in flight", up._uploads_in_flight() == 0)
up.reset_slot_record()

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
