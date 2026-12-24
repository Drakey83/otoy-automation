import { useEffect, useState } from 'react'

/** The current time, re-rendering the caller on a timer.
 *
 *  Anything that shows a countdown, a relative time ("in 8 min"), or colours a day by
 *  whether it has passed needs THIS rather than a bare `new Date()`. A date captured at
 *  render time is frozen for as long as the component lives: the full calendar was
 *  holding one in a `useMemo` with no dependencies, so a run due at 11:15 was still
 *  reading "in 8 min" at 12:16 — and a day that came and went while the modal was open
 *  kept its upcoming colour.
 *
 *  Default 15s, which keeps a minute-resolution countdown honest without waking the
 *  page up every second (the status-bar clock already owns the per-second tick).
 */
export function useNow(intervalMs = 15_000): Date {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), intervalMs)
    // Coming back from sleep, or from a background tab, can leave the interval a long
    // way behind — resync the moment the window is looked at again.
    const resync = () => setNow(new Date())
    window.addEventListener('focus', resync)
    document.addEventListener('visibilitychange', resync)
    return () => {
      clearInterval(id)
      window.removeEventListener('focus', resync)
      document.removeEventListener('visibilitychange', resync)
    }
  }, [intervalMs])
  return now
}
