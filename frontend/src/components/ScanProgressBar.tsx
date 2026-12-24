import { useEffect, useRef, useState } from 'react'
import { apiPostOk } from '../api'
import { BUSY } from '../ui'
import { useScanProgress } from '../hooks/useScanProgress'
import type { ScanKind } from '../hooks/useScanProgress'

const KIND_ICON: Record<ScanKind, string> = {
  env_switch: '🔄',
  update_new: '🔍',
  update_all: '⚠️',
  sync: '★',
}

const PHASE_LABEL: Record<'discovery' | 'sync', string> = {
  discovery: 'Discovering models',
  sync: 'Syncing Popular & Favorites',
}

// How long the bar lingers on "Done!" before disappearing on its own.
const LINGER_MS = 3000

/** Big, hard-to-miss bottom status bar for the 4 background scan triggers
 *  (environment switch, Update New Models, Update All Models, Sync Popular
 *  & Favorites) — rendered once at the App level (see App.tsx) so it shows
 *  on both Dashboard and Catalog and keeps updating regardless of which
 *  page is active. Deliberately NON-blocking: sits fixed at the bottom,
 *  covering only the less-critical tail of whatever page is showing (Run
 *  Log on Dashboard, the end of the grid on Catalog) — the header, nav,
 *  and Start Run button are never covered. Minimizes to a slim one-line
 *  strip that stays visible the whole time rather than disappearing, so
 *  it's never fully out of sight while something's running. */
export function ScanProgressBar() {
  const progress = useScanProgress()
  const [minimized, setMinimized] = useState(false)
  const [visible, setVisible] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const hideTimer = useRef<number | null>(null)
  const wasActive = useRef(false)

  // Cancel the in-flight scan. Sync uses its own endpoint; everything else
  // (Update New / Update All / environment switch) goes through cancel-discovery
  // — which, for an env switch, also rolls the active environment back to the
  // original (see server.py's _cancel_discovery).
  const handleCancel = async () => {
    setCancelling(true)
    const endpoint = progress.kind === 'sync' ? '/api/cancel-sync' : '/api/cancel-discovery'
    await apiPostOk(endpoint, {}) // the poll reflects the wind-down either way
  }

  useEffect(() => {
    if (progress.active && !wasActive.current) {
      // A fresh scan just started — always re-expand, even if a previous
      // one was left minimized, so a new event is never missed.
      setMinimized(false)
      setCancelling(false)
    }
    if (!progress.active || progress.done) setCancelling(false)
    wasActive.current = progress.active

    if (progress.active) {
      setVisible(true)
      if (hideTimer.current) {
        clearTimeout(hideTimer.current)
        hideTimer.current = null
      }
      if (progress.done) {
        hideTimer.current = window.setTimeout(() => setVisible(false), LINGER_MS)
      }
    }
  }, [progress.active, progress.done])

  useEffect(() => () => {
    if (hideTimer.current) clearTimeout(hideTimer.current)
  }, [])

  if (!visible) return null

  const kind = progress.kind ?? 'update_new'
  const icon = progress.failed ? '⚠️' : progress.done ? '✅' : KIND_ICON[kind]
  const total = progress.category_total ?? 0
  const index = progress.category_index ?? 0
  const pct = total > 0 ? Math.min(100, Math.round((index / total) * 100)) : 0
  const phaseText = progress.phase ? PHASE_LABEL[progress.phase] : ''

  if (minimized) {
    return (
      <div className="fixed inset-x-0 bottom-0 z-[var(--z-chrome)] flex items-center gap-2.5 border-t border-line-accent bg-panel px-4 py-1.5 text-ui-xs backdrop-blur-xl [animation:riseIn_0.3s_var(--ease-smooth)_both]">
        <span className="text-[13px] leading-none">{icon}</span>
        <span className="font-semibold text-primary">{progress.label}</span>
        {total > 0 && !progress.finalizing && <span className="text-muted">{index}/{total}</span>}
        {progress.finalizing && <span className="text-muted">verifying</span>}
        <div className="prog-track h-1 max-w-[160px] flex-1" role="progressbar" aria-label="Scan progress"
             aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress.done ? 100 : pct}>
          <div className="prog-fill" style={{ width: `${progress.done ? 100 : pct}%` }} />
        </div>
        <span className="truncate text-muted">{progress.detail}</span>
        <div className="ml-auto flex shrink-0 items-center gap-1">
          {!progress.done && (
            <button
              type="button"
              onClick={handleCancel}
              disabled={cancelling}
              className={`hover-tip rounded-tight px-1.5 py-0.5 text-ui-xs font-semibold text-err hover:bg-err/15 ${BUSY}`}
              data-tip="Cancel this scan"
            >{cancelling ? 'Cancelling…' : '✕ Cancel'}</button>
          )}
          <button
            type="button"
            onClick={() => setMinimized(false)}
            className="hover-tip rounded-tight px-1.5 py-0.5 text-ui-xs font-bold text-accent hover:bg-accent-dim"
            aria-label="Expand the scan progress bar"
            data-tip="Expand"
          >▲</button>
        </div>
      </div>
    )
  }

  return (
    // pointer-events-none on the full-width wrapper so its empty left/right
    // gutters don't sit as an invisible click-sheet over whatever's at the
    // bottom of the page (e.g. the sidebar's Minimize to Tray button) — only
    // the centered card below re-enables pointer events.
    <div className="pointer-events-none fixed inset-x-0 bottom-0 z-[var(--z-chrome)] [animation:slideUp_0.32s_var(--ease-spring)_both]">
      {/* bg-overlay, not bg-panel — bg-panel is a "glass" token capped at
          just 12% alpha in its own definition, so no opacity modifier on
          top of it can ever push it past that ceiling (bg-panel/85 was
          actually rendering at ~10% effective alpha, barely different from
          bg-panel/15). bg-overlay is already defined at exactly 85% alpha
          in both themes (same token used for tooltips/error bubbles that
          need to stay legible regardless of background) — genuinely 85%
          opaque here. The minimized strip stays on bg-panel — it's a thin
          line, not a big card, and doesn't need the extra solidity. */}
      <div className="pointer-events-auto mx-auto max-w-3xl rounded-t-card border border-b-0 border-line-accent bg-overlay px-5 pt-3.5 pb-4 shadow-[var(--shadow-panel),var(--shadow-glow)] backdrop-blur-xl backdrop-saturate-140">
        <div className="flex items-center gap-2">
          <span className="text-[20px] leading-none">{icon}</span>
          <span className="text-ui-md font-bold text-primary">{progress.label}</span>
          {phaseText && (
            <span className="rounded-full bg-accent-dim px-2 py-0.5 text-ui-2xs font-semibold tracking-label text-accent uppercase">{phaseText}</span>
          )}
          <div className="ml-auto flex items-center gap-1.5">
            {!progress.done && (
              <button
                type="button"
                onClick={handleCancel}
                disabled={cancelling}
                className={`rounded-tight border border-err/30 bg-err/12 px-2.5 py-1 text-ui-xs font-semibold text-err transition-colors duration-150 hover:bg-err/20 ${BUSY}`}
              >{cancelling ? 'Cancelling…' : '■ Cancel'}</button>
            )}
            <button
              type="button"
              onClick={() => setMinimized(true)}
              className="hover-tip rounded-tight px-2 py-1 text-ui-sm font-bold text-secondary hover:bg-card"
              aria-label="Minimize the scan progress bar"
              data-tip="Minimize"
            >▼</button>
          </div>
        </div>

        {/* ANNOUNCED AS A PROGRESS BAR. The scan's phase and count were drawn and never said; the
            run's own status line already speaks (StatusBar), this is the other long wait (C21). */}
        <div className="prog-track mt-3 h-2" role="progressbar" aria-label="Scan progress"
             aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress.done ? 100 : pct}>
          <div className="prog-fill" style={{ width: `${progress.done ? 100 : pct}%` }} />
        </div>

        <div className="mt-2 flex items-center justify-between gap-3 text-ui-xs">
          <span className={`truncate ${progress.failed ? 'text-warn' : 'text-secondary'}`}>
            {progress.failed
              ? "Reverted — scan didn't complete"
              : progress.done
              ? 'Done!'
              : progress.finalizing
              ? <>{progress.category_label || 'Running final verification'}…</>
              : progress.category_label
              ? <>Category <b className="text-primary">{index}</b> of <b className="text-primary">{total}</b> — {progress.category_label}</>
              : 'Starting…'}
          </span>
          <span className="truncate text-muted">{progress.detail}</span>
        </div>
      </div>
    </div>
  )
}
