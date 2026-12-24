"""A poll that never changes should stop costing anything, and must never answer stale.

/api/model-costs is fetched every five seconds for as long as the app is open, and the values
behind it only move when a run finishes. On an eight-hour run that is roughly six thousand reads,
parses and re-serialisations of the whole cache to say the same thing each time. The browser side
already dropped the unchanged answer — the hook keeps the last raw response and ignores a repeat
— but that comparison happens after all the work, so it fixed the re-rendering and none of the
cost.

An ETag moves the comparison to the end that can act on it: the file's own modification time and
size answer "has this changed?" without opening it.

WHAT MAKES THIS WORTH A SUITE OF ITS OWN. A conditional response is the one optimisation whose
failure mode is silence. Get it wrong and the app shows yesterday's numbers with no error
anywhere, and every one of the ways to get it wrong looks fine in a diff:

  * a 304 that carries a body (works in one client, hangs another)
  * a tag built from the path rather than the contents, so it never changes
  * a tag that ignores the environment, so switching between dev and prod — different files at
    the same path — reports "not changed" across a switch that changed everything
  * an ETag with no Cache-Control, which lets a browser reuse the body WITHOUT asking

So this drives the real server over a real socket and asks each of those directly.
"""
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


import server  # noqa: E402
# server_state is where the path lives now, and it is the ONLY place: two modules read it,
# so rebinding one module's copy would leave the other pointed at the real run log — which
# is the shape of a test that passes while asserting against live data.
import server_state
# The catalogue's routes live in their own module now, and a function reads its own
# module's globals — so the costs-file path has to be redirected where it is READ.
import server_routes_models
import environment_config as env_cfg  # noqa: E402

# A PORT NOBODY ELSE IS ON. The app itself serves on 8765 and is very often running while this
# suite is — killing or colliding with it is the one thing this must not do.
PORT = 8837
SANDBOX = tempfile.mkdtemp(prefix="otoy_etag_")
COSTS = os.path.join(SANDBOX, "model_costs.json")


def _write(costs):
    with io.open(COSTS, "w", encoding="utf-8") as fh:
        json.dump(costs, fh)
    # Timestamps are the tag's raw material, and Windows' file clock is coarse enough that two
    # writes in the same millisecond can share one. Nudging it forward removes that flake
    # without weakening what is being asked.
    st = os.stat(COSTS)
    os.utime(COSTS, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000))


_write({"Some Model [T2V]": {"estimated": 12, "duration": 30}})
_real_costs_file = server_routes_models._model_costs_file
server_routes_models._model_costs_file = lambda *a, **k: COSTS

httpd = server.ThreadedHTTPServer(("127.0.0.1", PORT), server.Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
time.sleep(0.3)


def get(headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    try:
        conn.request("GET", "/api/model-costs", headers=headers or {})
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read()
    finally:
        conn.close()


try:
    print("1) THE FIRST ASK GETS THE ANSWER, AND A WAY TO ASK AGAIN CHEAPLY")
    status, headers, body = get()
    chk(f"the endpoint answers ({status})", status == 200, str(status))
    chk("it hands back the costs", json.loads(body).get("Some Model [T2V]", {}).get("estimated") == 12,
        body[:120])
    tag = headers.get("ETag")
    chk("with an ETag to quote back", bool(tag), str(headers))
    chk("and Cache-Control: no-cache, so the browser always asks before reusing it",
        headers.get("Cache-Control") == "no-cache",
        f"{headers.get('Cache-Control')!r} — an ETag with no freshness rule falls into heuristic "
        f"caching, where a poll can be served a stale body without a question being asked")

    print("\n2) ASKING AGAIN WITH THAT TAG COSTS A HEADER")
    status2, headers2, _body2 = get({"If-None-Match": tag})
    chk("unchanged data answers 304, not 200", status2 == 304, str(status2))
    chk("  and repeats the tag, so the next ask can be conditional too",
        headers2.get("ETag") == tag, str(headers2.get("ETag")))

    # ASKED OF THE HANDLER, NOT OF A CLIENT — because neither a client nor a socket can answer
    # this. http.client cannot: the spec says a 304 has no body, so it never looks for one and
    # returns b"" whether or not bytes were sent. A raw socket could not either, and that attempt
    # is worth recording: two requests down one connection read back ZERO bytes, so the check
    # passed identically with and without a body — a probe that cannot fail, which is worse than
    # no probe, because it reports coverage.
    #
    # The property is simply "this method writes nothing", so ask it that. The real method is
    # called against a stand-in that records every write; anything at all in the buffer is the
    # defect. Those bytes stay in the socket and the NEXT reply on a kept-alive connection begins
    # with someone else's leftovers.
    class _Recorder:
        def __init__(self):
            self.wrote = b""
            self.headers = {"If-None-Match": tag}
            self.sent = []

        def write(self, b):
            self.wrote += b

        def send_response(self, code):
            self.sent.append(code)

        def send_header(self, *a):
            pass

        def end_headers(self):
            pass

        def _cors_origin(self):
            return "*"

    rec = _Recorder()
    rec.wfile = rec
    answered = server.Handler._answered_not_modified(rec, tag)
    chk("  a matching tag really is answered as not-modified", answered is True and rec.sent == [304],
        f"answered={answered} sent={rec.sent}")
    chk("  and sends NO body — leftover bytes desync the next reply on the connection",
        rec.wrote == b"", f"{rec.wrote[:60]!r} — a 304 must be headers and nothing else")

    stale = _Recorder()
    stale.wfile = stale
    stale.headers = {"If-None-Match": '"something else"'}
    chk("  a tag that does not match is not answered at all",
        server.Handler._answered_not_modified(stale, tag) is False and not stale.sent,
        f"sent={stale.sent} — the caller would then send a second response")

    print("\n3) A CHANGE IS NOT MISSED — the failure mode that has no error message")
    _write({"Some Model [T2V]": {"estimated": 99, "duration": 30}})
    status3, headers3, body3 = get({"If-None-Match": tag})
    chk("changed data answers 200 again", status3 == 200, str(status3))
    chk("  with the NEW value", json.loads(body3).get("Some Model [T2V]", {}).get("estimated") == 99,
        body3[:120])
    chk("  and a different tag", headers3.get("ETag") != tag,
        f"{headers3.get('ETag')} — a tag that does not move means the app never sees an update")

    print("\n4) A TAG FROM ANOTHER ENVIRONMENT IS NOT ACCEPTED")
    # The per-environment caches live at the same path; the file is swapped when the environment
    # is. A tag built from timestamp and size alone would say "not changed" across a switch that
    # changed every number on the screen — the reason the environment key is in the tag.
    tag_now = headers3.get("ETag")
    other = "prod" if env_cfg.get_active_environment_key() != "prod" else "dev"
    forged = tag_now.replace(env_cfg.get_active_environment_key(), other)
    status4, _h4, body4 = get({"If-None-Match": forged})
    chk("a tag naming a different environment gets the full answer",
        status4 == 200 and body4 != b"",
        f"{status4} — the environment is not part of the tag, so a switch can serve the "
        f"previous environment's costs")

    print("\n5) A MISSING FILE IS NOT AN ERROR, AND IS NOT CACHED AS ONE")
    os.remove(COSTS)
    status5, headers5, body5 = get()
    chk("no cache file yet still answers", status5 == 200, str(status5))
    chk("  with an empty set rather than an error", json.loads(body5) == {}, body5[:80])
    chk("  and no ETag, because there is nothing to tag",
        not headers5.get("ETag"),
        "tagging 'the file does not exist' would make the first real save invisible")
    _write({"Some Model [T2V]": {"estimated": 12}})   # section 5 removed it
    print("\n6) ONE CONNECTION, MANY POLLS")
    # THE SERVER WAS HTTP/1.0, so it closed the socket after every reply. This app polls itself
    # several times a second for hours with a thread per request behind it, which is tens of
    # thousands of TCP handshakes and thread spawns per overnight run — most of them to deliver
    # a body the ETag machinery has already decided not to send.
    #
    # KEEP-ALIVE IS ONLY SAFE WHILE EVERY RESPONSE DECLARES ITS LENGTH. Without one the client
    # cannot tell where a reply ends, so it reads the NEXT reply as the tail of this one and the
    # connection desynchronises — the failure looks like corrupted data rather than a protocol
    # mistake, and it only appears on the second request, which is why a single-request test
    # would never see it.
    #
    # So this makes four requests down one socket and checks each answer arrives whole and in
    # order. A stray byte anywhere shifts everything after it.
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    try:
        seen, etag = [], None
        for _ in range(4):
            conn.request("GET", "/api/model-costs",
                         headers={"If-None-Match": etag} if etag else {})
            resp = conn.getresponse()
            payload = resp.read()
            etag = resp.getheader("ETag") or etag
            seen.append((resp.version, resp.status, len(payload)))
        chk("every reply is HTTP/1.1", all(v == 11 for v, _s, _n in seen), seen)
        chk("  the first carries the costs and the rest are 304s",
            seen[0][1] == 200 and seen[0][2] > 0
            and all(st == 304 and n == 0 for _v, st, n in seen[1:]), seen)
        chk("  and nothing desynchronised across the four", len(seen) == 4, seen)
    finally:
        conn.close()

    print("\n7) THE BIGGEST FILE THE APP SERVES")
    # /run_log.json had no owner. It fell through to the static handler, which stamps cache
    # headers only on .html and .js — so the file the interface polls every two seconds, reaching
    # about 1.9 MB on a full run, was sent whole every time, uncompressed, with no ETag.
    #
    # Two different wins at two different times, and both are checked. The ETag covers the quiet
    # stretches — the confirmation drain, a finished run left on screen, the hours in the tray —
    # where nothing changes and the answer becomes a header. Compression covers everything else,
    # because this is repetitive JSON whether or not it moved.
    _rl = tempfile.mkdtemp(prefix="otoy_runlog_")
    _rl_path = os.path.join(_rl, "run_log.json")
    _real_rl = server_state._RUN_LOG
    server_state._RUN_LOG = _rl_path
    try:
        payload = {"results": {f"Model {i}": {"status": "success", "duration": 12.5,
                                              "error": None} for i in range(200)}}
        with io.open(_rl_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)

        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        try:
            conn.request("GET", "/run_log.json", headers={"Accept-Encoding": "gzip"})
            r = conn.getresponse()
            body, tag = r.read(), r.getheader("ETag")
            enc, raw_size = r.getheader("Content-Encoding"), os.path.getsize(_rl_path)
            chk(f"the run log is served ({r.status})", r.status == 200, str(r.status))
            chk("  with an ETag", bool(tag), str(dict(r.getheaders())))
            chk("  and Cache-Control: no-cache, so a NEW run is never read from a cached old one",
                r.getheader("Cache-Control") == "no-cache", r.getheader("Cache-Control"))
            chk(f"  compressed ({len(body)} bytes from {raw_size})",
                enc == "gzip" and len(body) < raw_size / 2,
                f"encoding={enc!r} {len(body)}/{raw_size} — repetitive JSON should compress hard")

            conn.request("GET", "/run_log.json", headers={"If-None-Match": tag})
            r2 = conn.getresponse()
            b2 = r2.read()
            chk("an unchanged poll costs a header, not a megabyte",
                r2.status == 304 and b2 == b"", f"{r2.status} {len(b2)} bytes")

            # AND A CHANGE IS NOT MISSED — the failure mode with no error message.
            payload["results"]["Model 0"]["status"] = "failed"
            with io.open(_rl_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
            _st = os.stat(_rl_path)
            os.utime(_rl_path, ns=(_st.st_atime_ns, _st.st_mtime_ns + 2_000_000))
            conn.request("GET", "/run_log.json", headers={"If-None-Match": tag})
            r3 = conn.getresponse()
            b3 = r3.read()
            chk("a changed run log answers 200 again", r3.status == 200, str(r3.status))
            chk("  with a different tag", r3.getheader("ETag") != tag, r3.getheader("ETag"))
            chk("  and the new content", b"failed" in b3, b3[:80])
        finally:
            conn.close()

        # NO RUN YET IS NOT AN ERROR. On a fresh install this file does not exist, and the hook
        # treats 404 as "nothing to show" rather than as a failure.
        os.remove(_rl_path)
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        try:
            conn.request("GET", "/run_log.json")
            r4 = conn.getresponse()
            r4.read()
            chk("a missing run log answers 404, not an error", r4.status == 404, str(r4.status))
        finally:
            conn.close()
    finally:
        server_state._RUN_LOG = _real_rl
        shutil.rmtree(_rl, ignore_errors=True)

    print("\n8) THE STATIC CACHE POLICY POINTS THE RIGHT WAY")
    # IT WAS BACKWARDS, and it cost the most on the file it tried hardest to protect. `no-store`
    # was stamped on every .js — including the bundle, which Vite names by the hash of its own
    # contents. A content-hashed filename cannot go stale: change the contents and the name
    # changes. So `no-store` forced a full ~400 KB re-download on every launch, with no 304 even
    # possible, to guarantee a freshness the filename already guaranteed.
    #
    # index.html is the opposite case and must never be cached hard: it is the file that NAMES
    # the current bundle, so a stale copy pins the app to an old build. That is the shape of the
    # "the app showed yesterday's interface" bug this project has already had.
    _assets = os.path.join(BASE, "_ui", "assets")
    _hashed = None
    if os.path.isdir(_assets):
        _hashed = next((f for f in sorted(os.listdir(_assets)) if f.endswith(".js")), None)
    if not _hashed:
        chk("a built bundle was found to check", False,
            "no _ui/assets/*.js — run build.bat; this check cannot answer without one")
    else:
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        try:
            conn.request("GET", f"/_ui/assets/{_hashed}")
            ra = conn.getresponse()
            ra.read()
            cc = ra.getheader("Cache-Control") or ""
            chk(f"the hashed bundle is cacheable ({_hashed[:28]}…)",
                "immutable" in cc and "no-store" not in cc,
                f"{cc!r} — its name IS its version; no-store re-downloads it every launch")
            conn.request("GET", "/_ui/index.html")
            rh = conn.getresponse()
            rh.read()
            hc = rh.getheader("Cache-Control") or ""
            chk("  and index.html is always revalidated",
                "no-cache" in hc or "no-store" in hc,
                f"{hc!r} — a stale index.html pins the app to an old bundle")
        finally:
            conn.close()

    print("\n9) A BIG BODY LEAVES COMPRESSED WHEN ASKED; A SMALL ONE AND A 304 DO NOT (B32)")
    # The run log had its own gzip; every other answer went out raw, including this endpoint's
    # ~480 KB cost cache and the 185 KB catalogue, on every change. Below 4 KB the encoding header
    # outweighs the saving, so the ~150-byte status answers stay as they were.
    import gzip as _gz                                                    # noqa: E402
    _write({f"Model {i} [T2V]": {"estimated": i, "duration": 30 + i} for i in range(300)})
    s9, h9, b9 = get({"Accept-Encoding": "gzip"})
    chk(f"a {len(b9):,}-byte answer to a client that accepts gzip is gzipped",
        s9 == 200 and h9.get("Content-Encoding") == "gzip", str(h9))
    chk("  and it round-trips", json.loads(_gz.decompress(b9)).get("Model 7 [T2V]", {}).get("estimated") == 7)
    chk("  with a Content-Length that is the compressed length", h9.get("Content-Length") == str(len(b9)),
        (h9.get("Content-Length"), len(b9)))
    s9b, h9b, b9b = get()
    chk("a client that did not ask gets it plain", s9b == 200 and not h9b.get("Content-Encoding")
        and json.loads(b9b).get("Model 7 [T2V]", {}).get("estimated") == 7, str(h9b))
    s9c, h9c, b9c = get({"Accept-Encoding": "gzip", "If-None-Match": h9.get("ETag")})
    chk("  and a 304 carries no body and no encoding", s9c == 304 and b9c == b"" and not h9c.get("Content-Encoding"),
        (s9c, len(b9c), h9c.get("Content-Encoding")))
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    try:
        conn.request("GET", "/api/status", headers={"Accept-Encoding": "gzip"})
        rs = conn.getresponse()
        bs = rs.read()
        chk(f"a small answer ({len(bs)} bytes) is left alone even when gzip is accepted",
            rs.status == 200 and not rs.getheader("Content-Encoding"), rs.getheader("Content-Encoding"))
    finally:
        conn.close()

    print("\n10) A CARD CLICK SEEDS THE POLL CACHE (B34)")
    # After the routes write the catalogue, the very next poll parsed all ~1,200 models again because
    # the file's (mtime, size) key had moved. The routes hold the dict the file was made from, so its
    # trimmed form is seeded under the stat of the file just written; the poll pays a stat.
    import builtins                                                        # noqa: E402
    _cat_dir = tempfile.mkdtemp(prefix="otoy_seed_")
    _cat = os.path.join(_cat_dir, "models_discovered_dev.json")
    _data = {"last_scan": "x", "models": [{"name": f"M{i}", "type": "T2I", "active": False,
                                            "profile": "generic", "widgets": [i] * 50} for i in range(40)]}
    server_routes_models._catalog_cache.clear()
    _opens = [0]
    _real_open = builtins.open

    def _spy_open(file, *a, **k):
        if str(file) == _cat and "w" not in str(a[0] if a else k.get("mode", "")):
            _opens[0] += 1
        return _real_open(file, *a, **k)
    try:
        _data["models"][3]["active"] = True
        _written = server_routes_models._write_catalogue(_cat, _data)
        chk("the writer hands back the stat of the file it wrote", hasattr(_written, "st_mtime_ns"), repr(_written)[:60])
        builtins.open = _spy_open
        try:
            _body, _tag = server_routes_models._catalog_for_ui(_cat)
        finally:
            builtins.open = _real_open
        chk("the poll after a click opens the file zero times", _opens[0] == 0, f"{_opens[0]} open(s) - the seed missed")
        chk("  and its body is the click", any(m.get("name") == "M3" and m.get("active") for m in _body["models"])
            and not any("widgets" in m for m in _body["models"]), str(_body)[:80])
        chk("  under a tag from the file's own stat", _tag and str(os.stat(_cat).st_size) in _tag, _tag)
        # ANOTHER PROCESS WRITES IN BETWEEN: the seed's key no longer matches, so the poll parses -
        # the safe way to be wrong (A23: a poll never keeps a stale body).
        time.sleep(0.02)
        io.open(_cat, "w", encoding="utf-8").write(json.dumps({"last_scan": "y", "models": []}))
        _st2 = os.stat(_cat)
        os.utime(_cat, ns=(_st2.st_atime_ns, _st2.st_mtime_ns + 5_000_000))
        _opens[0] = 0
        builtins.open = _spy_open
        try:
            _body2, _tag2 = server_routes_models._catalog_for_ui(_cat)
        finally:
            builtins.open = _real_open
        chk("a file rewritten by someone else is parsed again, not served from the seed",
            _opens[0] == 1 and _body2["models"] == [] and _tag2 != _tag, (_opens[0], len(_body2["models"])))
    finally:
        builtins.open = _real_open
        server_routes_models._catalog_cache.clear()
        shutil.rmtree(_cat_dir, ignore_errors=True)

finally:
    server_routes_models._model_costs_file = _real_costs_file
    httpd.shutdown()
    httpd.server_close()
    shutil.rmtree(SANDBOX, ignore_errors=True)


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
