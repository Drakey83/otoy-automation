import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPostOk } from '../api'
import type { ClaudeStatus } from '../types'

/** The one Claude switch, shown in several places and the same everywhere.
 *
 *  IT USED TO BE TWO, and the second one is what produced a report claiming "Claude is not
 *  connected on this machine" to somebody who had just turned Claude ON. The sidebar's button
 *  set one value; whether a finished run could ask Claude was a SECOND value, set somewhere
 *  else; and a run needed both. "i had the claude button turned to on" — they had, and the app
 *  demanded a second switch they were never shown. The instruction that settles it was already
 *  given: "all of these controls should be connected and should be persistent between
 *  selections and pages and popup menus." One switch. On means on.
 *
 *  ON MEANS: the Claude page is available, the chat answers, and a finished run asks Claude
 *  once about its failures. Off means none of that, anywhere, and nothing spends a credit.
 *
 *  IT STARTS OFF, which is the important half. Until the switch existed, a machine with Claude
 *  Code installed had every run ask it: nobody opted in, and the first anyone would know was
 *  the usage.
 *
 *  STORED WHERE THE ENGINE CAN READ IT. A run is its own process started long after the switch
 *  was flipped, so it lives in the same ui_prefs.json file the engine reads fresh each time —
 *  not in the browser, where a run could never see it. The old second key (claude_on_runs) is
 *  still written alongside, equal to the switch, so an engine from before the collapse reads
 *  the same answer.
 */
export function useClaudeSwitches() {
  const [enabled, setEnabledLocal] = useState(false)
  const [available, setAvailable] = useState(false)
  // THE WHOLE STATUS, not one boolean of it. The Claude page used to be handed a made-up one -
  // route null, no key, a fixed "connected on this machine" sentence - while the sidebar row
  // showed the server's real words: two surfaces, two answers, on the question this project
  // had already fixed once (C18).
  const [claude, setClaude] = useState<ClaudeStatus | null>(null)
  const [loaded, setLoaded] = useState(false)

  // WHETHER THERE IS ANYTHING TO SWITCH ON, read here as well as in the sidebar's own status
  // row. The tab bar has to know — a page hidden "if claude isnt connected" cannot be decided
  // from the switch alone — and the alternative was a second copy of the polling hook that
  // carries this, which would double a poll to learn one boolean.
  //
  // ONE READ, NOT A POLL, and refreshed when it can actually have changed: flipping the switch,
  // and coming back to the window (which is when somebody has been off installing Claude Code).
  const refresh = useCallback(() => {
    apiGet<{ claude_enabled?: boolean } | null>('/api/get-ui-prefs', null)
      .then(p => { if (p) setEnabledLocal(p.claude_enabled === true) })
      .finally(() => setLoaded(true))
    apiGet<{ claude?: ClaudeStatus } | null>('/api/schedules', null)
      .then(d => {
        if (!d) return
        setAvailable(d.claude?.available === true)
        if (d.claude) setClaude(d.claude)
      })
  }, [])

  useEffect(() => {
    refresh()
    const onFocus = () => refresh()
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [refresh])

  const setEnabled = useCallback((on: boolean) => {
    setEnabledLocal(on)
    // Sent as a patch rather than the whole file: this is the same prefs file the warning
    // opt-outs and the edit-verification switch use, and writing a whole object back would
    // erase whichever of them was set in another tab. claude_on_runs travels with it — equal,
    // always — so nothing reading the old key can ever disagree with the switch.
    void apiPostOk('/api/save-ui-prefs', { claude_enabled: on, claude_on_runs: on })
  }, [])

  return { enabled, available, loaded, setEnabled, refresh, claude }
}
