/** Keep every hover bubble on screen, wherever its trigger happens to sit.
 *
 *  WHY THIS IS NOT DONE IN CSS, having been attempted twice. A bubble is a `::after` on its
 *  trigger, positioned absolutely, and CSS cannot ask "would this fall off the window". Both
 *  previous answers were per-variant guesses at where the trigger would be:
 *
 *    * `.hover-tip--row` pinned the bubble to the LEFT EDGE OF THE ROW, so that the leftmost
 *      pills in a narrow column would not overflow. It worked for those and was wrong for every
 *      other pill in the row — hovering "Unpublished" at the far right showed its explanation all
 *      the way over on the left, next to a completely different control.
 *    * `--below` had to be hand-applied by whoever wrote the markup, so a control near the top of
 *      the window that nobody thought about grows its bubble upward into the title bar and gets
 *      cut in half. The theme switch in the header did exactly that.
 *
 *  Both are the same mistake: deciding placement from what the markup says instead of from where
 *  the thing actually is. So placement is measured at the moment of hover, which is the only time
 *  the answer is knowable.
 *
 *  ONE LISTENER FOR THE WHOLE APP, on the document. There are forty-odd of these bubbles across
 *  the interface and the whole complaint was that fixing them one at a time keeps missing some —
 *  so nothing has to opt in. A trigger that appears later, in a modal or a menu that did not exist
 *  at startup, is covered without anyone remembering to do anything.
 */

/** Room to leave between a bubble and the edge of the window. */
const MARGIN = 8

/** The box a bubble actually has to fit inside — the window, narrowed by any ancestor that
 *  clips what overflows it.
 *
 *  THE WINDOW WAS NEVER THE ONLY EDGE, and assuming it was is what cut the Claude row's
 *  explanation in half: "Check sign-in — Claude Code is installed here but could not answer
 *  las|". The sidebar is 228px wide and hides horizontal overflow; a `.hover-tip` bubble is up
 *  to 230px and centred on its trigger. Clamping it inside the WINDOW left it comfortably
 *  inside the window and two pixels too wide for the column it lives in, so the sidebar cut
 *  the last character off every line.
 *
 *  Two of the four variants already dodge this by being pinned to `right: 0` and a fixed 170px
 *  — narrow enough for the sidebar by luck of the numbers. That is not a rule, it is a
 *  coincidence that holds until someone writes a longer tip or the column gets narrower, so
 *  the real edge is measured instead.
 */
function clipBounds(el: Element): { left: number; right: number } {
  let left = MARGIN
  let right = window.innerWidth - MARGIN
  for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
    const o = getComputedStyle(p)
    // `visible` is the only value that lets a bubble escape. `clip`, `hidden`, `auto` and
    // `scroll` all cut it — auto and scroll included, because a bubble is not content anyone
    // can scroll to.
    if (o.overflowX === 'visible') continue
    const b = p.getBoundingClientRect()
    if (b.width <= 0) continue
    left = Math.max(left, b.left + MARGIN)
    right = Math.min(right, b.right - MARGIN)
  }
  return { left, right }
}

/** Read the bubble's own size. It is a pseudo-element, so it has no rect of its own — but the
 *  engine will report the width and height it resolved for it, which is what we need. */
function bubbleBox(el: Element): { w: number; h: number } | null {
  const cs = getComputedStyle(el, '::after')
  const w = parseFloat(cs.width)
  const h = parseFloat(cs.height)
  if (!isFinite(w) || !isFinite(h) || w <= 0 || h <= 0) return null
  return { w, h }
}

/** Place one trigger's bubble: centred on the trigger, nudged to stay on screen, and flipped
 *  below when there is not enough room above. */
export function placeTip(el: HTMLElement): void {
  if (!el.getAttribute('data-tip')) return
  const r = el.getBoundingClientRect()

  // ── narrow enough to fit, BEFORE anything is measured ─────────────────────────────────────
  //
  // Order matters here: capping the width changes how the text wraps, which changes the height,
  // which decides whether the bubble flips below. Measuring first and capping after would place
  // a bubble using the size it had before it was resized.
  //
  // Set every time rather than only when it is too wide — the same trigger can be measured
  // again after a window resize or a sidebar that collapsed, and a cap left over from a
  // narrower moment would keep a bubble small for the life of the page.
  const bounds = clipBounds(el)
  const room = Math.max(120, bounds.right - bounds.left)
  el.style.setProperty('--tip-max', `${Math.round(room)}px`)

  const box = bubbleBox(el)
  if (!box) return

  // ── across, and ONLY for the bubbles that are centred on their trigger ────────────────────
  //
  // `--tip-x` is a nudge applied on top of a -50% centring transform, so the arithmetic below
  // is only meaningful for a bubble whose CSS actually centres it. That is `.hover-tip` alone.
  //
  // The other three placements are pinned to an edge ON PURPOSE and must not be touched:
  // `.info-tip` and `.legend-tip` are `right: 0` so they grow LEFTWARD, because the sidebar they
  // live in is 228px wide and clips horizontal overflow on both sides; `.card-error-tip` is
  // `left: 0`. Setting --tip-x on those shifted them by half their own width with nothing
  // centring them in the first place, which pushed every sidebar explanation out through the
  // left edge of the column — reported as "you broke the speech bubbles in the sidebar again".
  //
  // Centred is what a person expects where it applies: the explanation appears under the thing
  // they pointed at, and the shift is only ever what it takes to bring it back inside the
  // window, so a bubble in the middle of the screen does not move at all.
  if (el.classList.contains('hover-tip')) {
    const centred = r.left + r.width / 2 - box.w / 2
    // Against the clipping box, not the window. Math.min inside Math.max on purpose: when the
    // bubble is wider than the room it has, the left edge wins, so the text starts where it can
    // be read rather than being pushed off the other side.
    const clamped = Math.max(bounds.left, Math.min(centred, bounds.right - box.w))
    el.style.setProperty('--tip-x', `calc(-50% + ${Math.round(clamped - centred)}px)`)
  } else if (el.classList.contains('info-tip') || el.classList.contains('legend-tip')) {
    // ── pinned to the trigger's RIGHT edge, growing leftward ────────────────────────────────
    //
    // Which is only safe while the trigger itself sits at the right edge of its column. The
    // stylesheet says so ("keep every trigger pinned at the right edge of its row — see the
    // ml-auto placement on each InfoTip usage") and that is a convention, not a mechanism: the
    // run ETA's "i" sits immediately after its own text, mid-column, so 170px of bubble grew
    // out through the left wall of a 228px sidebar and the first words were cut off —
    // "...ated from 2 model(s)". Reported with a screenshot.
    //
    // A PIXEL NUDGE, and that is why this is not the mistake the comment above warns about.
    // What broke the sidebar before was `calc(-50% + Npx)` on bubbles that have no -50% to
    // begin with, which shifted each one by half its own width. This adds nothing but the
    // distance needed to bring the left edge back inside, and stops at the point where the
    // right edge would leave — so a trigger that IS at the right edge gets a shift of zero and
    // does not move at all.
    // WHICH EDGE THE BUBBLE IS PINNED TO IS A CSS DECISION, so read it rather than assume it.
    // `.info-tip--left-anchor` sets `right: auto; left: 0`: the bubble starts at the trigger's
    // LEFT edge and grows RIGHTWARD, so the overhang to correct is on the other side. Written
    // for one direction only, this nudged the two environment-editor tips ~140px further right
    // and the sidebar cut them off (reported with a screenshot, 2026-09-28). The direction is
    // a sign now: a right-growing bubble is pulled LEFT by what pokes out, never past the room
    // on its left, so a trigger with space to spare still gets a shift of zero.
    const growsRight = el.classList.contains('info-tip--left-anchor')
    const over = growsRight ? (r.left + box.w) - bounds.right : bounds.left - (r.right - box.w)
    const room = growsRight ? Math.max(0, r.left - bounds.left) : Math.max(0, bounds.right - r.right)
    const shift = Math.round(Math.max(0, Math.min(over, room)))
    el.style.setProperty('--tip-x', `${growsRight ? -shift : shift}px`)
  } else {
    // Anything set on a previous hover, before this rule existed or by an earlier build, would
    // otherwise stay on the element for the life of the page.
    el.style.removeProperty('--tip-x')
  }

  // ── up or down ────────────────────────────────────────────────────────────────────────────
  // The gap is read from the element rather than assumed, because two of the placements set their
  // own. Flip only when the bubble genuinely would not fit above — a control in the middle of the
  // page keeps the upward default, which is what every one of these was designed around.
  const gap = parseFloat(getComputedStyle(el).getPropertyValue('--tip-gap')) || 7
  const below = r.top < box.h + gap + MARGIN
  const marker = el.classList.contains('info-tip') ? 'info-tip--below' : 'hover-tip--below'
  el.classList.toggle(marker, below)
}

/** Start watching. Returns the teardown, so a caller in React can hand it straight back.
 *
 *  POINTEROVER AND FOCUSIN, not mouseenter: both bubble, so one listener on the document sees
 *  every trigger including ones added later. The keyboard path matters as much as the pointer —
 *  the bubbles are revealed on :focus-visible too, and a tip that is placed only on hover would be
 *  mispositioned for anyone tabbing through.
 */
export function watchTipPlacement(): () => void {
  const onOver = (e: Event) => {
    const t = e.target
    if (!(t instanceof HTMLElement)) return
    const trigger = t.closest<HTMLElement>('[data-tip]')
    if (trigger) placeTip(trigger)
  }
  document.addEventListener('pointerover', onOver, true)
  document.addEventListener('focusin', onOver, true)
  return () => {
    document.removeEventListener('pointerover', onOver, true)
    document.removeEventListener('focusin', onOver, true)
  }
}
