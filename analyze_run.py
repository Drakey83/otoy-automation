"""Read a run's logs and say where the time actually went.

    python -X utf8 analyze_run.py              the current/most recent run
    python -X utf8 analyze_run.py --model NAME one model's full timeline
    python -X utf8 analyze_run.py --stalls     just the dead air, longest first

WHY THIS EXISTS, and it is worth being blunt about it. Asked for directly:

    "you need to build some log finding or verification tool that allows you to see what is
     going on better than you are now so you can get to the bottom of this"

Every wrong answer about this app's speed came from reading the logs by hand and sampling the
wrong part of them. Twice in one evening:

  * "the 27 seconds is all form-filling" — measured as the gap between two timestamps, which
    includes standing still. Corrected by someone who had simply watched the screen.
  * "the could-not-click-Create failures have stopped" — counted over the last 400 lines of a
    3,635-line log. There were 33.

Both were avoidable. Neither needed cleverness — they needed the whole file, counted properly,
which is a thing a script does perfectly and a person skimming does not. So: no sampling, no
windows, no eyeballing. It reads everything and it counts.

WHAT IT REPORTS
  1. Throughput — submitted, confirmed, failed, and how many generations were actually in
     flight over time. In-flight is the number that matters and the one no log states outright.
  2. Where the time went, per stage, if the run recorded timings (see oa_timing).
  3. Stalls — every stretch where nothing was submitted, longest first, with what the app was
     printing at the time. This is the "sitting idle doing nothing" made countable.
  4. Failures, split into OURS versus the SITE's, because they need completely different
     responses and mixing them is how a site outage gets read as a broken tool.
  5. Loops — the same action repeating on one model, which is what a self-correcting check
     fighting itself looks like from outside.

It is read-only and safe to run mid-run.
"""
import collections
import io
import json
import os
import re
import sys

# The installed app writes to LOCALAPPDATA; a dev run writes beside the source.
CANDIDATE_LOGS = [
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "OTOY Automation", "logs", "console_log.txt"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "console_log.txt"),
]
CANDIDATE_RUNLOGS = [
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation", "run_log.json"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "run_log.json"),
]

# Errors that are the SITE or the MODEL refusing what we sent. These are real results the web
# team wants; they are not defects in the automation and must not be counted as such. Anything
# not matching is treated as ours, which is the safe direction to be wrong in.
SITE_SIDE = re.compile(
    r"isn't a valid|couldn't find a clear subject|exclusive to .*subscribers|"
    r"please choose an|unnecessary det|too long or too high resolution|"
    r"needs to be at least|please include at least|choose an avatar|"
    r"couldn't access the file|unsupported|invalid|not supported|"
    r"trouble processing|high demand|temporarily unavailable|service unavailable", re.I)

STAMP = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\] (.*)")


def secs(h, m, s):
    return int(h) * 3600 + int(m) * 60 + int(s)


def find(paths):
    for p in paths:
        if p and os.path.exists(p):
            return p
    return None


def load():
    log = find(CANDIDATE_LOGS)
    if not log:
        print("No console log found. Looked in:")
        for p in CANDIDATE_LOGS:
            print(f"  {p}")
        sys.exit(1)
    lines = io.open(log, encoding="utf-8", errors="replace").read().split("\n")
    run = {}
    rp = find(CANDIDATE_RUNLOGS)
    if rp:
        try:
            run = json.load(io.open(rp, encoding="utf-8"))
        except Exception:
            run = {}
    return log, lines, run


def events(lines):
    """Every timestamped line, plus the untimestamped lines that followed it."""
    out = []
    for i, ln in enumerate(lines):
        m = STAMP.match(ln)
        if m:
            out.append({"t": secs(*m.groups()[:3]), "text": m.group(4), "i": i})
    for k, e in enumerate(out):
        nxt = out[k + 1]["i"] if k + 1 < len(out) else len(lines)
        e["after"] = [x.strip() for x in lines[e["i"] + 1:nxt] if x.strip()]
    return out


def main():
    args = sys.argv[1:]
    log_path, lines, run = load()
    ev = events(lines)
    if not ev:
        print("The log has no timestamped lines yet — nothing to measure.")
        return 0

    span = ev[-1]["t"] - ev[0]["t"]
    starts = [e for e in ev if e["text"].startswith("→")]
    oks = [e for e in ev if e["text"].startswith("OK")]
    fails = [e for e in ev if e["text"].startswith("FAIL")]

    if "--model" in args:
        want = args[args.index("--model") + 1].lower()
        print(f"TIMELINE — models matching {want!r}\n")
        for e in ev:
            if want not in e["text"].lower():
                continue
            print(f"  [{e['t'] // 3600:02}:{e['t'] % 3600 // 60:02}:{e['t'] % 60:02}] {e['text'][:90]}")
            for x in e["after"][:40]:
                print(f"        · {x[:96]}")
        return 0

    print(f"LOG   {log_path}")
    print(f"      {len(lines):,} lines · {span // 60}m {span % 60}s of wall clock\n")

    print("THROUGHPUT")
    print(f"  submitted {len(starts)} · confirmed OK {len(oks)} · failed {len(fails)}")
    if starts and span:
        print(f"  one submission every {span / max(len(starts), 1):.0f}s on average")

    # IN FLIGHT over time — the number the complaint is really about, and the one no log line
    # states outright.
    #
    # THE FIRST VERSION OF THIS WAS WRONG AND SAID SO CONFIDENTLY: it counted every "→" as a
    # submission and every OK/FAIL as a completion. But "→" also prints for each RETRY of a
    # model already counted, so it over-counted submissions and reported a healthy median of 6
    # while the dashboard showed nothing running at all. A tool built to stop me guessing must
    # not guess, so it is now tracked PER MODEL: a model is in flight from its first "→" until
    # its own OK or FAIL, and a retry of a model already in flight adds nothing.
    live, series = set(), []
    for e in ev:
        txt = e["text"]
        m = re.match(r"→ (.+?)(?:\s+[·.]\s+Attempt|$)", txt)
        if m:
            live.add(m.group(1).strip())
        else:
            # The console log separates fields with a plain ".", the interface renders "·".
            # Accept either: assuming one of them is how the previous version of this
            # matched nothing at all, removed nobody, and reported a median of 65 in flight.
            m = re.match(r"(?:OK|FAIL)\s+(.+?)\s+[·.]\s", txt)
            if m:
                live.discard(m.group(1).strip())
        series.append(len(live))
    if series:
        srt = sorted(series)
        print(f"  generations in flight: median {srt[len(srt) // 2]}, peak {max(series)}")
        empty = sum(1 for v in series if v <= 1)
        print(f"  {empty * 100 // len(series)}% of the time there were 0 or 1 in flight")
        print("  (in flight = submitted, not yet resolved. A retry of a model already in "
              "flight is not a second job.)")

    # STAGE TIMINGS, if the run recorded them.
    timings = (run or {}).get("timings") or {}
    if timings:
        print("\nWHERE THE TIME WENT (per model, median)")
        agg = collections.defaultdict(list)
        for v in timings.values():
            for k, sec in (v or {}).items():
                agg[k].append(sec)
        for k in ("total", "login", "select", "fill", "upload", "create", "unaccounted"):
            if k in agg:
                vals = sorted(agg[k])
                print(f"  {k:<12} median {vals[len(vals) // 2]:6.1f}s   worst {vals[-1]:6.1f}s"
                      f"   ({len(vals)} models)")
        if "unaccounted" in agg:
            print("  ^ 'unaccounted' is wall clock minus every stage — time nothing admits to.")
    else:
        print("\nWHERE THE TIME WENT")
        print("  No stage timings in this run. They start being recorded once the app is")
        print("  restarted with oa_timing (added 2026-08-07) — until then only the totals above")
        print("  are available, which is exactly the blindness this tool exists to end.")

    if "--stalls" in args or True:
        print("\nSTALLS — stretches with nothing submitted, longest first")
        gaps = []
        for k in range(1, len(starts)):
            dt = starts[k]["t"] - starts[k - 1]["t"]
            if dt > 45:
                gaps.append((dt, starts[k - 1], starts[k]))
        gaps.sort(key=lambda g: -g[0])
        if not gaps:
            print("  none longer than 45s.")
        for dt, a, _b in gaps[:8]:
            print(f"\n  {dt:>4}s   after {a['text'][:62]}")
            for x in a["after"][:6]:
                print(f"           · {x[:88]}")
            if len(a["after"]) > 6:
                print(f"           · ...+{len(a['after']) - 6} more lines")
        if gaps:
            print(f"\n  {len(gaps)} stalls, {sum(g[0] for g in gaps)}s total "
                  f"({sum(g[0] for g in gaps) * 100 // max(span, 1)}% of the run)")

    # AT THE SITE'S LIMIT is the one kind of waiting that is GOOD, and it must be told apart
    # from every other kind or this whole report misleads. It means the app is feeding the
    # site faster than the site can generate — the thing we spent an evening trying to reach.
    # From outside it looks identical to a stall: a screen where nothing happens.
    cap_waits = [x for x in lines if "AT THE SITE'S LIMIT" in x]
    frees = [x for x in lines if "slot free after" in x]
    if cap_waits or frees:
        secs = [int(m.group(1)) for x in frees
                for m in [re.search(r"slot free after (\d+)s", x)] if m]
        print()
        print("AT THE SITE'S LIMIT — waiting for a slot (the GOOD kind of waiting)")
        print(f"  hit the ceiling {len(cap_waits)} time(s)")
        if secs:
            secs.sort()
            print(f"  waited median {secs[len(secs)//2]}s for a slot, worst {secs[-1]}s, "
                  f"{sum(secs)}s total")
        print("  the app was submitting faster than the site could generate. Nothing to fix.")

    print("\nFAILURES — whose problem is which")
    ours, site = [], []
    for e in fails:
        (site if SITE_SIDE.search(e["text"]) else ours).append(e["text"])
    print(f"  site/model rejected our input : {len(site)}")
    print(f"  our side                      : {len(ours)}")
    for label, group in (("OURS", ours), ("SITE", site)):
        if not group:
            continue
        kinds = collections.Counter()
        for txt in group:
            m = re.search(r"·\s*(.{0,60})", txt.split("·", 2)[-1])
            kinds[(m.group(1).strip() if m else txt)[:58]] += 1
        print(f"  {label}:")
        for k, n in kinds.most_common(6):
            print(f"      {n:>3} x {k}")

    print("\nLOOPS — the same action repeating on one model")
    cur_model, loops = None, collections.defaultdict(collections.Counter)
    for ln in lines:
        m = re.match(r"^\[\d\d:\d\d:\d\d\] → (.+?)(?: · Attempt|$)", ln)
        if m:
            cur_model = m.group(1).strip()
        if not cur_model:
            continue
        for marker in ("FILE-TYPE MISMATCH", "click_create: gave up", "clear_slot",
                       "waiting for", "Attempt"):
            if marker in ln:
                loops[cur_model][marker] += 1
    repeated = [(n, mk, c) for n, cc in loops.items() for mk, c in cc.items() if c >= 3]
    repeated.sort(key=lambda r: -r[2])
    if not repeated:
        print("  nothing repeating 3+ times on a single model.")
    for name, marker, c in repeated[:10]:
        print(f"  {c:>3} x  {marker:<22} {name[:46]}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
