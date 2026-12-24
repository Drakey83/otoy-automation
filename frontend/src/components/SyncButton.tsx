import { useState, useRef, useEffect } from 'react'

interface Props {
  /** From the app's shared /api/status poll — the same poll that now owns the sync RESULT.
   *
   *  This button used to take onSyncDone and onReloadModels as well, and fired them from its
   *  own duplicate poll of /api/status. That endpoint deletes the result as it serves it, so
   *  the two polls raced for a one-shot and about half of all syncs finished with no popup and
   *  the result destroyed. Both props are gone rather than left unused: an unused callback is
   *  an invitation to wire this back up the way that broke it. See App.tsx's sync_result
   *  effect for where the popup and the model reload happen now. */
  syncRunning: boolean
}

export function SyncButton({ syncRunning }: Props) {
  const [loading, setLoading]   = useState(false)
  const [syncError, setSyncError] = useState<string | null>(null)
  const mountedRef = useRef(true)

  useEffect(() => {
    mountedRef.current = true
    return () => { mountedRef.current = false }
  }, [])

  const handleSync = async () => {
    if (loading || syncRunning) return
    setLoading(true)
    setSyncError(null)
    try {
      // START IT, THEN GET OUT OF THE WAY.
      //
      // This used to run its own 2-second poll of /api/status until sync_running went false,
      // and then fire the completion popup from whatever it read. But /api/status is
      // DESTRUCTIVE: it returns sync_result.json and deletes it in the same breath, so the
      // result reaches exactly one reader. The app already polls that endpoint continuously,
      // so the two raced — roughly half the time the shared poll won, this one saw
      // sync_running false with sync_result null, and the popup never appeared while the
      // result was already destroyed. Nothing errored. The sync just seemed to finish
      // silently, sometimes.
      //
      // The shared poll owns the result now (see App.tsx). This button only starts the job
      // and reflects `syncRunning`, which comes from that same poll — so the popup arrives
      // even if this button has been unmounted by a tab change in the meantime.
      // raw fetch on purpose: the HTTP status code appears in the error message — see api.ts's header
      const res = await fetch('/api/sync-popular-favorites', { method: 'POST' })
      if (!res.ok) throw new Error(`Sync trigger failed: HTTP ${res.status}`)
      // A REFUSAL IS NOT A START. The endpoint answers 200 with {started:false, reason} when
      // something else holds the browser — a run still confirming, a scan, a scheduled run —
      // and reading that as success left the button spinning against a sync that never began.
      const body = await res.json().catch(() => null)
      if (body && body.started === false) {
        throw new Error(body.reason
          ? `Sync did not start — ${body.reason}.`
          : 'Sync did not start.')
      }
    } catch (e) {
      if (mountedRef.current) setSyncError(e instanceof Error ? e.message : 'Sync failed')
    } finally {
      if (mountedRef.current) setLoading(false)
    }
  }

  const busy = loading || syncRunning

  return (
    <div className="flex flex-col gap-1">
      <button
        type="button"
        onClick={handleSync}
        disabled={busy}
        className={`flex w-full items-center justify-center gap-1.5 rounded-panel border py-2 text-ui-sm font-semibold transition-all duration-150 ${
          busy
            ? 'cursor-not-allowed border-line bg-input text-disabled'
            : 'sheen cursor-pointer border-line-accent bg-accent-dim text-accent hover:shadow-[var(--shadow-glow)]'
        }`}
      >
        <span className={`inline-block ${busy ? 'animate-spin' : ''}`}>↺</span>
        {busy ? 'Syncing…' : 'Sync Popular & Favorites'}
      </button>
      {syncError && (
        <div className="text-center text-ui-xs text-err">
          {syncError}
        </div>
      )}
    </div>
  )
}
