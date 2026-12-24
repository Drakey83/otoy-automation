import { useEffect } from 'react'
import { visibleInterval } from './useVisibleInterval'

/** Nudges every `.hr-shadow-line` divider onto a physical pixel boundary.
 *
 *  WHY: on a scaled display (this machine runs Windows at 125%) one CSS pixel is
 *  1.25 physical pixels, so a hairline's position usually falls mid-pixel. The
 *  renderer then spreads it across two physical rows — softer, and apparently
 *  thicker with a more obvious drop shadow — while a line that happens to land on a
 *  boundary draws as one crisp row. Identical elements, visibly different lines, and
 *  which ones differ moves around as spacing changes. Sizing them in device pixels
 *  (see --dpr and .hr-shadow-line in index.css) fixes their thickness; this fixes
 *  their position.
 *
 *  A TRANSFORM, never a margin: the sidebar measures its own content height to
 *  decide how much to compact, and a layout-affecting nudge would change the very
 *  measurement that produced it. Any previous nudge is cleared before measuring so
 *  repeated passes converge instead of accumulating drift.
 *
 *  Document-wide rather than per-container: these dividers appear in the sidebar, the
 *  main column, and inside panels, and a line that only matches its neighbours in
 *  one of those places is the bug this fixes.
 */
export function useCrispHairlines() {
  useEffect(() => {
    // Remembers the nudge already applied to each line, so the un-nudged position can
    // be derived by subtraction. The obvious alternative — clear the transform,
    // re-measure, re-apply — is a write/read/write on every pass, which forces a
    // synchronous reflow each time and is the same pattern that made this sidebar
    // visibly jitter once before. Reading only is cheaper and cannot oscillate.
    const applied = new WeakMap<HTMLElement, number>()

    const snap = () => {
      // Read the ratio each pass, not once: dragging the window to a monitor with
      // different scaling changes it while the app is open.
      const dpr = window.devicePixelRatio || 1
      document.querySelectorAll<HTMLElement>('.hr-shadow-line').forEach(line => {
        const cur = applied.get(line) ?? 0
        const rect = line.getBoundingClientRect()
        if (!rect.height) return          // hidden or not laid out yet
        if (dpr === 1) {                  // integer scaling: nothing to correct
          if (cur) { line.style.transform = ''; applied.set(line, 0) }
          return
        }
        const natural = (rect.top - cur) * dpr
        // FLOOR, so the nudge is never downward. A transformed element that ends up
        // below its container's content box counts toward scrollable overflow, so
        // nudging the LAST divider down by a fraction of a pixel was enough to put a
        // scrollbar on the sidebar (measured 2px over at one height). Upward can
        // never do that, and up to 0.8px either way is visually identical.
        const shift = (Math.floor(natural) - natural) / dpr
        // Only write when the nudge actually changes — re-writing the same value
        // every poll is wasted work and invites the churn this avoids.
        if (Math.abs(shift - cur) > 0.01) {
          line.style.transform = shift ? `translateY(${shift.toFixed(3)}px)` : ''
          applied.set(line, shift)
        }
      })
    }

    snap()
    // Re-snap whenever anything reflows. The poll is the backstop: plenty of layout
    // changes (a run starting, a panel opening, the sidebar re-spacing itself) emit
    // no event this could hook.
    const ro = new ResizeObserver(snap)
    ro.observe(document.body)
    // 400ms -> 3s AND skipped while hidden. The ResizeObserver above does the real work;
    // this only catches changes an observer cannot see, and it was forcing a layout every
    // 400ms for the hours this app sits in the tray.
    const stopTimer = visibleInterval(snap, 3000)
    window.addEventListener('resize', snap)
    return () => {
      ro.disconnect()
      stopTimer()
      window.removeEventListener('resize', snap)
    }
  }, [])
}
