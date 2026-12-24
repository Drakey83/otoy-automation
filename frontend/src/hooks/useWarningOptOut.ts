import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPostOk } from '../api'

/** "Don't show this again" for a confirmation dialog, remembered per preference key.
 *
 *  Stored in ui_prefs.json (server-side) rather than localStorage. The Edit
 *  Verification warning originally used localStorage and reappeared on every single
 *  turn-on for the user — a webview's local storage is not a durable place to keep a
 *  preference, since it goes away with a cleared cache, a reinstall, or a rebuilt
 *  shell. ui_prefs.json is the same file every other setting lives in, so an
 *  acknowledgement now lasts as long as the rest of them.
 *
 *  Starts as `hidden: true` so a dialog can never flash open during the initial
 *  load, before the server has answered. */
export function useWarningOptOut(prefKey: string) {
  const [hidden, setHidden] = useState(true)

  useEffect(() => {
    // Null on failure keeps `hidden` as it is (true until the server answers) — a failed read
    // must not flash a dialog that was opted out of.
    apiGet<Record<string, unknown> | null>('/api/get-ui-prefs', null)
      .then(prefs => { if (prefs) setHidden(prefs[prefKey] === true) })
  }, [prefKey])

  const hideFromNowOn = useCallback(() => {
    setHidden(true)
    void apiPostOk('/api/save-ui-prefs', { [prefKey]: true })
  }, [prefKey])

  return { hidden, hideFromNowOn }
}
