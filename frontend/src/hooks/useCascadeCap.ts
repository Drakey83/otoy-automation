import { useEffect } from 'react'

/** Size the entrance cascade to the window, so it takes about the same time on any screen.
 *
 *  A fixed pace cannot work across screen sizes. At the 58ms-per-item pace that feels right on a
 *  laptop, a 4K monitor — which shows six hundred cards at once — would take thirty-six seconds to
 *  sweep them, and anything not swept arrives in one lump while you are looking straight at it.
 *
 *  So the DURATION is what stays constant, not the step. Count what fits on screen, then divide
 *  the target duration between them:
 *
 *      laptop  1366x768    ~56 cards   53ms apart    3.0s
 *      1080p   1920x1080  ~130 cards   23ms apart    3.0s
 *      1440p   2560x1440  ~246 cards   12ms apart    3.0s
 *      4K      3840x2160  ~622 cards    8ms apart    5.0s  (step floored, so it stays legible)
 *
 *  Both values are written to the root as custom properties, so all three cascades — the queue,
 *  the Add-Models pills and the Catalog grid — pick them up together and stay identical to each
 *  other, which is the thing that actually matters.
 */
const CARD_W = 150        // a card and its gap, roughly
const CARD_H = 90
const TARGET_MS = 3000    // how long one sweep should take, matching the pills' original feel
const MIN_STEP = 8        // below this the stagger stops reading as a sweep and becomes a flash
const MAX_STEP = 58       // the pace the user chose; never slower than this
const MIN_CAP = 24        // a tiny window still gets a recognisable sweep
// High enough that even a 4K screen is fully covered — it shows around 620 cards at once, and
// anything past the cap arrives in one lump, which is only acceptable when it is below the fold.
// With the step floored at 8ms that is a five-second sweep at 4K, against three seconds elsewhere:
// a big screen simply has more to get through.
const MAX_CAP = 700

export function useCascadeCap() {
  useEffect(() => {
    const apply = () => {
      const cols = Math.max(1, Math.floor(window.innerWidth / CARD_W))
      const rows = Math.max(1, Math.ceil(window.innerHeight / CARD_H))
      const cap = Math.min(MAX_CAP, Math.max(MIN_CAP, cols * rows))
      const step = Math.min(MAX_STEP, Math.max(MIN_STEP, Math.round(TARGET_MS / cap)))
      const root = document.documentElement.style
      root.setProperty('--cascade-cap', String(cap))
      root.setProperty('--cascade-step', `${step}ms`)
    }
    apply()
    window.addEventListener('resize', apply)
    return () => window.removeEventListener('resize', apply)
  }, [])
}
