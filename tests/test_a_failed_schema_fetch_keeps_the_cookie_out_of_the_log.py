"""A failed schema fetch says one line about why — never the request's cookie.

FOUND IN A LOG, 2026-10-02. When a run is stopped while the site's schema call is in flight,
the request context is disposed under it and the fetch fails. The failure handler printed the
whole exception — and a Playwright request failure carries the request it was making, headers
included:

    schema load failed: APIRequestContext.get: Request context disposed.
    Call log:
      - → GET https://dev.example.com/api/models?category=all
        - cookie: signed_in=true; ... __Secure-next-auth.session-token=eyJhbGci...

That is the signed-in session, written into a console log that is rotated, kept for
troubleshooting, and attached to bug reports. The handler now prints the exception's first
line only, and names a stopped run for what it is instead of a fault.

Driven with a stand-in page whose request raises exactly that shape of error; nothing here
touches the site.
"""
import asyncio
import contextlib
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


with contextlib.redirect_stdout(io.StringIO()):
    import oa_model_knowledge as K

SECRET = "eyJhbGciOiJkaXIiLCJlbmMiOiJBMjU2R0NNIn0..PLvwJiTLo7PwFwUs.sYgCHuf59qWetPh9nYEdPnzE5VZH"
DISPOSED = ("APIRequestContext.get: Request context disposed.\n"
            "Call log:\n"
            "  - → GET https://dev.example.com/api/models?category=all\n"
            "    - user-agent: Mozilla/5.0\n"
            "    - cookie: signed_in=true; first_name=Reid; "
            f"__Secure-next-auth.session-token={SECRET}; __stripe_sid=abc\n")
OTHER = ("APIRequestContext.get: connect ECONNREFUSED 127.0.0.1:443\n"
         "Call log:\n"
         "  - → GET https://dev.example.com/api/models?category=all\n"
         f"    - cookie: __Secure-next-auth.session-token={SECRET}\n")


class _Req:
    def __init__(self, exc):
        self.exc = exc

    async def get(self, *a, **k):
        raise Exception(self.exc)


class _Page:
    def __init__(self, exc):
        self.request = _Req(exc)


async def drive(exc):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        got = await K._fetch_model_schemas_raw(_Page(exc))
    return got, buf.getvalue()


print("1) a fetch that fails because the run was stopped")
got, said = asyncio.run(drive(DISPOSED))
chk("returns an empty map, so nothing downstream caches a failure", got == {})
chk("the cookie is NOT in the log", SECRET not in said and "cookie:" not in said.lower(),
    said[-200:])
chk("  nor the request's call log", "Call log" not in said and "GET https" not in said,
    said[-200:])
chk("  and it says the run was stopped rather than reporting a fault",
    "stopped" in said.lower() or "disposed" in said.lower(), said.strip()[-160:])
chk("  in one line", said.strip().count("\n") == 0, repr(said.strip()[:200]))

print("\n2) any other failure: the first line, and only the first line")
got, said = asyncio.run(drive(OTHER))
chk("returns an empty map", got == {})
chk("the cookie is NOT in the log", SECRET not in said and "cookie:" not in said.lower(),
    said[-200:])
chk("the reason survives (its first line)", "ECONNREFUSED" in said, said.strip()[-160:])
chk("  and nothing after it", "Call log" not in said and said.strip().count("\n") == 0,
    repr(said.strip()[:200]))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
