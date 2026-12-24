import { useMemo, useState } from 'react'
import { GRID_LABEL, SECTION_LABEL } from '../ui'
import type { Schedule } from '../types'
import { InfoTip } from './InfoTip'
import { useClockFormat } from '../hooks/useClockFormat'
import { useNow } from '../hooks/useNow'
import {
  WEEKDAY_INITIALS, dayRunColor, dayRunState, formatCountdown, formatWhen, monthGrid,
  schedulesOn, toDateKey, upcoming,
} from '../utils/scheduleTime'
import type { DayRunState } from '../utils/scheduleTime'
import { ENV_LABELS } from '../utils/scheduleLabels'

interface Props {
  schedules: Schedule[]
  /** Open the full calendar. `dateKey` focuses it on that day when given. */
  onOpenCalendar: (dateKey?: string) => void
  /** Open the form for a brand-new schedule. */
  onNewSchedule: () => void
  /** Drop the month grid and show just the header + next-run line (~130px
   *  shorter). Used when the sidebar is short on room.
   *
   *  A COMPACT form rather than hiding the section: removing it entirely also
   *  removed the + button and the only route to the full calendar, so scheduling
   *  became unreachable on a short window with no way back. Here every action
   *  survives — add a run, open the calendar, see what's next. */
  compact?: boolean
}

/** Interactive mini calendar for the sidebar's empty stretch.
 *
 *  Fits inside the 228px sidebar (≈200px of usable width → 7 cells of ~28px).
 *  Days carrying a scheduled run get a dot; today is outlined. Clicking the
 *  month title opens the full calendar as-is; clicking a specific day opens it
 *  focused on that day.
 *
 *  Hover detail is an inline line UNDER the grid rather than a floating bubble,
 *  on purpose: a 28px cell in a 200px-wide, overflow-hidden sidebar cannot host
 *  a readable tooltip without it being clipped at the panel edge (the exact
 *  problem the .info-tip bubble hit here). An inline line can't clip, stays
 *  readable, and doubles as the "next run" readout when nothing is hovered. */
export function ScheduleMiniCalendar({ schedules, onOpenCalendar, onNewSchedule, compact = false }: Props) {
  const { format } = useClockFormat()
  const use12h = format === '12'

  // Shared with the full calendar so the two can never disagree about the time —
  // minute-resolution is all a countdown needs, and the status-bar clock owns the
  // per-second tick.
  const now = useNow()

  const [view, setView] = useState(() => new Date(now.getFullYear(), now.getMonth(), 1))
  const [hovered, setHovered] = useState<string | null>(null)

  const cells = useMemo(() => monthGrid(view), [view])

  // Which schedules fall on each visible day — computed once per month/schedule
  // change rather than per cell per render.
  const byDay = useMemo(() => {
    const map = new Map<string, Schedule[]>()
    for (const d of cells) {
      const hits = schedulesOn(schedules, d)
      if (hits.length) map.set(toDateKey(d), hits)
    }
    return map
  }, [cells, schedules])

  const next = useMemo(() => upcoming(schedules, now)[0], [schedules, now])
  const todayKey = toDateKey(now)
  const monthLabel = view.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })

  const step = (months: number) =>
    setView(v => new Date(v.getFullYear(), v.getMonth() + months, 1))

  // The detail line: hovered day if any, else the next upcoming run.
  const hoveredRuns = hovered ? (byDay.get(hovered) ?? []) : []
  const detail = (() => {
    if (hovered) {
      const d = new Date(`${hovered}T00:00:00`)
      const dayLabel = d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
      if (!hoveredRuns.length) return { main: `${dayLabel} — nothing scheduled`, sub: 'Click to open the calendar' }
      const first = hoveredRuns[0]
      return {
        main: `${dayLabel} · ${hoveredRuns.length > 1 ? `${hoveredRuns.length} runs` : first.time}`,
        sub: hoveredRuns.length > 1
          ? hoveredRuns.map(s => `${s.time} ${s.label || 'Untitled'}`).join(' · ')
          : `${first.label || 'Untitled run'} · ${ENV_LABELS[first.env] ?? first.env}${first.enabled ? '' : ' · paused'}`,
      }
    }
    if (next) {
      return {
        main: `Next: ${formatWhen(next.at, use12h, now)}`,
        sub: `${next.sch.label || 'Untitled run'} · ${ENV_LABELS[next.sch.env] ?? next.sch.env} · ${formatCountdown(next.at, now)}`,
      }
    }
    return { main: 'Nothing scheduled', sub: 'Click a day to set up a run' }
  })()

  const navBtn =
    'flex h-[16px] w-[16px] shrink-0 cursor-pointer items-center justify-center rounded-tight border border-line-strong bg-card text-ui-xs leading-none text-secondary transition-colors duration-150 hover:border-line-accent hover:text-accent'

  if (compact) {
    return (
      <div>
        <div className="mb-1 flex items-center gap-1">
          <span className={SECTION_LABEL}>
            Scheduled Runs
          </span>
          <button
            type="button"
            onClick={onNewSchedule}
            aria-label="Schedule a new run"
            data-tip="Schedule a new run"
            className="hover-tip ml-auto cursor-pointer rounded-tight border border-line-strong bg-card px-1.5 py-0.5 text-ui-sm leading-none font-bold text-secondary transition-colors duration-150 hover:border-line-accent hover:text-accent"
          >
            +
          </button>
          <InfoTip tip="Runs you've scheduled. The month calendar is hidden because the window is short on height — click below to open the full calendar, which has everything. These fire on their own, even with the app closed, as long as this computer is on and signed in." />
        </div>
        {/* SAME ACCESSIBLE NAME as the month-title button in the tall layout, because it is the
            same action. This is the ONLY way to reach the full calendar when the window is short
            on height, and it had no name at all — so a screen reader announced whichever
            schedule happened to be summarised inside it, and nothing could ask for "the calendar
            opener" without knowing which layout it was looking at. The dialog-fitting suite was
            silently measuring one dialog fewer at the smallest window for exactly that reason. */}
        <button
          type="button"
          onClick={() => onOpenCalendar()}
          aria-label="Open the full calendar"
          className="btn-no-scale-press w-full cursor-pointer rounded-tight border border-line-strong bg-card/50 px-1.5 py-snug text-left transition-colors duration-150 hover:border-line-accent hover:bg-card-hover"
        >
          <div className="truncate text-ui-2xs font-semibold leading-cell text-primary">
            {detail.main}
          </div>
          <div className="truncate text-ui-2xs leading-cell text-muted">
            {next ? detail.sub : 'Click to open the calendar'}
          </div>
        </button>
      </div>
    )
  }

  return (
    // Natural height — deliberately NOT flex-1. Growing to fill made this one
    // section swallow ALL of the sidebar's leftover space, which pooled into two
    // big holes around the detail bar while every other section stayed pinched.
    // Spare space is now shared evenly between every section by the sidebar's own
    // computed gap (see useSidebarDensity's spread calculation).
    <div>
      {/* Header. The InfoTip is LAST (right edge) and keeps the DEFAULT bubble,
          which is right-anchored and grows leftward — the same arrangement
          QuickGroups documents. That's the only combination that fits: the
          sidebar is overflow-hidden at 228px, so a 170px bubble anchored at the
          left of a left-positioned icon clips off the window edge, while a
          rightward-growing one clips against the sidebar's right boundary.
          Anchored at the right edge and growing leftward, it lands fully inside. */}
      <div className="mb-1 flex items-center gap-1">
        <span className={SECTION_LABEL}>
          Scheduled Runs
        </span>
        <button
          type="button"
          onClick={onNewSchedule}
          aria-label="Schedule a new run"
          data-tip="Schedule a new run"
          className="hover-tip ml-auto cursor-pointer rounded-tight border border-line-strong bg-card px-1.5 py-0.5 text-ui-sm leading-none font-bold text-secondary transition-colors duration-150 hover:border-line-accent hover:text-accent"
        >
          +
        </button>
        <InfoTip tip="Runs you've scheduled. Dots mark days with a run. Click any day to open the full calendar there, or the month name to just open it. These fire on their own — even with the app closed — as long as this computer is on and signed in." />
      </div>

      {/* Month nav — the title is a button so "click the mini calendar" opens the
          full one, as distinct from clicking a specific day. */}
      <div className="mb-1 flex items-center gap-1">
        <button type="button" onClick={() => step(-1)} className={navBtn} aria-label="Previous month">‹</button>
        <button
          type="button"
          onClick={() => onOpenCalendar()}
          aria-label="Open the full calendar"
          data-tip="Open the full calendar"
          className="hover-tip btn-no-scale-press min-w-0 flex-1 cursor-pointer truncate rounded-tight px-1 py-0.5 text-center text-ui-xs font-bold text-primary transition-colors duration-150 hover:bg-card-hover hover:text-accent"
        >
          {monthLabel}
        </button>
        <button type="button" onClick={() => step(1)} className={navBtn} aria-label="Next month">›</button>
      </div>

      {/* Weekday initials */}
      <div className="grid grid-cols-7 gap-px">
        {WEEKDAY_INITIALS.map((w, i) => (
          <div key={i} className={`text-center ${GRID_LABEL}`}>
            {w}
          </div>
        ))}
      </div>

      {/* Day grid */}
      <div className="grid grid-cols-7 gap-px" onMouseLeave={() => setHovered(null)}>
        {cells.map((d, i) => {
          const key = toDateKey(d)
          const inMonth = d.getMonth() === view.getMonth()
          const isToday = key === todayKey
          const runs = byDay.get(key) ?? []
          const isHovered = hovered === key
          // One marker for the day, so pick the state that matters most: something
          // still to come outranks history, and a failure outranks a success.
          const states = runs.map(s => dayRunState(s, d))
          const dayState: DayRunState =
            states.includes('upcoming') ? 'upcoming'
            : states.includes('failed') ? 'failed'
            : states.includes('ran') ? 'ran'
            : states.includes('no-record') ? 'no-record'
            : 'paused' 
          return (
            <button
              key={`${key}-${i}`}
              type="button"
              onClick={() => onOpenCalendar(key)}
              onMouseEnter={() => setHovered(key)}
              onFocus={() => setHovered(key)}
              aria-label={`${d.toLocaleDateString(undefined, { dateStyle: 'full' })}${runs.length ? `, ${runs.length} scheduled run${runs.length > 1 ? 's' : ''}` : ''}`}
              className={`relative flex h-[18px] cursor-pointer flex-col items-center justify-center rounded-tight border transition-colors duration-100 ${
                isToday ? 'border-line-active' : 'border-transparent'
              } ${isHovered ? 'bg-card-hover' : ''} ${inMonth ? '' : 'opacity-30'}`}
            >
              <span
                className={`text-ui-2xs leading-none ${
                  isToday ? 'font-bold text-accent' : 'font-semibold text-secondary'
                }`}
              >
                {d.getDate()}
              </span>
              {/* Run marker. One dot for a single run, a wider bar for several —
                  at this size stacking multiple dots is unreadable. */}
              {runs.length > 0 && (
                <span
                  className="absolute bottom-[2px] rounded-full"
                  style={{
                    height: '3px',
                    width: runs.length > 1 ? '9px' : '3px',
                    background: dayRunColor(dayState),
                  }}
                />
              )}
            </button>
          )
        })}
      </div>

      {/* Hover / next-run detail, vertically CENTRED in the space between the grid
          and the sidebar's bottom section (flex-1 + items-center on this wrapper).
          Height is left to the content with symmetric py, rather than pinned to a
          fixed px value: every state renders exactly two truncated lines, so the
          height is inherently stable — the earlier fixed 26px was BELOW what two
          lines need, which is what squeezed the second line against the bottom. */}
      {/* Sits directly under the grid with a normal gap. It used to be centred in
          a flex-1 wrapper, which is what created the two large holes the user
          reported — the leftover space belongs to the whole sidebar, not to this
          one section. */}
      <div className="mt-1.5">
        <div className="w-full rounded-tight border border-line-strong bg-card/50 px-1.5 py-snug">
          <div
            className="truncate text-ui-2xs font-semibold leading-cell"
            style={{ color: hovered && !hoveredRuns.length ? 'var(--color-muted)' : 'var(--color-primary)' }}
          >
            {detail.main}
          </div>
          <div className="truncate text-ui-2xs leading-cell text-muted">{detail.sub}</div>
        </div>
      </div>
    </div>
  )
}
