import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { visibleInterval } from './useVisibleInterval'

/** How much the sidebar has had to compact itself to fit the window.
 *
 *  0 — everything at full size
 *  1 — Status Key compacted to a single row of swatches (~110px)
 *  2 — …and Quick Groups compacted to a dropdown (~90px)
 *  3 — …and the mini calendar compacted to its header + next-run line (~130px)
 *
 *  NOTHING IS EVER HIDDEN — every level only ever COMPACTS a section, and every
 *  control and explanation stays reachable at every level. An earlier version
 *  hid sections outright, which removed the Status Key (the only key to the card
 *  colours) and the mini calendar (the only route to the + button and the full
 *  calendar) with no way to get either back. That was the wrong trade.
 *
 *  Order is deliberate: the Status Key goes first because it is purely
 *  informational, then Quick Groups, then the calendar — most operable last.
 */
export type SidebarDensity = 0 | 1 | 2 | 3
export const MAX_DENSITY: SidebarDensity = 3

/** Base gap between sidebar sections, in px (the design's 2.5 spacing). */
// 7, not 10. There are 17 gaps in the sidebar, so each pixel here is worth 17px of height —
// this alone is ~51px, and the sidebar was fitting only by squeezing every gap to MIN_GAP
// with 13px to spare (measured in the real window: 1165px of content into 1076px). At 7 the
// sidebar fits at its natural spacing instead of living permanently on the edge.
const BASE_GAP = 7
/** How tight the gaps may get before any SECTION is compacted.
 *
 *  Whitespace is given up first, always. With ~15 gaps this buys roughly 90px —
 *  more than enough to absorb Edit Verification's two extra Status Key rows — so a
 *  normal window keeps every section at FULL size instead of collapsing one to
 *  save space it could have taken from padding (user: "there seems to be plenty of
 *  padding to make that possible"). Squeezing the gap is also free of re-renders:
 *  it is a style write, not state, so unlike changing density it cannot flap. */
const MIN_GAP = 4
/** How often to re-check fit. Cheap: a couple of rect reads off one element. */
const POLL_MS = 400
/** Minimum time between density changes. A hard rate limit, independent of the
 *  decision logic — an earlier version could flip level every render and tripped
 *  React's "maximum update depth exceeded", which unmounts the entire app and
 *  leaves a blank window. Nothing here is worth that risk. */
const MIN_CHANGE_MS = 220
/** Headroom required before expanding to a less-compact level, so a level that
 *  only just fits doesn't immediately have to compact again. */
const EXPAND_MARGIN = 6
/** First-guess height each level reclaims, used only until the real figure has
 *  been observed once (see `savings`). Deliberately slight OVER-estimates: too low
 *  and the sidebar stays compacted when it had room — the exact complaint this
 *  replaced — whereas too high costs one corrective step, after which the measured
 *  value takes over permanently. */
//  Which section each level compacts is decided in Dashboard.tsx, and it changed: 1 is now
//  Quick Groups, 2 the Status Key, 3 the mini calendar. These remain first guesses only —
//  each is replaced by the measured figure the first time that level is actually crossed.
const DEFAULT_SAVINGS: Record<number, number> = { 1: 100, 2: 130, 3: 140 }
/** How much MORE room than a failed attempt had before that attempt is retried.
 *  Keeps the retry bar rising, so retrying can never become a flip-flop. */
const RETRY_SLACK = 10

/** Choose the least amount of compacting that fits, and share any leftover space
 *  evenly between the sections.
 *
 *  Measures the real rendered box rather than predicting from the viewport,
 *  because the sidebar's height genuinely isn't a function of screen size — it
 *  changes with runtime state (a run in progress adds a progress bar and a "Retry
 *  Failed" button to Run Controls; Edit Verification adds two Status Key rows).
 *  Every hand-tuned `@media (max-height: …)` threshold this replaced was wrong in
 *  one direction or the other.
 *
 *  Steps BOTH ways. An up-only ladder (the previous version) got stuck: density
 *  rose while a run was making Run Controls taller and then never came back down
 *  once the run ended, leaving the Status Key compacted with obvious empty space
 *  below it. Stepping down uses the height actually reclaimed on the way up as the
 *  threshold to reverse, so it can't oscillate between two levels.
 */
export function useSidebarDensity(
  ref: React.RefObject<HTMLElement | null>,
  /** Changes when something known to affect content height changes. Only a hint —
   *  the poll below catches everything else, including changes nothing tells us
   *  about. */
  contentKey: unknown,
  /** True while a run is going: HOLD THE SPACING STILL.
   *
   *  Reported twice — "the sidebar on dashboard randomly shifts up and down during a run".
   *  Measured, rather than reasoned about: the gap takes two values, 21.8px and 4px, and
   *  crossing between them moves sections by up to 111px. That is the whole complaint.
   *
   *  It is not jitter and it is not a rounding error. Spare space is shared evenly across
   *  seventeen boundaries, so ANY section changing height re-divides the lot and everything
   *  below it moves. During a run the Run Controls card genuinely does change height — a
   *  progress bar, a Retry Failed button once something fails — and each of those changes
   *  is multiplied across every gap in the column.
   *
   *  So while a run is on, the spacing is left exactly as it is. Real overflow is still
   *  handled, by the density ladder below, and that is the better tool for it anyway: it
   *  compacts ONE section and leaves the other boundaries where they were. */
  freeze = false,
) {
  const [density, setDensity] = useState<SidebarDensity>(0)
  const [tick, setTick] = useState(0)
  // How much height each level RECLAIMS, learned by watching real transitions:
  // savings[n] = contentHeight(n-1) - contentHeight(n).
  //
  // This is a delta, not an absolute height, and that is the whole point. The
  // previous version remembered the absolute content height of each level and
  // compared a remembered figure against today's available space. Those figures go
  // stale the instant anything ELSE in the sidebar changes size — a run starting
  // adds a progress bar and a Retry button, Edit Verification adds two Status Key
  // rows (~46px), a schedule appears in the calendar — and a stale absolute made
  // the sidebar refuse to expand back out even with room to spare. That was papered
  // over with a blanket 70px safety margin, which on a window with only ~25px of
  // true slack meant the Status Key could NEVER return to full size once compacted:
  // the user's "shrink the window and back, Status stays collapsed" bug.
  //
  // A saving is a property of ONE section's full-vs-compact difference, so it stays
  // valid while the rest of the sidebar changes freely, and it is combined with a
  // FRESH measurement of the current level every pass. No stale absolutes, no
  // blanket safety margin, no permanently-stuck level.
  const savings = useRef<Partial<Record<number, number>>>({})
  // Most recent content height seen at each level — only used to compute the
  // savings above at the moment of a transition.
  const lastHeight = useRef<Partial<Record<number, number>>>({})
  // Which level the previous pass ran at, so a transition can be detected.
  const prevDensity = useRef<SidebarDensity>(density)
  // The level we last expanded AWAY from, and — once an expansion has actually been
  // proven not to fit — how much room there was at the time. Together these are the
  // safety net described in the expand branch: they let a level be retried when
  // conditions genuinely improve, while guaranteeing the retry can't loop.
  const expandedFrom = useRef<number | null>(null)
  const pendingFail = useRef<number | null>(null)
  const failHeadroom = useRef<Partial<Record<number, number>>>({})
  // The content height when each level's expansion failed. A recorded failure is only
  // comparable while the sidebar holds the same amount of stuff: turning Edit Verification
  // ON adds two Status Key rows, the expansion fails and records its headroom, and turning
  // it OFF again frees that height back — but the retry bar only ever RISES, so the Status
  // Key stayed compacted with room to spare. Reported exactly that way. Keeping the height
  // alongside the headroom lets a failure be discarded once it is measuring a sidebar that
  // no longer exists.
  const failContentHeight = useRef<Partial<Record<number, number>>>({})
  // Timestamp of the last density change — a hard backstop on update frequency.
  const lastChange = useRef(0)
  // The spacing this run settled on, or 0 when no run is on. Non-zero means the
  // boundaries are held and must not be rewritten — see the write below.
  const frozenGap = useRef(0)
  /** The column height the last pass saw — so a REAL window resize can unfreeze the
   *  mid-run spacing hold below. The hold exists to stop SELF-caused movement (content
   *  growing as results land); a resize is the user's own act, and holding through it is
   *  what produced the 4K report of 2026-08-22: run started in a smaller window, window
   *  maximised on a 4K screen, gaps stayed frozen at the small window's value, and every
   *  spare pixel pooled under the tray button as one giant void while the sections sat
   *  packed at the top. */
  const lastAvail = useRef(0)
  /** The content height the last pass saw — mid-run, a 40px+ change unfreezes the
   *  spacing hold so growth re-spreads evenly instead of pooling into one gap. */
  const lastFixed = useRef(0)

  const bump = useCallback(() => setTick(t => t + 1), [])

  // Fit pass. Runs after every render that could change the answer.
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return

    const kids = (Array.from(el.children) as HTMLElement[])
      .filter(k => k.getBoundingClientRect().height > 0)
    if (!kids.length) return

    // Deliberately NOT scrollHeight anywhere in here: it is defined as at least
    // clientHeight, so the moment content is shorter than the box it reports exactly
    // clientHeight and any surplus reads as zero — 5 spare pixels and 500 look
    // identical. That is why the sidebar could not tell it had room to expand, and
    // why the even-spacing pass had nothing to distribute. Worse, using it to LEARN
    // how much a compaction saved meant the learning always came out empty, the
    // step-down barrier fell back to a fixed guess, and the ladder ping-ponged
    // expand→doesn't fit→compact→looks roomy→expand until React bailed out with
    // "maximum update depth exceeded" and unmounted the whole app.
    const style = getComputedStyle(el)
    const padBottom = parseFloat(style.paddingBottom) || 0
    // The TOP inset is fixed (it sets the brand block off from the title bar) and is
    // NOT one of the slots we distribute into, so it has to come out of the budget
    // before dividing. Omitting it handed every slot an extra padTop/slots, which
    // pushed the last child down by exactly padTop — the tray button ended up with
    // ~14px LESS beneath it than the gaps above it, and the column slightly overflowed
    // at tight heights.
    const padTop = parseFloat(style.paddingTop) || 0
    // Spacing SLOTS, not just gaps: the space below the last section counts too, and
    // is set to the same value as the gaps. Otherwise surplus grew the gaps between
    // sections while the space under the final button stayed at its fixed padding,
    // so the button ended up with visibly more room beneath it than above — the
    // user's "why is there so much space below Minimize to Tray".
    // Counted from ALL element children, not just the visible ones: CSS `gap` is
    // applied between every child, including one that renders nothing (the tray
    // button is empty outside the desktop shell, and sections can render empty as
    // state changes). Counting only visible children under-counts the gaps the
    // browser actually inserts, so the arithmetic below comes out short and the
    // column overflows — caught by the audit, where the tray button renders nothing.
    const gapsCount = Math.max(1, el.children.length - 1)

    // An earlier version wrote BASE_GAP to the element, measured, then wrote the
    // final gap — two style writes per pass. That made the baseline a real rendered
    // state, and with animations turned off it became visible: the gap alternated
    // 10px/11px every poll and the whole sidebar jumped ~16px up and down
    // continuously. One write per pass cannot flicker.
    const curGap = parseFloat(style.rowGap || style.gap || '') || BASE_GAP
    const avail = el.clientHeight

    // Sum the SECTIONS' own heights, rather than reading the last child's position.
    //
    // This is the fix for a self-inflicted feedback loop. Deriving the height from
    // `lastChild.bottom - container.top` includes the spacing we ourselves just
    // wrote, and the renderer rounds each of ~17 gaps to device pixels, so the
    // arithmetic used to normalise it back out never quite matched. Every pass
    // therefore measured a slightly different height, wrote a slightly different
    // gap, and moved every section a fraction of a pixel — endlessly. With
    // animations ON the transitions hid it; with them OFF it was visible as the
    // divider lines jittering up and down.
    //
    // A section's own height does not depend on the gap between sections, so this
    // number is stable no matter what spacing we apply. No feedback, no jitter.
    // MARGINS COUNT. getBoundingClientRect().height is the border box and excludes
    // them, so a section carrying a vertical margin was silently unaccounted for —
    // the column came out ~2px taller than the arithmetic said and put a scrollbar on
    // the sidebar at one height. Margins don't depend on the gap either, so including
    // them keeps this measurement free of feedback.
    // …with ONE exception, and it matters: a margin that is itself derived from the gap.
    // .sb-divider and .sb-tight both pull themselves in by a fraction of --sidebar-gap,
    // so counting those margins here made this measurement depend on the very number it
    // is used to compute. That loop settled at a gap roughly double the intended one and
    // — far worse — made the fit test UNDER-estimate the column's real height, so the
    // sidebar concluded it fitted at full size when it did not and clipped the tray
    // button off the bottom instead of compacting. Reported as the sidebar shifting up
    // and down on a 1920-tall screen. Those margins are gap-multiples, so they belong in
    // the slot count below, not in this height.
    let sectionsHeight = 0
    let dividerCount = 0
    let tightCount = 0
    for (const k of kids) {
      sectionsHeight += k.getBoundingClientRect().height
      if (k.classList.contains('sb-divider')) { dividerCount++; continue }
      if (k.classList.contains('sb-tight')) { tightCount++; continue }
      const ks = getComputedStyle(k)
      sectionsHeight += (parseFloat(ks.marginTop) || 0) + (parseFloat(ks.marginBottom) || 0)
    }

    // How many gap-widths the column actually spends. A .sb-divider pulls in by half a
    // gap on each side, so a boundary WITH a rule in it costs one gap rather than two;
    // .sb-tight cancels half a gap; the bottom inset is half a gap (see paddingBottom).
    const effSlots = Math.max(1, gapsCount - dividerCount - tightCount / 2 + 0.5)
    /** Everything that does NOT scale with the gap. The 2px per divider is the constant
     *  inside its own negative margin, which the gap-multiple above does not cover. */
    const fixedHeight = padTop + sectionsHeight - 2 * dividerCount

    // How much EMPTY room the last child carries below the control it contains. The tray
    // row is sized by its info icon's hover target rather than by the pill, so padding
    // measured from that row's box put visibly more space under the pill than the gap
    // above it — measured 13px below against 7px above, reported twice as "too much
    // padding on the bottom". Measuring the painted edge instead means this self-corrects
    // whatever ends up in the last row, rather than being a number tuned for today's.
    let lastInset = 0
    const lastKid = kids[kids.length - 1]
    if (lastKid) {
      // getComputedStyle ON EVERY DESCENDANT resolves style for the whole subtree, and this
      // measurement runs every 400ms. What is being looked for is the lowest edge that PAINTS
      // something, so an element whose bottom is already above the best one found cannot
      // improve the answer whatever its style says — and a rect is a cheap layout read where
      // the style resolution is the expensive part.
      //
      // Iterating from the END means the deepest, lowest elements are seen first, so the bar
      // rises immediately and most of the subtree is skipped without ever being styled.
      let painted = -Infinity
      const kidsOfLast = Array.from(lastKid.querySelectorAll('*')) as HTMLElement[]
      for (let i = kidsOfLast.length - 1; i >= 0; i--) {
        const e = kidsOfLast[i]
        const bottom = e.getBoundingClientRect().bottom
        if (bottom <= painted) continue
        const cs = getComputedStyle(e)
        const paints = parseFloat(cs.borderBottomWidth) > 0
          || (cs.backgroundColor !== 'rgba(0, 0, 0, 0)' && cs.backgroundColor !== 'transparent')
        if (paints) painted = bottom
      }
      if (painted > -Infinity) {
        lastInset = Math.max(0, Math.min(24, lastKid.getBoundingClientRect().bottom - painted))
      }
    }

    /** Height the column would occupy with every spacing slot at BASE_GAP, including
     *  the fixed top inset — so it is directly comparable to clientHeight. */
    // MEASURED WITH THE SPACING THAT IS ACTUALLY APPLIED, which matters the moment the
    // spacing is held still. BASE_GAP is 7 and a settled column often sits at 13 or 20, so
    // while the gap is frozen this arithmetic was under-counting the real column by nearly a
    // hundred pixels across sixteen boundaries — and a ladder that thinks the column is
    // shorter than it is compacts a beat late. That late compaction is a 155px jump in one
    // section, which is the reported shifting wearing different clothes.
    const gapInUse = freeze ? curGap : BASE_GAP
    const contentHeight = fixedHeight + gapInUse * effSlots

    // Just changed level? Then we hold a fresh reading for one level and the
    // previous pass's reading for the other, one step apart — the only moment the
    // true saving for that level can be observed. Must run BEFORE lastHeight is
    // updated below, since it needs the pre-transition figure.
    if (prevDensity.current !== density) {
      const lo = Math.min(prevDensity.current, density)
      const hi = Math.max(prevDensity.current, density)
      if (hi - lo === 1) {
        const hLo = lo === density ? contentHeight : lastHeight.current[lo]
        const hHi = hi === density ? contentHeight : lastHeight.current[hi]
        if (hLo !== undefined && hHi !== undefined && hLo > hHi) {
          savings.current[hi] = hLo - hHi
        }
      }
      prevDensity.current = density
    }
    lastHeight.current[density] = contentHeight

    // Height obtainable purely by tightening the gaps to MIN_GAP. Whitespace is
    // ALWAYS spent before a section is compacted, so `avail` is effectively this
    // much larger for every fit decision below.
    // NO SQUEEZE TO SPEND while the spacing is held. Counting room the gaps are not
    // allowed to give up would have the fit test believe the column fits when it does not,
    // and the ladder would then decline to compact — which is how a frozen gap could put a
    // scrollbar on a sidebar that must never have one.
    const squeezeCapacity = freeze ? 0 : effSlots * (BASE_GAP - MIN_GAP)
    const effectiveAvail = avail + squeezeCapacity
    /** Room to spare at THIS level, counting whitespace we're willing to give up. */
    const headroom = effectiveAvail - contentHeight

    // An expansion attempt that has now been proven not to fit: record how much
    // room there was, so the retry below only fires when there is genuinely more.
    if (pendingFail.current === density) {
      failHeadroom.current[density] = headroom
      failContentHeight.current[density] = contentHeight
      pendingFail.current = null
    }

    // FORGET A FAILURE THAT NO LONGER APPLIES. If this level now holds materially LESS
    // than it did when its expansion failed, the sidebar has genuinely changed (a section
    // collapsed, Edit Verification's rows went away, a run ended and took its progress bar
    // with it) and the old headroom figure is not a fair bar to clear. Dropping it lets the
    // level judge itself fresh, which is what returns the Status Key to full size.
    // Threshold, not zero: normal reflow jitters by a pixel or two.
    const failedAt = failContentHeight.current[density]
    if (failedAt !== undefined && contentHeight < failedAt - 6) {
      delete failHeadroom.current[density]
      delete failContentHeight.current[density]
    }

    // At most one density change per MIN_CHANGE_MS. Belt-and-braces: even a future
    // logic mistake here can no longer flood React with updates.
    const now = performance.now()
    const mayChange = now - lastChange.current > MIN_CHANGE_MS

    if (contentHeight > effectiveAvail + 1) {
      // Even with every gap at its minimum this level does not fit.
      if (density < MAX_DENSITY && mayChange) {
        // If we arrived here by expanding, that expansion just failed. Flag it so
        // the level we fall back to records the room it had.
        if (expandedFrom.current === density + 1) pendingFail.current = density + 1
        expandedFrom.current = null
        lastChange.current = now
        setDensity(d => (d + 1) as SidebarDensity)
        return
      }
    } else if (density > 0 && mayChange) {
      // Expand when the next level out would fit, predicted from THIS pass's live
      // measurement plus what un-compacting this level costs back.
      const cost = savings.current[density] ?? DEFAULT_SAVINGS[density] ?? 100
      const predicted = contentHeight + cost

      // SAFETY NET. `cost` is learned by watching a transition, so a single bad
      // reading poisons it — and a level whose cost reads too high can never
      // justify expanding again, stranding it for the whole session. That is not
      // hypothetical: the shell sizes and positions its window AFTER the page
      // loads, so the very first measurements happen at a size the user never
      // sees, and this is exactly the "Status Key stays collapsed" report.
      //
      // So a learned cost is treated as PROVISIONAL until an expansion has
      // actually been tried and failed. Until then, judge by the generic estimate
      // instead. After a real failure, retry only when there is more room than
      // there was when it failed — which makes the retry bar monotonically rise,
      // so this cannot become a flip-flop: every retry either succeeds or raises
      // its own threshold.
      const lastFail = failHeadroom.current[density]
      const worthRetrying = lastFail === undefined
        ? headroom > (DEFAULT_SAVINGS[density] ?? 100) + EXPAND_MARGIN
        : headroom > lastFail + RETRY_SLACK

      if (predicted <= effectiveAvail - EXPAND_MARGIN || worthRetrying) {
        expandedFrom.current = density
        lastChange.current = now
        setDensity(d => (d - 1) as SidebarDensity)
        return
      }
    } else {
      // Settled without needing to move: nothing is mid-attempt.
      expandedFrom.current = null
    }

    // Settled at this level. Set the gap to whatever makes the content fit.
    //
    //  • Surplus  → grow every gap equally, so spare space is shared between the
    //    sections instead of pooling in one place (a single flex-1 section used to
    //    swallow all of it, leaving big holes around that section while everything
    //    else stayed pinched — worse the taller the screen).
    //  • Shortfall → tighten every gap equally, down to MIN_GAP. This is what lets
    //    a normal window keep every section FULL: the space comes out of padding
    //    rather than out of the Status Key.
    // ONE write, and only when the value actually changes — re-writing the same
    // value every 400ms poll is pointless work and invites exactly the kind of
    // flicker this replaced.
    // FRACTIONAL, to one decimal. A whole-pixel gap cannot divide the surplus
    // exactly: with ~16 slots, up to 15px is left over, and in a flex column that
    // remainder pools AFTER the last child — a visible pocket under the tray button
    // that grew and shrank with the window. (Rounding the other way, so the gaps
    // absorb slightly more than the surplus, would overflow the column instead.)
    // A tenth-of-a-pixel gap leaves under 1px unaccounted, so the button now sits
    // with the same space below it as between every other section.
    // Every spacing slot gets an EQUAL share of whatever is left over once the
    // sections themselves are accounted for. Computed straight from the sections'
    // total height, so it does not depend on the spacing currently applied.
    //
    // NO UPPER BOUND, on purpose. An earlier 40px ceiling meant that on a tall
    // window every pixel of surplus beyond 40-per-slot had nowhere to go and pooled
    // after the last child instead: measured 187px of dead space under the tray
    // button at 1700px tall and 587px at 2100px. Capping the gaps IS what creates a
    // pocket, so the only way to keep spacing even at any height is to let the gap
    // be however large the surplus divides into.
    // Floor, with a 1px reserve. Rounding to the NEAREST tenth can round up, and
    // there are ~17 slots — up to 0.05px each, ~0.8px in total, which was enough to
    // make the column exactly 1px taller than its box and put a scrollbar on the
    // sidebar (measured: scrollHeight 1077 vs clientHeight 1076, with visible slack
    // everywhere). Rounding down can only ever leave the column shorter than its
    // box, which is invisible; rounding up is a scrollbar.
    // The bottom slot only takes HALF a share (see paddingBottom below), so it must be
    // divided as half a slot too. Dividing by the full count and then spending half of
    // it left the other half UNSPENT — and unspent space in a flex column pools after
    // the last child, which is the very pocket under the tray button this was meant to
    // remove. The space did not shrink, it just stopped being called padding.
    // The reserve is left UNSPENT so a rounding overshoot can never scroll the column — but
    // unspent space in a flex column lands after the last child, so it shows up as space
    // below the tray button and has to be taken off that padding (see padWanted).
    const RESERVE = 4
    // NOT minus the reserve: padWanted below already gives it up, so subtracting it here too
    // took it off twice and the second copy reappeared as unspent space under the button.
    const share = (avail - fixedHeight + lastInset) / effSlots

    // UNCAPPED, by the owner's explicit spec (2026-08-22): "I want all of these fields
    // and buttons to be equally centered from each other both horizontally and
    // vertically." Equal spacing means every spare pixel is shared across every gap —
    // the one-stretch spacer tried the opposite and was rejected on sight. The fit
    // matrix now MEASURES gap uniformity, so a pocket is a failing build, not a repeat
    // owner report.
    const nextGap = Math.floor(Math.max(share, MIN_GAP) * 10) / 10
    // Only write on a real change: re-writing the same value every poll is wasted
    // work, and writing twice in one pass is what made the sidebar visibly jitter.
    // THE SPACING SETTLES ONCE FOR THE RUN, THEN HOLDS. This is the line the report is
    // about.
    //
    // Refusing to write it at all was the first attempt and it was not enough: the value it
    // held was the one from BEFORE the run, chosen for a shorter column, so the ladder then
    // had to compact a section to make room — trading "everything moves a little" for "one
    // section moves a lot". Both are visible.
    //
    // So one write is allowed on the first pass after a run begins, with the run's own
    // content already measured, and after that the boundaries stay exactly where they are for
    // the rest of the run. Anything that grows later is absorbed by the ladder, which moves
    // ONE section and leaves the other sixteen boundaries alone.
    // A GENUINE RESIZE UNFREEZES THE HOLD. 24px of hysteresis so result cards landing
    // (which can nudge clientHeight by a scrollbar's worth) never count as one.
    const availChanged = lastAvail.current !== 0 && Math.abs(avail - lastAvail.current) > 24
    lastAvail.current = avail
    // AND SO DOES REAL CONTENT GROWTH. Holding the gap while a section grows or shrinks
    // by 40px+ (Run Controls gaining its progress bar and Retry button, a compaction
    // step) pools the difference into ONE spot — the owner's mid-run "giant gap"
    // screenshot (2026-08-22). Equal spacing outranks stillness at that scale; the
    // 40px bar keeps small wobbles from re-dividing the column every poll, which was
    // the original shifting complaint.
    const contentChanged = lastFixed.current !== 0
      && Math.abs(fixedHeight - lastFixed.current) > 40
    lastFixed.current = fixedHeight
    const mayWrite = !freeze || !frozenGap.current || availChanged || contentChanged
    if (mayWrite && Math.abs(nextGap - curGap) >= 0.2) {
      el.style.setProperty('--sidebar-gap', `${nextGap}px`)
    }
    frozenGap.current = freeze ? (nextGap || curGap) : 0
    // HALF a gap below the last child, not a whole one. Every other boundary in this
    // column has a divider in the middle of it, so the space you actually SEE between
    // two things is half a gap. A full gap here therefore reads as double: measured
    // 9px above the tray button against ~20px below it, which is the "too much padding
    // on the bottom" that was reported. Half matches what sits above the button.
    // The unclaimed half simply leaves the column shorter, which is invisible — and it
    // is also the slack that keeps a rounding overshoot from scrolling the sidebar.
    // Half a gap MINUS whatever empty room the last row already carries, so the space you
    // SEE under the pill is half a gap — the same as above it. The share above adds
    // lastInset back into the budget so this reduction is spent on the gaps rather than
    // left unspent: unspent space in a flex column pools after the last child, which is
    // the pocket this is removing, so it would otherwise achieve nothing at all.
    const padWanted = Math.max(0, Math.round((nextGap / 2 - lastInset - RESERVE - 1) * 10) / 10)
    if (Math.abs(padWanted - padBottom) >= 0.2) {
      el.style.paddingBottom = `${padWanted}px`
    }

    // Divider crispness is handled document-wide by useCrispHairlines — these lines
    // appear in the main column and inside panels too, not just here.
  }, [ref, density, tick, contentKey])

  // Re-measure on resize AND on a slow poll. The poll is what makes this robust:
  // plenty of content changes emit no event we can hook (a run starting or
  // ending, a label changing length), and a window resize does not re-render
  // React by itself either.
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(bump)
    ro.observe(el)
    // Skipped while the window is hidden, and much slower — the observer above is what
    // actually keeps this right.
    const stopTimer = visibleInterval(bump, POLL_MS * 8)
    return () => { ro.disconnect(); stopTimer() }
  }, [ref, bump])

  return density
}
