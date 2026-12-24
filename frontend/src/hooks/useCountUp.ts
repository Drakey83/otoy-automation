import { useEffect, useRef, useState } from 'react'

/** Animates a displayed number toward `target` whenever it changes, instead
 *  of snapping straight to it — stat cards feel alive when their own numbers
 *  visibly move rather than just flipping. Skips animating on first mount
 *  (nothing to animate FROM yet) and honors prefers-reduced-motion by
 *  jumping straight to the target. */
export function useCountUp(target: number, durationMs = 400): number {
  const [display, setDisplay] = useState(target)
  const prevRef = useRef(target)
  const mountedRef = useRef(false)

  useEffect(() => {
    const from = prevRef.current
    prevRef.current = target
    if (!mountedRef.current) {
      mountedRef.current = true
      setDisplay(target)
      return
    }
    if (from === target) return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setDisplay(target)
      return
    }
    let raf = 0
    const start = performance.now()
    const tick = (now: number) => {
      const t = Math.min((now - start) / durationMs, 1)
      const eased = 1 - Math.pow(1 - t, 3) // ease-out cubic — matches --ease-smooth's feel
      setDisplay(Math.round(from + (target - from) * eased))
      if (t < 1) raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [target, durationMs])

  return display
}
