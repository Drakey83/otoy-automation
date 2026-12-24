import { useEffect } from 'react'

/** Publishes the display's device-pixel ratio as `--dpr` on :root.
 *
 *  Windows desktops commonly run at 125% or 150% scaling, where one CSS pixel is
 *  1.25 or 1.5 physical pixels. A 1px hairline then cannot land on a physical pixel
 *  boundary: depending on where it happens to fall, the same element renders either
 *  as one crisp row or spread across two, which reads as some divider lines being
 *  thin and flat while others look thicker with an obvious drop shadow. Exposing the
 *  ratio lets CSS size hairlines in DEVICE pixels — `calc(2px / var(--dpr))` — so
 *  they are consistent everywhere.
 *
 *  Re-runs on change, which happens when the window is dragged to a monitor with
 *  different scaling or the user changes their display settings while the app is
 *  open. */
export function useDevicePixelRatio() {
  useEffect(() => {
    const apply = () => {
      document.documentElement.style.setProperty('--dpr', String(window.devicePixelRatio || 1))
    }
    apply()
    // resolution media queries fire on scaling/monitor changes; the resize listener
    // covers browsers that don't support the query.
    const mq = window.matchMedia(`(resolution: ${window.devicePixelRatio}dppx)`)
    mq.addEventListener?.('change', apply)
    window.addEventListener('resize', apply)
    return () => {
      mq.removeEventListener?.('change', apply)
      window.removeEventListener('resize', apply)
    }
  }, [])
}
