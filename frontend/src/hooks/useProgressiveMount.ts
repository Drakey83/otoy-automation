import { useEffect, useState } from 'react'

/**
 * How many of `total` items to render right now, growing across frames until all of them are.
 *
 * THE PROBLEM IT SOLVES, measured rather than guessed. Choosing "All" in Add-models builds
 * 1,037 chips — the whole dev catalogue minus what is queued — into a box 210px tall that shows
 * about a dozen; the Catalog grid builds 1,104 cards the same way. All of that happens in a
 * single blocking burst, and the entrance cascade is animating *through* it. The first frames
 * are starved, so the sweep stutters, jumps, or arrives all at once. That is the glitch: not the
 * animation, the mount happening underneath it.
 *
 * THE RESET IS DONE DURING RENDER, AND THAT IS THE WHOLE POINT OF THIS SHAPE. It was written as
 * an effect first, and the effect runs one render too late: reopening the panel rendered with
 * the count left over from last time — all 1,037 — and only then dropped back to 48. So the very
 * first paint, the one being watched, still built everything at once and the glitch was exactly
 * as before ("cascade animation is still glitching as soon as i open all"). Comparing the key
 * during render and re-seeding immediately is React's own documented way to derive state from a
 * prop change; it re-renders before committing anything to the DOM, so the oversized render is
 * never painted.
 *
 * WHY NOT JUST RENDER LESS. Rendering only what is visible (windowing) fixes the cost and
 * changes the thing: the scrollbar starts short and grows, and the list stops being "all there".
 * Nothing about the layout or the scrolling changes here — every item still renders, and within
 * a few frames the grid is exactly what it was. Only the timing changes.
 *
 * WHY THE FIRST CHUNK MATTERS MOST. Only the first --cascade-cap items are staggered (40), so
 * the opening chunk covers everything the eye is actually watching. It lands in the first frame,
 * unblocked; the rest arrive behind it, a slice per frame, while the cascade plays out.
 *
 * requestAnimationFrame, not requestIdleCallback: idle callbacks can be deferred for hundreds of
 * milliseconds under load, which is exactly when this is running. A frame is a frame.
 */
export function useProgressiveMount(total: number, resetKey: unknown,
                                    first = 48, chunk = 120): number {
  const seed = Math.min(total, first)
  const [state, setState] = useState({ key: resetKey, shown: seed })

  // Re-seed DURING RENDER when the list becomes a different list. Not in an effect — see above.
  if (state.key !== resetKey) {
    setState({ key: resetKey, shown: seed })
  }

  const shown = state.key === resetKey ? state.shown : seed

  useEffect(() => {
    if (shown >= total) return
    const id = requestAnimationFrame(() =>
      setState(s => (s.key === resetKey ? { ...s, shown: Math.min(total, s.shown + chunk) } : s)))
    return () => cancelAnimationFrame(id)
  }, [shown, total, chunk, resetKey])

  // Never report more than exists — a shrinking list (a search narrowing) would otherwise hand
  // out an index past the end.
  return Math.min(shown, total)
}
