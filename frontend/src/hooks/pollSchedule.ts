/** How often to ask the server something, and how much of that to skip while nobody is looking.
 *
 *  THIS APP SPENDS MOST OF ITS LIFE MINIMISED. A run takes hours and the window is in the tray
 *  for nearly all of it — the documented, intended way to use it. Every poll used to carry on at
 *  full speed the whole time: roughly 9,700 requests an hour across the polled endpoints, purely
 *  to paint pixels that are not on screen.
 *
 *  SLOWED, NOT STOPPED, and the difference is load-bearing. The popup that announces a finished
 *  run keys off a phase TRANSITION — 'draining' to 'complete' — so a poll that stops entirely can
 *  miss the edge and swallow the only signal the run ended. At fifteen times the period the edge
 *  is still observed, just later, on a screen nobody is reading. And the moment the window is
 *  looked at again the poll fires immediately, so what you see when you look is never stale.
 *
 *  WHY IT IS ITS OWN FILE. The rule was written once, inside the shared feed, and the two hooks
 *  that do not use the shared feed — the catalogue and the run status — kept their plain
 *  `setInterval` and polled a hidden window at full rate anyway. Half the pollers obeying a rule
 *  is not a rule. Here it is one function, and asking a hidden window less often is the only way
 *  any of them know how to poll.
 */
import { isAppHidden, onAppVisibilityChange } from '../utils/appHidden'

export const HIDDEN_MULTIPLIER = 15

/** Run `poll` now, then on a repeating schedule, until the returned stop is called.
 *
 *  A SELF-SCHEDULING TIMEOUT, not `setInterval`, because the period has to be re-decided on every
 *  tick rather than fixed when the timer starts — the window can be hidden or shown at any point,
 *  and a fixed interval cannot change its mind.
 *
 *  `alive` is asked before every re-schedule so a caller whose own teardown has already run
 *  (an aborted controller, an unmounted feed) never revives the loop from inside a poll that was
 *  still in flight when it was stopped.
 */
export function startPolling(
  poll: () => Promise<void> | void,
  intervalMs: number,
  alive: () => boolean = () => true,
): () => void {
  let timer: ReturnType<typeof setTimeout> | null = null
  let stopped = false
  const running = () => !stopped && alive()

  // ASKED OF appHidden, NOT OF `document.hidden`. This file's whole subject is not polling a
  // window nobody can see, and it was reading the one signal that may never change: the shell
  // hides this window with Win32 ShowWindow(SW_HIDE), and WebView2's visibilityState follows the
  // controller rather than the window. See utils/appHidden — it ORs that signal with the tray
  // flag the shell actually acts on, so the rule holds whichever of the two is telling the truth.
  const schedule = () => {
    if (!running()) return
    const wait = isAppHidden() ? intervalMs * HIDDEN_MULTIPLIER : intervalMs
    timer = setTimeout(() => { void Promise.resolve(poll()).then(schedule) }, wait)
  }

  const onVisible = () => {
    if (isAppHidden() || !running()) return
    // Looked at again: answer now rather than serving whatever the slow tick last saw.
    if (timer) clearTimeout(timer)
    void Promise.resolve(poll()).then(schedule)
  }

  const unsubscribe = onAppVisibilityChange(onVisible)
  void Promise.resolve(poll()).then(schedule)

  return () => {
    stopped = true
    if (timer) clearTimeout(timer)
    timer = null
    unsubscribe()
  }
}
