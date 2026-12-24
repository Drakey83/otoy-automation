import { useRef } from 'react'

/**
 * Freeze a stagger `index` at a component's FIRST render and return that
 * initial value forever after (used by the entrance-cascade animation in
 * QueueCard / ModelCard / AddModelsPanel's AddModelButton).
 *
 * Why this is needed: the cascade uses `index` as a CSS custom property
 * (--stagger-index) to compute each card's animation-delay. That delay is
 * re-evaluated LIVE by the browser for as long as the animation is still
 * running — it is NOT locked in when the animation starts. The parent
 * (Dashboard/Catalog) recomputes `index` (e.g. as `hasRevealed ? 0 :
 * realIndex`) on every render, and a background poll (every 1-2s) can
 * re-render a card mid-cascade. If that lands after the "revealed" flag flips,
 * every still-animating card's delay snaps to 0 and the cascade collapses into
 * "everything at once" — the "sometimes staggered, sometimes all at once"
 * inconsistency this prevents. A ref seeded from the prop only ever takes the
 * prop's value on this instance's very first render, so no later re-render
 * from any cause can disturb it.
 */
export function useFrozenIndex(index: number): number {
  return useRef(index).current
}

/** RETIRED — do not reinstate without reading this.
 *
 *  This limited how many items got the entrance animation at all, and everything past it rendered
 *  with none. That is fine for a list where the remainder is scrolled out of view (the Add-Models
 *  pills), and wrong everywhere else: on Catalog the whole grid is on screen, so the later
 *  cards appeared INSTANTLY while the first forty were still waiting their turn, and the grid
 *  filled in from the bottom up with a hole at the top.
 *
 *  The cap belongs on the STAGGER, not on the animation — see --cascade-cap in index.css. Items
 *  past it share the last one's delay and arrive with it, so nothing is ever visible before the
 *  sweep reaches it. */
