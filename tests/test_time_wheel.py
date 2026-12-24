"""The time picker: snap wheels, every minute reachable (56-59 included), and typeable.

The three things reported: the flat list looked bad and overhung the dialog, minutes
56-59 could not be picked at all, and scrolling behaved erratically.
"""
import asyncio, json, os, sys, threading, time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import server  # noqa: E402
# server_state is where the path lives now, and it is the ONLY place: two modules read it,
# so rebinding one module's copy would leave the other pointed at the real run log — which
# is the shape of a test that passes while asserting against live data.
import server_state

PORT = 8785
PREFS = os.path.join(SCRATCH, "ui_prefs_wheel.json")
json.dump(json.load(open(os.path.join(BASE, "ui_prefs.json"), encoding="utf-8")),
          open(PREFS, "w", encoding="utf-8"))
SCHED = os.path.join(SCRATCH, "sch_wheel.json")
json.dump([], open(SCHED, "w", encoding="utf-8"))
server_state._UI_PREFS = PREFS
# BOTH NAMES. server.py re-imports _SCHEDULES, so patching server's copy alone used to
# be enough — nothing in server_state read it back. The schedules lock does now (it
# resolves the path on every acquire, so a test's isolated copy is what gets guarded),
# which means server_state's binding is live and this suite would otherwise lock and
# read the user's REAL schedules.json. test_structural_budget catches exactly this.
server_state._SCHEDULES = server._SCHEDULES = SCHED
# NO FINISHED RUN IN THIS SANDBOX, so no completion popup can arrive mid-test.
#
# THE FLAKE THIS REMOVES, and it was not the test's fault. The app throws a "Perfect Run!" popup
# whenever run_log.json holds a finished run — and it does that on a status POLL, not on a click,
# so it can appear at any moment. These two suites open the schedule form and then work inside it
# for half a minute; the popup landing in that window either swallowed a click or covered the
# field being read, and it landed on some runs and not others. Six formats through the loop one
# run, none the next.
#
# Dismissing it harder was the wrong answer, tried first: the popup is not a stale dialog to be
# cleared, it is the app correctly reporting a run that really did finish. The suite just should
# not be running against a machine that has one. It has its own empty run log now, the same way it
# already has its own prefs and schedules.
RUNLOG = os.path.join(SCRATCH, "run_log_wheel.json")
json.dump({}, open(RUNLOG, "w", encoding="utf-8"))
server_state._RUN_LOG = RUNLOG

server.PORT = PORT

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False

PANEL = 'div[role="dialog"][aria-label="Choose a time"]'


async def dismiss(pg):
    for _ in range(4):
        if await pg.locator("div.fixed.inset-0").count() == 0:
            break
        await pg.evaluate("""() => {
            const ov=[...document.querySelectorAll('div.fixed.inset-0')].filter(d=>d.getClientRects().length)
            if(ov.length){const bt=[...ov[ov.length-1].querySelectorAll('button')].pop(); if(bt) bt.click()}
        }""")
        await pg.wait_for_timeout(600)


async def open_picker(pg):
    await open_schedule(pg)
    await pg.locator("button[aria-haspopup='dialog']").nth(1).click()
    await pg.wait_for_timeout(400)


async def field_text(pg):
    return await pg.locator("button[aria-haspopup='dialog']").nth(1).inner_text()



# OPENING THE FORM IS NOT ONE CLICK, and treating it as one is why these two suites were flaky.
#
# A fresh profile greets you with the welcome modal AND, whenever run_log.json holds a finished
# run, the completion popup. `dismiss` clears what is on screen when it runs — but the completion
# popup is driven by a status poll, so it can arrive AFTER the dismissal and land on top of the
# schedule form, or swallow the click that was meant to open it. Nothing about that is
# deterministic, which is exactly how it presented: six formats through the loop one run, none the
# next.
#
# So: clear whatever is up, click, and then WAIT FOR THE FORM ITSELF. If something else got there
# first, clear it and try once more. The retry is bounded on purpose — a form that will not open
# twice is a real failure and should be reported as one.
SCHEDULE_FORM = 'div[role="dialog"]:has-text("Schedule a Run")'


async def open_schedule(pg):
    for attempt in range(2):
        await dismiss(pg)
        await pg.locator("[aria-label='Schedule a new run']").first.click()
        try:
            await pg.locator(SCHEDULE_FORM).wait_for(state="visible", timeout=6000)
            return
        except Exception:
            if attempt:
                raise

async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for w, h in ((1920, 1080), (1376, 1076), (1280, 720)):
            pg = await b.new_page(viewport={"width": w, "height": h})
            await pg.goto(f"http://127.0.0.1:{PORT}/_ui/index.html")
            await pg.wait_for_timeout(2400)
            await dismiss(pg)
            await pg.wait_for_timeout(800)
            print(f"\n=== {w}x{h} ===")
            await open_picker(pg)

            geo = await pg.evaluate(f"""() => {{
              const panel = document.querySelector('{PANEL}')
              if (!panel) return null
              const wheels = [...panel.querySelectorAll('[role=listbox]')]
              const r = panel.getBoundingClientRect()
              return {{
                rect: {{x: r.x, y: r.y, w: r.width, h: r.height}},
                wheels: wheels.map(el => ({{
                  label: el.getAttribute('aria-label'),
                  items: el.querySelectorAll('[role=option]').length,
                  visible: el.clientHeight,
                  bar: getComputedStyle(el).scrollbarWidth,
                }})),
                dialogRect: (() => {{
                  const d = [...document.querySelectorAll('div.fixed.inset-0')].pop()
                  const c = d && d.querySelector('div.relative, div[class*=rounded]')
                  return c ? (({{x,y,width,height}}) => ({{x,y,width,height}}))(c.getBoundingClientRect()) : null
                }})(),
              }}
            }}""")
            chk("the picker opened", geo is not None)
            if not geo:
                await pg.close()
                continue

            chk("three wheels: hour, minute, AM/PM",
                [x["label"] for x in geo["wheels"]] == ["Hour", "Minute", "AM or PM"],
                geo["wheels"])
            chk("the minute wheel offers all 60 minutes",
                geo["wheels"][1]["items"] == 60, geo["wheels"][1])
            chk("the hour wheel offers all 12 hours",
                geo["wheels"][0]["items"] == 12, geo["wheels"][0])
            chk("the wheels are short (5 rows, 140px)",
                all(x["visible"] == 140 for x in geo["wheels"]),
                [x["visible"] for x in geo["wheels"]])
            chk("no scrollbars on the wheels",
                all(x["bar"] == "none" for x in geo["wheels"]),
                [x["bar"] for x in geo["wheels"]])
            r = geo["rect"]
            chk("the panel is fully on screen",
                r["y"] >= 0 and r["y"] + r["h"] <= h + 0.5
                and r["x"] >= 0 and r["x"] + r["w"] <= w + 0.5, r)
            chk("the panel is compact (was 344px tall)", r["h"] <= 220, r["h"])

            # 57 minutes — the exact value that was unreachable before.
            await pg.evaluate(f"""() => {{
              const wheel = document.querySelectorAll('{PANEL} [role=listbox]')[1]
              wheel.scrollTop = 57 * 28
              wheel.dispatchEvent(new Event('scroll', {{bubbles: true}}))
            }}""")
            await pg.wait_for_timeout(400)
            chk("minute 57 can be selected", ":57" in await field_text(pg),
                await field_text(pg))

            # A settled wheel must stay where it was left.
            got = await pg.evaluate(f"""() => {{
              const wheel = document.querySelectorAll('{PANEL} [role=listbox]')[1]
              return {{top: wheel.scrollTop, sel: wheel.querySelector('[aria-selected=true]')?.textContent}}
            }}""")
            chk("the wheel didn't snap back after committing",
                abs(got["top"] - 57 * 28) <= 2 and got["sel"] == "57", got)

            # Reported: "select 6 in the hour field, move over to the min field, and 6
            # switches back to 1". Both clicks go out back-to-back inside ONE evaluate, with
            # no chance for a re-render in between — that is the harshest form of the race,
            # and the form the user actually hit. If the minute wheel is sending a stale
            # hour along with its own value, the hour is gone by the time this reads it.
            await pg.evaluate(f"""() => {{
              const ws = document.querySelectorAll('{PANEL} [role=listbox]')
              const pick = (wheel, text) => [...wheel.querySelectorAll('[role=option]')]
                .find(o => o.textContent.trim() === text)?.click()
              pick(ws[0], '6')
              pick(ws[1], '30')
            }}""")
            # Read SOON on purpose. A longer wait here would hide a wheel that commits a
            # row it is merely scrolling past and only corrects itself a moment later —
            # which is what clicking 30 and seeing 6:31 flash up before 6:30 was.
            await pg.wait_for_timeout(500)
            chk("picking the hour then the minute keeps BOTH (hour doesn't revert)",
                "6:30" in await field_text(pg), await field_text(pg))

            await pg.screenshot(path=os.path.join(SCRATCH, "shots", f"wheel_{w}x{h}.png"))

            # Typing.
            box = pg.locator(f"{PANEL} input[aria-label='Type a time']")
            for typed, expect in (("11:55 pm", "11:55 PM"), ("1930", "7:30 PM"),
                                  ("7a", "7:00 AM"), ("12:05 am", "12:05 AM")):
                await box.fill(typed)
                await box.press("Enter")
                await pg.wait_for_timeout(350)
                shown = await field_text(pg)
                chk(f"typing {typed!r} gives {expect}", expect in shown, shown)
                await pg.locator("button[aria-haspopup='dialog']").nth(1).click()
                await pg.wait_for_timeout(350)
                box = pg.locator(f"{PANEL} input[aria-label='Type a time']")

            # A typed value must move the wheels, not just the label.
            await box.fill("3:42 am")
            await box.press("Enter")
            await pg.wait_for_timeout(350)
            await pg.locator("button[aria-haspopup='dialog']").nth(1).click()
            await pg.wait_for_timeout(500)
            pos = await pg.evaluate(f"""() => {{
              const ws = document.querySelectorAll('{PANEL} [role=listbox]')
              return [...ws].map(w => w.querySelector('[aria-selected=true]')?.textContent)
            }}""")
            chk("the wheels follow a typed time", pos == ["3", "42", "AM"], pos)

            # Nonsense is refused rather than silently mangled.
            box = pg.locator(f"{PANEL} input[aria-label='Type a time']")
            await box.fill("99:99")
            await pg.wait_for_timeout(200)
            flagged = await box.get_attribute("class")
            chk("an impossible time is flagged", "border-err" in (flagged or ""), flagged)
            await box.press("Escape")
            await pg.wait_for_timeout(250)
            chk("and the real value is kept", "3:42 AM" in await field_text(pg),
                await field_text(pg))

            # 24-hour mode, for the international side of the team. The STORED value never
            # changes shape (Task Scheduler is always handed 24-hour "HH:MM") — this is
            # purely how the same time is shown, so the check is that 3:42 AM is still the
            # same instant, written 03:42, with the now-meaningless AM/PM wheel gone.
            toggle = pg.locator(f"{PANEL} button[aria-pressed]")
            chk("the 12h/24h switch is there", await toggle.count() == 1)
            await toggle.click()
            await pg.wait_for_timeout(350)
            state = await pg.evaluate(f"""() => {{
              const ws = [...document.querySelectorAll('{PANEL} [role=listbox]')]
              return {{labels: ws.map(x => x.getAttribute('aria-label')),
                      hours: ws[0].querySelectorAll('[role=option]').length,
                      sel: ws[0].querySelector('[aria-selected=true]')?.textContent,
                      btn: document.querySelector('{PANEL} button[aria-pressed]').textContent}}
            }}""")
            chk("24h mode drops the AM/PM wheel", state["labels"] == ["Hour", "Minute"], state)
            chk("24h mode offers all 24 hours", state["hours"] == 24, state)
            chk("24h mode shows the same time as 03:42",
                "03:42" in await field_text(pg) and state["sel"] == "03",
                (await field_text(pg), state["sel"]))
            chk("the switch reads 24h once switched", state["btn"].strip() == "24h", state)

            # An evening hour is where the two modes actually differ.
            await pg.evaluate(f"""() => {{
              const ws = document.querySelectorAll('{PANEL} [role=listbox]')
              ;[...ws[0].querySelectorAll('[role=option]')]
                .find(o => o.textContent.trim() === '19')?.click()
            }}""")
            await pg.wait_for_timeout(350)
            chk("picking 19 in 24h mode gives 19:42", "19:42" in await field_text(pg),
                await field_text(pg))

            # Back to 12h — and it must land back on the SAME instant, as 7:42 PM.
            await pg.locator(f"{PANEL} button[aria-pressed]").click()
            await pg.wait_for_timeout(350)
            back = await pg.evaluate(f"""() => ({{
              n: document.querySelectorAll('{PANEL} [role=listbox]').length,
              stored: localStorage.getItem('otoyTime24h'),
            }})""")
            chk("switching back restores the AM/PM wheel", back["n"] == 3, back)
            # EVERYTHING NEEDED TO SETTLE IT, if this ever fails again. It failed once, in a
            # full sweep, reading 6:42 AM — and passes on an idle machine every time, so the
            # ordering behind it could not be reproduced. A bare "6:42 AM" is not enough to say
            # WHICH wheel committed a row nobody chose, so the state of all three goes with it.
            _diag = await pg.evaluate(f"""() => {{
              const panel = document.querySelector('{PANEL}')
              return [...panel.querySelectorAll('[role=listbox]')].map(w => ({{
                rows: w.querySelectorAll('[role=option]').length,
                top: Math.round(w.scrollTop),
                selected: w.querySelector('[aria-selected="true"]')?.textContent?.trim() || '',
              }}))
            }}""")
            chk("and 19:42 reads as 7:42 PM", "7:42 PM" in await field_text(pg),
                "%s — wheels: %s" % (await field_text(pg), _diag))
            # Left at 12h on purpose: the choice is remembered per machine, so leaving it
            # set would silently change what every later check in this run is looking at.
            chk("the choice is remembered (and reset here)", back["stored"] == "0", back)

            # ── AND THE CLAMP CANNOT COMMIT A ROW NOBODY CHOSE ──────────────────────────────
            #
            # THE FAILURE THIS PINS was found by the full sweep and not by this suite: on a busy
            # machine "19:42 reads as 7:42 PM" came back 6:42 AM. Switching 24-hour mode off
            # leaves the hour wheel scrolled to row 19 with only 12 rows to sit on; the browser
            # clamps the position the moment the DOM is shorter, that clamp arrives as an
            # ordinary scroll, and 110ms later the wheel commits the row it landed on. The
            # centring effect repositions and normally makes that harmless — but the two are
            # ordered only by how busy the machine is.
            #
            # A wrong hour here is not cosmetic: a scheduled run fires at twenty to seven in the
            # MORNING instead of the evening.
            #
            # DETERMINISTIC, rather than hoping to lose a race. The clamp is performed exactly as
            # the browser performs it — in the same task as the switch, so the scroll is handled
            # by the render that already has the shorter list, while the wheel has not yet been
            # repositioned. That is the whole window the guard covers, and firing it by hand
            # closes it in this suite instead of waiting for a busy afternoon.
            await pg.evaluate(f"""() => {{
              const sw = document.querySelector('{PANEL} button[aria-pressed]')
              sw.click()                       // to 24h; the hour list grows to 24 rows
            }}""")
            await pg.wait_for_timeout(400)
            await pg.evaluate(f"""() => {{
              const ws = document.querySelectorAll('{PANEL} [role=listbox]')
              ;[...ws[0].querySelectorAll('[role=option]')]
                .find(o => o.textContent.trim() === '19')?.click()
            }}""")
            await pg.wait_for_timeout(400)
            # THE CLAMP'S OWN MOMENT, not an approximation of it. A MutationObserver callback
            # is a microtask: it runs after React has changed the DOM and before the browser
            # paints, which is before React flushes the effect that repositions the wheel. That
            # is precisely where the browser's own clamp lands, and it is the only place this can
            # be tested from — an evaluate that clicks and then scrolls in one go finds the list
            # still 24 rows long, so it proves nothing (it passed with the guard removed).
            armed = await pg.evaluate(f"""() => new Promise(resolve => {{
              const panel = document.querySelector('{PANEL}')
              const sw = panel.querySelector('button[aria-pressed]')
              let done = false
              const obs = new MutationObserver(() => {{
                if (done) return
                const wheel = panel.querySelectorAll('[role=listbox]')[0]
                const rows = wheel ? wheel.querySelectorAll('[role=option]').length : 0
                if (rows !== 12) return              // the shorter list has not arrived yet
                done = true
                obs.disconnect()
                // What the browser does by itself: the old position is impossible now, so it
                // clamps, and the wheel hears an ordinary scroll.
                wheel.scrollTop = 99999
                wheel.dispatchEvent(new Event('scroll', {{bubbles: true}}))
                resolve({{rows, top: wheel.scrollTop}})
              }})
              obs.observe(panel, {{childList: true, subtree: true}})
              sw.click()                            // back to 12h — the list shrinks
              setTimeout(() => {{
                if (!done) {{ obs.disconnect(); resolve({{rows: -1}}) }}
              }}, 3000)
            }})""")
            chk("  the shrunken list was caught mid-change (%s rows)" % armed.get("rows"),
                armed.get("rows") == 12,
                "the clamp was never applied to the shorter list, so the check below cannot "
                "prove anything — it would pass with the guard removed")
            # Well past the 110ms the wheel waits before committing what it thinks it read.
            await pg.wait_for_timeout(600)
            chk("the clamp when the hour list shrinks commits nothing (%s rows)"
                % armed.get("rows"),
                "7:42 PM" in await field_text(pg),
                "the time became %r — a row the browser landed on while the list was changing "
                "was committed as though somebody had chosen it, which on a schedule means the "
                "run fires at the wrong hour" % (await field_text(pg),))

            # ESCAPE CLOSES ONE LAYER, NOT EVERYTHING UNDER IT.
            #
            # THE BUG THIS PINS, which is why both this suite and test_date_typing were red:
            # pressing Escape inside the time picker closed the whole schedule form, so the
            # name, the date and the queue all went with it. A person typing a bad time and
            # pressing Escape to undo it lost the schedule they were building.
            #
            # Both pickers already contained the right code — their typing boxes handle Escape
            # with "abandon the edit, keep the panel open" and call stopPropagation — and it had
            # never run once. Modal took Escape on `document` in the CAPTURE phase, which fires
            # before the event reaches the input at all, so stopPropagation from the target
            # could not beat a listener that had already run. It read as correct.
            #
            # Checked as behaviour, and at every size, because the wrong version passed a source
            # read for the entire life of the project.
            await open_picker(pg)
            layers = []
            for _ in range(3):
                layers.append((await pg.locator(PANEL).count(),
                               await pg.locator(SCHEDULE_FORM).count()))
                await pg.keyboard.press("Escape")
                await pg.wait_for_timeout(400)
            layers.append((await pg.locator(PANEL).count(),
                           await pg.locator(SCHEDULE_FORM).count()))
            chk("Escape closes the picker and leaves the form standing",
                layers[0] == (1, 1) and layers[1] == (0, 1), layers)
            chk("  and a second Escape closes the form, not the first one",
                layers[2] == (0, 0), layers)
            await pg.close()
        await b.close()


os.makedirs(os.path.join(SCRATCH, "shots"), exist_ok=True)
threading.Thread(target=server.run, daemon=True).start()
time.sleep(3.0)
try:
    asyncio.run(run())
finally:
    for f in (PREFS, SCHED):
        if os.path.exists(f):
            os.remove(f)
    print("\n  cleaned up")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
