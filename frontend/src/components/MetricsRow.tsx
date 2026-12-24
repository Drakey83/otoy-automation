import type { RunProgress } from '../types'
import { SECTION_LABEL } from '../ui'
import { useCountUp } from '../hooks/useCountUp'

interface Props {
  progress: RunProgress
  // When true (edit mode — Phase 2 running, or the "Edit Test" view selected),
  // the SAME five counters just relabel to "Edit …" and read from editResults,
  // instead of a second row of counters being added.
  viewingEditResults?: boolean
}

type Tone = 'ok' | 'err' | 'accent' | 'pending' | 'edit-ok' | 'edit-pending'

// Complete literal strings (no interpolation) so Tailwind's scanner keeps each
// utility. 'pending' = light green (--color-pending, the "Started"/1-of-2 key
// color); 'ok' = dark green (--color-ok, the "Confirmed"/2-of-2 key color).
const TONE_CLASS: Record<Tone, string> = {
  ok: 'text-ok',
  err: 'text-err',
  accent: 'text-accent',
  pending: 'text-pending',
  'edit-ok': 'text-edit-ok',
  'edit-pending': 'text-edit-pending',
}

function Metric({ label, value, tone, historical }: { label: string; value: number; tone?: Tone; historical?: number }) {
  const toneClass = tone ? TONE_CLASS[tone] : 'text-primary'
  const displayValue = useCountUp(value)
  // historical = the original run's value for this same metric, shown as a small
  // FADED sub-line inside the SAME card (not a second row of counters) so the
  // first run's numbers stay visible for reference during the edit pass.
  return (
    <div className="rounded-panel border border-line-strong bg-card px-3 py-2 shadow-[var(--edge-highlight)] transition-colors duration-300">
      <div className={SECTION_LABEL}>{label}</div>
      <div className={`mt-0.5 font-mono text-ui-num font-bold tabular-nums ${toneClass}`}>{displayValue}</div>
      {historical != null && (
        <div className="mt-0.5 font-mono text-ui-2xs tabular-nums text-muted">original {historical.toLocaleString()}</div>
      )}
    </div>
  )
}

export function MetricsRow({ progress, viewingEditResults = false }: Props) {
  if (viewingEditResults) {
    // Same five cards, just relabelled "Edit …" and reading from editResults.
    // Edit-test totals derive purely from editResults' current keys — there's no
    // separate "queued for Phase 2" figure from the backend, so "Edit Total"
    // grows as jobs submit rather than being known upfront. Started = reached at
    // least the first success pass (1 of 2); Confirmed = fully-verified (2 of 2).
    // Colors match the edit-round Status Key: pale purple/pink Started, deep
    // purple/pink Confirmed.
    const editVals = Object.values(progress.editResults)
    // The round's PLANNED size, reported by the backend. Counting results instead made
    // this read "1" while nine models were queued, climbing as the round went rather
    // than stating the size of the job. Falls back to the count for an older run log.
    const editTotal = progress.editTotal || editVals.length
    const editStarted = editVals.filter(r => r.status === 'success' || r.status === 'success_pending').length
    const editConfirmed = editVals.filter(r => r.status === 'success').length
    const editFailed = editVals.filter(r => r.status === 'failed').length
    const editRemaining = Math.max(editTotal - editStarted - editFailed, 0)
    return (
      // SAME five fields — relabelled "Edit …", each carrying its original-run
      // value as a faded "orig N" sub-line (no second row of counters).
      <div className="grid grid-cols-[repeat(auto-fit,minmax(88px,1fr))] gap-2.5 px-4 py-2.5 [@media(max-width:900px)]:gap-1.5">
        <Metric label="Edit Total" value={editTotal} historical={progress.total} />
        <Metric label="Edit Started" value={editStarted} tone="edit-pending" historical={progress.succeeded} />
        <Metric label="Edit Confirmed" value={editConfirmed} tone="edit-ok" historical={progress.confirmedSucceeded} />
        <Metric label="Edit Failed" value={editFailed} tone="err" historical={progress.failed} />
        <Metric label="Edit Remaining" value={editRemaining} tone="accent" historical={progress.remaining} />
      </div>
    )
  }

  return (
    <div className="grid grid-cols-[repeat(auto-fit,minmax(88px,1fr))] gap-2.5 px-4 py-2.5 [@media(max-width:900px)]:gap-1.5">
      <Metric label="Total" value={progress.total} />
      {/* SUCCEEDED split into two per user request, colored to match the Status
          Key: Started = generation began (1 of 2) → light green (pending tone);
          Confirmed = verified via Usage History (2 of 2) → dark green (ok tone). */}
      <Metric label="Started" value={progress.succeeded} tone="pending" />
      <Metric label="Confirmed" value={progress.confirmedSucceeded} tone="ok" />
      <Metric label="Failed" value={progress.failed} tone="err" />
      <Metric label="Remaining" value={progress.remaining} tone="accent" />
      {/* Only appears once a balance has actually been read (credit_balance_start
          set at run start). Updates in REAL TIME during the run: the watcher
          re-reads the live balance at every success confirmation
          (_refresh_credits_spent in otoy_automation.py), so credits_spent
          (start − current) ticks up as models finish, then settles at the final
          total at run end. */}
      {progress.creditsSpent != null && (
        <Metric label="Credits Spent" value={progress.creditsSpent} />
      )}
    </div>
  )
}
