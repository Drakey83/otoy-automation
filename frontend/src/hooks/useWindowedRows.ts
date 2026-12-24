import { useCallback, useEffect, useRef, useState } from 'react'

/** Which rows of a grid are near enough to the viewport to be worth building.
 *
 *  THE PROBLEM. The Catalog holds every model on the environment — 1,147 cards, roughly ten
 *  thousand elements — and every one of them stays built for as long as the app is open. About
 *  sixty are ever on screen. Scrolling that grid is the heaviest interaction in the app.
 *
 *  EVERYTHING HERE IS MEASURED, NOTHING IS ASSUMED, and that is the requirement rather than a
 *  refinement: "this needs to be dynamic based on what shows up on the screen in any given
 *  resolution even 4k+". A fixed row count, a guessed column count or a hardcoded card height is
 *  wrong on somebody's monitor by definition — this app is used on a 34" ultrawide, a 4K
 *  television and two laptop panels, and the same number cannot be right on all four.
 *
 *  So: the column count is read out of the grid's own resolved `grid-template-columns`, which is
 *  what `auto-fill` actually decided rather than what we think it decided. The row height is
 *  measured from a real card. The viewport height is the scroller's own. All of it is re-read on
 *  resize and on the frame after the list changes.
 *
 *  ── THE BUG THIS SHIPPED WITH, because it is the whole difficulty of the idea ──────────────
 *
 *  The first version measured the block's top position from the first BUILT card. That card is not
 *  at the top of the block — it sits below a spacer whose height is exactly how far we have
 *  scrolled past. So the measurement contained its own output: scroll down, the spacer grows, the
 *  probe's position grows with it, the maths concludes we are higher up the list than we are,
 *  the window jumps backwards, the spacer shrinks, and round again. It thrashed until React gave
 *  up and the window went blank. Reported as "scrolled down and suddenly it blinked out".
 *
 *  THE FIX IS TO MEASURE FROM SOMETHING THAT DOES NOT MOVE. The top spacer is always rendered —
 *  at zero height when nothing is above — so its own top edge IS row zero of the block, whatever
 *  the window is doing. Height still comes from a card, because a spacer has no card's height.
 *  Two anchors, one of them deliberately immovable.
 *
 *  THE SCROLLBAR STAYS EXACTLY RIGHT, which is the objection that sank windowing here before:
 *  "the scrollbar starts short and grows, and the list stops being 'all there'". True of a
 *  windower that discovers its height as it goes. This one knows the total up front — rows are a
 *  uniform height and the count is arithmetic — so it reserves the full height from the first
 *  frame. The scrollbar is the same length it would be with every card built.
 *
 *  AND IT FAILS OPEN. Until the first measurement lands, and any time the numbers look wrong, it
 *  returns the whole list. A windower that renders nothing because it could not find a card is a
 *  blank screen; one that renders everything is merely as slow as it was yesterday.
 */
export type WindowedRows = {
  /** Index of the first item to build. */
  start: number
  /** Index one past the last item to build. */
  end: number
  /** Pixels to reserve above the built rows. */
  padTop: number
  /** Pixels to reserve below them. */
  padBottom: number
  /** Attach to the element that scrolls. */
  scrollRef: (el: HTMLElement | null) => void
  /** Attach to the ALWAYS-PRESENT spacer at the top of the block. This is row zero. */
  anchorRef: (el: HTMLElement | null) => void
  /** Attach to the first built item, for its height only. */
  probeRef: (el: HTMLElement | null) => void
}

// Rows built beyond the viewport, above and below. Four is enough that a fast flick does not
// outrun it at any size this app is used at, and small enough to matter at 4K — where the
// viewport alone holds twenty-odd rows, so the overscan is a fifth of the work rather than the
// bulk of it.
const OVERSCAN_ROWS = 4

export function useWindowedRows(total: number, resetKey: unknown): WindowedRows {
  const scrollEl = useRef<HTMLElement | null>(null)
  const anchorEl = useRef<HTMLElement | null>(null)
  const probeEl = useRef<HTMLElement | null>(null)
  const [box, setBox] = useState({ cols: 0, rowH: 0, top: 0, height: 0, scroll: 0 })
  const frame = useRef(0)

  const measure = useCallback(() => {
    const scroller = scrollEl.current
    const anchor = anchorEl.current
    const probe = probeEl.current
    if (!scroller || !anchor || !probe) return
    const style = getComputedStyle(scroller)
    // What auto-fill ACTUALLY resolved to. Counting the tracks in the computed value is the only
    // way to know: the CSS says `repeat(auto-fill, minmax(146px, 1fr))`, which is a rule, not an
    // answer, and the answer changes with the window.
    const cols = style.gridTemplateColumns.split(/\s+/).filter(Boolean).length
    const gap = parseFloat(style.rowGap || '0') || 0
    const rowH = probe.offsetHeight + gap
    if (!cols || rowH <= gap) return
    // FROM THE SPACER, NOT THE CARD. The spacer is always present and always at row zero; the
    // first card is not, and measuring from it made the result depend on itself.
    const top = anchor.offsetTop
    const height = scroller.clientHeight
    const scroll = scroller.scrollTop
    setBox(prev => (
      prev.cols === cols && prev.rowH === rowH && prev.top === top
        && prev.height === height && prev.scroll === scroll
        ? prev                       // identity matters: this runs every scroll frame
        : { cols, rowH, top, height, scroll }
    ))
  }, [])

  const onScroll = useCallback(() => {
    if (frame.current) return
    frame.current = requestAnimationFrame(() => { frame.current = 0; measure() })
  }, [measure])

  const scrollRef = useCallback((el: HTMLElement | null) => {
    if (scrollEl.current) scrollEl.current.removeEventListener('scroll', onScroll)
    scrollEl.current = el
    if (el) el.addEventListener('scroll', onScroll, { passive: true })
  }, [onScroll])

  const anchorRef = useCallback((el: HTMLElement | null) => { anchorEl.current = el }, [])
  const probeRef = useCallback((el: HTMLElement | null) => { probeEl.current = el }, [])

  // MEASURING HAPPENS IN AN EFFECT, NEVER IN A REF CALLBACK. A ref callback runs during commit,
  // and setting state from there on every commit is the other way to build the same loop: the
  // first built card is a different element each time the window moves, so its ref fires, which
  // measures, which moves the window. An effect runs once per settled render.
  useEffect(() => {
    const id = requestAnimationFrame(measure)
    const ro = new ResizeObserver(measure)
    if (scrollEl.current) ro.observe(scrollEl.current)
    window.addEventListener('resize', measure)
    return () => {
      cancelAnimationFrame(id)
      ro.disconnect()
      window.removeEventListener('resize', measure)
      if (frame.current) cancelAnimationFrame(frame.current)
    }
  }, [measure, resetKey, total])

  // FAIL OPEN. No measurement yet, or a nonsense one, means build everything.
  if (!box.cols || !box.rowH || total <= 0) {
    return { start: 0, end: total, padTop: 0, padBottom: 0, scrollRef, anchorRef, probeRef }
  }

  const rows = Math.ceil(total / box.cols)
  const firstVisibleRow = Math.min(
    Math.max(0, rows - 1),
    Math.floor(Math.max(0, box.scroll - box.top) / box.rowH))
  const visibleRows = Math.ceil(box.height / box.rowH) + 1

  const from = Math.max(0, firstVisibleRow - OVERSCAN_ROWS)
  const to = Math.min(rows, firstVisibleRow + visibleRows + OVERSCAN_ROWS)

  return {
    start: from * box.cols,
    end: Math.min(total, to * box.cols),
    padTop: from * box.rowH,
    padBottom: Math.max(0, (rows - to) * box.rowH),
    scrollRef,
    anchorRef,
    probeRef,
  }
}
