import { useMemo } from 'react'
import type { Model } from '../types'
import type { ModelCostEntry } from '../hooks/useModelCosts'
import { computeQueueCostEstimate } from '../utils/queueCostEstimate'
import { useCountUp } from '../hooks/useCountUp'
import { InfoTip } from './InfoTip'

interface Props {
  models: Model[]
  costs: Record<string, ModelCostEntry>
  balance: number | null
  // When Edit Verification is ON, every confirmed success is generated a SECOND
  // time (the edit rerun), so the run costs roughly double — reflect that here.
  editVerificationEnabled?: boolean
}

/** Live running total of the active queue's ESTIMATED cost — updates
 *  immediately as models are checked/unchecked in Catalog, not just once
 *  Start Run is clicked (per user request: "add up the estimated cost in
 *  real time as you populate the queue"). Lives in the app-level top nav bar
 *  (App.tsx) rather than inside Dashboard specifically, since Catalog —
 *  where the queue actually gets populated — needs to see it live too.
 *  Purely informational, never blocks starting a run (user explicitly chose
 *  "never block" over a confirm-gate modal). */
export function RunCostEstimate({ models, costs, balance, editVerificationEnabled = false }: Props) {
  const { total, known, unknown } = useMemo(
    () => computeQueueCostEstimate(models, costs),
    [models, costs],
  )

  // Edit Verification re-runs each confirmed success once → ~2× the queue cost.
  // A pre-run upper estimate (not every model necessarily succeeds), so it's
  // shown with the same "~"/"+" hedging the base estimate already uses.
  const effectiveTotal = editVerificationEnabled ? total * 2 : total
  const displayValue = useCountUp(effectiveTotal)
  if (known + unknown === 0) return null   // empty queue — nothing to estimate

  const overBudget = balance != null && effectiveTotal > balance
  // known === 0 is NOT the same thing as "this queue costs 0" — it means we
  // have NO measured cost for ANY active model (all first-timers). Showing
  // "~0 credits queued" there reads as "this is free," which is wrong — show
  // an honest "cost unknown" instead. A live screenshot caught this exact
  // case: a queue of 6 never-run models displayed "~0 credits queued".
  const allUnknown = known === 0

  return (
    <div className={`flex items-center gap-1.5 px-1 ${overBudget ? 'text-err' : 'text-secondary'}`}>
      {allUnknown ? (
        <span className="text-ui-xs font-semibold text-muted">cost unknown</span>
      ) : (
        <>
          {/* Fixed width for the same reason as the balance — see CreditBalance. */}
          <span className={`inline-block min-w-[6ch] text-right font-mono text-ui-sm font-bold tabular-nums ${overBudget ? 'text-err' : 'text-primary'}`}>
            {displayValue.toLocaleString()}
          </span>
          {/* "cr queued" shortens to "cr" when the bar is tight — see CreditBalance for why.
              The hover explanation still says what it is in full. */}
          <span className="text-ui-xs text-muted">
            cr{unknown > 0 ? '+' : ''}<span className="hidden min-[1100px]:inline"> queued</span>
          </span>
        </>
      )}
      <InfoTip
        className="info-tip--below"
        tip={
          allUnknown
            ? `None of the ${unknown} active model(s) have ever been run before, so no cost estimate is available yet — it'll be measured the first time each one runs.`
            : (overBudget
                ? `⚠ This estimate exceeds your current balance (${balance!.toLocaleString()}). `
                : '') +
              `Estimated cost of the active queue, based on each model's last-measured cost` +
              (unknown > 0
                ? `. ${unknown} model${unknown === 1 ? '' : 's'} in the queue ${unknown === 1 ? 'has' : 'have'} never been run yet, so ${unknown === 1 ? 'its' : 'their'} cost isn't known — the real total will likely be higher than shown.`
                : `. All ${known} active models have a measured cost.`) +
              (editVerificationEnabled
                ? ' Doubled (~2×) because Edit Verification is on — each confirmed success is generated a second time through its Edit form.'
                : '')
        }
      />
    </div>
  )
}
