import { useState, useEffect, useCallback, useRef } from 'react'
import { apiPostOk } from '../api'
import { startPolling } from './pollSchedule'
import type { Model, ModelData } from '../types'

const POLL_MS = 2000

export function useModels() {
  const [models, setModels] = useState<Model[]>([])
  // THE LATEST LIST, readable without re-creating callbacks. A bulk write sends the whole active
  // set, and it must be the set as it is when the request LEAVES — a snapshot captured when the
  // click happened would silently un-queue everything clicked after it.
  const modelsRef = useRef<Model[]>([])
  modelsRef.current = models
  const [lastScan, setLastScan] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  // Timestamp of the last local mutation (toggle / replace / delete). The
  // background poll skips a beat right after a mutation so an in-flight
  // optimistic flip isn't briefly reverted by a poll that reads the file
  // before the backend has finished writing it.
  const lastMutationAt = useRef(0)

  // The server's tag for the catalog we already hold, so a poll can ask "changed?" instead of
  // downloading megabytes to find out.
  const catalogTag = useRef<string | null>(null)

  // Names with a toggleActive() request currently in flight. Guards against
  // a single physical click firing two rapid "click" events (double-click
  // chatter, seen on some mice/trackpads) hitting the same still-mounted
  // button before React removes it from the list — without this, the second
  // event re-enters toggleActive for the same name and flips it straight
  // back off, so a model appears to add itself then vanish a moment later.
  const togglesInFlight = useRef<Set<string>>(new Set())

  const load = useCallback(async () => {
    // Reset loading on every call so the UI reflects in-progress reloads
    setLoading(true)
    try {
      // No If-None-Match here on purpose: an explicit reload should always fetch.
      // raw fetch on purpose: reads the ETag header and the status code — see api.ts's header
      const res = await fetch('/api/model-catalog')
      if (!res.ok) throw new Error(`Server returned ${res.status}`)
      catalogTag.current = res.headers.get('ETag')
      const data: ModelData = await res.json()
      setModels(data.models ?? [])
      setLastScan(data.last_scan ?? null)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unknown error loading models')
    } finally {
      setLoading(false)
    }
  }, [])

  // Background poll — keeps the queue/model list live so changes made to
  // models_discovered.json from OUTSIDE this UI (e.g. a run reconfigured via
  // the backend API, or another window) show up within ~2s instead of only
  // on a manual reload. Silent: never toggles `loading`, so it doesn't flash
  // the whole panel on every tick.
  useEffect(() => {
    load()
    const controller = new AbortController()
    const poll = async () => {
      if (Date.now() - lastMutationAt.current < POLL_MS + 500) return  // let a fresh mutation settle first
      try {
        // ASK BEFORE DOWNLOADING. The catalog is ~5.4 MB and this poll runs every two seconds;
        // it used to fetch, parse and re-render all of it every time, almost always to arrive at
        // the identical list. The server compares the tag against the file's own timestamp and
        // answers 304 with no body when nothing has changed, which costs a stat() and nothing
        // else. This was the app's heaviest single cost and the periodic stall behind the UI
        // feeling like a slideshow.
        // raw fetch on purpose: conditional If-None-Match/304 polling — see api.ts's header
        const res = await fetch('/api/model-catalog', {
          signal: controller.signal,
          headers: catalogTag.current ? { 'If-None-Match': catalogTag.current } : {},
        })
        if (res.status === 304) return          // unchanged — nothing to parse, nothing to re-render
        if (!res.ok) return
        catalogTag.current = res.headers.get('ETag')
        const data: ModelData = await res.json()
        setModels(data.models ?? [])
        setLastScan(data.last_scan ?? null)
        setError(null)
      } catch (e) {
        if (e instanceof Error && e.name === 'AbortError') return
        // Transient failure — keep the last known list rather than clearing it.
      }
    }
    // The conditional request above makes a hidden poll cheap, not free: it is still a request
    // every two seconds, for hours, to be told nothing changed. Same rule as everything else now.
    const stop = startPolling(poll, POLL_MS, () => !controller.signal.aborted)
    return () => { controller.abort(); stop() }
  }, [load])

  // Sets a model's active flag to an EXPLICIT desired value, rather than
  // computing "the opposite of whatever the client currently believes" —
  // that computation is exactly what broke AddModelsPanel's "+" button: its
  // local `models` snapshot can go stale (polling is suppressed for 2.5s
  // after every mutation, so a burst of clicks never gets a chance to
  // refresh from the server), and a stale belief that a model was already
  // active caused a real click on "+" to compute and send `active: false`,
  // silently undoing itself. "+" always means "make this active" and the
  // remove ("×") button always means "make this inactive" — there is no
  // legitimate reason either would need to derive that from current state,
  // so this makes the request idempotent and immune to local staleness.
  // ── ONE WRITE FOR A BURST OF CLICKS ────────────────────────────────────────────────────
  //
  // MEASURED, on the real catalogue: every single toggle made the server read and parse 5.6MB,
  // flip one boolean, and serialise and fsync all 5.6MB back — 142ms of work holding the same
  // lock the interface's own catalogue poll waits on. Queueing twenty models one at a time was
  // 2.8 seconds and 225MB of disk I/O for twenty booleans. The optimistic interface hides it
  // completely, which is why nobody ever noticed.
  //
  // A LONE CLICK IS UNCHANGED and still writes immediately: somebody who queues one model and
  // closes the app must not lose it. Only clicks that arrive while another is still in flight
  // are gathered, and they settle into a single bulk write of the whole active set — which the
  // server can now order, so the queue position a burst produces is the same one it always was.
  const pending = useRef<{ order: string[] | null } | null>(null)
  const inFlight = useRef<Promise<Response> | null>(null)

  const flushQueued = useCallback((order: string[] | null) => {
    const active = modelsRef.current.filter(m => m.active).map(m => m.name)
    // raw fetch on purpose: the write coalescer threads Response through inFlight — see api.ts's header
    return fetch('/api/save-models', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ active, order: order ?? active }),
    })
  }, [])
  // ONE WRITE AT A TIME, ALWAYS. The first draft cleared the in-flight marker before starting
  // the bulk write, so a click arriving during that write took the "nothing is running" path and
  // raced it — a single flip and a whole-set write in the air together, and whichever landed
  // second won. This keeps the marker set for the WHOLE chain, and drains until nothing is left.
  //
  // AND IT WAITS FOR THE PRESSES TO STOP, not merely for the previous write to land. This chained
  // straight into the next write the instant one finished, so the number of writes a burst costs
  // was decided by how fast the disk is: a held arrow key produced six writes on the machine this
  // was measured on and seventeen on an idle one, because the faster the write, the more of them
  // fit inside the same burst. That is backwards — a faster machine should not do more work.
  //
  // A short quiet period fixes it at the source. Everything arriving during it merges into the
  // same pending entry, which only ever holds the LATEST ordering, so a held key now costs a
  // couple of writes however quick the disk is. A LONE CLICK IS STILL IMMEDIATE — this only ever
  // runs when a write was already in flight, which is the definition of a burst — so somebody
  // who queues one model and closes the app still cannot lose it.
  const QUIET_MS = 200
  const pump = useCallback(() => {
    if (!pending.current) { inFlight.current = null; return }
    inFlight.current = new Promise<Response>(resolve => {
      setTimeout(() => {
        const latest = pending.current
        pending.current = null
        resolve(flushQueued(latest ? latest.order : null))
      }, QUIET_MS)
    }).finally(pump)
  }, [flushQueued])

  const queueWrite = useCallback((name: string, desired: boolean, order: string[] | null) => {
    // Nothing else is being written: send this one on its own, exactly as before.
    if (!inFlight.current) {
      // raw fetch on purpose: the write coalescer threads Response through inFlight — see api.ts's header
      const p = fetch('/api/toggle-model', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, active: desired, order }),
      }).finally(pump)
      inFlight.current = p
      return p
    }
    // Something is already writing. Remember the newest ordering and let it be sent once.
    pending.current = { order }
    return Promise.resolve(new Response('{}', { status: 200 }))
  }, [pump])

  // THE WHOLE ACTIVE SET, read at the moment of sending rather than captured when the click
  // happened — a burst's last state is the true one, and an older snapshot would silently
  // un-queue whatever arrived after it.

  const setModelActive = useCallback(async (name: string, desired: boolean) => {
    // Ignore a duplicate call for a model that's still mid-request — guards
    // against a single physical click firing two rapid "click" events
    // (double-click chatter, seen on some mice/trackpads) hitting the same
    // still-mounted button before React removes it from the list.
    if (togglesInFlight.current.has(name)) return
    togglesInFlight.current.add(name)
    lastMutationAt.current = Date.now()
    let newActiveOrder: string[] | null = null
    let noOp = false
    setModels(prev => {
      const target = prev.find(m => m.name === name)
      if (!target || target.active === desired) { noOp = true; return prev }
      if (!desired) {
        return prev.map(m => m.name === name ? { ...m, active: false } : m)
      }
      // Activating — append after the current active set so it lands at the
      // END of the visible queue instead of wherever it already sat in the
      // underlying catalog order.
      const activeOthers = prev.filter(m => m.active && m.name !== name)
      const rest = prev.filter(m => !m.active && m.name !== name)
      newActiveOrder = [...activeOthers.map(m => m.name), name]
      return [...activeOthers, { ...target, active: true }, ...rest]
    })
    if (noOp) { togglesInFlight.current.delete(name); return }
    try {
      // Sends the reorder in the SAME request as the active flip (backend
      // applies both in one locked read-modify-write) rather than a separate
      // follow-up /api/reorder-models call — that used to leave a real gap
      // where the model was active but not yet repositioned, wide enough for
      // a poll to observe it once this catalog file grew into the megabytes.
      const res = await queueWrite(name, desired, newActiveOrder)
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
    } catch {
      // Revert the optimistic flip on any failure
      setModels(prev => prev.map(m => m.name === name ? { ...m, active: !desired } : m))
    } finally {
      togglesInFlight.current.delete(name)
    }
  }, [queueWrite])

  // Genuinely bidirectional — used by Catalog's card click, which always
  // toggles from whatever `model.active` the SAME card is currently
  // rendering (so the click's intent and the visible state can't disagree
  // the way AddModelsPanel's derived "available to add" list could).
  // Reads modelsRef, not `models` (B38, 2026-09-10): with `models` in the dependency list this
  // callback got a new identity on every catalogue change - every poll, every optimistic flip -
  // and every memoised card that receives it re-rendered, ~1,100 of them per click. The ref is
  // assigned during render, so the value is the same one the closure would have seen.
  const toggleActive = useCallback((name: string) => {
    const target = modelsRef.current.find(m => m.name === name)
    return setModelActive(name, !(target?.active ?? false))
  }, [setModelActive])

  const activateModel = useCallback((name: string) => setModelActive(name, true), [setModelActive])
  const deactivateModel = useCallback((name: string) => setModelActive(name, false), [setModelActive])

  // Atomically replace the active set. Uses functional setModels to avoid
  // stale-closure races when concurrent toggleActive calls are in-flight.
  // Sends `names` directly so it never depends on the captured `models` snapshot.
  const setAllActive = useCallback(async (names: string[]) => {
    lastMutationAt.current = Date.now()
    const nameSet = new Set(names)
    setModels(prev => prev.map(m => ({ ...m, active: nameSet.has(m.name) })))
    // FIX: backend's _save_models does payload.get("active", []) — it
    // needs the object wrapper, not a bare array. Sending a bare array
    // made every call 500 (caught silently below, then reloaded from
    // disk) — Clear Queue / Replace Queue were never actually persisting.
    const ok = await apiPostOk('/api/save-models', { active: names })
    // Reload from server to restore authoritative state
    if (!ok) load()
  }, [load])

  // Queue order = the order of active models within `models` itself (no
  // second parallel array) — matches /api/reorder-models's contract, which
  // moves the given names to the front in that order and appends the rest.
  const reorderActive = useCallback(async (orderedNames: string[]) => {
    lastMutationAt.current = Date.now()
    setModels(prev => {
      const byName = new Map(prev.map(m => [m.name, m]))
      const reordered = orderedNames.map(n => byName.get(n)).filter((m): m is Model => !!m)
      // A Set, not `orderedNames.includes(...)`. `includes` walks the array, so inside this
      // filter it was a full scan per model — with the whole catalogue queued that is over a
      // million string comparisons for one drag of one card.
      const ordered = new Set(orderedNames)
      const rest = prev.filter(m => !ordered.has(m.name))
      return [...reordered, ...rest]
    })
    // THROUGH THE SAME COALESCER AS EVERY OTHER WRITE, which this was the one path escaping.
    //
    // Reordering used to POST immediately and unconditionally. That was harmless for a DRAG,
    // which fires once on drop — but keyboard reorder (Alt+arrow) repeats at the operating
    // system's key-repeat rate. Holding the key for one second is about thirty presses, each a
    // full read-modify-write of the 5.9 MB catalogue under the server's lock at roughly 140 ms
    // apiece: seconds of serialised writes and hundreds of megabytes of disk, still draining
    // after the key is released, each one invalidating the catalogue tag so the two-second poll
    // re-parses behind them.
    //
    // The machinery to prevent that already existed for toggles and this simply did not use it:
    // the first write goes out at once, and anything arriving while it is in flight collapses
    // into ONE bulk write of the final order. A burst of thirty presses now costs two writes
    // rather than thirty, and the order that lands is the one the user stopped on.
    try {
      if (!inFlight.current) {
        const p = flushQueued(orderedNames).finally(pump)
        inFlight.current = p
        const res = await p
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
      } else {
        pending.current = { order: orderedNames }
      }
    } catch {
      load()
    }
  }, [load, flushQueued, pump])

  const deleteModels = useCallback(async (names: string[]) => {
    const prevModels = modelsRef.current          // the list as it is when the delete LEAVES (B38)
    const nameSet = new Set(names)
    setModels(prev => prev.filter(m => !nameSet.has(m.name)))
    const ok = await apiPostOk('/api/delete-models', { names })
    if (!ok) setModels(prevModels)
  }, [])

  return {
    models, lastScan, loading, error, reload: load,
    toggleActive, activateModel, deactivateModel, setAllActive, reorderActive, deleteModels,
  }
}
