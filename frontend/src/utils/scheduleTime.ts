import type { Schedule } from '../types'

/** Date/time math for scheduled runs.
 *
 *  Everything here works in the user's LOCAL time, deliberately. A schedule set
 *  for "2:00 AM" means 2 AM on the machine that will actually drive the browser
 *  — converting to UTC would make the saved value drift across a DST boundary
 *  and fire an hour off, which for an overnight run means landing in the middle
 *  of the workday. Storing plain 'YYYY-MM-DD' + 'HH:MM' strings and resolving
 *  them locally is what keeps "2 AM" meaning 2 AM year-round.
 */

/** Build a local Date from a schedule's stored date + time strings.
 *  `new Date('2026-07-29T02:00')` (no trailing Z) is parsed as LOCAL time by
 *  spec — but explicit component construction avoids relying on that subtlety. */
export function parseLocal(date: string, time: string): Date | null {
  const dm = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date || '')
  const tm = /^(\d{1,2}):(\d{2})$/.exec(time || '')
  if (!dm || !tm) return null
  const d = new Date(
    Number(dm[1]), Number(dm[2]) - 1, Number(dm[3]),
    Number(tm[1]), Number(tm[2]), 0, 0,
  )
  return Number.isNaN(d.getTime()) ? null : d
}

/** 'YYYY-MM-DD' for a Date, in LOCAL time — `toISOString()` would convert to
 *  UTC first and hand back the wrong day for anyone west of Greenwich in the
 *  evening (a 9 PM click on the 29th would file itself under the 30th). */
export function toDateKey(d: Date): string {
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${mm}-${dd}`
}

/** When this schedule will next fire, or null if it never will again
 *  (a one-time schedule whose moment has passed, or a disabled one). */
export function nextOccurrence(sch: Schedule, from: Date = new Date()): Date | null {
  if (!sch.enabled) return null
  const start = parseLocal(sch.date, sch.time)
  if (!start) return null

  if (sch.repeat === 'once') return start > from ? start : null

  // Repeating: walk forward from the original date in whole-day/week steps.
  // Stepping with setDate() (rather than adding milliseconds) is what keeps a
  // 2 AM schedule at 2 AM across a DST shift — ms arithmetic would slide it.
  const stepDays = sch.repeat === 'weekly' ? 7 : 1
  const next = new Date(start)
  if (next > from) return next
  // Jump most of the way in one go instead of looping day-by-day from a date
  // that might be months back, then fine-step to land just past `from`.
  const dayMs = 86_400_000
  const behind = Math.floor((from.getTime() - next.getTime()) / (dayMs * stepDays))
  if (behind > 0) next.setDate(next.getDate() + behind * stepDays)
  let guard = 0
  while (next <= from && guard++ < 400) next.setDate(next.getDate() + stepDays)
  return next > from ? next : null
}

/** Every schedule that has a future occurrence, soonest first. */
export function upcoming(schedules: Schedule[], from: Date = new Date()) {
  return schedules
    .map(sch => ({ sch, at: nextOccurrence(sch, from) }))
    .filter((x): x is { sch: Schedule; at: Date } => x.at !== null)
    .sort((a, b) => a.at.getTime() - b.at.getTime())
}

/** Does this schedule fire on the given calendar day? Used to dot the calendar.
 *  Checks the day itself rather than only the NEXT occurrence, so a daily
 *  schedule marks every day it runs, not just tomorrow. */
export function occursOn(sch: Schedule, day: Date): boolean {
  if (!sch.enabled) return false
  const start = parseLocal(sch.date, sch.time)
  if (!start) return false
  const dayStart = new Date(day.getFullYear(), day.getMonth(), day.getDate())
  const startDay = new Date(start.getFullYear(), start.getMonth(), start.getDate())
  if (dayStart < startDay) return false
  if (sch.repeat === 'once') return dayStart.getTime() === startDay.getTime()
  if (sch.repeat === 'daily') return true
  // weekly — same weekday as the start date
  return day.getDay() === start.getDay()
}

/** "Today 2:00 AM" / "Tomorrow 2:00 AM" / "Wed, Aug 5, 2:00 AM" — a relative
 *  label for the next two days (the ones people think about in those terms) and
 *  an absolute one beyond that. `use12h` follows the app's own clock setting so
 *  the agenda never disagrees with the clock in the status bar. */
export function formatWhen(at: Date, use12h: boolean, now: Date = new Date()): string {
  const time = at.toLocaleTimeString(undefined, {
    hour12: use12h, hour: use12h ? 'numeric' : '2-digit', minute: '2-digit',
  })
  const dayKey = toDateKey(at)
  if (dayKey === toDateKey(now)) return `Today ${time}`
  const tomorrow = new Date(now)
  tomorrow.setDate(tomorrow.getDate() + 1)
  if (dayKey === toDateKey(tomorrow)) return `Tomorrow ${time}`
  const sameYear = at.getFullYear() === now.getFullYear()
  const date = at.toLocaleDateString(undefined, {
    weekday: 'short', month: 'short', day: 'numeric',
    ...(sameYear ? {} : { year: 'numeric' }),
  })
  return `${date}, ${time}`
}

/** "in 4 min" / "in 3 h" / "in 2 days" — the countdown the clock hover uses. */
export function formatCountdown(at: Date, now: Date = new Date()): string {
  const mins = Math.round((at.getTime() - now.getTime()) / 60_000)
  if (mins <= 0) return 'now'
  if (mins === 1) return 'in 1 min'
  if (mins < 60) return `in ${mins} min`
  const hrs = Math.floor(mins / 60)
  if (hrs < 24) {
    const rem = mins % 60
    return rem ? `in ${hrs}h ${rem}m` : `in ${hrs}h`
  }
  const days = Math.round(hrs / 24)
  return days === 1 ? 'in 1 day' : `in ${days} days`
}

/** Minutes from now until `at` (negative once it's past). */
export function minutesUntil(at: Date, now: Date = new Date()): number {
  return (at.getTime() - now.getTime()) / 60_000
}

/** A fixed 6-row (42-cell) month grid, Sunday-first, starting on the Sunday on
 *  or before the 1st. Fixed-size deliberately: months span 4–6 visual weeks, and
 *  sizing the grid per-month makes it visibly jump taller/shorter as you page
 *  through it. Shared by the sidebar mini calendar and the full calendar so the
 *  two can never disagree about which days a month occupies. */
export const MONTH_GRID_CELLS = 42

export function monthGrid(view: Date): Date[] {
  const first = new Date(view.getFullYear(), view.getMonth(), 1)
  const start = new Date(first)
  start.setDate(1 - first.getDay())
  return Array.from({ length: MONTH_GRID_CELLS }, (_, i) => {
    const d = new Date(start)
    d.setDate(start.getDate() + i)
    return d
  })
}

/** Weekday initials in the viewer's own language, via Intl rather than hardcoded
 *  English. 'narrow' gives single letters, which is all a 28px-wide cell fits. */
export const WEEKDAY_INITIALS = (() => {
  const sunday = new Date(2024, 0, 7)
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(sunday)
    d.setDate(sunday.getDate() + i)
    return d.toLocaleDateString(undefined, { weekday: 'narrow' })
  })
})()

/** Every schedule landing on `day`, soonest-in-the-day first — the per-day
 *  detail both calendars show on hover. */
export function schedulesOn<T extends Schedule>(schedules: T[], day: Date): T[] {
  return schedules
    .filter(s => occursOn(s, day))
    .sort((a, b) => (a.time || '').localeCompare(b.time || ''))
}

/** How a scheduled run should READ on a given day.
 *
 *  'paused'   — never fires until re-enabled
 *  'ran'      — that day's occurrence ran, and everything succeeded
 *  'unconfirmed' — it ran, nothing failed, but at least one result was never confirmed
 *                  finished (the site said it started; the watcher gave up asking after an hour)
 *  'failed'   — it ran, and something failed
 *  'no-record'— the day has passed and we have no record of a run for it
 *  'upcoming' — still to come
 *
 *  Deliberately distinguishes a recorded run from a passed date: a date passing is NOT
 *  evidence that anything happened — the machine may have been off, or the occurrence
 *  skipped because another run was going — so colouring purely by the clock would claim
 *  runs that never took place.
 *
 *  Equally, 'no-record' does NOT assert that nothing ran. Run history only began being
 *  recorded on 2026-07-30, so days before that have no entry however well they went, and
 *  a schedule can be re-created without its history. Saying "no record" is the honest
 *  reading; saying "didn't run" would be a claim we can't support.
 */
export type DayRunState = 'paused' | 'ran' | 'unconfirmed' | 'failed' | 'no-record' | 'upcoming'

export function dayRunState(sch: Schedule, day: Date, now: Date = new Date()): DayRunState {
  if (!sch.enabled) return 'paused'
  const at = parseLocal(sch.date, sch.time)
  // The occurrence ON THIS DAY, not the schedule's start date.
  const occurrence = at
    ? new Date(day.getFullYear(), day.getMonth(), day.getDate(), at.getHours(), at.getMinutes())
    : null
  if (!occurrence || occurrence.getTime() > now.getTime()) return 'upcoming'

  const dayKey = toDateKey(day)
  // Match on the OCCURRENCE the run was recorded against, never on when it finished:
  // a run starting at 23:45 and finishing after midnight finishes on the following day,
  // and matching by finish time would leave the day it was due looking like it never ran.
  // last_run is included, not just consulted as a fallback: it is the ONLY record for
  // runs from before the history existed, and for those it's all we have.
  const history = [
    ...(Array.isArray(sch.runs) ? sch.runs : []),
    ...(sch.last_run ? [sch.last_run] : []),
  ]
  const entry = history.find(r => r?.occurrence === dayKey)
    // Records written before `occurrence` existed only have a finish time. Matching on
    // it is the best available guess for those, and wrong only for the narrow case of an
    // old run that crossed midnight.
    ?? history.find(r => r?.at && !r.occurrence && toDateKey(new Date(r.at)) === dayKey)
  // THREE OUTCOMES, THREE STATES. The runner stamps `unconfirmed` for a model the site confirmed
  // STARTED and never confirmed FINISHED (the watcher asks for an hour and gives up). That is
  // neither a success nor a failure, and `ok` is false for it — so before this state existed a
  // night like that showed green ("all succeeded") from the old stamp and would have shown red
  // from the new one. Both are wrong; the Slack post for the same night says "1 unconfirmed".
  if (entry) {
    if (entry.ok) return 'ran'
    if (!(entry.failed ?? 0) && (entry.unconfirmed ?? 0) > 0) return 'unconfirmed'
    return 'failed'
  }
  return 'no-record'
}

/** The dot/marker colour for a day's run state, in the app's existing status language
 *  (the same greens and reds the Status Key already explains). */
export function dayRunColor(state: DayRunState): string {
  switch (state) {
    case 'ran': return 'var(--color-ok)'
    // Amber, the app's existing warning colour: not the green of "all succeeded", not the red of
    // "something failed" — a night with an unverified model is neither, and painting it either
    // way is the false verdict the three-count rule exists to prevent. No new token.
    case 'unconfirmed': return 'var(--color-warn)'
    case 'failed': return 'var(--color-err)'
    case 'no-record': return 'var(--color-unpublished)'   // passed, nothing recorded
    case 'paused': return 'var(--color-muted)'
    default: return 'var(--color-accent)'
  }
}

export const DAY_RUN_STATE_LABEL: Record<DayRunState, string> = {
  ran: 'ran, all succeeded',
  unconfirmed: 'ran, but a result was never confirmed',
  failed: 'ran, with failures',
  'no-record': 'no record of a run',
  paused: 'paused',
  upcoming: 'upcoming',
}
