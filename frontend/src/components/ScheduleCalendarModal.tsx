import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import type { Schedule } from '../types'
import { Modal } from './Modal'
import { StatusDot } from './StatusDot'
import { InfoTip } from './InfoTip'
import { useClockFormat } from '../hooks/useClockFormat'
import { useNow } from '../hooks/useNow'
import {
  DAY_RUN_STATE_LABEL, WEEKDAY_INITIALS, dayRunColor, dayRunState, formatCountdown,
  formatWhen, monthGrid, schedulesOn, toDateKey, upcoming,
} from '../utils/scheduleTime'
import { ENV_LABELS, REPEAT_LABELS, SOURCE_LABELS } from '../utils/scheduleLabels'
import { BTN, GRID_LABEL, SECTION_LABEL } from '../ui'

interface Props {
  open: boolean
  schedules: Schedule[]
  /** Day to open on ('YYYY-MM-DD') — set when the sidebar mini calendar was
   *  clicked on a specific day, so the full view lands on that month with the
   *  day highlighted instead of always opening on today. */
  focusDate?: string
  onClose: () => void
  /** Clicking a day opens the form pre-filled with that date. */
  onPickDay: (dateKey: string) => void
  onEditSchedule: (sch: Schedule) => void
  /** Remove one schedule (and its Windows task). */
  onDeleteSchedule: (id: string) => void
  /** Remove every schedule and every Windows task behind them. */
  onClearAll: () => void
  onOpenSlackSetup: () => void
  slackConfigured: boolean
}

/** The full month calendar, opened from the sidebar mini calendar. Days carry a
 *  dot per scheduled run, hovering explains what's scheduled, and clicking any
 *  day opens the scheduler form for that date. Grid geometry and weekday labels
 *  come from utils/scheduleTime so this and the mini calendar always agree. */
export function ScheduleCalendarModal({
  open, schedules, focusDate, onClose, onPickDay, onEditSchedule, onDeleteSchedule,
  onClearAll, onOpenSlackSetup, slackConfigured,
}: Props) {
  const { format } = useClockFormat()
  const use12h = format === '12'
  // Ticks: everything here is time-relative — countdowns, "Today", and whether a day
  // has already passed. This used to be a `useMemo(() => new Date(), [])`, frozen for
  // as long as the dialog stayed open, so a run due at 11:15 still read "in 8 min" an
  // hour later.
  const today = useNow()
  const [view, setView] = useState(() => new Date(today.getFullYear(), today.getMonth(), 1))

  // Jump to the focused day's month each time the dialog opens (or the focus
  // changes) — without this, clicking a September day in the mini calendar would
  // open the full view still showing July.
  // Deliberately NOT dependent on `today`: it now ticks, and re-running this on every
  // tick would yank the month back from wherever the user had browsed to.
  useEffect(() => {
    if (!open) return
    const d = focusDate ? new Date(`${focusDate}T00:00:00`) : new Date()
    if (!Number.isNaN(d.getTime())) setView(new Date(d.getFullYear(), d.getMonth(), 1))
  }, [open, focusDate])

  const cells = useMemo(() => monthGrid(view), [view])

  // Which schedules land on each visible day — computed once per month rather
  // than per-cell-per-render.
  const byDay = useMemo(() => {
    const map = new Map<string, Schedule[]>()
    for (const d of cells) {
      const hits = schedulesOn(schedules, d)
      if (hits.length) map.set(toDateKey(d), hits)
    }
    return map
  }, [cells, schedules])

  // Every schedule, soonest first, with the ones that have no upcoming occurrence
  // (paused, or a one-off already in the past) kept at the end rather than dropped —
  // `upcoming` filters those out, which is what made them unreachable.
  const allRuns = useMemo(() => {
    const withNext = upcoming(schedules, today)
    const seen = new Set(withNext.map(x => x.sch.id))
    const rest = schedules
      .filter(s => !seen.has(s.id))
      .map(sch => ({ sch, at: null as Date | null }))
    return [...withNext, ...rest]
  }, [schedules, today])
  const [confirmingId, setConfirmingId] = useState<string | null>(null)
  const [clearAllOpen, setClearAllOpen] = useState(false)
  // Never leave a half-finished confirmation showing next time this opens.
  useEffect(() => {
    if (!open) { setConfirmingId(null); setClearAllOpen(false) }
  }, [open])
  const monthLabel = view.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })
  const todayKey = toDateKey(today)

  const step = (months: number) =>
    setView(v => new Date(v.getFullYear(), v.getMonth() + months, 1))

  const navBtn =
    'cursor-pointer rounded-control border border-line-strong bg-card px-2 py-1 text-ui-sm font-semibold text-secondary transition-all duration-150 hover:border-line-accent hover:text-accent'

  if (!open) return null

  // Double-portal, matching EnvironmentSwitchConfirmModal: this is rendered from
  // inside the sidebar, whose transform/filter would otherwise become the
  // containing block for Modal's fixed overlay.
  return createPortal(
    <Modal open={open} onClose={onClose} icon="🗓" title="Scheduled Runs" width={620}>
      {/* Month header */}
      <div className="flex items-center gap-2">
        <button type="button" onClick={() => step(-1)} className={navBtn} aria-label="Previous month">‹</button>
        <div className="flex-1 text-center text-ui-md font-bold text-primary">{monthLabel}</div>
        <button
          type="button"
          onClick={() => setView(new Date(today.getFullYear(), today.getMonth(), 1))}
          className={navBtn}
        >
          Today
        </button>
        <button type="button" onClick={() => step(1)} className={navBtn} aria-label="Next month">›</button>
      </div>

      {/* Weekday header */}
      <div className="grid grid-cols-7 gap-1">
        {WEEKDAY_INITIALS.map((w, i) => (
          <div key={i} className={`text-center ${GRID_LABEL}`}>
            {w}
          </div>
        ))}
      </div>

      {/* Day grid */}
      <div className="grid grid-cols-7 gap-1">
        {cells.map(d => {
          const key = toDateKey(d)
          const inMonth = d.getMonth() === view.getMonth()
          const isToday = key === todayKey
          const runs = byDay.get(key) ?? []
          const tip = runs.length
            ? runs
                .map(
                  s =>
                    `${s.time} · ${s.label || 'Untitled run'} (${ENV_LABELS[s.env] ?? s.env})`
                    // Name the state in words as well as colour, so hovering explains
                    // what a dot means without consulting the key.
                    + ` — ${DAY_RUN_STATE_LABEL[dayRunState(s, d, today)]}`,
                )
                .join('\n') + '\n\nClick to add another run on this day.'
            : 'Click to schedule a run on this day.'

          return (
            <button
              key={key}
              type="button"
              onClick={() => onPickDay(key)}
              // The full date, not just the number shown in the cell. A month grid carries
              // days either side of the month it is titled with, so a given number can
              // appear twice — "29" is both late July and late August in the August grid.
              // Anything identifying a cell by its number alone silently picks the wrong one.
              data-day={key}
              data-tip={tip}
              className={`card-error-tip relative flex h-[52px] cursor-pointer flex-col items-center justify-start rounded-control border px-1 pt-1 transition-all duration-150 hover:border-line-accent hover:bg-card-hover ${
                // The day arrived-at from the mini calendar gets the strongest
                // treatment, so a click there visibly lands somewhere.
                key === focusDate
                  ? 'border-line-active bg-accent-dim'
                  : isToday
                    ? 'border-line-active bg-card'
                    : 'border-line-strong bg-card'
              } ${inMonth ? '' : 'opacity-35'}`}
            >
              <span
                className={`text-ui-sm leading-none ${
                  isToday ? 'font-bold text-accent' : 'font-semibold text-secondary'
                }`}
              >
                {d.getDate()}
              </span>
              {runs.length > 0 && (
                <span className="mt-1 flex flex-wrap items-center justify-center gap-hair">
                  {/* Colour carries the STATE, not just enabled/disabled: a day that
                      has already run reads differently from one still to come, and a
                      day that passed without running differently again. */}
                  {runs.slice(0, 4).map(s => (
                    <span
                      key={s.id}
                      className="h-snug w-snug rounded-full"
                      style={{ background: dayRunColor(dayRunState(s, d, today)) }}
                    />
                  ))}
                  {runs.length > 4 && (
                    <span className="text-ui-2xs leading-none text-muted">+{runs.length - 4}</span>
                  )}
                </span>
              )}
            </button>
          )
        })}
      </div>

      {/* A key for the dot colours. Four states with no legend is just coloured dots —
          and the states are the point of the colouring. Mirrors the Status Key's habit
          of naming every colour it uses. */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-ui-2xs text-muted">
        {/* No 'paused' entry: a paused schedule is deliberately NOT dotted on the
            calendar (it can't fire), so naming its colour here would promise something
            that never appears. Paused runs are marked in the list below instead. */}
        {/* Labels come from the single shared map, so the key and a day's hover text can
            never drift apart. */}
        {(['upcoming', 'ran', 'failed', 'no-record'] as const).map(state => (
          <span key={state} className="flex items-center gap-1">
            <span
              className="h-snug w-snug shrink-0 rounded-full"
              style={{ background: dayRunColor(state) }}
            />
            {DAY_RUN_STATE_LABEL[state]}
          </span>
        ))}
      </div>

      <div className="hr-shadow-line -mx-6" />

      {/* EVERY schedule, with visible Edit and Cancel on each row.
          Two problems this replaces:
            * it listed only the soonest FOUR, so anything further out was
              unreachable from here;
            * it listed only schedules with a NEXT OCCURRENCE, because `upcoming`
              drops the rest — which silently hid every PAUSED schedule and every
              past one-off, leaving no way to edit or delete them at all.
          Editing was also only discoverable by hovering a tooltip: the row was
          clickable but nothing said so, which is why it read as "no way to change
          or cancel it". */}
      <div>
        <div className="mb-1.5 flex items-center gap-1">
          <span className={SECTION_LABEL}>
            Scheduled Runs{allRuns.length > 0 ? ` (${allRuns.length})` : ''}
          </span>
          <InfoTip tip="Every run you've scheduled, soonest first. Edit changes when it runs or what it runs; Cancel removes it, and stops Windows firing it." />
          <div className="flex-1" />
          {allRuns.length > 0 && (
            <button
              type="button"
              onClick={() => setClearAllOpen(true)}
              className="cursor-pointer text-ui-xs font-semibold text-secondary underline decoration-dotted underline-offset-2 hover:text-[color:var(--color-err)]"
            >Clear all</button>
          )}
        </div>
        {allRuns.length === 0 ? (
          <div className="text-ui-xs text-muted">
            Nothing scheduled. Click any day above to set up a run.
          </div>
        ) : (
          // Scrolls rather than growing: this dialog must not outgrow a short window.
          <div className="flex max-h-[188px] flex-col gap-1 overflow-y-auto [scrollbar-gutter:stable] pr-0.5">
            {allRuns.map(({ sch, at }) => {
              const confirming = confirmingId === sch.id
              return (
                <div
                  key={sch.id}
                  className={`flex items-center gap-2 rounded-control border border-line-strong bg-card px-2.5 py-1.5 transition-colors duration-150 ${
                    sch.enabled === false ? 'opacity-60' : ''
                  }`}
                >
                  <span className="w-[132px] shrink-0 truncate text-ui-xs font-semibold text-primary">
                    {at ? formatWhen(at, use12h, today) : 'No upcoming run'}
                  </span>
                  <span className="w-[52px] shrink-0 text-ui-xs text-muted">
                    {sch.enabled === false ? 'Paused' : at ? formatCountdown(at, today) : '—'}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-ui-xs text-secondary">
                    {sch.label || 'Untitled run'}
                    <span className="text-muted">
                      {' · '}
                      {ENV_LABELS[sch.env] ?? sch.env}
                      {' · '}
                      {SOURCE_LABELS[sch.source] ?? sch.source}
                    </span>
                  </span>
                  {sch.repeat !== 'once' && (
                    <span className="hover-tip shrink-0 text-ui-2xs text-muted" data-tip={REPEAT_LABELS[sch.repeat]}>↻</span>
                  )}
                  {confirming ? (
                    // Two-step rather than a dialog: cancelling one run is easily
                    // redone, so a full confirmation modal would be heavier than the
                    // action deserves — but a bare one-click delete next to Edit is
                    // too easy to hit by accident.
                    <span className="flex shrink-0 items-center gap-1">
                      <span className="text-ui-2xs text-muted">Sure?</span>
                      <button
                        type="button"
                        onClick={() => { onDeleteSchedule(sch.id); setConfirmingId(null) }}
                        className="btn-no-scale-press cursor-pointer rounded-tight border border-err/40 bg-err/16 px-1.5 py-0.5 text-ui-2xs font-bold text-err"
                      >Yes</button>
                      <button
                        type="button"
                        onClick={() => setConfirmingId(null)}
                        className="btn-no-scale-press cursor-pointer rounded-tight border border-line-strong px-1.5 py-0.5 text-ui-2xs font-semibold text-secondary"
                      >No</button>
                    </span>
                  ) : (
                    <span className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        onClick={() => onEditSchedule(sch)}
                        className="btn-no-scale-press cursor-pointer rounded-tight border border-line-strong bg-card px-1.5 py-0.5 text-ui-2xs font-semibold text-secondary transition-colors duration-150 hover:border-line-accent hover:text-accent"
                      >Edit</button>
                      <button
                        type="button"
                        onClick={() => setConfirmingId(sch.id)}
                        className="btn-no-scale-press cursor-pointer rounded-tight border border-line-strong bg-card px-1.5 py-0.5 text-ui-2xs font-semibold text-secondary transition-colors duration-150 hover:border-err/50 hover:text-[color:var(--color-err)]"
                      >Cancel</button>
                    </span>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* Clearing EVERYTHING gets a real dialog — it's several actions at once and
          there's no undo. The count is stated so it can't be confused with cancelling
          the one run you were looking at. */}
      <Modal
        open={clearAllOpen}
        onClose={() => setClearAllOpen(false)}
        icon="⚠"
        title={`Clear all ${allRuns.length} scheduled run${allRuns.length === 1 ? '' : 's'}?`}
        tone="danger"
        width={420}
        actions={
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setClearAllOpen(false)}
              className={`flex-1 ${BTN.default}`}
            >Keep them</button>
            <button
              type="button"
              onClick={() => { onClearAll(); setClearAllOpen(false) }}
              className={`flex-1 ${BTN.danger}`}
            >Clear all</button>
          </div>
        }
      >
        <div className="text-ui-sm leading-relaxed text-secondary">
          Removes every schedule listed here, and removes them from Windows so none of
          them can fire. Runs already in progress aren't affected.
        </div>
        <div className="text-ui-xs leading-relaxed text-muted">
          There's no undo — you'd have to set them up again.
        </div>
      </Modal>

      {/* Slack status — surfaced here because a scheduled run you never hear
          about is the failure mode this whole feature exists to prevent. */}
      <button
        type="button"
        onClick={onOpenSlackSetup}
        className="btn-no-scale-press flex w-full cursor-pointer items-center gap-2 rounded-control border border-line-strong bg-card/60 px-2.5 py-2 text-left transition-all duration-150 hover:border-line-accent hover:bg-card-hover"
      >
        {/* Red, not grey, while unset. Grey reads as "just information"; this is the
            failure mode the whole scheduling feature exists to avoid — a run nobody hears
            about — so it should look like a problem until it is fixed. */}
        <StatusDot color={slackConfigured ? 'var(--color-ok)' : 'var(--color-err)'} />
        <span
          className="min-w-0 flex-1 text-ui-xs leading-relaxed"
          style={slackConfigured ? undefined : { color: 'var(--color-err)' }}
        >
          {slackConfigured ? (
            <span className="text-secondary">
              <b className="text-primary">Slack connected</b> — reports post automatically after each
              scheduled run.
            </span>
          ) : (
            <>
              <b>Slack not set up</b> — scheduled runs still work, they just won't report
              anywhere. <span className="font-bold underline decoration-dotted">Set up Slack</span>
            </>
          )}
        </span>
        <span
          className="shrink-0 text-ui-xs font-semibold"
          style={{ color: slackConfigured ? 'var(--color-accent)' : 'var(--color-err)' }}
        >
          {slackConfigured ? 'Change' : 'Set up'}
        </span>
      </button>
    </Modal>,
    document.body,
  )
}
