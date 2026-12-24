"""What the app's repeated work actually costs, measured — and an alarm if it grows.

WHY THIS IS A MEASUREMENT AND NOT A SET OF OPTIMISATIONS. A review named three inefficiencies
here. Two of them turned out to cost less than a millisecond, and the fix for one would have
risked something serious. Numbers first, changes second:

  * READING THE ENVIRONMENT re-parses a file on every call, several times per poll. That is 41
    microseconds. Caching it would risk a genuinely bad failure — the file says WHICH SITE a run
    targets, and a stale read once sent a whole verification phase at a paid account when the
    schedule said Development. Trading a real correctness hazard for forty microseconds is a bad
    trade in any direction you read it.
  * THE RUN LOG has no delta protocol and grows all run. At full size — 1,147 models and three
    thousand log lines — it is 0.68 MB, gzips to about 20 KB in 2 ms, and parses in 2 ms. Every
    two seconds. That is 0.2% of the interval, and it already answers 304 whenever the file has
    not moved. A delta protocol would add a second way to be wrong about what the screen shows,
    in exchange for nothing anybody could perceive.
  * THE CATALOGUE WRITE is the one that is genuinely large: 5.7 MB, and the lock is held across
    read, parse, mutate, serialise and write. That is the app's biggest single piece of
    server-side work and it is guarded here rather than optimised, because every way of making
    it faster costs something real — compact JSON turns a tracked file into one unreadable line
    and its diffs into noise, and an in-memory cache adds an invalidation nobody would test.

CEILINGS, NOT BENCHMARKS. Every number here is set at several times what was measured, because a
timing check tight enough to be precise is a timing check that fails when the machine is busy —
this project already had one of those, and the lesson was that a red people re-run is worse than
no red at all. These will not notice a 20% drift. They will notice a hot path becoming ten times
more expensive, which is the thing worth being told about.
"""
import gzip
import io
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


def fastest(fn, rounds=5):
    """The best of several runs. A slow round means something else had the processor; the
    fastest is the closest this machine gets to the real cost."""
    best = float("inf")
    for _ in range(rounds):
        t = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t)
    return best * 1000.0


print("1) READING THE ENVIRONMENT — called several times per status poll")
import environment_config as _env                                       # noqa: E402

per_call_us = fastest(lambda: [_env.get_active_environment_key() for _ in range(200)]) * 5.0
chk(f"the active environment costs {per_call_us:.0f} microseconds to read", per_call_us < 500,
    "measured at 41; a ceiling of 500 catches this becoming a real cost without failing on a "
    "busy laptop. Do NOT answer a regression here with a cache — see this file's header")

per_call_us = fastest(lambda: [_env.load_environments() for _ in range(200)]) * 5.0
chk(f"the environment list costs {per_call_us:.0f} microseconds to read", per_call_us < 600,
    "measured at 58")


print("\n2) THE RUN LOG THE INTERFACE DOWNLOADS EVERY TWO SECONDS")
# Built at the size a full 1,147-model run produces rather than read from disk, so the number
# means the same thing on a machine that has never run one.
_sample = {"model": "Bytedance Seedance 2.0", "status": "success", "error": None,
           "duration": 41.2, "time": "14:03:11", "generation_id": "gen_abc123def456",
           "thumbnail_url": "https://cdn.example.com/x/" + "a" * 60,
           "local_thumb": "_thumb_cache/" + "b" * 40 + ".jpg", "phase": "main"}
_full_run = {
    "results": {f"Model {i} [T2V]": dict(_sample) for i in range(1147)},
    "log_lines": [f"[14:0{i % 10}:11] OK Model {i} . 41.2s" for i in range(3000)],
    "phase": "main", "start_time": "2026-08-15T14:00:00",
    "model_types": {f"Model {i} [T2V]": "T2V" for i in range(1147)},
    "costs": {f"Model {i} [T2V]": {"estimated": 120} for i in range(1147)},
}
_raw = json.dumps(_full_run, indent=2).encode("utf-8")
_mb = len(_raw) / 1024 / 1024

gz_ms = fastest(lambda: gzip.compress(_raw, 6))
parse_ms = fastest(lambda: json.loads(_raw))
wire_kb = len(gzip.compress(_raw, 6)) / 1024

chk(f"a full run's log is {_mb:.2f} MB and gzips to {wire_kb:.0f} KB", wire_kb < 200,
    "this is what makes a delta protocol unnecessary — repetitive JSON compresses to almost "
    "nothing, so the wire cost of sending the whole thing is already tiny")
chk(f"  compressing it takes {gz_ms:.0f} ms", gz_ms < 60,
    "measured at 2; the server pays this once per poll")
chk(f"  parsing it takes {parse_ms:.0f} ms", parse_ms < 60,
    "measured at 2; the browser pays this on the thread that draws")
chk(f"  so a poll during a full run costs about {gz_ms + parse_ms:.0f} ms of the 2000 available",
    (gz_ms + parse_ms) < 120)

# ...and the endpoint really does answer 304, which is what covers the long stretches — the
# confirmation drain, a finished run left on screen, hours in the tray — where nothing changes.
#
# ASKED OF A RUNNING SERVER, not of the source. Reading the file for the word "ETag" proves
# somebody typed it; only a second request can show the header is right, the comparison works,
# and the body is genuinely withheld. That distinction is most of what was wrong with this
# project's older checks.
import shutil                                                           # noqa: E402
import socket                                                           # noqa: E402
import subprocess                                                       # noqa: E402
import tempfile                                                         # noqa: E402
import urllib.error                                                     # noqa: E402
import urllib.request                                                   # noqa: E402

_sandbox = tempfile.mkdtemp(prefix="otoy_hot_")
io.open(os.path.join(_sandbox, "run_log.json"), "w", encoding="utf-8").write(
    json.dumps(_full_run))
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    _port = _s.getsockname()[1]
_proc = subprocess.Popen(
    [sys.executable, "-X", "utf8", os.path.join(BASE, "server.py"), "--no-browser"],
    cwd=BASE, env=dict(os.environ, OTOY_PORT=str(_port), OTOY_BASE_DIR=_sandbox,
                       OTOY_NO_TASK_SYNC="1", PYTHONUTF8="1"),
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    _deadline = time.time() + 45
    while time.time() < _deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{_port}/api/status", timeout=2).read()
            break
        except (urllib.error.URLError, OSError):
            time.sleep(0.25)

    _url = f"http://127.0.0.1:{_port}/run_log.json"
    _req = urllib.request.Request(_url, headers={"Accept-Encoding": "gzip"})
    with urllib.request.urlopen(_req, timeout=20) as _r:
        _first_bytes = len(_r.read())
        _etag = _r.headers.get("ETag")
        _enc = _r.headers.get("Content-Encoding")
    chk(f"the run log comes back compressed ({_first_bytes / 1024:.0f} KB on the wire)",
        _enc == "gzip" and _first_bytes < 200 * 1024,
        f"Content-Encoding was {_enc!r}")
    chk("  with an ETag to ask about next time", bool(_etag), "no ETag header")

    # The same request again, quoting the tag — the poll's normal case.
    _again = urllib.request.Request(_url, headers={"If-None-Match": _etag or "",
                                                   "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(_again, timeout=20) as _r2:
            _code, _len = _r2.status, len(_r2.read())
    except urllib.error.HTTPError as _e:
        _code, _len = _e.code, len(_e.read() or b"")
    chk(f"an unchanged run log answers 304 with no body ({_code}, {_len} bytes)",
        _code == 304 and _len == 0,
        "without this the whole file goes out every two seconds even while nothing is happening")

    # And a CHANGED file must not answer 304 — a cache that never expires would freeze the
    # dashboard on the last run, which is a far worse bug than sending too many bytes.
    time.sleep(0.05)
    _full_run["phase"] = "draining"
    io.open(os.path.join(_sandbox, "run_log.json"), "w", encoding="utf-8").write(
        json.dumps(_full_run))
    _third = urllib.request.Request(_url, headers={"If-None-Match": _etag or ""})
    try:
        with urllib.request.urlopen(_third, timeout=20) as _r3:
            _code3, _body3 = _r3.status, _r3.read()
    except urllib.error.HTTPError as _e3:
        # A 304 arrives here as an error, and this branch is the difference between this check
        # FAILING and this file CRASHING. Found by mutation: with an ETag hard-coded to a
        # constant — the shape that freezes the dashboard on a finished run — the unguarded
        # version threw, printed no failure line, and read as a pass to anything scanning output.
        _code3, _body3 = _e3.code, (_e3.read() or b"")
    chk(f"but a changed one is sent in full ({_code3})",
        _code3 == 200 and b"draining" in _body3,
        "a 304 here would freeze the dashboard on a finished run — the ETag must follow the "
        "file's modification time and size, not be a constant")
finally:
    _proc.terminate()
    try:
        _proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        _proc.kill()
    shutil.rmtree(_sandbox, ignore_errors=True)


print("\n3) THE CATALOGUE WRITE — the biggest piece of work the server does")
_cat = os.path.join(BASE, "models_discovered.json")
if not os.path.exists(_cat):
    print("  (skipped one section: no catalogue on this machine to measure)")
else:
    size_mb = os.path.getsize(_cat) / 1024 / 1024
    read_ms = fastest(lambda: json.load(io.open(_cat, encoding="utf-8")), rounds=3)
    _data = json.load(io.open(_cat, encoding="utf-8"))
    write_ms = fastest(lambda: json.dumps(_data, indent=2, ensure_ascii=False), rounds=3)
    total = read_ms + write_ms
    chk(f"the catalogue is {size_mb:.1f} MB, and a queue change holds the lock for about "
        f"{total:.0f} ms", total < 600,
        f"read {read_ms:.0f} ms + serialise {write_ms:.0f} ms. Measured at 120 together. This is "
        f"the one worth watching: everything else that needs the catalogue waits behind it")
    # The batching in the interface is what keeps the FREQUENCY down, and it is checked
    # separately — see test_queueing_is_one_write. Named here so the two are known to be a pair:
    # this measures the cost of one write, that one measures how many writes a burst costs.
    chk("  and the interface still batches bursts so this is paid rarely",
        os.path.exists(os.path.join(BASE, "tests", "test_queueing_is_one_write.py")),
        "the cost above is only acceptable because a burst of clicks does not pay it per click")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
