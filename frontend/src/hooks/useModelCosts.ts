
export interface ModelCostEntry {
  estimated?: number
  measured_at?: string
  // Real generation time (seconds) from the last confirmed success — see
  // otoy_automation.py's watch_pending_confirmations (#5 time-ETA capture).
  duration?: number
}

import { useSharedPoll } from './sharedPoll'

const POLL_MS = 5000

/** Polls the live per-model cost cache (model_costs.json via /api/model-costs)
 *  — read fresh from disk rather than from run_log.json's `costs` snapshot, so
 *  the pre-run estimate reflects the CURRENT active queue even if it differs
 *  from whatever queue was active during the last run. Costs only change after
 *  a run finishes, so a slower poll than useRunLog's is fine. */
export function useModelCosts() {
  // Through the shared poller: one timer for this endpoint however many components ask, and the
  // unchanged-answer comparison lives there instead of being written out a fourth time. The
  // endpoint answers with an ETag, so an unchanged poll costs a header and no body at all.
  return useSharedPoll<Record<string, ModelCostEntry>>('/api/model-costs', POLL_MS) ?? {}
}
