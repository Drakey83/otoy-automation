import { useState, useEffect } from 'react'
import { BUSY, SECTION_LABEL } from '../ui'
import type { Model, RunProgress } from '../types'
import type { ModelCostEntry } from '../hooks/useModelCosts'
import { useRunEta } from '../hooks/useRunEta'
import { formatDuration } from '../utils/formatDuration'
import { InfoTip } from './InfoTip'
import { visibleInterval } from '../hooks/useVisibleInterval'

interface Props {
  progress: RunProgress
  /** Returns whether the ask reached the engine. `void` here is what let a failed Stop
   *  leave the button saying "Stopping…" over a run that was still going. */
  onStop: () => void | Promise<boolean | void>
  onRetry: () => void
  // Needed for the run ETA — which specific active models are still waiting
  // (not just how many), matched against their last-measured duration.
  models: Model[]
  modelCosts: Record<string, ModelCostEntry>
}

function formatElapsedMs(ms: number): string {
  if (ms < 0 || Number.isNaN(ms)) return ''
  const s = Math.floor(ms / 1000)
  const m = Math.floor(s / 60)
  return m > 0 ? `${m}m ${s % 60}s` : `${s}s`
}

/** Sidebar Run Controls (mockup): shimmer progress bar, current-model line
 *  with pulse dot, ✓/✕/elapsed stats, Stop + Retry Failed buttons.
 *  Start Run lives in the page header, not here. */
export function RunControls({ progress, onStop, onRetry, models, modelCosts }: Props) {
  const { running, currentModel, succeeded, failed, total, startTime, endTime, hasLog } = progress
  const done = succeeded + failed
  const pct = total > 0 ? Math.round((done / total) * 100) : 0

  const eta = useRunEta(progress, models, modelCosts)

  // FIX: this used to always compute Date.now() - startTime on every render,
  // which kept climbing forever after the run finished (nothing ever froze
  // it — any unrelated re-render, e.g. from the 2s status poll, recomputed
  // it against the current wall clock). While running, tick live off
  // Date.now(); once stopped, freeze at end_time - start_time — a real
  // duration that a viewer coming back hours later still reads correctly,
  // where the old code would have shown hours of bogus "elapsed" time.
  const [, setTick] = useState(0)
  // Already idle between runs; now also idle while the window is hidden, which is most of a
  // run. The elapsed figure is computed from the start timestamp at render, so returning to
  // the window shows the true elapsed time rather than a resumed count.
  useEffect(() => {
    if (!running) return
    return visibleInterval(() => setTick(t => t + 1), 1000)
  }, [running])

  const elapsed = startTime
    ? running
      ? formatElapsedMs(Date.now() - new Date(startTime).getTime())
      : endTime
        ? formatElapsedMs(new Date(endTime).getTime() - new Date(startTime).getTime())
        : ''
    : ''

  // Optimistic "Stopping…" state — Cancel can take a few seconds to actually
  // land server-side, and with no feedback the click reads as if it did
  // nothing. This makes the click register instantly regardless of how long
  // the backend takes to actually wind down.
  const [stopping, setStopping] = useState(false)
  useEffect(() => { if (!running) setStopping(false) }, [running])
  // AND IT TAKES THE WORD BACK IF THE ASK NEVER LANDED. The optimistic state above is right -
  // Cancel genuinely takes a few seconds - but it was optimistic with no way to be wrong. If the
  // request itself failed, the button said "Stopping…" forever over a run that was still going.
  const [stopFailed, setStopFailed] = useState(false)
  const handleStop = async () => {
    setStopping(true)
    setStopFailed(false)
    const asked = await onStop()
    if (asked === false) {
      setStopping(false)
      setStopFailed(true)
    }
  }

  return (
    <div>
      <div className={`mb-2 ${SECTION_LABEL}`}>
        Run Controls
      </div>

      {running && (
        <>
          <div className="prog-track">
            <div className="prog-fill" style={{ width: `${Math.max(pct, 4)}%` }} />
          </div>
          <div className="my-cozy flex items-center gap-1.5 overflow-hidden text-ui-xs whitespace-nowrap text-secondary">
            <span className="pulse-dot h-1.5 w-1.5 flex-shrink-0 rounded-full bg-accent shadow-[0_0_6px_var(--color-accent)]" />
            <span className="truncate">{currentModel ?? 'Preparing next model…'}</span>
          </div>
          {/* THE ROW ALWAYS EXISTS; ONLY ITS WORDS COME AND GO.
              Reported as "the sidebar on dashboard randomly shifts up and down during a run".
              This whole row used to be conditional, so the moment there was no estimate it
              stopped taking up any space and everything below it jumped a line — then jumped
              back when the estimate returned. There are two ordinary ways to have no estimate:
              the countdown's anchor is set in an effect, so the first render after a run starts
              has none; and once every queued model has finished but the run is still winding
              down there is nothing left to estimate. Neither is rare, and each one moved the
              sidebar.
              A non-breaking space holds exactly one line when there is nothing to say — no
              invented wording, no guessed pixel height, and nothing left to shift. */}
          <div className="mb-cozy flex items-center gap-1 text-ui-xs text-muted">
            {eta ? (
              <>
              <span>~{formatDuration(eta.etaSeconds)} remaining</span>
              <InfoTip
                tip={
                  eta.unknownCount > 0
                    ? `Estimated from ${eta.knownCount} model(s) with a measured typical time. ${eta.unknownCount} model(s) in the remaining queue have never been run before, so their time isn't known yet — the real remaining time will likely be higher than shown.`
                    : `Estimated from all ${eta.knownCount} remaining model(s)' last-measured generation time.`
                }
              />
              </>
            ) : <span>&nbsp;</span>}
          </div>
        </>
      )}

      {(running || (hasLog && done > 0)) && (
        <div className="mb-roomy flex flex-wrap gap-2.5 text-ui-xs text-secondary">
          <b className="font-bold text-ok">✓ {succeeded}</b>
          <b className="font-bold text-err">✕ {failed}</b>
          {elapsed && <span>{elapsed}</span>}
        </div>
      )}

      {!running && (!hasLog || done === 0) && (
        <div className="mb-roomy text-ui-xs leading-relaxed text-muted">
          Idle — press ▶ Start Run in the header to begin.
        </div>
      )}

      {/* Only rendered when it actually holds a button. Idle with no failures, this
          row is empty — and an empty row still made the last text block's bottom
          margin count, which is what left a 27px pocket above the divider here
          while every other boundary in the sidebar measured ~17px. */}
      {(running || failed > 0) && (
      <div className="flex gap-1.5">
        {running && (
          <button
            type="button"
            onClick={handleStop}
            disabled={stopping}
            className={`flex-1 rounded-control border border-err/30 bg-err/12 py-1.5 text-center text-ui-xs font-semibold text-err transition-colors duration-150 hover:bg-err/20 ${BUSY}`}
          >{stopping ? '■ Stopping…' : stopFailed ? '■ Stop — try again' : '■ Stop'}</button>
        )}
        {failed > 0 && !running && (
          <button
            type="button"
            onClick={onRetry}
            className="flex-1 rounded-control border border-accent/30 bg-transparent py-1.5 text-center text-ui-xs font-semibold text-accent transition-colors duration-150 hover:bg-accent-dim"
          >↺ Retry Failed ({failed})</button>
        )}
      </div>
      )}
    </div>
  )
}
