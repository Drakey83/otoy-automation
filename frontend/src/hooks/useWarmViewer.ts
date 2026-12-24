import { useEffect, useRef } from 'react'
import { apiPostOk } from '../api'
import type { ModelResult } from '../types'

/** Start the result viewer before the first card is clicked.
 *
 *  MEASURED AGAINST DEV, which is the only reason this exists:
 *
 *      opening a result in a window that is already up      2.5s
 *      the first one, which has to start a browser          6.8s
 *        of which the site booting its own history page     5.8s
 *
 *  Our own share is about a second either way and there is nothing further to trim from it. The
 *  saving left was to have that boot already done by the time the click arrives — so the viewer
 *  starts early, hidden, with the site loaded, and the first click takes the same in-place path
 *  every later one takes. Measured after: the first click is 2.4s. The warm-up still costs 7.6s;
 *  what changed is that nobody is waiting on it.
 *
 *  WHEN, AND WHY NOT SOONER. On the first result that can actually be opened, not at startup:
 *  before then there is nothing to click, and starting a browser somebody may never use is a
 *  cost with no return. Once per session — a poll runs every second or two, and without the
 *  latch this would ask on every one of them. The server ignores the request if a viewer is
 *  already listening, so the latch and the guard cover each other.
 *
 *  IT CANNOT BREAK A CLICK. Unawaited, its failure swallowed: this is an optimisation, and every
 *  click still works exactly as it did without it.
 *
 *  Lifted out of Dashboard rather than written inline. That file sits on both its size and its
 *  state-count ratchets, and "the biggest file grows a little more" is how it got there.
 */
export function useWarmViewer(results: Record<string, ModelResult> | undefined) {
  const asked = useRef(false)
  useEffect(() => {
    if (asked.current) return
    if (!Object.values(results ?? {}).some(r => r?.result_url)) return
    asked.current = true
    void apiPostOk('/api/prewarm-viewer')
  }, [results])
}
