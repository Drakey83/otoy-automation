import { memo, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { apiPost } from '../api'
import type { Model } from '../types'
import { SearchField } from './SearchField'
import { PillBar } from './PillBar'
import { TypeBadge } from './TypeBadge'
import { UnpublishedBadge } from './UnpublishedBadge'
import { displayName } from '../utils/modelDisplayName'
import { rankByName } from '../utils/rankByName'
import { ALL_TYPES } from '../utils/modelTypes'
import { useUnpublishedFilter } from '../hooks/useUnpublishedFilter'
import { useFrozenIndex } from '../hooks/useFrozenIndex'
import { useWindowedRows } from '../hooks/useWindowedRows'
import { useArrivalSweep } from '../hooks/useArrivalSweep'
import { useProgressiveMount } from '../hooks/useProgressiveMount'
import { DISABLED } from '../ui'


// Must match the `width` set on .card-error-portal in index.css — same
// reasoning as CARD_ERROR_TIP_WIDTH in QueueCard.tsx: keeps the JS clamping
// math and the CSS box size from silently drifting apart.
const NAME_TIP_WIDTH = 220

// The cap belongs on the STAGGER, never on the set of animated elements. This constant used to
// decide which items got an entrance animation AT ALL, and an item with none is drawn
// immediately while the ones before it are still invisible waiting their turn — a grid with a
// hole in it. It is gone; --cascade-cap (index.css, sized to the window by useCascadeCap) caps
// the DELAY instead, so a 4K screen showing ~620 items gets a cap of 700 rather than 24, and
// everything past it arrives WITH the sweep rather than ahead of it.
// Do not reintroduce this. The mount cost it was guarding against lives in useProgressiveMount.


// Separate component (not inlined in the .map below) so it can freeze its own
// stagger index at first render via useFrozenIndex — see that hook for why a
// background poll re-rendering this panel mid-cascade would otherwise collapse
// the entrance animation to "all at once."
// MEMOISED, and the reason is the panel above it rather than this button. The Dashboard
// re-renders on every status poll and every progress tick, and each of those re-ran this
// component for every chip in the list — up to about a thousand of them, into a box 210px tall
// that shows roughly twelve. Measured in the defect list at 25-40ms per Dashboard render, spent
// entirely on chips nobody can see.
//
// The props are a model object, a number, a callback and a boolean, so the default shallow
// comparison is the right one: `model` comes from the same catalogue array between renders, and
// `onActivate` is already a stable callback from the parent.
const AddModelButton = memo(function AddModelButton({ model, index, onActivate, animate, rootRef }:
    { model: Model; index: number; onActivate: (name: string) => void; animate: boolean
      // Only the FIRST chip of the built block gets this, and only so the window can measure a
      // real chip's height. Everything about where the block starts comes from the spacer above.
      rootRef?: (el: HTMLElement | null) => void }) {
  const frozenIndex = useFrozenIndex(index)
  // Full name on hover — these cards are only ~130px wide, so most names
  // truncate. Portaled to <body> (same pattern as CardErrorTip in
  // QueueCard.tsx) so it escapes this button's own truncate AND the
  // results grid's overflow-y-scroll, which would otherwise clip a plain
  // CSS ::after bubble.
  const [rect, setRect] = useState<DOMRect | null>(null)
  const btnRef = useRef<HTMLButtonElement>(null)
  const showTip = () => setRect(btnRef.current?.getBoundingClientRect() ?? null)
  return (
    <button
      // Two readers, one element: this button's own ref for the hover tip's position, and the
      // windower's probe. A callback ref is how both get it without either owning the element.
      ref={el => { btnRef.current = el; rootRef?.(el) }}
      type="button"
      onClick={() => onActivate(model.name)}
      onMouseEnter={showTip}
      onMouseLeave={() => setRect(null)}
      style={{ '--stagger-index': frozenIndex } as React.CSSProperties}
      className={`btn-no-scale-press ${animate ? 'animate-chip-in' : ''} flex items-center justify-between gap-1.5 rounded-control border border-line-strong bg-card px-roomy py-cozy text-left text-ui-xs font-semibold text-primary transition-colors duration-150 hover:border-line-accent hover:bg-card-hover`}
    >
      <span className="flex items-center gap-1.5 truncate">
        <TypeBadge type={model.type} />
        {model.unpublished && <UnpublishedBadge compact />}
        <span className="truncate">{displayName(model)}</span>
      </span>
      <span className="text-accent">+</span>
      {rect && createPortal(
        <div
          // .card-name-portal (NOT .card-error-portal): the neutral,
          // theme-aware 85%-opaque bubble (var(--color-overlay)) used by every
          // non-error tooltip in the app. This is just a model NAME on hover,
          // so it must not wear the red error-bubble styling (user-reported).
          className="card-name-portal"
          style={{
            // width:max-content + maxWidth shrinks to fit short names and
            // only grows up to NAME_TIP_WIDTH for long ones (then wraps —
            // .card-name-portal sets white-space:normal). The left-clamp still
            // reasons in terms of the WORST-CASE width (NAME_TIP_WIDTH), not the
            // actual shrunk width, so a short name's smaller box is simply
            // left-aligned within that same safe zone rather than needing its
            // own measurement.
            width: 'max-content',
            maxWidth: NAME_TIP_WIDTH,
            left: Math.max(16, Math.min(rect.left, window.innerWidth - NAME_TIP_WIDTH - 16)),
            // .card-name-portal shifts up by its own height via
            // translateY(-100%), so `top` is the bubble's BOTTOM edge — anchor
            // it just above the button (matches TruncationTip's -6).
            top: Math.max(8, rect.top - 6),
          }}
        >
          {displayName(model)}
        </div>,
        document.body,
      )}
    </button>
  )
})

interface Props {
  models: Model[]
  open: boolean
  onToggleOpen: () => void
  // Always means "make this active" — see useModels.ts's setModelActive for
  // why this must be an explicit-intent call, not a bidirectional toggle.
  onActivate: (name: string) => void
}

export function AddModelsPanel({ models, open, onToggleOpen, onActivate }: Props) {
  const [search, setSearch] = useState('')
  const [typeFilter, setTypeFilter] = useState<string | null>(null)

  // The plain-English queue box. One slim row; the answer replaces the input's
  // placeholder for a few seconds. Works Claude-less too — the server answers the
  // common shapes ("clear the queue", "rerun the failures", "queue 10 image to
  // video") from its own grammar, and hands anything fuzzier to Claude when
  // connected. It only ever SETS the queue; starting a run stays on the button.
  const [cmd, setCmd] = useState('')
  const [cmdBusy, setCmdBusy] = useState(false)
  const [cmdSaid, setCmdSaid] = useState<string | null>(null)
  // One timer, remembered: a second command inside the first's eight seconds used to have its
  // answer cleared by the first's timer, and an unmount left the timer running (C16).
  const cmdTimer = useRef<number>(0)
  useEffect(() => () => window.clearTimeout(cmdTimer.current), [])
  const sendCommand = async () => {
    const text = cmd.trim()
    if (!text || cmdBusy) return
    setCmdBusy(true)
    const data = await apiPost<{ did?: string; error?: string } | null>(
      '/api/claude-command', { text }, null)
    if (data) {
      setCmd('')
      setCmdSaid(String(data.did || data.error || 'No answer came back.'))
    } else {
      setCmdSaid('The app could not reach its own server — try again.')
    }
    setCmdBusy(false)
    // The confirmation stays readable but never becomes furniture.
    window.clearTimeout(cmdTimer.current)
    cmdTimer.current = window.setTimeout(() => setCmdSaid(null), 8000)
  }

  const inactive = useMemo(() => models.filter(m => !m.active), [models])

  // Cascade the chips in when the panel EXPANDS and whenever the CATEGORY
  // changes — but never while typing in the search box.
  //
  // Previously the cascade was armed only for the first render after opening, so
  // it played once on "All" and every category click after that appeared
  // instantly. Two things suppressed it: this flag zeroing every stagger index,
  // and the chips being keyed by model name, so switching category REUSED the
  // existing elements and no entrance animation could replay on them.
  //
  // Bumping a token on category change and keying the grid with it remounts the
  // chips, which both restores real stagger indices and lets the animation run
  // again. Typing is excluded on purpose (the original reasoning still holds — a
  // cascade on every keystroke reads as lag); a chip that newly matches a search
  // mounts on its own and animates by itself, which is a subtle, welcome cue.
  const [cascadeToken, setCascadeToken] = useState(0)

  const unpubAvailable = useMemo(
    () => inactive.filter(m => m.unpublished).length, [inactive])

  // Whether to offer the pill AT ALL is asked of the WHOLE catalog, never of what is left to
  // add - the two reasons (Production has none; queueing every unpublished model would make the
  // pill vanish mid-session) and the gate on the filter live in the one hook both rows share (C23).
  const { envHasUnpublished, setUnpubOnly, unpubActive } = useUnpublishedFilter(models)

  const availableTypes = useMemo(() => {
    const seen = new Set<string>()
    for (const m of inactive) seen.add(m.type.toUpperCase())
    return ALL_TYPES.filter(t => seen.has(t))
  }, [inactive])

  const filtered = useMemo(() => {
    let list = inactive
    if (typeFilter) list = list.filter(m => m.type.toUpperCase() === typeFilter)
    // On top of the type, not instead of it — see PillBar's Unpublished note.
    if (unpubActive) list = list.filter(m => m.unpublished)
    const q = search.trim()
    // Typo-tolerant, best-match-first - the shared step (C23).
    if (q) return rankByName(list, q)
    return [...list].sort((a, b) => a.name.localeCompare(b.name))
  }, [inactive, typeFilter, unpubActive, search])

  // WHY the list is empty, not just THAT it is. Reported as a bug and it was not one: the
  // Unpublished filter showed nothing because all 124 unpublished models were already in the
  // queue, and this panel only ever offers what is NOT queued. "No models available to add."
  // is true and tells you none of that, so a filter working perfectly read as a broken one.
  //
  // Ordered narrowest-cause-first, because the useful sentence is the one naming the filter
  // the reader just touched.
  const emptyReason = useMemo(() => {
    const q = search.trim()
    if (q) return `Nothing matches “${q}”.`
    const label = typeFilter ? `${typeFilter} ` : ''
    if (unpubActive) {
      return inactive.length === 0
        ? 'Every model is already in the queue.'
        : `Every unpublished ${label}model is already in the queue.`
    }
    if (typeFilter) return `Every ${typeFilter} model is already in the queue.`
    return inactive.length === 0
      ? 'Every model is already in the queue.'
      : 'No models available to add.'
  }, [search, typeFilter, unpubActive, inactive.length])

  // Re-arm the cascade on expand and on every category change. Deliberately NOT
  // keyed on `search` or on filtered.length — those change while typing, and a
  // remount per keystroke is exactly the lag the original code avoided.
  useEffect(() => {
    if (!open) return
    setCascadeToken(t => t + 1)
  }, [open, typeFilter, unpubActive])

  // MOUNTED ACROSS FRAMES, not all in one. "All" is 1,080 chips into a box that shows about a
  // dozen, and building them in a single burst is what made the entrance cascade stutter every
  // time this was opened — the animation was running through the mount, not after it. Nothing
  // about the layout or scrolling changes; within a few frames every chip is present as before.
  // WINDOWED, LIKE THE OTHER THREE LISTS (G10, owner decision 2026-09-11). "All" is about 1,080
  // chips mounted into a box that shows two and a half rows. Windowing was held back because
  // these chips arrive with the entrance cascade, and a windowed grid mounts fresh rows as it
  // scrolls — which, with an entrance animation still armed, is the hole-in-the-grid bug by a
  // fifth road: a chip scrolled into view would animate in on its own, long after the sweep.
  // The arrival latch is what makes it safe, and it is the same one the Catalog uses: once the
  // sweep has run, `hasRevealed` turns the animation off for good, so every chip mounted by
  // scrolling appears immediately and in place, exactly as it does today.
  const win = useWindowedRows(filtered.length, `${cascadeToken}|${search}|${filtered.length}`)
  const windowed = filtered.slice(win.start, win.end)
  // Paced by frames only for the FIRST paint of a new list — not per scroll position, which is
  // why win.start is deliberately absent from this key. See the Catalog's note: re-seeding on
  // every row crossed drops the grid to its first chunk for a painted frame each time.
  const mountedCount = useProgressiveMount(windowed.length, `${cascadeToken}|${search}`)
  const [hasRevealed] = useArrivalSweep(
    'add-models', open && filtered.length > 0 && mountedCount >= windowed.length)

  return (
    // max-h-[210px] bounds how tall this can ever GROW to — measured against
    // the real catalog (hundreds of models, real card size): each grid row
    // is 35px, so 210px = button + search + pill row + ~2.5 rows of cards,
    // then the grid's own overflow-y-auto scrolls for the rest. Without this
    // cap, flex-basis:auto is computed from the grid's actual content height
    // (thousands of px for a real catalog), so the panel would demand far
    // more room than intended — this pins it to exactly "2.5 rows, then
    // scroll" regardless of catalog size.
    <div className={`flex min-h-0 max-h-[210px] flex-col rounded-panel border border-line-strong bg-panel ${open ? 'overflow-hidden' : ''}`}>
      {/* Whole row is one button — cursor-pointer added since native <button>
          UA styling doesn't always apply it, and w-full so the click target
          spans the entire visual bar edge-to-edge, not just the text.
          Caret is two plain swapped glyphs (▾/▸), NOT a rotated single
          glyph — a `transform: rotate()` on a flex child inside a <button>
          is exactly the kind of thing that's already caused real
          WebView2-specific hit-testing/compositing mismatches elsewhere in
          this app (see the backdrop-filter "white lines" saga), and this
          bar's own caret corner is precisely where clicks were reported as
          not registering. */}
      <button
        type="button"
        onClick={onToggleOpen}
        className="btn-no-scale-press relative flex w-full flex-shrink-0 cursor-pointer items-center gap-1.5 px-inset py-2.5 text-left text-ui-xs font-semibold text-secondary"
      >
        {/* Invisible hit-area extension — 50px past each edge of the visible
            bar. A child positioned outside its parent's own box still
            bubbles clicks up to the parent (DOM ancestry, not visual
            bounds), as long as nothing between it and here clips with
            overflow-hidden — see this panel's root div above, now
            conditional on `open` for exactly this reason. z-20 is required
            on the LEFT side specifically: Dashboard's sidebar sits at
            `relative z-10`, which otherwise wins the overlap regardless of
            DOM order, silently eating clicks in that stretch. Pragmatic
            brute-force fix: whatever the exact cause of clicks not
            registering near this bar's edges, a hit zone this much larger
            than the bar itself makes it a non-issue regardless. */}
        <span aria-hidden className="absolute inset-y-0 -left-[50px] -right-[50px] z-20" />
        <span className="inline-block w-[8px] flex-shrink-0 text-[8px] leading-none">{open ? '▾' : '▸'}</span>
        <span className="flex-1">Add Models to Queue {open && `(${inactive.length} available)`}</span>
      </button>

      {open && (
        <div className="flex min-h-0 flex-1 flex-col gap-2 px-inset pb-3">
          <SearchField
            className="flex-shrink-0"
            value={search}
            onChange={setSearch}
            label="Search models to add to the queue"
            placeholder="Search models to add…"
          />
          <PillBar
            types={availableTypes}
            active={typeFilter}
            onChange={setTypeFilter}
            unpublishedOn={unpubActive}
            onToggleUnpublished={envHasUnpublished ? () => setUnpubOnly(v => !v) : undefined}
            unpublishedCount={unpubAvailable}
          />
          {/* The plain-English queue box — see sendCommand above for the contract. Same
              compact height as the search row so the panel's 210px budget holds. */}
          <div className="flex flex-shrink-0 items-center gap-1.5">
            <input
              type="text"
              value={cmd}
              onChange={e => setCmd(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') void sendCommand() }}
              aria-label="Tell the app what to queue, in plain English"
              placeholder={cmdSaid ?? 'Or say it: "queue 10 image to video", "rerun the failures"…'}
              className="search-field-input min-w-0 flex-1"
            />
            <button
              type="button"
              onClick={() => void sendCommand()}
              disabled={cmdBusy || !cmd.trim()}
              className={`flex-shrink-0 cursor-pointer rounded-tight border border-line-strong px-1 py-1 text-ui-2xs font-bold text-secondary transition-all duration-150 ${DISABLED}`}
            >
              {cmdBusy ? 'Working…' : 'Do it'}
            </button>
          </div>
          {/* overflow-y-scroll + scrollbar-gutter:stable — see the matching
              comment in Dashboard.tsx's queue grid: forces the scrollbar
              track permanently present so available width never shifts as
              results filter, regardless of how a given rendering engine
              implements scrollbar-gutter. */}
          <div
            key={cascadeToken}
            ref={win.scrollRef}
            className="relative grid min-h-[80px] flex-1 grid-cols-[repeat(auto-fill,minmax(130px,1fr))] content-start gap-1.5 overflow-y-scroll [scrollbar-gutter:stable]"
          >
            {filtered.length === 0 ? (
              <div className="col-[1/-1] py-2.5 text-ui-xs text-muted">
                {emptyReason}
              </div>
            ) : (
              <>
              {/* Always rendered, at zero height when nothing is above: it is the one thing in
                  the block that does not move, so the window measures from it rather than from
                  the first built chip, whose position already contains how far we scrolled. */}
              <div
                ref={win.anchorRef}
                aria-hidden="true"
                className="col-[1/-1]"
                style={{ height: win.padTop }}
              />
              {windowed.slice(0, mountedCount).map((m, i) => (
                <AddModelButton
                  key={m.name}
                  // The first built chip gives its HEIGHT and nothing else; where the block
                  // starts comes from the spacer above, which cannot move.
                  rootRef={i === 0 ? win.probeRef : undefined}
                  model={m}
                  index={hasRevealed ? 0 : win.start + i}
                  onActivate={onActivate}
                  // NO ENTRANCE ANIMATION WHILE SEARCHING.
                  //
                  // riseIn is delayed by index * 58ms with fill-mode `both`, so a chip is
                  // invisible-but-still-occupying-its-grid-cell until its turn. Retyping
                  // remounts the matches, so the grid filled with invisible placeholders
                  // and the few that had arrived looked scattered and out of order — which
                  // is exactly what was reported while typing and deleting letters.
                  // Results must appear immediately, in order, on every keystroke.
                  // NOTHING IS EXCLUDED FROM THE CASCADE. This used to read `i < CASCADE_LIMIT`, and that is the
                  // bug that keeps coming back: an item with no entrance animation is drawn IMMEDIATELY, while the
                  // items before it are still invisible waiting their turn. The result is a grid with a hole in it
                  // — top rows mid-sweep, a block of nothing, and the bottom rows already fully there. Reported
                  // twice; documented in useFrozenIndex's own retired-code note; still shipped in three places.
                  //
                  // The cap belongs on the STAGGER, not on the set of animated elements — --cascade-cap in
                  // index.css, sized to the window by useCascadeCap so a 4K screen (which shows ~620 items at
                  // once) gets a cap of 700 rather than 24. Items past the cap share the last delay and arrive
                  // together, which is fine: they arrive WITH the sweep, never before it.
                  //
                  // The cost this limit was protecting against is handled where the cost actually is — see
                  // useProgressiveMount, which spreads the MOUNT across frames.
                  animate={!search.trim() && !hasRevealed}
                />
              ))}
              {/* Always rendered too — dropping it at zero height takes a row gap with it and
                  the grid shrinks exactly as the scroll reaches the end, which clamps the
                  position back up. */}
              <div aria-hidden="true" className="col-[1/-1]" style={{ height: win.padBottom }} />
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
