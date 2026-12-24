import { useEffect, useMemo, useRef, useState } from 'react'
import type { Model, RunProgress } from '../types'
import type { ModelCostEntry } from './useModelCosts'
import { visibleInterval } from './useVisibleInterval'

export interface RunEta {
  etaSeconds: number
  knownCount: number
  unknownCount: number
}

/** Shared ETA calculation — sums the last-measured duration for every active
 *  model that HASN'T finished yet (waiting or running), not just a count,
 *  since each model's own typical time can differ hugely (a TTS model vs. a
 *  slow video model). Models with no measured duration yet are counted
 *  separately (unknownCount) rather than guessed at with a fabricated
 *  average — an honest "unknown" beats a made-up number that could be
 *  wildly wrong.
 *
 *  Extracted out of RunControls.tsx (2026-07-10) so the sidebar countdown
 *  has one place for this logic — a header progress bar also used to read
 *  from this hook but was removed (2026-07-10, user request: it didn't
 *  behave the way they wanted and was more confusing than useful).
 *
 *  FIX (2026-07-10): the original version only recomputed etaSeconds when
 *  progress.results changed — i.e. only the instant a model finished — so
 *  between completions (which can be minutes apart for slow models) the
 *  displayed number sat completely frozen, looking broken ("the numbers
 *  didn't count at all"). Now the raw per-model-duration sum is treated as
 *  a BASELINE, anchored to the real time it was computed, and a 1s ticker
 *  subtracts real elapsed time from it every render — so the countdown
 *  actually counts down, and resets to a fresh baseline the instant a
 *  model completes and the sum changes. */
export function useRunEta(progress: RunProgress, models: Model[], modelCosts: Record<string, ModelCostEntry>): RunEta | null {
  const baseline = useMemo(() => {
    if (!progress.running) return null
    let etaSeconds = 0, knownCount = 0, unknownCount = 0
    for (const m of models) {
      if (!m.active) continue
      const status = progress.results[m.name]?.status
      if (status === 'success' || status === 'success_pending' || status === 'failed') continue
      const dur = modelCosts[m.name]?.duration
      if (dur != null) { etaSeconds += dur; knownCount++ }
      else unknownCount++
    }
    if (knownCount === 0 && unknownCount === 0) return null
    return { etaSeconds, knownCount, unknownCount }
  }, [progress.running, progress.results, models, modelCosts])

  // Anchor: the baseline estimate + the real time it was computed, so the
  // displayed number can tick down every second in between recalculations.
  const anchorRef = useRef<{ eta: RunEta; at: number } | null>(null)
  const [, forceTick] = useState(0)

  useEffect(() => {
    if (!baseline) {
      anchorRef.current = null
      return
    }
    anchorRef.current = { eta: baseline, at: Date.now() }
  }, [baseline])

  // The countdown is derived from an anchor timestamp at render, so skipping ticks while the
  // window is hidden cannot make it drift — it recomputes correctly the moment it is seen.
  useEffect(() => {
    if (!baseline) return
    return visibleInterval(() => forceTick(t => t + 1), 1000)
  }, [baseline])

  if (!baseline || !anchorRef.current) return null
  const elapsed = Math.floor((Date.now() - anchorRef.current.at) / 1000)
  const etaSeconds = Math.max(0, anchorRef.current.eta.etaSeconds - elapsed)
  return { ...anchorRef.current.eta, etaSeconds }
}
