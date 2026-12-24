import { useState, useEffect } from 'react'
import type { RunProgress } from '../types'
import { useClockFormat } from '../hooks/useClockFormat'
import { visibleInterval } from '../hooks/useVisibleInterval'

interface Props {
  progress: RunProgress
  // When true, this bar describes the edit-verification (Phase 2) pass
  // instead of the original run — set by Dashboard.tsx while the user is
  // looking at the "Edit Test" view of the Queue grid.
  viewingEditResults?: boolean
}

function statusText(p: RunProgress, viewingEdit: boolean): string {
  if (viewingEdit) {
    const editVals = Object.values(p.editResults)
    if (p.phase === 'edit_running' || p.phase === 'edit_draining') return 'Running edit tests…'
    if (editVals.length === 0) return 'Waiting for edit tests…'
    const editSucceeded = editVals.filter(r => r.status === 'success' || r.status === 'success_pending').length
    const editFailed = editVals.filter(r => r.status === 'failed').length
    return `Edit tests complete · ${editSucceeded} succeeded · ${editFailed} failed`
  }
  if (p.running) return `Generating ${p.currentModel ?? 'model'}…`
  if (!p.hasLog) return 'Waiting for a run…'
  // A run is NOT over when the queue empties. Submitting the last model releases the run
  // flag, but the automation keeps going — polling the site's history to confirm each
  // generation actually finished, which is the second half of "2 of 2" and takes minutes.
  //
  // Saying "Run complete" at that point was wrong twice over: it claimed a result that
  // was not yet confirmed, and for a scheduled run it announced success several minutes
  // before the Slack report and the environment handback, leaving the user waiting with
  // nothing on screen explaining what for. Reported as "seemed like 5 minutes".
  //
  // Now everything lands together: this says what is still happening until the run is
  // genuinely finished, and only then does it read complete.
  if (p.phase === 'draining') {
    const done = p.confirmedSucceeded + p.failed
    return `Confirming results… ${done} of ${p.total} checked`
  }
  if (p.succeeded > 0 || p.failed > 0) return `Run complete · ${p.succeeded} succeeded · ${p.failed} failed`
  return 'Waiting for a run…'
}

export function StatusBar({ progress, viewingEditResults = false }: Props) {
  // Live wall clock on the right edge (mockup .statustime) — mono, dim.
  // Always renders in the viewer's own system timezone (Date does this for
  // free); the 12h/24h format defaults to whatever the browser's locale
  // would pick (e.g. New Zealand defaults 12h) and is click-toggleable,
  // persisted per-browser the same way useTheme.ts persists dark/light.
  const [now, setNow] = useState(() => new Date())
  const { format, toggle } = useClockFormat()
  // A CLOCK NOBODY CAN SEE DOES NOT NEED TO TICK. This repainted the time once a second for
  // the whole life of the app, including the hours it spends in the tray during a run.
  // visibleInterval fires again the instant the window is looked at, and the value is read
  // from the clock at render — so what you see on returning is right, not a second stale.
  useEffect(() => visibleInterval(() => setNow(new Date()), 1000), [])

  return (
    // No border-b: the separator underneath is a real .hr-shadow-line element
    // (rendered by Dashboard right after this bar) so it matches every other
    // section divider in the app — same colour, same soft shadow, and sized and
    // positioned in DEVICE pixels so display scaling can't render it thinner than
    // its neighbours. A CSS border can't be snapped that way, and `border-line` was
    // also a weaker colour than the dividers it sat alongside.
    <div className="relative flex-shrink-0 overflow-hidden">
      <div className="relative z-10 flex flex-wrap items-center gap-2.5 px-4 py-2 text-ui-sm text-secondary">
        <span
          className={`h-2 w-2 flex-shrink-0 rounded-full ${
            progress.running ? 'pulse-dot bg-accent shadow-[0_0_7px_var(--color-accent)]' : 'bg-line-strong'
          }`}
        />
        {/* THE APP'S WHOLE JOB IS TO REPORT WHAT A RUN IS DOING, and it said none of it out
            loud. This sentence is recomputed on every poll — "Generating X…", "Confirming
            results… 4 of 12 checked", "Run complete · 9 succeeded · 1 failed" — and a screen
            reader was never told it changed, across runs that last hours.
            `polite` rather than `assertive`: it should be read at the next natural pause, not
            cut across whatever the operator is doing. `aria-atomic` so the whole sentence is
            re-read rather than only the word that changed, which on its own is meaningless. */}
        <span role="status" aria-live="polite" aria-atomic="true">
          {statusText(progress, viewingEditResults)}
        </span>
        <button
          type="button"
          onClick={toggle}
          data-tip={`Switch to ${format === '12' ? '24' : '12'}-hour clock`}
          className="hover-tip ml-auto cursor-pointer rounded-tight px-1 font-mono opacity-65 transition-opacity hover:opacity-100 hover:text-primary"
        >
          {now.toLocaleTimeString(undefined, { hour12: format === '12', hour: '2-digit', minute: '2-digit', second: '2-digit' })}
        </button>
      </div>
    </div>
  )
}
