"""Every response the app's server writes says how long it is — or says it will close.

WHY THIS MATTERS. server.py sets protocol_version = "HTTP/1.1" under a comment asserting that every
response sets Content-Length, because under HTTP/1.1 the connection is kept alive by default and a
keep-alive response with neither a length nor chunked framing nor a Connection: close header leaves
the client waiting for a body that never ends. Three sites broke the invariant the comment rests
on: the redirect from "/" (302 with only a Location), do_OPTIONS (200 with only CORS headers), and
both text/event-stream responses of the Claude chat stream — a stream has no length by nature, so
the honest framing is to CLOSE the connection when it ends. Fix the framing, not the protocol
version (the invariant is what makes the shared poller cheap).

Proven on the source and then live, against the real Handler on a loopback port: the redirect and
the OPTIONS answer carry Content-Length: 0 and a second request on the SAME connection is answered
(the keep-alive did not hang); the stream's refusal path carries Connection: close and the client
reads it to the end.
"""
import http.client
import io
import json
import os
import re
import sys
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


SRC = io.open(os.path.join(BASE, "server.py"), encoding="utf-8").read()

print("1) ON THE SOURCE: THE THREE SITES THAT BROKE THE INVARIANT")
chk("protocol_version stays HTTP/1.1 (the fix is the framing, not the protocol)",
    'protocol_version = "HTTP/1.1"' in SRC)
i302 = SRC.find("self.send_response(302)")
chk("the redirect from '/' states a length",
    i302 > 0 and 'send_header("Content-Length", "0")' in SRC[i302:SRC.find("end_headers()", i302)])
iopt = SRC.find("def do_OPTIONS(self):")
chk("the OPTIONS answer states a length",
    iopt > 0 and 'send_header("Content-Length", "0")' in SRC[iopt:SRC.find("end_headers()", iopt)])
streams = [m.start() for m in re.finditer(r'send_header\("Content-Type", "text/event-stream"\)', SRC)]
closed = [s for s in streams if 'send_header("Connection", "close")' in SRC[s:SRC.find("end_headers()", s)]]
chk(f"every event-stream response says it will close ({len(closed)}/{len(streams)})",
    streams and len(closed) == len(streams))

print("\n2) LIVE, ON A LOOPBACK PORT")
import server                                                            # noqa: E402

PORT = 8843
httpd = server.ThreadedHTTPServer(("127.0.0.1", PORT), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
time.sleep(0.3)
try:
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=8)
    conn.request("GET", "/")
    r = conn.getresponse()
    body = r.read()
    chk("GET / redirects with a stated length",
        r.status in (301, 302) and r.getheader("Content-Length") == "0" and body == b"",
        (r.status, r.getheaders()))
    # the keep-alive is the point: a SECOND request on the same connection must be answered
    conn.request("OPTIONS", "/api/status")
    r2 = conn.getresponse()
    body2 = r2.read()
    chk("  and the same connection answers a second request (keep-alive did not hang)",
        r2.status == 200, r2.status)
    chk("OPTIONS states a length of zero", r2.getheader("Content-Length") == "0" and body2 == b"",
        r2.getheaders())
    conn.request("GET", "/api/status")
    r3 = conn.getresponse()
    r3.read()
    chk("  and a third request on the same connection still works", r3.status == 200, r3.status)
    conn.close()

    payload = json.dumps({"message": ""}).encode("utf-8")          # the refusal path needs no Claude
    c2 = http.client.HTTPConnection("127.0.0.1", PORT, timeout=8)
    c2.request("POST", "/api/claude-chat-stream", body=payload,
               headers={"Content-Type": "application/json", "Content-Length": str(len(payload))})
    rs = c2.getresponse()
    data = rs.read()
    chk("the chat stream's refusal is an event stream that says it will close",
        rs.status == 200 and "text/event-stream" in (rs.getheader("Content-Type") or "")
        and (rs.getheader("Connection") or "").lower() == "close", rs.getheaders())
    chk("  and the client reads it to the end", b"data:" in data, data[:80])
    c2.close()
except Exception as e:                                                   # noqa: BLE001
    chk("the live probes ran", False, repr(e))
finally:
    httpd.shutdown()

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
