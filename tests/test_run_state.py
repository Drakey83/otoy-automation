"""The three run-state bugs, each proven against the real app.

1. A repeating schedule keeps a HISTORY, so every day it ran reads as having run —
   not just the most recent one.
2. A run that crosses midnight is attributed to the day it FIRED, not the day it
   finished.
3. A day with no record says exactly that, and history is recovered from the run log
   for schedules that ran before records existed.

Reads each day cell's own hover text (data-tip), which names the state in words, so the
assertions check what the user actually sees.
"""
import asyncio, datetime as dt, json, os, sys, threading, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import server  # noqa: E402
# The redirectable paths live in server_state, which is the ONLY place holding them:
# more than one module reads each, so rebinding one module's copy leaves the others
# pointed at the real files.
import server_state
import schedule_tasks as st  # noqa: E402

PORT = 8779
PREFS = os.path.join(SCRATCH, "ui_prefs_state.json")
json.dump(json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8")),
          open(PREFS, "w", encoding="utf-8"))
SCHED = os.path.join(SCRATCH, "sch_state.json")
server_state._UI_PREFS = PREFS
# BOTH NAMES. server.py re-imports _SCHEDULES, so patching server's copy alone used to
# be enough — nothing in server_state read it back. The schedules lock does now (it
# resolves the path on every acquire, so a test's isolated copy is what gets guarded),
# which means server_state's binding is live and this suite would otherwise lock and
# read the user's REAL schedules.json. test_structural_budget catches exactly this.
server_state._SCHEDULES = server._SCHEDULES = SCHED
server.PORT = PORT

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False

today = dt.date.today()
d1 = today - dt.timedelta(days=1)
d2 = today - dt.timedelta(days=2)
d3 = today - dt.timedelta(days=3)

# A schedule whose log exists but which has no recorded runs — the backfill's job.
BACKFILL_ID = "state_backfill"
LOG = os.path.join(BASE, "logs", f"scheduled_{BACKFILL_ID}.txt")
CONSOLE = os.path.join(BASE, "logs", f"scheduled_{BACKFILL_ID}_console.txt")

SEED = [
    # (1) daily, ran three days running
    {"id": "state_hist", "label": "Daily with history", "env": "dev",
     "date": d3.isoformat(), "time": "02:00", "repeat": "daily",
     "source": "active", "enabled": True,
     "runs": [
         {"occurrence": d3.isoformat(), "at": f"{d3}T02:06:00", "succeeded": 9, "failed": 0, "ok": True},
         {"occurrence": d2.isoformat(), "at": f"{d2}T02:07:00", "succeeded": 8, "failed": 1, "ok": False},
         {"occurrence": d1.isoformat(), "at": f"{d1}T02:05:00", "succeeded": 9, "failed": 0, "ok": True},
     ],
     "last_run": {"occurrence": d1.isoformat(), "at": f"{d1}T02:05:00",
                  "succeeded": 9, "failed": 0, "ok": True}},
    # (2) fired 23:45, finished after midnight
    {"id": "state_midnight", "label": "Crosses midnight", "env": "dev",
     "date": d2.isoformat(), "time": "23:45", "repeat": "once",
     "source": "active", "enabled": True,
     "runs": [{"occurrence": d2.isoformat(), "at": f"{d1}T00:12:00",
               "succeeded": 9, "failed": 0, "ok": True}],
     "last_run": {"occurrence": d2.isoformat(), "at": f"{d1}T00:12:00",
                  "succeeded": 9, "failed": 0, "ok": True}},
    # (3a) passed with nothing recorded
    {"id": "state_norecord", "label": "Nothing recorded", "env": "dev",
     "date": d1.isoformat(), "time": "05:00", "repeat": "once",
     "source": "active", "enabled": True},
    # (3b) nothing recorded, but its log proves it ran
    {"id": BACKFILL_ID, "label": "Recovered from log", "env": "dev",
     "date": d1.isoformat(), "time": "06:00", "repeat": "once",
     "source": "active", "enabled": True},
]


async def dismiss(pg):
    for _ in range(4):
        if await pg.locator("div.fixed.inset-0").count() == 0:
            break
        await pg.evaluate("""() => {
            const ov=[...document.querySelectorAll('div.fixed.inset-0')].filter(d=>d.getClientRects().length)
            if(ov.length){const bt=[...ov[ov.length-1].querySelectorAll('button')].pop(); if(bt) bt.click()}
        }""")
        await pg.wait_for_timeout(600)


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1376, "height": 1076})
        await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
        await pg.wait_for_timeout(2500)
        await dismiss(pg)
        await pg.wait_for_timeout(1200)
        await pg.locator("[aria-label='Open the full calendar']").first.click()
        await pg.wait_for_timeout(1400)

        # {day number: that cell's hover text}
        # Keyed by FULL DATE, never by the number in the cell. A month grid carries days
        # either side of the month it is titled with, so the same number appears twice -
        # in the August grid, "29" is both late July and late August. Keying by number
        # let the later cell overwrite the earlier one, and this test quietly started
        # reading August 29 (still to come) while asking about July 29. It only surfaced
        # when the month rolled over and put the days under test in the previous month.
        # AND THE MONTH BEFORE IT, because the days under test are "today minus a few" and on
        # the first of a month those land in the PREVIOUS grid. The comment above records
        # exactly this failure ("it only surfaced when the month rolled over") and the fix then
        # was to key by full date, which stops the wrong cell answering but cannot conjure a
        # cell that is not rendered. Read this month, step back, read again, merge — so the
        # suite does not fail every 1st.
        read_grid = """() => {
            const out = {}
            const modal = [...document.querySelectorAll('div.fixed.inset-0')].pop()
            for (const bt of modal.querySelectorAll('button[data-day]')) {
                out[bt.getAttribute('data-day')] = bt.getAttribute('data-tip')
            }
            return out
        }"""
        tips = await pg.evaluate(read_grid)
        try:
            # SCOPED TO THE MODAL. Three components on this page carry a "Previous month"
            # button; an unscoped click stepped one of the others and this grid never moved.
            await pg.locator('div.fixed.inset-0 button[aria-label="Previous month"]').last.click()
            await pg.wait_for_timeout(250)
            for k, v in (await pg.evaluate(read_grid)).items():
                tips.setdefault(k, v)
            await pg.locator('div.fixed.inset-0 button[aria-label="Next month"]').last.click()
            await pg.wait_for_timeout(200)
        except Exception:
            pass

        def tip(day):
            return tips.get(day.isoformat(), "")

        print("1) a repeating schedule shows EVERY day it ran, not just the newest")
        chk(f"{d3} (ran, all succeeded)",
            "Daily with history" in tip(d3) and "ran, all succeeded" in tip(d3), tip(d3))
        chk(f"{d2} (ran, with failures)",
            "ran, with failures" in tip(d2), tip(d2))
        chk(f"{d1} (ran, all succeeded)",
            "Daily with history" in tip(d1) and "ran, all succeeded" in tip(d1), tip(d1))
        # Per LINE, not per cell: a day holds several schedules and another one on the
        # same day legitimately has no record.
        def line_for(day, label):
            return next((l for l in tip(day).splitlines() if label in l), "")
        chk("no day it ran is called a no-record",
            not any("no record" in line_for(d, "Daily with history")
                    for d in (d3, d2, d1)),
            [line_for(d, "Daily with history") for d in (d3, d2, d1)])

        print("\n2) a run finishing after midnight belongs to the day it FIRED")
        chk(f"{d2} 23:45 reads as having run",
            "Crosses midnight" in tip(d2) and tip(d2).count("ran, all succeeded") >= 1, tip(d2))
        chk("the day it merely finished on isn't credited with it",
            "Crosses midnight" not in tip(d1), tip(d1))

        print("\n3) an unrecorded day says 'no record', and the log fills in what it can")
        chk("the truly-unrecorded one says no record",
            "Nothing recorded" in tip(d1) and "no record of a run" in tip(d1), tip(d1))
        chk("it does NOT claim the run didn't happen",
            "didn't run" not in tip(d1), tip(d1))
        recovered = [s for s in json.load(open(SCHED, encoding="utf-8"))
                     if s["id"] == BACKFILL_ID][0]
        chk("history was recovered from the log file",
            len(recovered.get("runs") or []) == 1, recovered.get("runs"))
        chk("with the real counts out of the console log",
            (recovered.get("last_run") or {}).get("succeeded") == 7
            and (recovered.get("last_run") or {}).get("ok") is True,
            recovered.get("last_run"))
        chk("and the recovered day reads as having run",
            "Recovered from log" in tip(d1) and tip(d1).count("ran, all succeeded") >= 1,
            tip(d1))

        os.makedirs(os.path.join(SCRATCH, "shots"), exist_ok=True)
        await pg.screenshot(path=os.path.join(SCRATCH, "shots", "run_states.png"),
                            clip={"x": 330, "y": 60, "width": 700, "height": 660})
        await b.close()


json.dump(SEED, open(SCHED, "w", encoding="utf-8"), indent=2)
os.makedirs(os.path.join(BASE, "logs"), exist_ok=True)
with open(LOG, "w", encoding="utf-8") as f:
    f.write(f"[{d1} 06:00:01] scheduled run fired: id={BACKFILL_ID}\n")
    f.write(f"[{d1} 06:05:22] automation exited rc=0 after 322s\n")
with open(CONSOLE, "w", encoding="utf-8") as f:
    f.write("OK Succeeded: 7\nFAIL Failed: 0\n")

threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    # The startup sync registers real Windows tasks for the seeds — never leave those
    # behind on the user's machine.
    for _id in [s["id"] for s in SEED]:
        st.remove(_id)
    for f in (PREFS, SCHED, LOG, CONSOLE):
        if os.path.exists(f):
            os.remove(f)
    print("\n  cleaned up (isolated files and the fake logs deleted)")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
