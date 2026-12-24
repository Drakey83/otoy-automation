import { isAppHidden, onAppVisibilityChange } from '../utils/appHidden'

/** A repeating timer that does nothing while nobody is looking at the window.
 *
 *  THIS APP SPENDS MOST OF ITS LIFE IN THE TRAY. A run takes hours and the window is minimised for
 *  nearly all of it — that is the documented, intended way to use it. Sixteen timers ran the whole
 *  time and only four ever asked whether the window was visible.
 *
 *  Three of them are the expensive kind: they MEASURE THE LAYOUT. Every hairline's rectangle every
 *  400ms, the sidebar density every 400ms, the header height every 500ms — each forcing the
 *  browser to compute a layout it will not draw, for hours, to answer a question about a window
 *  nobody can see.
 *
 *  The stylesheet already pauses the ANIMATIONS on a hidden window, with the reasoning written
 *  out: "Nothing is on screen, so this cannot change how anything looks." Exactly that argument
 *  applies to a timer, and the timers never got it.
 *
 *  IT SKIPS THE TICK, NOT THE WORK. The moment the window is looked at again the callback runs
 *  immediately rather than waiting out the rest of its interval, so nothing is stale for longer
 *  than a frame. That is also why these three can afford a much slower period than they had: each
 *  already has a ResizeObserver doing the real work, and the timer is only a backstop for changes
 *  an observer cannot see.
 *
 *  NOT FOR POLLING THE SERVER — but not for the reason this comment used to give. It said the
 *  run log and run status "must keep arriving while the window is hidden… that is how the tray
 *  icon, the Slack report and the scheduled runner stay honest". None of that was true. The
 *  frontend never calls Tauri's `invoke` at all, `set_tray_tooltip` has no callers anywhere, and
 *  Slack and the scheduler are separate processes reading the same files off disk. The interface
 *  is a viewer, and the polls were running at full speed for hours to paint a hidden window.
 *
 *  They are handled in sharedPoll.ts instead, which SLOWS them rather than skipping them: a
 *  skipped poll can miss a phase transition, and the end-of-run popup keys off one. A skipped
 *  layout measurement cannot miss anything, which is what makes this file's harder rule safe.
 *
 *  Not a hook, so it drops into an effect that already owns an observer and a resize listener
 *  without rearranging it: call it, keep the returned stop, call that in the cleanup.
 */
export function visibleInterval(fn: () => void, ms: number): () => void {
  // ASKED OF appHidden, NOT OF `document.hidden`. The window is hidden by the shell calling
  // Win32 ShowWindow(SW_HIDE), and WebView2's visibilityState follows the controller rather than
  // the window — so this file's harder rule (skip entirely, do not merely slow) was quite
  // possibly never skipping anything at all. See utils/appHidden.
  const tick = () => { if (!isAppHidden()) fn() }
  const id = window.setInterval(tick, ms)
  const unsubscribe = onAppVisibilityChange(tick)
  return () => {
    window.clearInterval(id)
    unsubscribe()
  }
}
