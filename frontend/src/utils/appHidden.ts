/** Is this window actually out of sight — one answer, instead of two guesses.
 *
 *  WHY `document.hidden` IS NOT ENOUGH, AND WAS THE ONLY THING BEING ASKED. Every repeating
 *  poll and every animation gate in this interface keyed off it. But the dashboard window is
 *  hidden by the desktop shell calling Win32 `ShowWindow(SW_HIDE)` from its flag-watcher thread,
 *  and in WebView2 `document.visibilityState` follows `CoreWebView2Controller.IsVisible` — which
 *  a window-level hide does not necessarily toggle. Nobody had ever checked. If it does not
 *  flip, then for every hour the app sits in the tray it is polling at full rate and compositing
 *  every animation to paint a window that is not on screen; overnight that is thousands of
 *  requests and every layer held live.
 *
 *  THE FLAG FILE IS THE COMPLETE ANSWER, and that is what makes this reliable rather than a
 *  second guess laid over the first. Both Tauri commands that could hide the window —
 *  `hide_to_tray` and `minimize_all_to_tray` — have no caller anywhere: Tauri 2 blocks command
 *  calls from the http:// origin this interface loads over, which is precisely why the
 *  Minimize-to-Tray button posts to the Python server instead. The shell's watcher thread hides
 *  the window while `tray_minimize.flag` exists and shows it when the file goes away. So there
 *  is no path that hides this window without that file, and `/api/status` — already polled every
 *  two seconds — now reports whether it is there.
 *
 *  BOTH SIGNALS, OR'D, deliberately. If `document.hidden` does work in this WebView2 build then
 *  nothing here changes anything; if it does not, the flag covers it. Neither has to be right on
 *  its own, and finding out which is true does not block the fix.
 *
 *  THE LATCH IS SET IMMEDIATELY on pressing the button rather than waiting for the next poll to
 *  report it, because that poll may be up to two seconds away and would run at full rate in the
 *  meantime — a small thing on its own, and exactly the kind of "we will catch it next tick"
 *  that adds up over a night.
 */

let trayLatched = false
const listeners = new Set<() => void>()

function announce() {
  for (const fn of listeners) {
    try {
      fn()
    } catch {
      /* a listener that throws must not stop the others hearing about it */
    }
  }
}

/** The Minimize-to-Tray button calls this as it posts, so the very next tick already knows. */
export function noteTrayMinimiseRequested() {
  if (trayLatched) return
  trayLatched = true
  announce()
}

/** Called with each `/api/status` answer. The server reads the flag the shell acts on, so this
 *  is what eventually clears the latch — including when the window is restored by clicking the
 *  tray icon, which this interface never hears about any other way. */
export function noteTrayFlagFromStatus(flagPresent: boolean) {
  if (trayLatched === flagPresent) return
  trayLatched = flagPresent
  announce()
}

/** True when this window is in the tray OR the browser says the document is hidden. */
export function isAppHidden(): boolean {
  return trayLatched || (typeof document !== 'undefined' && document.hidden)
}

/** Fires on either signal changing. Returns its own unsubscribe.
 *
 *  Subscribing to `visibilitychange` here rather than in each caller means one listener for the
 *  whole interface instead of one per poller, and it keeps the two signals from being handled in
 *  two different ways in two different files — which is how they came to disagree.
 */
export function onAppVisibilityChange(fn: () => void): () => void {
  listeners.add(fn)
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', fn)
  }
  return () => {
    listeners.delete(fn)
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', fn)
    }
  }
}

/** Tests only: forget the latch between cases. */
export function _resetAppHiddenForTests() {
  trayLatched = false
  listeners.clear()
}
