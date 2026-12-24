"""Eight small things that were not swept — each driven, none taken on trust.

Each is minor on its own; together they are the residue of the last section-A bundle, and every one
had the same shape: a sibling of a rule the project already keeps, sitting on a branch the sweep
that made the rule never reached.

  (3)  a success confirmed WITHOUT a browser looked for its picture with page=None — the lookup
       raised inside, was swallowed, and twelve backoffs slept 159 s per success recording nothing;
  (5)  pid_is_alive raised off Windows (ctypes.windll) instead of answering;
  (8)  a --dry-run that gave up waiting for the lock posted to the team's real Slack;
  (9)  a --dry-run returned before the restore block: environment switched, queue rewritten;
  (10) a paused schedule's task was removed twice, the second logged as a failure;
  (11) run_scheduled ignored OTOY_BASE_DIR while every module it talks to honours it;
  (12) tidying an interrupted run cleared its results but not its thumbnail cache;
  (13) every result-card click inserted BASE_DIR into sys.path again;
  and the queue command's sentence said "Added 3 3 …".
"""
import asyncio
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types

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


def src(name):
    return io.open(os.path.join(BASE, name), encoding="utf-8").read()


# ── (3) the picture lookup without a page ───────────────────────────────────────────────
print("(3) A SUCCESS CONFIRMED WITHOUT A BROWSER STILL GETS ITS PICTURE")
import oa_dashboard as dash                                              # noqa: E402
import oa_watcher as w                                                   # noqa: E402

RECORD = {"data": [{"id": "g1", "meta": {"generation_history": {"queue_id": "job_1"},
                                         "thumbnail_url": "https://cdn/thumb.png"}}]}
asked = []


async def _stub_fetch(path):
    asked.append(path)
    return RECORD


link, thumb = asyncio.run(dash._fetch_generation_result_url(None, "Probe", queue_id="job_1", fetch=_stub_fetch))
chk("with no page, the lookup asks the fetcher it was handed and finds the record",
    thumb == "https://cdn/thumb.png" and link and len(asked) == 1, (link, thumb, asked))
link2, thumb2 = asyncio.run(dash._fetch_generation_result_url(None, "Probe", queue_id="job_1"))
chk("  with no page and no fetcher it answers (None, None) at once rather than raising",
    (link2, thumb2) == (None, None))
WSRC = src("oa_watcher.py")
calls = re.findall(r"_fetch_generation_result_url\(watcher_page, search_name,[^)]*\)", WSRC, flags=re.S)
chk(f"  every lookup the watcher makes hands over its plain-HTTP fetch ({len(calls)} calls)",
    calls and all("fetch=_site_json_without_a_page" in c for c in calls), [c[-60:] for c in calls])

# ── (5) pid_is_alive off Windows ─────────────────────────────────────────────────────────
print("\n(5) A PROCESS CHECK THAT CANNOT ASK ANSWERS 'ALIVE', NEVER RAISES")
import environment_config as env_cfg                                     # noqa: E402
_real_ctypes = env_cfg.ctypes
try:
    env_cfg.ctypes = types.SimpleNamespace()          # no windll, as off Windows
    try:
        answer = env_cfg.pid_is_alive(os.getpid())
    except Exception as e:                                               # noqa: BLE001
        answer = f"RAISED {e!r}"
    chk("without ctypes.windll, pid_is_alive answers True (never guess dead)", answer is True, answer)
finally:
    env_cfg.ctypes = _real_ctypes

# ── (8) (9) (11) the scheduled runner ────────────────────────────────────────────────────
print("\n(8) A DRY RUN THAT GIVES UP WAITING NEVER POSTS")
import run_scheduled as rs                                               # noqa: E402
import slack_notify                                                      # noqa: E402
posted = []
_real_post, _real_busy, _real_wait, _real_poll = (slack_notify.post_message, rs.server._busy_reason,
                                                   rs.WAIT_FOR_LOCK_SECONDS, rs.LOCK_POLL_SECONDS)
try:
    slack_notify.post_message = lambda *a, **k: posted.append(a[0] if a else k)
    rs.server._busy_reason = lambda: "another run"
    rs.WAIT_FOR_LOCK_SECONDS, rs.LOCK_POLL_SECONDS = 0, 0
    lines = []
    got = rs._wait_for_the_lock(os.path.join(tempfile.gettempdir(), "otoy_probe.flag"), "Probe", lines.append,
                                dry_run=True)
    chk("the wait gives up and returns 0", got == 0, got)
    chk("  and posts NOTHING to Slack on a dry run", posted == [], posted)
    chk("  but says so in the log", any("dry run" in ln.lower() for ln in lines), lines)
    got = rs._wait_for_the_lock(os.path.join(tempfile.gettempdir(), "otoy_probe.flag"), "Probe", lines.append)
    chk("a real run that gives up still posts the skip", len(posted) == 1, posted)
finally:
    slack_notify.post_message, rs.server._busy_reason = _real_post, _real_busy
    rs.WAIT_FOR_LOCK_SECONDS, rs.LOCK_POLL_SECONDS = _real_wait, _real_poll

print("\n(9) (11) ON THE SOURCE: THE DRY RUN PUTS THINGS BACK; BASE_DIR HONOURS OTOY_BASE_DIR")
RS = src("run_scheduled.py")
dry = RS[RS.index('if args.dry_run:\n                log("DRY RUN'):]
dry = dry[:dry.index("return 0")]
chk("the dry-run branch restores the queue before returning", "sync_queue_to_run(prev_queue" in dry)
chk("  and the environment", "set_active_environment_key(prev_env" in dry)
chk("run_scheduled's BASE_DIR honours OTOY_BASE_DIR", 'BASE_DIR = os.environ.get("OTOY_BASE_DIR") or' in RS)

# ── (10) one removal per paused schedule ─────────────────────────────────────────────────
print("\n(10) A PAUSED SCHEDULE'S TASK IS REMOVED ONCE")
import schedule_tasks as st                                              # noqa: E402
ST = src("schedule_tasks.py")
# The first loop (`elif sid in existing: remove(sid)`) is the one removal; the second pass over
# `existing` that removed the same task again is gone, so its loop header must not exist at all.
chk("no second pass removes what the first already removed",
    "for sid in existing:" not in ST and ST.count("ok, msg = remove(sid)") == 1,
    ST.count("ok, msg = remove(sid)"))

# ── (12) tidy clears the thumbnails too ──────────────────────────────────────────────────
print("\n(12) TIDYING AN INTERRUPTED RUN CLEARS ITS THUMBNAILS TOO")
import server_runlog                                                     # noqa: E402
wiped = []
# Patched where the NAME IS LOOKED UP. server_runlog binds _wipe_thumb_cache at import since the
# D4 hoist (2026-09-10); patching server_scan's copy would leave the bound name untouched.
_real_wipe = server_runlog._wipe_thumb_cache
tmp = tempfile.mkdtemp(prefix="otoy_tidy_")
try:
    server_runlog._wipe_thumb_cache = lambda why="": wiped.append(why)
    log = os.path.join(tmp, "run_log.json")
    io.open(log, "w", encoding="utf-8").write(json.dumps({"results": {"Probe": {"status": "running"}}}))
    stuck = server_runlog.tidy_interrupted_run(log)
    chk("a run stuck at 'running' is cleared", stuck == ["Probe"] and not os.path.exists(log), (stuck, os.path.exists(log)))
    chk("  and the thumbnail cache is wiped with it", len(wiped) == 1, wiped)
    io.open(log, "w", encoding="utf-8").write(json.dumps({"results": {"Probe": {"status": "success"}}}))
    server_runlog.tidy_interrupted_run(log)
    chk("  a healthy log wipes nothing", len(wiped) == 1 and os.path.exists(log), wiped)
finally:
    server_runlog._wipe_thumb_cache = _real_wipe
    shutil.rmtree(tmp, ignore_errors=True)

# ── (13) sys.path grows once ─────────────────────────────────────────────────────────────
print("\n(13) ON THE SOURCE: SYS.PATH GROWS ONCE, NOT PER CLICK")
SV = src("server.py")
bare = re.findall(r"\n(\s*)sys\.path\.insert\(0, _state\.BASE_DIR\)", SV)
guarded = re.findall(r"if _state\.BASE_DIR not in sys\.path:\s*\n\s*sys\.path\.insert\(0, _state\.BASE_DIR\)", SV)
chk("every sys.path.insert of BASE_DIR in server.py is guarded", len(bare) == len(guarded) and len(guarded) >= 2,
    (len(bare), len(guarded)))

# ── the sentence counts once ─────────────────────────────────────────────────────────────
print("\nAND THE QUEUE COMMAND'S SENTENCE COUNTS ONCE")
import server                                                            # noqa: E402
h = server.Handler.__new__(server.Handler)
models = [{"name": f"P{i} [T2V]", "type": "T2V", "active": False} for i in range(5)]
did, new_active = h._apply_command_plan({"action": "add", "type": "T2V", "count": 3}, models)
chk("the sentence names the count once", not re.search(r"\b(\d+) \1\b", did), did)
chk("  and three were queued", len(new_active) == 3, new_active)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
