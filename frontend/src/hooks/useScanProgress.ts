
export type ScanKind = 'env_switch' | 'update_new' | 'update_all' | 'sync'

export interface ScanProgress {
  active: boolean
  kind?: ScanKind
  label?: string
  phase?: 'discovery' | 'sync'
  category_index?: number
  category_total?: number
  category_label?: string
  detail?: string
  done?: boolean
  // True once the 8 numbered categories are finished and the run is in its
  // finalize/verify phase — the bar then shows the phase label alone
  // ("Running final verification…") instead of a stale "Category 8 of 8 — …".
  finalizing?: boolean
  // Set by server.py's _watch_scan_completion when an environment-switch
  // scan fails or is cancelled (e.g. closing its browser windows) and the
  // active environment gets reverted server-side — `label` is already
  // rewritten to "Reverting to X" at that point, so the bar just needs to
  // style itself differently, not recompute any wording of its own.
  failed?: boolean
}

import { useSharedPoll } from './sharedPoll'

const POLL_MS = 1000

/** Powers the bottom ScanProgressBar — polls whichever of the 4 scan
 *  triggers (environment switch, Update New Models, Update All Models, Sync
 *  Popular & Favorites) is currently running. `active: false` means nothing
 *  has ever run, or the bar has already shown and dismissed the last one's
 *  completion. A tight 1s poll (vs the usual 2s elsewhere) because this is
 *  meant to feel like a live, in-your-face status, not a background detail. */
export function useScanProgress(): ScanProgress {
  // MOUNTED FOUR TO FIVE TIMES AT ONCE — App, ScanProgressBar, and twice more inside
  // useEnvironments, which is itself mounted twice on the Dashboard. Each instance ran its own
  // 1s timer, so the app asked the server the same question four or five times a second, for as
  // long as it was open, to receive the same 155-byte answer. None of those callers was wrong;
  // the hook had no way to notice the others.
  return useSharedPoll<ScanProgress>('/api/scan-progress', POLL_MS) ?? { active: false }
}
