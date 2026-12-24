import { useEffect, useState } from 'react'

/** Has this grid already done its one arrival cascade? Answered for the PAGE, not the mount.
 *
 *  THE BUG THIS CLOSES, measured live: cards the window scrolled back into view were at opacity
 *  0 with `riseIn` still inside its delay — seven or eight at a time, with real stagger indices
 *  (0.667s, 0.690s, 0.713s … 1.058s), which means they were told to animate. Reported originally
 *  as "why am i randomly missing a card", and pinned down as "it happened when scrolling up and
 *  down".
 *
 *  BOTH GRIDS ALREADY HAD A FLAG FOR THIS and it was a useRef, so it lived and died with the
 *  component. App.tsx renders the page as `<main key={tab}>`, and a changing key is a full
 *  remount — so switching to the Catalog and back reset the flag, the whole grid became
 *  "never swept" again, and any card the window mounted from then until the sweep finished came
 *  in at opacity 0. Scrolling during that window is what leaves the hole.
 *
 *  Hunting every path that can remount a page is the wrong shape of fix; there is always one
 *  more. The flag simply has to outlive the mount, which is what this does — one latch per grid,
 *  for as long as the page is open.
 *
 *  THREE STATES, NOT TWO, and the middle one is the whole correction. The first version of this
 *  latched straight from "never" to "done" during the render that started the sweep — so on a
 *  Dashboard that opens with a queue already full, `doneNow` was true on the very first render
 *  and the answer came back "already revealed" before a single card had animated. The queue's
 *  cascade simply stopped happening, while the catalogue's — whose condition is not true until
 *  its rows have mounted — carried on. Caught by tests/test_cascade and
 *  tests/test_cascade_parity, whose entire subject is that all three cascades behave alike.
 *
 *  So a sweep now STARTS during render, which is what lets this render's cards keep their real
 *  stagger indices, and finishes on a timer the length of the cascade itself. Cards mounting
 *  during that window are part of the sweep and animate with it; cards mounting after it — the
 *  ones a scroll brings in — read "done" and appear instantly, which is the hole closed.
 *
 *  IT IS TIME, NOT POSITION, which is the distinction CLAUDE.md rule 3 turns on. The retired bug
 *  it forbids capped WHICH cards animate by index, so the grid filled from the bottom up with a
 *  hole at the top. This asks one question of the whole grid — has the arrival finished yet —
 *  and every card at any moment gets the same answer.
 *
 *  THE START IS DURING RENDER, deliberately, and the same reasoning is already written on the
 *  progressive-mount reset: a card reads this while rendering, so a value set in an effect
 *  arrives one render too late. Only the FINISH is allowed to be an effect, because by then
 *  being one render late is the correct answer anyway. */

type Phase = 'none' | 'running' | 'done'

// Per grid, because the queue and the catalogue sweep independently and at different moments.
// Module scope is the point: this is what survives the remount.
const swept = new Map<string, Phase>()

/** How long a full cascade takes, read from the stylesheet that defines it rather than repeated
 *  here. The pace lives in one place (--cascade-step / --cascade-cap / --cascade-rise) precisely
 *  so a second copy cannot drift from it; a hard-coded 2800 here would be that second copy. */
function cascadeMs(): number {
  try {
    const cs = getComputedStyle(document.documentElement)
    const num = (name: string, fallback: number) => {
      const raw = cs.getPropertyValue(name).trim()
      if (!raw) return fallback
      const v = parseFloat(raw)
      if (Number.isNaN(v)) return fallback
      return raw.endsWith('ms') ? v : raw.endsWith('s') ? v * 1000 : v
    }
    const step = num('--cascade-step', 58)
    const cap = num('--cascade-cap', 40)
    const rise = num('--cascade-rise', 450)
    // A little margin, for the same reason every other bound in this project carries one: a
    // window that ends at the exact instant the last card finishes lands on the wrong side of
    // it often enough to matter.
    return step * cap + rise + 250
  } catch {
    return 2800
  }
}

/**
 * @param key      which grid — 'queue' or 'catalogue'.
 * @param doneNow  whether this grid's arrival has STARTED as of this render. Each page decides
 *                 that differently (the queue: it has cards at all; the catalogue: every
 *                 windowed row has mounted), so the condition stays with the page and only the
 *                 latch is shared.
 * @returns [revealed, resetForANewSweep]
 */
export function useArrivalSweep(key: string, doneNow: boolean): [boolean, () => void] {
  // Only to re-render when the sweep finishes. The latch itself lives in the module Map, which
  // is what survives a remount; this is how a card that mounts afterwards is told.
  const [, tick] = useState(0)

  if (doneNow && (swept.get(key) ?? 'none') === 'none') swept.set(key, 'running')
  const running = swept.get(key) === 'running'

  useEffect(() => {
    if (!running) return
    const ms = cascadeMs()
    const t = setTimeout(() => {
      // Guard against a reset having happened while the timer was in flight: it would otherwise
      // declare a brand-new sweep finished before it had begun.
      if (swept.get(key) === 'running') {
        swept.set(key, 'done')
        tick(n => n + 1)
      }
    }, ms)
    return () => clearTimeout(t)
  }, [key, running])

  // Quick Groups "Replace" swaps the entire set in one shot and deserves a fresh cascade —
  // a dozen cards landing at once is an arrival, not an addition. Returned rather than done
  // here so the page keeps deciding when that is true.
  const reset = () => {
    swept.set(key, 'none')
    tick(n => n + 1)
  }
  return [swept.get(key) === 'done', reset]
}

/** Testing only: forget every latch, so a suite can watch a first sweep happen more than once. */
export function __resetAllArrivalSweeps() {
  swept.clear()
}
