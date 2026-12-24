/** The interface's pure logic, tested for the first time.
 *
 *  WHAT WAS UNTESTED. Seven small modules decide things the operator sees and acts on: when a
 *  schedule next fires, whether it fires on a given day, how a countdown reads, what a queue is
 *  going to cost, and which models a search matches. Every one is a pure function — no browser,
 *  no server, no state — and not one of them had a test. They were exported anyway, which is the
 *  usual sign that somebody meant to.
 *
 *  These are exactly the functions where a quiet mistake is invisible: an off-by-one in a
 *  weekday, a countdown that rounds the wrong way, a cost estimate that silently counts a model
 *  twice. Nothing crashes. The number is just wrong, on a screen somebody trusts.
 *
 *  NO TEST FRAMEWORK, DELIBERATELY. Node runs TypeScript directly now, so this is a plain script
 *  that the Python runner executes and reads the output of — the same PASS/FAIL shape as every
 *  other suite here. Adding a framework would mean a dependency, a config file, and a second way
 *  to run tests in a project that already has one.
 */
import { nextOccurrence, occursOn, minutesUntil, formatCountdown, toDateKey, monthGrid,
         MONTH_GRID_CELLS } from "../frontend/src/utils/scheduleTime.ts"
import { fuzzyMatch, fuzzyScore } from "../frontend/src/utils/fuzzySearch.ts"
import { computeQueueCostEstimate } from "../frontend/src/utils/queueCostEstimate.ts"
import { isFrozenSource } from "../frontend/src/utils/scheduleLabels.ts"
import { parseTypedDate, parseTypedTime } from "../frontend/src/utils/parseTyped.ts"
import { isAppHidden, noteTrayMinimiseRequested, noteTrayFlagFromStatus,
         onAppVisibilityChange, _resetAppHiddenForTests }
  from "../frontend/src/utils/appHidden.ts"

let ok = true
function chk(name: string, cond: boolean, why = "") {
  console.log((cond ? "  PASS  " : "  FAIL  ") + name + (cond ? "" : `   ${why}`))
  if (!cond) ok = false
}

// A fixed "now" so nothing here depends on when it is run — a schedule test that passes in the
// morning and fails at midnight is worse than none.
const NOW = new Date(2026, 7, 15, 10, 0, 0)      // Saturday 15 August 2026, 10:00 local
// THE FIXTURE HAS TO BE A REAL SCHEDULE. The first version left out `enabled` and wrote
// `repeat: "none"` where the type says `"once"` — so `occursOn` returned false for everything,
// and every "does it NOT occur here" check passed for the wrong reason. Hollow passes in a
// brand-new suite, which is the exact fault these suites exist to catch elsewhere. The positive
// control in section 2 is there so the same mistake cannot hide a second time.
const sched = (over: Record<string, unknown> = {}) => ({
  id: "s1", label: "test", enabled: true, date: "2026-08-15", time: "14:30",
  repeat: "once", source: "queue", env: "development", ...over,
}) as never

console.log("1) WHEN A SCHEDULE NEXT FIRES")
chk("a one-off later today is next at its own time",
    nextOccurrence(sched(), NOW)?.getHours() === 14,
    String(nextOccurrence(sched(), NOW)))
chk("  a one-off already past does not fire again",
    nextOccurrence(sched({ time: "09:00" }), NOW) === null,
    "a time that has gone is not upcoming; showing it would promise a run that never comes")
chk("  a daily repeat that has passed today rolls to tomorrow",
    nextOccurrence(sched({ time: "09:00", repeat: "daily" }), NOW)?.getDate() === 16,
    String(nextOccurrence(sched({ time: "09:00", repeat: "daily" }), NOW)))

console.log("\n2) WHETHER IT FIRES ON A GIVEN DAY")
// A POSITIVE CONTROL FIRST. Every other check here is a "does not occur", and those all pass if
// the fixture is malformed enough that nothing occurs at all — which is precisely how the first
// draft of this file reported green while testing nothing.
chk("the fixture is a schedule that actually occurs somewhere",
    occursOn(sched(), new Date(2026, 7, 15)),
    "if this fails, every negative check below is passing for the wrong reason")
// The calendar colours a cell by asking this for every day on screen, so an off-by-one here is
// a wrong dot on a wrong square — the kind of thing that gets noticed as "the calendar is weird".
chk("a one-off occurs on its own date", occursOn(sched(), new Date(2026, 7, 15)))
chk("  and on no other", !occursOn(sched(), new Date(2026, 7, 16)))
chk("a daily repeat occurs on a later day",
    occursOn(sched({ repeat: "daily" }), new Date(2026, 7, 20)))
chk("  but not before it starts",
    !occursOn(sched({ repeat: "daily" }), new Date(2026, 7, 14)),
    "a repeat that fires before its own start date would run a schedule nobody created yet")
chk("a weekly repeat lands on the same weekday",
    occursOn(sched({ repeat: "weekly" }), new Date(2026, 7, 22)))
chk("  and not on the day after",
    !occursOn(sched({ repeat: "weekly" }), new Date(2026, 7, 23)))

console.log("\n3) THE COUNTDOWN")
const at = (mins: number) => new Date(NOW.getTime() + mins * 60_000)
chk("minutes are counted, not guessed", minutesUntil(at(90), NOW) === 90,
    String(minutesUntil(at(90), NOW)))
chk("  something already past is not negative-in-words",
    !formatCountdown(at(-5), NOW).includes("-"),
    `it reads as ${formatCountdown(at(-5), NOW)}`)
chk("  an hour away says hours, not sixty minutes",
    /h|hour/i.test(formatCountdown(at(65), NOW)),
    formatCountdown(at(65), NOW))

console.log("\n4) THE MONTH GRID IS ALWAYS THE SAME SHAPE")
// A grid that changes height between months makes the whole panel jump.
for (const m of [0, 1, 6, 11]) {
  const grid = monthGrid(new Date(2026, m, 1))
  chk(`  month ${m + 1} has ${MONTH_GRID_CELLS} cells`, grid.length === MONTH_GRID_CELLS,
      String(grid.length))
}
chk("  a date key round-trips", toDateKey(new Date(2026, 7, 5)).endsWith("-05"),
    toDateKey(new Date(2026, 7, 5)))

console.log("\n5) SEARCHING 1,147 MODEL NAMES")
chk("an exact substring matches", fuzzyMatch("flux", "FLUX [Dev]"))
chk("  letters in order match", fuzzyMatch("fdev", "FLUX [Dev]"))
chk("  letters out of order do not",
    !fuzzyMatch("vedf", "FLUX [Dev]"),
    "matching any anagram would make the search useless on a list this long")
chk("  a closer match scores higher",
    fuzzyScore("flux", "FLUX [Dev]") > fuzzyScore("flux", "Fast Luxury Upscaler X"),
    "the ranking is the whole value of the search box")

console.log("\n6) WHAT THE QUEUE WILL COST")
const models = [
  { name: "A", active: true }, { name: "B", active: true }, { name: "C", active: false },
] as never
const costs = { A: { estimated: 10 }, B: { estimated: 5 } } as never
const est = computeQueueCostEstimate(models, costs)
chk("only queued models are counted", est.total === 15, String(est.total))
chk("  a model with no measured cost is reported as unknown, not as zero",
    computeQueueCostEstimate([{ name: "Z", active: true }] as never, {} as never).unknown === 1,
    "counting an unmeasured model as free is how an estimate quietly becomes a lie")

console.log("\n7) WHICH SCHEDULES HAVE A FIXED MODEL LIST")
// A frozen source stores its models at creation; the others resolve from the catalogue when the
// run fires. Getting this backwards means a schedule silently runs a different set than the one
// it was set up with — which nothing on screen would show.
//
// THE FIRST VERSION OF THIS CHECK WAS `x === false || x === true`, which is true for every
// possible value and tested nothing at all. Left here as a note because a tautology that reads
// like an assertion is the single most common way a suite lies, and I wrote one.
chk("a snapshot is frozen", isFrozenSource("snapshot" as never))
chk("  and a custom list is too", isFrozenSource("custom" as never))
chk("  but the live queue is not", !isFrozenSource("queue" as never),
    "freezing the queue source would run yesterday's queue forever")
chk("  nor are the catalogue-derived ones", !isFrozenSource("all" as never)
    && !isFrozenSource("favorites" as never))

console.log("\n8) READING A TYPED DATE")
// TWO FORGIVING PARSERS WITH NO TESTS AT ALL. Both accept about a dozen shapes, both are full of
// branches, and both fail by returning the WRONG DATE rather than by crashing — a schedule set
// for a day nobody intended, which nothing on screen would contradict. They lived inside their
// components, exported and never imported, which is usually where untested code hides.
//
// A FIXED "today" for every case that needs one. Anything that resolves a missing year against
// the real clock is a test that passes until it does not: written in July, red in December.
const TODAY = new Date(2026, 6, 15)          // 15 July 2026, a Wednesday
const D = (s: string) => parseTypedDate(s, TODAY)

chk("the American order is the default for all-digit input", D("07/30/2026") === "2026-07-30",
    String(D("07/30/2026")))
chk("  a two-digit year is this century", D("7/30/26") === "2026-07-30", String(D("7/30/26")))
chk("  dashes and dots read the same as slashes",
    D("7-30-2026") === "2026-07-30" && D("7.30.2026") === "2026-07-30")
chk("  a four-digit first number can only be a year", D("2026-07-30") === "2026-07-30")
chk("  a first number above 12 can only be a day", D("30/07/2026") === "2026-07-30",
    String(D("30/07/2026")))
chk("a written month works in either position",
    D("Jul 30 2026") === "2026-07-30" && D("30 July 2026") === "2026-07-30")
chk("  and an ordinal is ignored", D("July 30th 2026") === "2026-07-30", String(D("July 30th 2026")))
chk("bare digits are read right-to-left", D("0803") === "2026-08-03", String(D("0803")))
chk("  eight digits are a whole date", D("20261225") === "2026-12-25", String(D("20261225")))

// A DATE THAT DOES NOT EXIST MUST BE REFUSED, not rolled forward into the next month, which is
// what a bare Date does with 31 April and is the whole reason the parser round-trips it.
chk("31 April is refused rather than becoming 1 May", D("4/31/2026") === null, String(D("4/31/2026")))
chk("  29 February in a common year too", D("2/29/2026") === null, String(D("2/29/2026")))
chk("  and 29 February in a leap year is allowed", D("2/29/2028") === "2028-02-29",
    String(D("2/29/2028")))
// I ASSERTED THIS ONE BACKWARDS AND THE CODE WAS RIGHT. "13/1/2026" is not a bad month — it
// is 13 January, read day-first precisely BECAUSE 13 cannot be a month, which is what the
// docstring says and what anybody typing it means. The genuinely impossible case is both
// numbers above 12, and that is what a refusal test should ask.
chk("a first number above 12 with a valid month is a DAY, not a bad month",
    D("13/1/2026") === "2026-01-13", String(D("13/1/2026")))
chk("  and a month that cannot exist either way is refused",
    D("13/13/2026") === null, String(D("13/13/2026")))
chk("nonsense is refused rather than guessed at",
    D("") === null && D("hello") === null && D("Smarch 3") === null)

// A MISSING YEAR MEANS THE NEXT TIME IT COMES ROUND. Scheduling is always forward, so reading a
// bare date as one already past would set a run for a day that cannot arrive.
chk("a missing year picks the next occurrence — later this year",
    D("12/25") === "2026-12-25", String(D("12/25")))
chk("  and rolls to next year when the date has gone",
    D("1/5") === "2027-01-05", String(D("1/5")))

console.log("\n9) READING A TYPED TIME")
chk("a plain 24-hour time is kept", parseTypedTime("23:45", false) === "23:45")
chk("  pm is applied", parseTypedTime("11:55 pm", false) === "23:55",
    String(parseTypedTime("11:55 pm", false)))
chk("  and am", parseTypedTime("9a", true) === "09:00", String(parseTypedTime("9a", true)))
chk("four bare digits split into hours and minutes",
    parseTypedTime("1155", true) === "23:55", String(parseTypedTime("1155", true)))
chk("midnight and noon are the awkward pair",
    parseTypedTime("12 am", false) === "00:00" && parseTypedTime("12 pm", false) === "12:00",
    `${parseTypedTime("12 am", false)} / ${parseTypedTime("12 pm", false)}`)

// WITH NOTHING SAID EITHER WAY, the half of the day already chosen is kept — otherwise typing
// just the hour silently moves the schedule twelve hours.
chk("a bare hour stays in the half of the day already selected",
    parseTypedTime("7", true) === "19:00" && parseTypedTime("7", false) === "07:00",
    `${parseTypedTime("7", true)} / ${parseTypedTime("7", false)}`)
chk("  but an hour of 13 or more is unambiguous on its own",
    parseTypedTime("18:30", false) === "18:30")
chk("minutes above 59 are refused", parseTypedTime("10:75", false) === null,
    String(parseTypedTime("10:75", false)))
chk("  and so is an impossible 12-hour reading", parseTypedTime("13 pm", false) === null,
    String(parseTypedTime("13 pm", false)))
chk("nonsense is refused", parseTypedTime("", false) === null
    && parseTypedTime("later", false) === null)


console.log("")
console.log("8) IS THIS WINDOW ACTUALLY OUT OF SIGHT")
// EVERY POLL AND EVERY ANIMATION GATE USED TO ASK `document.hidden` AND NOTHING ELSE. The window
// is hidden by the desktop shell calling Win32 ShowWindow(SW_HIDE), and in WebView2
// `visibilityState` follows CoreWebView2Controller.IsVisible — which a window-level hide does not
// necessarily toggle. Nobody had ever checked. If it does not flip, then for every hour this app
// sits in the tray it polls at full rate and composites every animation to paint a window that is
// not on screen.
//
// The tray flag IS the whole answer: both Tauri commands that could hide the window have no
// caller anywhere (Tauri 2 blocks command calls from the http:// origin this loads over, which is
// why the button posts to the server), and the shell's watcher thread hides on that file existing
// and shows on it going away.
//
// There is no `document` in Node, and that is the point of testing it here: appHidden must answer
// on the tray signal ALONE, with no browser to ask.
_resetAppHiddenForTests()
chk("a window nobody has minimised is not hidden", isAppHidden() === false)

noteTrayMinimiseRequested()
chk("pressing Minimize to Tray is believed at once, not at the next poll",
    isAppHidden() === true,
    "the status poll is up to two seconds away and everything would run at full rate until it")

noteTrayMinimiseRequested()
chk("  and pressing it twice is not a state change", isAppHidden() === true)

// THE RESTORE DIRECTION IS THE ONE NOTHING ELSE OBSERVES. Clicking the tray icon is handled
// entirely by the shell; this document is never told, and `document.hidden` may never have said
// it was gone. The server reports the same flag the shell acts on, so the poll is where both
// directions are seen.
noteTrayFlagFromStatus(false)
chk("the server reporting the flag gone brings it back", isAppHidden() === false,
    "the window is on screen again and every timer is still running at tray speed")

noteTrayFlagFromStatus(true)
chk("  and the server reporting it present hides it again", isAppHidden() === true)
noteTrayFlagFromStatus(true)
chk("  repeated agreement is not a change either", isAppHidden() === true)

// Subscribers are how the pollers re-decide their interval, so a change nobody hears about is a
// timer that stays at the wrong speed until it happens to tick.
_resetAppHiddenForTests()
let heard = 0
const stop = onAppVisibilityChange(() => { heard += 1 })
noteTrayMinimiseRequested()
chk("a change reaches the subscribers", heard === 1, `heard ${heard}`)
noteTrayFlagFromStatus(true)
chk("  and an unchanged report does not wake them", heard === 1, `heard ${heard}`)
noteTrayFlagFromStatus(false)
chk("  but a real change does", heard === 2, `heard ${heard}`)
stop()
noteTrayMinimiseRequested()
chk("  and unsubscribing stops them", heard === 2, `heard ${heard}`)

// A listener that throws must not stop the others hearing about it, or one bad subscriber
// silently pins every poller in the interface at the wrong rate.
_resetAppHiddenForTests()
let second = 0
onAppVisibilityChange(() => { throw new Error("bad subscriber") })
onAppVisibilityChange(() => { second += 1 })
noteTrayMinimiseRequested()
chk("one throwing subscriber does not deafen the rest", second === 1, `second ${second}`)
_resetAppHiddenForTests()

console.log()
console.log(ok ? "ALL PASS" : "FAILURES ABOVE")
process.exit(ok ? 0 : 1)
