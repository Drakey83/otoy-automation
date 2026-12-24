import { useEffect, useState } from 'react'
import { startPolling } from './pollSchedule'

/** One timer and one request per endpoint, however many components ask for it.
 *
 *  WHY THIS EXISTS. A polling hook looks like it costs one timer, and costs one PER CALLER.
 *  `useScanProgress` was mounted four to five times at once — App, ScanProgressBar, and twice
 *  more inside `useEnvironments`, which is itself mounted twice on the Dashboard — so the app
 *  asked the server the same question four or five times a second, forever, for a 155-byte
 *  answer. `useRunLog` was mounted twice, and its file grows to about 1.9 MB on a full run, so
 *  that pair alone was megabytes a second over loopback late in a run.
 *
 *  Nothing about the components was wrong. Each one asked for what it needed; the hook simply
 *  had no way to say "somebody is already asking". This gives it one.
 *
 *  HOW IT BEHAVES. The first subscriber starts the timer, the last one to leave stops it, and
 *  the newest answer is handed to a late subscriber immediately rather than making it wait a
 *  full interval for its first paint. State lives at module scope on purpose: a Context would
 *  work too and would mean threading a provider through every caller, which is a larger change
 *  for the same result.
 *
 *  UNCHANGED ANSWERS ARE DROPPED, comparing the raw text before parsing. That guard already
 *  existed in four separate hooks, written out four times; it is here once now. It matters
 *  because handing React a fresh object every tick re-renders every consumer for no new
 *  information — during the long confirmation drain the run log barely changes, so nearly all
 *  of that work was wasted, and a poll landing mid-gesture is a visible hitch.
 */
interface Feed<T> {
  subscribers: Set<(value: T | null) => void>
  /** Stops the loop; also the flag for whether one is running. */
  stop: (() => void) | null
  controller: AbortController | null
  lastRaw: string | null
  current: T | null
}

const feeds = new Map<string, Feed<unknown>>()

function feedFor<T>(url: string): Feed<T> {
  let feed = feeds.get(url) as Feed<T> | undefined
  if (!feed) {
    feed = { subscribers: new Set(), stop: null, controller: null,
             lastRaw: null, current: null }
    feeds.set(url, feed as Feed<unknown>)
  }
  return feed
}


/** Poll `url` for JSON, shared across every caller.
 *
 *  A 404 is not an error: the run log has never been written on a fresh install, so it clears
 *  the value rather than logging a failure.
 */
export function useSharedPoll<T>(url: string, intervalMs: number): T | null {
  const feed = feedFor<T>(url)
  const [value, setValue] = useState<T | null>(feed.current)

  useEffect(() => {
    const receive = (v: T | null) => setValue(v)
    feed.subscribers.add(receive)
    // A late subscriber gets the answer already in hand rather than a blank first paint.
    if (feed.current !== null) setValue(feed.current)

    const poll = async () => {
      if (!feed.controller) return
      try {
        // raw fetch on purpose: status-sensitive polling (404 clears, abort signal, raw-text dedupe) — see api.ts's header
        const res = await fetch(url, { signal: feed.controller.signal })
        if (res.status === 404) {
          feed.lastRaw = null
          feed.current = null
          feed.subscribers.forEach(fn => fn(null))
          return
        }
        if (!res.ok) return
        const raw = await res.text()
        if (raw === feed.lastRaw) return
        feed.lastRaw = raw
        feed.current = JSON.parse(raw) as T
        feed.subscribers.forEach(fn => fn(feed.current))
      } catch (e) {
        if (e instanceof Error && e.name === 'AbortError') return
        // A transient failure keeps the last known answer rather than blanking the screen.
      }
    }

    // The first subscriber starts the loop; every later one joins the one already running.
    if (!feed.stop) {
      feed.controller = new AbortController()
      feed.stop = startPolling(poll, intervalMs, () => feed.controller !== null)
    }

    return () => {
      feed.subscribers.delete(receive)
      if (feed.subscribers.size === 0) {
        feed.controller?.abort()
        feed.controller = null
        feed.stop?.()
        feed.stop = null
      }
    }
    // The url and interval are constants at every call site; re-running this on a changed
    // interval would tear down a feed other components are still using.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url])

  return value
}
