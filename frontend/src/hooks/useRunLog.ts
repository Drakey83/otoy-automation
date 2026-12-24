import type { RunLogData } from '../types'
import { useSharedPoll } from './sharedPoll'

const POLL_MS = 2000

/** Polls run_log.json — the only source of *per-model* run status (name →
 *  waiting/running/success/failed + duration/error). RunStatus from
 *  useRunStatus only has aggregate counts, not per-model detail. */
export function useRunLog() {
  // ONE POLL, HOWEVER MANY CALLERS. This hook is mounted twice — RunLogPanel and useRunProgress
  // — and each instance had its own timer, so the same file was fetched twice every two
  // seconds. That file reaches about 1.9 MB on a full run.
  //
  // AND NO CACHE-BUSTER. The URL used to carry ``, which makes every request
  // unique and therefore uncacheable: the server's own Last-Modified handling could never fire,
  // so an unchanged log was re-sent in full every time. The freshness guard it was standing in
  // for is the raw-text comparison in useSharedPoll, which is a better one — it drops an
  // unchanged answer without re-rendering anything, and lets the browser skip the download
  // entirely when the file has not moved.
  const log = useSharedPoll<RunLogData>('/run_log.json', POLL_MS)
  return { log }
}
