import { useState, useEffect, useCallback } from 'react'
import { apiGet, apiPostOk } from '../api'
import { visibleInterval } from './useVisibleInterval'

/** "Post THIS run's results to Slack" — a per-run opt-in for runs the user starts
 *  by hand. Scheduled runs always report and are not affected by this.
 *
 *  Deliberately NOT a sticky setting (explicit user choice): it arms one run, and
 *  the automation clears it once that run finishes, so a throwaway test can never
 *  quietly post weeks later because someone left a switch on. `reload()` exists so
 *  the switch can catch up with that server-side clear the moment a run ends —
 *  otherwise it would keep showing ON while the stored value had already gone off,
 *  which is exactly the kind of lie that makes a control untrustworthy.
 *
 *  The "this arms one run" explanation and its opt-out live in useWarningOptOut,
 *  shared with the Edit Verification warning — this hook only owns the armed flag. */
export function useSlackManualReport() {
  const [enabled, setState] = useState(false)

  const reload = useCallback(() => {
    // Null on failure so a transient miss keeps the current value rather than disarming it.
    apiGet<{ slackReportManualRun?: boolean } | null>('/api/get-ui-prefs', null)
      .then(prefs => { if (prefs) setState(prefs.slackReportManualRun === true) })
  }, [])

  useEffect(() => { reload() }, [reload])

  // SELF-CORRECT WHILE ARMED. The Dashboard also reloads on the running -> not-running
  // edge, but that is a single moment: miss it (the app reopened after the run, the phase
  // never flipped the way this expected, a fetch failed) and the switch shows ON for a run
  // that finished long ago. Reported exactly that way after a manual run.
  //
  // Only polled while this believes it is ARMED, because that is the only direction it can
  // be wrong in — the stored flag never turns itself back ON. So there is no poll at all in
  // the normal idle case, and no way for the poll to fight the user's own click.
  // ...and not while the window is in the tray either. This asked the server every three
  // seconds for as long as the switch was armed, whether or not anyone could see the answer.
  // Skipping is safe here for the same reason the poll exists at all: the flag only ever moves
  // in one direction, so a tick missed while hidden is caught by the one that fires the instant
  // the window is looked at again.
  useEffect(() => {
    if (!enabled) return
    return visibleInterval(reload, 3000)
  }, [enabled, reload])

  const save = useCallback((patch: Record<string, boolean>) => {
    void apiPostOk('/api/save-ui-prefs', patch)
  }, [])

  const setEnabled = useCallback((next: boolean) => {
    setState(next)
    save({ slackReportManualRun: next })
  }, [save])

  return { enabled, setEnabled, reload }
}
