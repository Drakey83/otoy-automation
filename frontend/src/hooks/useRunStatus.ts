import { useState, useEffect, useCallback, useRef } from 'react'
import { apiPost, apiPostOk } from '../api'
import { startPolling } from './pollSchedule'
import type { RunStatus } from '../types'
import { noteTrayFlagFromStatus } from '../utils/appHidden'

const POLL_MS = 2000

export function useRunStatus() {
  const [status, setStatus] = useState<RunStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const lastRaw = useRef<string | null>(null)

  useEffect(() => {
    // AbortController cancels in-flight fetches on unmount, preventing
    // stale responses from updating state after the component is gone.
    const controller = new AbortController()
    const { signal } = controller

    const poll = async () => {
      try {
        // raw fetch on purpose: abort signal + raw-text dedupe, and its failure is what raises
        // the offline banner — see api.ts's header
        const res = await fetch('/api/status', { signal })
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        // Compare as text and drop an unchanged poll, same reasoning as useRunLog: a fresh
        // object every two seconds re-rendered everything downstream for no new information.
        const raw = await res.text()
        if (raw !== lastRaw.current) {
          lastRaw.current = raw
          const next = JSON.parse(raw) as RunStatus
          // WHERE THE INTERFACE FINDS OUT IT IS BACK ON SCREEN. Restoring the window is done by
          // the desktop shell, from a thread watching a flag file; nothing tells this document
          // about it, and `document.hidden` may never have said it was gone in the first place.
          // The server reports that same flag, so this poll — which happens anyway — is the one
          // place both directions are observed. Unchanged answers are dropped above, so this
          // runs only when something actually moved.
          noteTrayFlagFromStatus(Boolean((next as { tray_hidden?: boolean }).tray_hidden))
          setStatus(next)
        }
        setError(null)
      } catch (e) {
        // Ignore abort errors — they're intentional on unmount/cleanup
        if (e instanceof Error && e.name === 'AbortError') return
        setError(e instanceof Error ? e.message : 'Connection error')
      }
    }

    // Was a plain setInterval, so it asked a minimised window for the run status every two
    // seconds for the whole length of a run. It keeps its own fetch — it reports a connection
    // error the shared feed has no way to expose, and that error is what raises the offline
    // banner — but the schedule is no longer its own business.
    const stop = startPolling(poll, POLL_MS, () => !controller.signal.aborted)
    return () => { controller.abort(); stop() }
  }, [])

  // FIX: these were POSTing to /api/start-run, /api/stop-run, /api/retry-failed
  // — none of which exist on the backend (real routes are /api/run-automation
  // and /api/cancel-automation; there is no dedicated retry endpoint, not even
  // in the old dashboard.html — "Retry Failed" has never had backend support).
  // Every click silently 404'd and was swallowed by the catch block, so the
  // Start Run button appeared to do nothing.
  // `editRound` tells the backend that Edit Verification is on, because the BACKEND now
  // starts the second half — this page used to, and then a refresh at the wrong second
  // lost it entirely, while a scheduled run with the app open got two.
  const startRun = useCallback(async (
    opts?: { editRound?: boolean },
  ): Promise<{ started: boolean; reason?: string }> => {
    const res = await apiPost<{ started: boolean; reason?: string }>(
      '/api/run-automation', { editRound: !!opts?.editRound })
    if (!res) {
      console.error('[useRunStatus] startRun failed')
      return { started: false, reason: 'request failed' }
    }
    return res
  }, [])

  // IT SAYS WHETHER IT WORKED. This swallowed every failure into console.error and returned
  // nothing, so the caller had no way to know - and the caller had already switched its button
  // to "Stopping…" the moment it was pressed. A failed Stop therefore left a run going with a
  // button that said it was stopping, permanently, and the only way to find out was to open the
  // developer console. Of about thirty failure sites in the interface this is the one that lies
  // to the operator about a run that is still spending credits.
  //
  // ONE RETRY FIRST, and only for the transport. The engine is on loopback and the usual cause
  // of a failure here is that it was mid-restart; asking twice costs a few hundred milliseconds
  // and turns most of these into no event at all. A refusal from the server is NOT retried -
  // that is an answer, not a dropped call.
  const stopRun = useCallback(async (): Promise<boolean> => {
    for (let attempt = 0; attempt < 2; attempt++) {
      if (await apiPostOk('/api/cancel-automation')) return true
      console.error('[useRunStatus] stopRun failed')
      if (attempt === 0) await new Promise(r => setTimeout(r, 400))
    }
    return false
  }, [])

  // Discovery lives on this hook (not a separate poller) because /api/status
  // already carries discovery_running/discovery_result on every 2s poll —
  // a second hook polling the same endpoint would just risk desyncing.
  const runDiscovery = useCallback(async (): Promise<{ started: boolean; reason?: string }> => {
    const res = await apiPost<{ started: boolean; reason?: string }>('/api/run-discovery')
    if (!res) {
      console.error('[useRunStatus] runDiscovery failed')
      return { started: false, reason: 'request failed' }
    }
    return res
  }, [])

  const runDiscoveryFull = useCallback(async (): Promise<{ started: boolean; reason?: string }> => {
    const res = await apiPost<{ started: boolean; reason?: string }>('/api/run-discovery-full')
    if (!res) {
      console.error('[useRunStatus] runDiscoveryFull failed')
      return { started: false, reason: 'request failed' }
    }
    return res
  }, [])

  return { status, error, startRun, stopRun, runDiscovery, runDiscoveryFull }
}
