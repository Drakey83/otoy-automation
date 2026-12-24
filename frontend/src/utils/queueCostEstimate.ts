import type { Model } from '../types'
import type { ModelCostEntry } from '../hooks/useModelCosts'

export interface QueueCostEstimate {
  total: number
  known: number
  unknown: number
}

/** Sums the active queue's last-measured cost — shared by the collapsed
 *  credits-widget badge and the expanded RunCostEstimate view, so both stay
 *  in sync off one calculation instead of two copies drifting apart. */
export function computeQueueCostEstimate(models: Model[], costs: Record<string, ModelCostEntry>): QueueCostEstimate {
  const active = models.filter(m => m.active)
  let total = 0, known = 0, unknown = 0
  for (const m of active) {
    const est = costs[m.name]?.estimated
    if (est != null) { total += est; known++ } else { unknown++ }
  }
  return { total, known, unknown }
}
