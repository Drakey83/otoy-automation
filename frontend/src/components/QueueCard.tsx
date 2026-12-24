import { useState, useRef, useEffect, memo } from 'react'
import { createPortal } from 'react-dom'
import { apiPostOk } from '../api'
import type { Model, ModelResult, ModelRunStatus } from '../types'
import { TypeBadge } from './TypeBadge'
import { UnpublishedBadge } from './UnpublishedBadge'
import { BadgeTip } from './BadgeTip'
import { TruncationTip } from './TruncationTip'
import { displayName, filteredResultLink, siteSearchTerm } from '../utils/modelDisplayName'
import { STATUS_ICON, STATUS_ICON_NUDGE_PX, STATUS_TEXT_CLASS } from '../utils/statusMeta'
import { useFrozenIndex } from '../hooks/useFrozenIndex'
import { formatDuration } from '../utils/formatDuration'
import { FavoriteHeart } from './FavoriteHeart'

// THE RESULT PICTURE BEHIND A CARD — STRONGER in light mode than in dark.
//
// It was a flat 50% in both, and 50% behaves completely differently depending on what it is
// blended with. On a dark card the picture is lightening a near-black ground, so half strength
// still reads clearly. On a light card it is blending toward near-white, which washes the
// picture out until the card looks blank and paler than the ones around it.
//
// "I like the level of transparency for these cards in dark mode but I wish they were more
// opaque in light mode... i want the pictures to be LESS transparent in light mode."
//
// I GOT THIS BACKWARDS FIRST TIME and made light mode FAINTER (28%), reading "more opaque" as
// "let less of the picture through". That is the opposite of what the words say, and it made
// every light-mode card paler still — reported twice, correctly, as looking lighter rather
// than darker. The picture is the thing being asked about, and it wants MORE of itself, not
// less. Dark mode is untouched at 50%.
//
// LIGHT MODE LANDED AT 72%, after 85% came back as "too dark now, back it off maybe 10-15%".
// The picture is a background for text, not the subject: past roughly three-quarters it starts
// competing with the caption instead of sitting behind it.
//
// A complete literal string, not composed — Tailwind's scanner only sees class names it can
// read verbatim in the source.
const THUMB_CLASS =
  'qcard-shot pointer-events-none absolute inset-0 z-0 h-full w-full rounded-card object-cover ' +
  'opacity-[0.72] dark:opacity-50'

// A MESH RENDER HAS ITS OWN LEVEL PER THEME, and the two themes need OPPOSITE corrections —
// which is why it cannot share the photo numbers above.
//
// DARK MODE, stronger (0.85): reported with two full screens of cards — "look at how many
// confirmed queue cards are blank thumbnails". Most were not blank: the render was there at
// half opacity, and a mesh render is pale geometry that vanishes when dimmed. "Brighter for 3D
// only" settled it.
//
// LIGHT MODE, softer (0.62): the site draws every mesh render on a NEAR-BLACK ground, so the
// dark-mode cure at 0.90 turned each one into a black slab on a light card — "3d cards being
// SO dark makes the other cards with the errors and Icons look really out of place". Lower
// than even the photo level, deliberately: a photo's average tone is close to the card's, a
// mesh render's ground is the opposite of it, so it needs more of the card showing through to
// sit in the same tonal family as its neighbours. The geometry survives because it is pale —
// blending toward a light card LIFTS it while it sinks the black around it.
const MESH_THUMB_CLASS =
  'qcard-shot pointer-events-none absolute inset-0 z-0 h-full w-full rounded-card object-cover ' +
  'opacity-[0.62] dark:opacity-[0.85]'

// Must match the `width` set on .card-error-portal in index.css — kept in one
// place so the JS clamping math and the CSS box size can't silently drift apart.
const CARD_ERROR_TIP_WIDTH = 340

// Mirrors the backend's TRANSIENT category (classify_error in otoy_automation.py):
// a momentary SITE error, not a defect in the model. A failed card whose error
// matches this is being retried automatically, so we present it calmly instead
// of as a hard red failure. Keep these phrases in sync with the backend list.
// KEEP IN STEP WITH classify_error's TRANSIENT list in otoy_automation.py — asserted by
// tests/test_transient_agreement.py, because this copy had already drifted.
//
// Bare "try again" was removed from the backend on 2026-07-14 and left here. Plenty of
// DETERMINISTIC rejections end with a polite "please try again": "Your audio needs to be at
// least 3 seconds long. Please try again with a longer clip" is OUR bug — we built the clip
// too short — and this showed it as an amber "Slight hiccup — retrying", i.e. as the site
// having a moment. Reported exactly that way. Only "try again in a few" is characteristically
// transient.
const TRANSIENT_RE = /trouble processing|high demand|temporary issue|try again in a few|temporary technical|temporary problem|service unavailable|temporarily unavailable|internal server error|bad gateway|system-wide technical|overloaded/i

/** Status caption that reveals the FULL untruncated error on hover.
 *  Rendered via a portal to <body> with fixed positioning so it escapes the
 *  caption's `truncate`, the card's `overflow-hidden`, AND the grid's
 *  `overflow-y-auto` — a plain CSS ::after bubble gets clipped by all three. */
function CardErrorTip({ text, error, className = '', onClick, warn = false }: {
  text: string
  error: string
  className?: string
  /** Tan bubble instead of red. Red means "this failed", and the card behind it is red to
   *  match; the no-thumbnail warning belongs to a card that SUCCEEDED, so wearing the error
   *  colour contradicted both the tan card and the sentence inside the bubble. */
  warn?: boolean
  /** Passed when this caption sits ABOVE the whole-card link overlay (see the caption's
   *  z-index note). Being above the overlay is what lets it be hovered at all, and it also
   *  means clicks land here instead of on the link — so the click is handed back, and the
   *  card behaves exactly as it looks. */
  onClick?: () => void
}) {
  const [rect, setRect] = useState<DOMRect | null>(null)
  const [gridLeft, setGridLeft] = useState(16)
  const ref = useRef<HTMLSpanElement>(null)
  // Anchor the bubble to the whole CARD (not just the caption) so it floats
  // above the card, per design.
  const showTip = () => {
    const card = (ref.current?.closest('[data-name]') as HTMLElement | null) ?? ref.current
    setRect(card?.getBoundingClientRect() ?? null)
    // The real left boundary for clamping is the QUEUE GRID's own left edge
    // (the grid scroll container), NOT the browser viewport — the sidebar
    // sits between them. Clamping to the viewport let the bubble slide under
    // the sidebar for narrow left-column cards. Falls back to a 16px margin
    // if the grid container can't be found.
    const grid = ref.current?.closest('.overflow-y-auto') as HTMLElement | null
    setGridLeft(grid ? grid.getBoundingClientRect().left + 4 : 16)
  }
  return (
    // TWO ELEMENTS, and it has to be two. The outer one carries the soft fill layer and must
    // NOT clip, or the blur that makes the edge soft is cut off flush against the box — which
    // is exactly what happened: "the success badge is not feathered, it is just a straight
    // rounded-tight edge". The inner one does the truncating, so `overflow: hidden` lives on an
    // element that has no fill of its own to cut.
    <span
      ref={ref}
      className={`cursor-help ${className}`}
      onMouseEnter={showTip}
      onMouseLeave={() => setRect(null)}
      onClick={onClick}
    >
      <span className="block truncate">{text}</span>
      {rect && createPortal(
        <div
          className={`card-error-portal${warn ? ' card-error-portal--warn' : ''}`}
          style={{
            // Top-right anchor: the bubble's right edge normally lines up with
            // the card's right edge. Computed as a literal pixel value (not a
            // CSS transform) so it can be CLAMPED — cards are narrower (~180px)
            // than the bubble (340px), so a pure right-edge anchor pushed the
            // bubble's left edge off the grid entirely, overlapping the SIDEBAR
            // instead of the card. Clamping keeps it growing rightward over the
            // grid (matching the reference) instead of leftward into the sidebar.
            // Cumulative user-requested manual offset from that anchor:
            // +150 right, -50 up; +150 right, +20 down; -50 left, +10 down
            // = +250 right, -20 up total.
            left: Math.max(gridLeft, Math.min(rect.right - CARD_ERROR_TIP_WIDTH + 250, window.innerWidth - CARD_ERROR_TIP_WIDTH - 16)),
            top: Math.max(8, rect.top - 20),
          }}
        >
          {error}
        </div>,
        document.body,
      )}
    </span>
  )
}

// WHICH CARDS KEEP A PRE-WARMED HOVER DECODER: the ones the window builds, and only while the
// window is on. The comment beside the element weighed the cost against "thirty of them today";
// a finished 165-model run has about eighty video results, and the queue stops windowing for the
// length of a drag (a native drag cancels if its element leaves the DOM) - which used to mount
// every one of them at once, the documented Out-of-Memory shape. `warm` is false during a drag,
// so the decoders are gated on the drag itself rather than on the windowing it switches off (C17).
// NOT THE ON-SCREEN BUDGET THAT WAS REVERTED. An earlier prop limited the pre-warm to the twelve
// nearest rows and cost the instant hover on every card past them - taken back whole on the
// owner's word. Outside a drag this gate is always open: every card the window builds is warm,
// exactly as before; only the drag itself, when nobody hovers to play, holds the decoders back.
interface Props {
  /** The card's own outer element, for measuring a row's height. Given to exactly one card
   *  in the grid — the windower needs a height, not a position. */
  rootRef?: (el: HTMLElement | null) => void
  model: Model
  result?: ModelResult
  editResult?: ModelResult
  isEditView: boolean
  /** The ORIGINAL run's result, passed only while showing the Edit Test view.
   *  Without it a card that never got an edit test cannot say WHY: it just showed
   *  "Queued" forever, which reads as "still to come" when in fact it will never
   *  run (edit verification only reruns CONFIRMED successes). */
  originalResult?: ModelResult
  // Last-measured cost for this model (from model_costs.json), if known —
  // undefined for a model that's never been run yet.
  estimatedCost?: number
  /** Whether this card may hold its local clip's decoder ready for a hover. The queue passes
   *  false while a card is being dragged - see the note above the interface. */
  warm?: boolean
  /** True once the run is genuinely over — phase 'complete' or 'edit_complete'.
   *
   *  Needed for the empty-success warning below and for nothing else. The run spends up to
   *  five minutes AFTER the results are final backfilling previews, because a video's poster
   *  frame is rendered by the site some time after the job completes. So "no thumbnail yet" is
   *  completely normal mid-run, and a warning keyed on it without this would cry wolf on every
   *  card for minutes. Defaults to false: absent this prop, nothing ever warns. */
  runFinished?: boolean
  // Last-measured real generation time in seconds, same source/lifecycle as
  // estimatedCost. Used for the "usually ~Ns" badge + RunControls' run ETA.
  typicalDuration?: number
  isMyFav: boolean
  onToggleMyFav: (name: string) => void
  onRemove: (name: string) => void
  // Position in the queue — purely cosmetic: staggers this card's one-time
  // entrance animation so the grid fills in rather than popping in at once.
  // Stays stable across drag-reorders (React moves the existing DOM node by
  // key, it doesn't remount it), so the entrance never replays on reorder.
  index?: number
  /** Whether this card should play the entrance cascade at all.
   *
   *  THE HOLE-IN-THE-GRID BUG, and it is not the one this project already knows about.
   *  Reported as "why am i randomly missing a card", then pinned down as "it happened when
   *  scrolling up and down" — which is the whole answer. Both grids window: a card scrolled out
   *  of view is removed from the page, and scrolling back mounts it AGAIN. A fresh mount plays
   *  the entrance animation, which starts at opacity 0, so the card is genuinely invisible while
   *  it runs. Scrolling therefore blanks whatever it brings back, every time.
   *
   *  This is NOT the retired by-position cap that CLAUDE.md forbids. Nothing here decides by an
   *  item's position whether it animates; the grid decides ONCE, for all of its cards, that the
   *  arrival sweep has already happened. */
  animate?: boolean
  // Drag state is owned by Dashboard (React state, not DOM classList) — see
  // its own comment for why. This card only reports its own drag gestures
  // upward and renders dimmed while isDragging is true; it never mutates
  // its own className imperatively.
  isDragging?: boolean
  /** Move this card by one place. -1 is towards the front of the queue. */
  onMoveCard?: (name: string, delta: number) => void
  onDragStartCard?: (name: string) => void
  onDragEndCard?: () => void
}

// STATUS_ICON + STATUS_TEXT_CLASS are imported from utils/statusMeta (shared
// with RunLogPanel). The badge/card FILL tables below are QueueCard-specific.
//
// Every branch here is a complete literal string — see PillBar.tsx for why
// that matters to Tailwind's scanner. Values match the mockup's .qcard
// status variants exactly (design_final.html), plus a light-green
// success_pending variant (see --color-pending in index.css) — same hue
// family as confirmed success (bg-ok), just lighter, so it reads as
// "partway there" rather than a warning color standing in for success.
const BADGE_CLASS: Record<ModelRunStatus, string> = {
  // was bg-white/14 — a hardcoded white tint reads as a bright, clearly
  // visible badge against dark theme's dark cards, but the identical value
  // has almost no contrast against light theme's already-light cards. Using
  // the status's own text color (already correct per theme) instead of a
  // literal white keeps this consistently visible in both.
  waiting:         'bg-secondary/14 text-secondary',
  running:         'bg-accent text-on-status',
  success_pending: 'bg-pending text-on-status',
  success:         'bg-ok text-on-status',
  failed:          'bg-err text-on-status',
}
// Edit-test round's own success colors (see --color-edit-ok/--color-edit-pending
// in index.css) — a distinct blue family so a card showing edit-round results
// never looks like it's reporting the original run's colors. Only the two
// success states differ; waiting/running/failed read the same either way.
const EDIT_BADGE_CLASS: Partial<Record<ModelRunStatus, string>> = {
  success_pending: 'bg-edit-pending text-on-status',
  success:         'bg-edit-ok text-on-status',
}
// Original Aero card variants, restored after the glass-redesign detour.
// The 'waiting' hover red hint (border+bg color change) is back and safe:
// the long-hunted "white lines" hover glitch was PROVEN by elimination to
// be backdrop-filter on these cards — WebView2's compositor mis-sampled
// the shared backdrop texture whenever the hovered card changed GPU layers,
// painting artifacts onto cards half a grid-width away — NOT color
// interpolation, not this hover, not the inset highlight. The ONE permanent
// rule that survives from that hunt: never put backdrop-blur/saturate on
// these cards (see the className note on the card root).
const CARD_CLASS: Record<ModelRunStatus, string> = {
  // Hover was red (matched the remove-× button's own color) — changed to the
  // app's accent teal per user request (2026-07-10); the × button stays red on
  // its own, which is enough to signal "destructive" without tinting the
  // whole card. Same alpha intensities as the old red version, just re-hued.
  // THESE TWO WERE THE DARK THEME'S ACCENT, WRITTEN OUT LONGHAND. Every other row here names a
  // token and swaps with the theme; waiting and running carried literal teal, so in light mode
  // the card you actually watch kept a pale dark-mode cyan while its neighbours went deep green
  // and deep red. The tokens for exactly this already existed and were used nowhere:
  // --color-line-active is the same value the border was hardcoding, and --color-card-active is
  // the fill. Both have a light half. (The badge four rows up had this same bug fixed already,
  // which is how it was found — one surface repaired, its neighbour missed.)
  waiting:         'border-line bg-panel hover:border-line-accent hover:bg-accent/7',
  running:         'card-pulse border-line-active bg-card-active',
  success_pending: 'border-pending/40 bg-pending/10',
  success:         'border-ok/34 bg-ok/10 opacity-80',
  failed:          'border-err/42 bg-err/13',
}
const EDIT_CARD_CLASS: Partial<Record<ModelRunStatus, string>> = {
  success_pending: 'border-edit-pending/40 bg-edit-pending/10',
  success:         'border-edit-ok/34 bg-edit-ok/10 opacity-80',
}
const EDIT_STATUS_TEXT_CLASS: Partial<Record<ModelRunStatus, string>> = {
  success_pending: 'text-edit-pending',
  success:         'text-edit-ok',
}

// THE CAP BELONGS ON THE STAGGER, NEVER ON THE SET OF ANIMATED ELEMENTS.
//
// This rule was written here for the ENTRANCE animation, and then an `AMBIENT_LIMIT = 18`
// sat three lines below it doing the very thing it forbids — to the float, the breathe and
// the corner shimmer. Eighteen cards is exactly three rows at six columns, which is what
// "hover animation is only on the top few rows" is: the top three rows alive, everything
// below them dead still, with a visible line across the grid where the effect stops.
//
// WHY IT IS SAFE TO ANIMATE THEM ALL, on this project's own measurements rather than on
// hope. The limit was added believing ~140 continuous animations were starving the main
// thread mid-run. They were not. The real cost was the background glow running a live
// blur(90px) behind every translucent panel — 100ms a frame, fixed by pre-baking the
// gradient — and when the card float was later paused during a slider drag to test exactly
// this theory, it changed the frame time NOT AT ALL, and was reverted for that reason. The
// mount cost that DOES scale with list size is handled where it actually lives, in
// useProgressiveMount.
//
// So: every card floats, every queued card gets its hairline, and the grid reads as one
// surface instead of three live rows above a static wall.
//
// For the entrance, --cascade-cap (index.css, sized to the window by useCascadeCap) caps the
// DELAY instead, so a 4K screen showing ~620 items gets a cap of 700 rather than 24 and
// everything past it arrives WITH the sweep rather than ahead of it. Do not reintroduce a
// count that decides WHICH cards animate, in either place.

/** ONE VOCABULARY FOR THE TWO-STAGE RESULT, across every surface that shows it.
 *
 *  The same state had three names on three surfaces you look at simultaneously: the status key
 *  said "Confirmed 2/2", the metrics tile said "Confirmed", and the card said "Success (2 of
 *  2)". Nothing was wrong individually; together they make the reader do translation work to
 *  notice that all three are the same thing.
 *
 *  The cards were the outlier, and they were also the least accurate: BOTH stages said
 *  "Success", differing only by a number, so a job the site had not confirmed yet still read as
 *  a success at a glance. That is precisely the distinction the two stages exist to draw. The
 *  key and the metrics row already used Started / Confirmed; the cards now do too. */
function statusLabel(status: ModelRunStatus, result?: ModelResult): string {
  const took = result?.duration != null ? ` ${result.duration.toFixed(1)}s` : ''
  if (status === 'running') return 'Generating…'
  if (status === 'success_pending') return `Started (1 of 2)${took}`
  if (status === 'success') return `Confirmed (2 of 2)${took}`
  if (status === 'failed') return result?.error ?? 'Failed'
  // A QUEUED CARD THAT CARRIES AN ERROR HAS ALREADY BEEN TRIED. That happens exactly once: a
  // model whose first attempt failed is parked for the end-of-run drain rather than holding the
  // queue up behind it. It used to be marked 'running' so it read "Generating…" for the rest of
  // the run — three cards spinning while nothing happened to them, which is what "the run is
  // stalling" turned out to be. Saying which is honest, and the alternative is a card that
  // looks identical to one that has never been tried at all.
  if (result?.error) return result.error
  return 'Queued'
}

function QueueCardBase({ rootRef, model, result, editResult, isEditView, originalResult, estimatedCost, runFinished, typicalDuration, isMyFav, onToggleMyFav, onRemove, index = 0, animate = true, isDragging = false, warm = true, onMoveCard, onDragStartCard, onDragEndCard }: Props) {
  const status = result?.status ?? 'waiting'
  // ALWAYS reserve the edit sub-line's height on every card — whether edit
  // verification is on or off, Phase 1 or Phase 2. This keeps ALL queue cards
  // the exact same (taller) height in every situation, so they never differ
  // between a plain run and an edit-verification run, and never resize when
  // Phase 2 takes over. (User: cards must always be the same, bigger size.)
  const reserveEditRow = true
  // In the Edit Test view, a card with no edit result that can never GET one is
  // "skipped", not "queued" — edit verification only reruns generations the first
  // run confirmed successful. Saying "Queued" implied it was still coming.
  const editSkipped = isEditView && !result && !!originalResult
    && originalResult.status !== 'success'
  const editSkipReason = !editSkipped ? '' : (
    originalResult!.status === 'failed'
      ? 'Failed during the first run'
      : originalResult!.status === 'success_pending'
        ? 'First run never confirmed'
        : 'Did not complete the first run'
  )
  const editSkipTip = !editSkipped ? '' : (
    originalResult!.status === 'failed'
      ? `Skipped — this model FAILED during the first run, so there is no successful generation to re-open and edit. Edit verification only reruns confirmed successes.${originalResult!.error ? `

First-run error: ${originalResult!.error}` : ''}`
      : 'Skipped — the first run never reached a CONFIRMED success for this model, so there is no verified generation to re-open and edit. Edit verification only reruns confirmed successes.'
  )
  const removable = status === 'waiting'
  // A model parked for the end-of-run drain: tried once, did not take, and the run will come
  // back to it when the queue empties. Declared here because `hasFullError` needs it — without
  // that, the card shows the flat label and the reason it failed is reachable nowhere at all.
  const parkedForRetry = status === 'waiting' && /will retry later/i.test(result?.error ?? '')
  const hasFullError = ((status === 'failed' || status === 'success_pending') && !!result?.error)
    || parkedForRetry
  // A real failure, which is opened differently: there is no result to look at, so its card
  // goes to the site's Edit form — the settings we submitted, as the site recorded them.
  const isFailure = status === 'failed'

  // A FAILED status whose error is a transient site error (see TRANSIENT_RE)
  // isn't a real failure — the run is already retrying it. Present it calmly in
  // amber ("Slight hiccup — retrying") instead of the alarming red "Failed",
  // WITHOUT hiding the real error (still revealed on hover via CardErrorTip).
  // Genuine failures are completely unaffected. Complete literal class strings
  // (Tailwind scanner requirement — see the note above BADGE_CLASS).
  //
  // AND THE SAME TREATMENT FOR A MODEL PARKED FOR THE END-OF-RUN DRAIN, which is a different
  // route to the same situation: it has been tried once, it did not take, and the run will have
  // another go — it is simply waiting its turn rather than about to be re-pressed.
  //
  // It used to be marked 'running', so its card read "Generating…" indefinitely while nothing
  // was generating and no history row ever appeared. That is what it was reported as: two Kling
  // cards claiming to generate with nothing behind them. It is 'waiting' now, which keeps it in
  // REMAINING and out of FAILED — correct, since it has not finished and has not failed — and
  // this line gives it the amber "we are coming back to this" look the run already uses for the
  // other retry route, instead of the flat "Queued" of a model nothing has touched.
  // AND NOTHING IS RETRYING ONCE THE RUN IS OVER. A transient site error is presented calmly
  // BECAUSE another attempt is coming; when the run has ended no attempt is coming, and four
  // cards sat there afterwards showing an amber spinner and "Slight hiccup — retrying" for
  // something that had already finished failing. The run log called them failed the whole time
  // — only the card disagreed. So the calm presentation is tied to the thing that justifies it.
  const transientRetry = (!runFinished && status === 'failed' && TRANSIENT_RE.test(result?.error ?? ''))
    || parkedForRetry

  const badgeClass = editSkipped ? 'bg-secondary/12 text-secondary'
    : transientRetry ? 'bg-warn text-on-status'
    : (isEditView && EDIT_BADGE_CLASS[status]) || BADGE_CLASS[status]
  // Greyed and de-emphasised so a skipped card reads as "not participating" at a
  // glance, without being mistaken for a failure (which is red) either.
  const cardClass = editSkipped ? 'border-line bg-card/40 opacity-55'
    : transientRetry ? 'border-warn/45 bg-warn/12'
    : (isEditView && EDIT_CARD_CLASS[status]) || CARD_CLASS[status]
  const statusTextClass = editSkipped ? 'text-muted'
    : transientRetry ? 'text-warn'
    : (isEditView && EDIT_STATUS_TEXT_CLASS[status]) || STATUS_TEXT_CLASS[status]

  // EXPERIMENTAL (result links): a confirmed success with a result URL turns the
  // WHOLE card into a link to the generation, with the generation's thumbnail
  // filling the card at ~50% opacity behind the text. Audio results (which have
  // no visual thumbnail) get an audio icon instead, just to signal "done".
  const isSuccess = status === 'success' || status === 'success_pending'
  const isAudioModel = model.type === 'T2A' || model.type === 'A2A'
  // The site's "thumbnail_url" for a VIDEO generation is the video/mp4 file
  // itself (not a poster image) — so it can't go in an <img>; it needs a
  // <video> element showing the first frame. Image generations return a real
  // image/jpeg. Route by the model's output type.
  const isVideoModel = model.type === 'I2V' || model.type === 'T2V' || model.type === 'V2V'
  // 3D results DO have a real picture, and this comment used to say they did not.
  //
  // It claimed the thumbnail was a .glb mesh file with nothing drawable in it, so 3D got a
  // cube icon like audio gets a music note. That is no longer true and may never have been:
  // the site renders a grey shaded preview of each mesh on its own history page, and hands
  // us that image. Measured on a real run — all five 3D models returned a preview the
  // backend fetched, verified as genuine image bytes, and cached locally, exactly like an
  // image or video result.
  //
  // So `is3DModel` is NOT part of the image/video test below: a 3D card shows its render.
  // The cube icon remains only as the fallback for a 3D result that genuinely has no
  // preview, which is the same fallback every other type has.
  const is3DModel = model.type === 'I23D'
  const resultThumb = result?.thumbnail_url ?? null
  // Narrowed to THIS model at click time, not at run time — see filteredResultLink. The link
  // the backend stored is frozen the moment the result arrived, so cards from before the site
  // had URL filters would otherwise keep opening the whole usage history forever.
  const resultLink = filteredResultLink(model, result?.result_url)
  // LOCAL cached still image (set by the end-of-run backfill — videos already
  // converted to a first-frame jpg). When present we ALWAYS render it as a plain
  // <img>: instant on view-toggle (local file, no re-download) and smooth to
  // animate (no embedded <video>). It's the same picture, just cached + still.
  const localThumb = result?.local_thumb ?? null
  // LOCAL hover clip — the opening seconds of a video result, cached beside the still.
  const localClip = result?.local_clip ?? null
  // A preview that CANNOT be shown: either the site told us so (a 404 link, or a
  // QuickTime .mov no browser will draw a frame from — see check_preview_asset), or
  // the element failed to load it here. Without this a perfectly successful model sat
  // as an empty card, which reads exactly like something went wrong.
  const [deadThumb, setDeadThumb] = useState<string | null>(null)
  /** Retry counter for a thumbnail that failed to load, and the reason it exists.
   *
   *  Updating the GPU driver mid-run made every thumbnail vanish. A driver update restarts the
   *  browser's GPU process, Chromium throws away every decoded image, and the reloads that are in
   *  flight at that moment fail. Nothing about the result is lost — the paths are still in
   *  run_log.json — but the card had no way back:
   *
   *    * the LOCAL cached image had no error handling at all, so a failed load just left a blank
   *      card with nothing to retry it
   *    * the REMOTE one treated its first error as permanent (setDeadThumb), so a momentary blip
   *      was recorded as a broken asset for the rest of the session
   *
   *  A load failure is usually transient — a lost GPU process, a suspended window, a slow moment.
   *  So retry a couple of times, spaced out, and only give up after that. Bumping the counter
   *  changes the src, which is what makes the browser fetch it again rather than reuse its
   *  cached failure. */
  // COUNTED PER SOURCE, not per card. One counter served both the local still and the remote
  // fallback, so the local's three failures were the remote's too: it arrived with the count
  // already spent and was recorded dead on its first error, with no retry of its own - in the
  // GPU-restart case that motivated retrying at all (C16).
  const [thumbRetry, setThumbRetry] = useState<{ src: string | null; n: number }>({ src: null, n: 0 })
  const retriesFor = (src: string | null | undefined) => (src && thumbRetry.src === src ? thumbRetry.n : 0)
  // HOVER-TO-PLAY. A video result loops while the pointer is on its card and is torn down the
  // moment it leaves, so exactly one <video> is ever decoding — not one per card. Sixty
  // decoders on a 196px grid is the version worth being careful about; one is not.
  const [hoverPlay, setHoverPlay] = useState(false)
  const THUMB_RETRIES = 3
  // The pending retry is remembered so an unmount cancels it: cards leave the DOM as the grid
  // scrolls, and a timer firing into a card that is gone is a wake-up nobody asked for.
  const retryTimer = useRef<number>(0)
  useEffect(() => () => window.clearTimeout(retryTimer.current), [])
  const retryThumb = (src: string | null) => {
    const n = retriesFor(src)
    if (n < THUMB_RETRIES) {
      window.clearTimeout(retryTimer.current)
      retryTimer.current = window.setTimeout(() => setThumbRetry({ src, n: n + 1 }), 400 * (n + 1))
      return
    }
    if (src) setDeadThumb(src)          // genuinely gone, not just a bad moment
  }
  /** Same URL, but different enough that the browser refetches instead of reusing its failure. */
  const withRetry = (src: string | null | undefined) => {
    const n = retriesFor(src)
    return !src ? undefined : n === 0 ? src : `${src}${src.includes('?') ? '&' : '?'}r=${n}`
  }
  const thumbUnusable = result?.thumbnail_ok === false
    || (!!resultThumb && deadThumb === resultThumb)
  // A LOCAL still that failed all its retries is ABSENT, not present-but-broken: every
  // condition below that suppresses the remote fallback or the "produced nothing"
  // designation because "we have a local still" must stop doing so the moment that still
  // is known dead — otherwise the card sits blank with no designation at all (reported
  // with arrows drawn on five such cards, 2026-08-24).
  const localDead = !!(result?.local_thumb) && deadThumb === result?.local_thumb
  const localUsable = !!(result?.local_thumb) && !localDead
  // WHAT THE HOVER FALLBACK PLAYS when there is no local clip: the remote url, unless the site's
  // file is one a browser cannot draw (a QuickTime .mov, a 404). The local clip has its own
  // element below, mounted before the pointer arrives and never gated on thumbnail_ok - that
  // flag is about the SITE's file, and the clip is our own remux, playable precisely in that
  // case. This used to read `localClip || ...`, and that first operand could never be reached:
  // the remote element is only rendered when there is no local clip (C25).
  const hoverSrc = thumbUnusable ? null : resultThumb
  // PLAY ON HOVER, PAUSE AND REWIND ON LEAVE. Rewinding matters: leaving a card mid-clip and
  // coming back should start the loop again rather than resume it half way through, which reads
  // as a stutter. play() is deliberately unawaited and its rejection swallowed - a browser that
  // refuses (a tab that has never been interacted with) must not put an error in the console on
  // every hover.
  const warmVideo = useRef<HTMLVideoElement | null>(null)
  useEffect(() => {
    const v = warmVideo.current
    if (!v) return
    if (hoverPlay) { void v.play().catch(() => {}) }
    else { v.pause(); if (v.currentTime) v.currentTime = 0 }
  }, [hoverPlay])
  // Show the thumbnail/icon background whenever we have a local still, a remote
  // thumbnail, or a link (decoupled so one missing doesn't blank the others).
  const hasResultData = isSuccess && (!!localThumb || !!resultThumb || !!resultLink)

  // SUCCEEDED, BUT MADE NOTHING YOU CAN LOOK AT.
  //
  // REPORTED LIVE, pointing at two green cards with no picture on them: "the generation said
  // it was successful but it did not create a generation that was either an image or a video."
  // A green tick with a blank card reads as a slow preview, so the run is filed as a clean
  // sweep and the real event — the site accepting a job and returning no output — is never
  // looked at. Both cards had passed the two-stage confirmation: the site itself said the job
  // completed.
  //
  // Deliberately narrow, because a false alarm here would teach everyone to ignore it:
  //   * only a CONFIRMED success (2 of 2), never the tentative first stage;
  //   * only once the run is over, so the five-minute preview backfill has had its chance;
  //   * only model types that MUST produce something visual. Audio has no thumbnail by
  //     nature, and 3D returns a .glb we cannot draw — neither is evidence of anything wrong;
  //   * and only when there is no local still, no remote thumbnail AND no result link. Any one
  //     of those means output exists.
  //
  // Not a failure and not styled as one: the run did what it was told and the site said yes.
  // This says "worth checking", which is the honest claim — and it is the web team's to
  // investigate, so it must stay visible rather than be smoothed over.
  // THE FIRST VERSION OF THIS COULD NEVER FIRE, and it shipped that way. It required
  // `!resultThumb && !resultLink` — but the backend sets result_url to the history page for
  // EVERY success (73 of 73 in the run that reported this), and the site returns a preview URL
  // for every success too. Both were always truthy, so the whole condition was permanently
  // false. Reported a second time, correctly: "these green cards with no thumbnails still
  // aren't doing what we discussed."
  //
  // What actually happens is narrower and already known to the backend: the site returns a
  // preview link that no browser can draw — a QuickTime .mov, a 404, an expired link. It
  // fetches the first bytes and records thumbnail_ok=false with a plain-English reason.
  // THAT is the signal, and it was sitting unused behind a hover tip.
  //
  // Two ways to have nothing to show, and they are not equally certain:
  //   * thumbnail_ok === false — the site has ALREADY told us the file is undrawable. No
  //     waiting required, so this shows the moment it is known, mid-run.
  //   * no preview at all — could still be backfilling, so this one waits for the run to end.
  // Opening the generation, as a named action rather than a handler buried in the overlay.
  // The badge row sits above that overlay now (so badge tooltips can be reached at all) and
  // has to be able to do the same thing, or lifting it would have quietly broken the click.
  const openResult = () => {
    // NOT `if (!resultLink) return`. A failure has no link — that is the whole point of it —
    // and this guard was left behind when the gates around it widened, so a failed card became
    // clickable, showed a pointer, and then silently did nothing. Caught in the shipped bundle,
    // not in the source, where it reads perfectly reasonably.
    if (!canOpen) return
    // OUR OWN BROWSER, WITH THE RESULT ALREADY OPEN. The site has no address for a single
    // generation, so a plain link can only reach that model's filtered list — the last click
    // is not something a URL can express. We drive a browser ourselves, so the server opens
    // one and performs it: land on the filtered page, open the exact generation.
    //
    // A FAILURE GOES TO ITS EDIT FORM instead. There is no result to look at, so the useful
    // destination is the form that produced it, filled in with the settings we submitted.
    //
    // Inside the Tauri shell a plain target=_blank opens nothing, which is why this goes
    // through the server at all. If the viewer cannot start, the server falls back to the OS
    // browser on the same filtered page — the behaviour this replaced.
    void apiPostOk('/api/open-generation', {
      // A failure has no url — the server builds one from `search` instead.
      url: resultLink,
      search: siteSearchTerm(model),
      generation_id: result?.generation_id ?? null,
      // WHICH generation this card is showing. The site's search matches near names —
      // "Seedream v4" also finds "Seedream v4 (Edit)" — so the newest tile is regularly the
      // wrong one, which is how a card opened a picture that was not its own. Every preview
      // URL ends in a UUID unique to its generation, and the history tile carries the same
      // one, so this identifies it exactly even on cards recorded before ids were kept.
      thumb: result?.thumbnail_url ?? null,
      edit: isFailure,
    })
  }

  // THE BACKEND DECIDES THIS NOW, once, at the end of the run — see
  // _flag_missing_result_previews. Two reasons it cannot be worked out here any more:
  //
  //   * A card with no result preview is given the photo WE uploaded as a last resort, so by
  //     the time this renders, "does it have a picture?" is true for every card. The old
  //     condition below would never fire again.
  //   * 3D belongs in this warning now. It was excluded when a mesh's only preview was a .glb
  //     nothing could draw — but the site does render meshes, and its own history showed a
  //     BROKEN IMAGE where Hyper3D - Rodin's render should be. That is the site failing to
  //     produce something it normally produces, which is exactly what this is for. Audio stays
  //     out: it has no thumbnail by nature and its music-note icon is the finished state.
  //
  // The old client-side condition is kept as a second route so a card still says something if
  // it is looked at mid-run, before the end-of-run pass has had its say.
  const mustBeVisual = !isAudioModel && !is3DModel
  // WHOSE FAULT IT IS, and the card was getting it wrong.
  //
  // Reported with the generation open on screen beside the card: "this is saying there was no
  // thumbnail, not only is that not true". It was true that WE had no picture; it was not true
  // that the site produced none. The condition below asked only "do we have a picture", and
  // when the answer was no it printed "no thumbnail, may be a site issue" — blaming the site
  // for our own lookup coming back empty.
  //
  // The two are distinguishable from what we hold. The site gave us a RECORD (a link, or a
  // thumbnail URL) and that record has no drawable picture → the site's, and worth the web
  // team's attention. We never obtained a record at all → ours, and the honest thing to say is
  // that we could not find it.
  // THROUGH resultLink, not the raw field. The stored link is read in exactly one place on
  // purpose — a second raw read is a second card path that never gets filtered, which is the
  // rule test_card_link_opens_this_model exists to hold.
  const foundTheRecord = !!resultLink || !!resultThumb || !!result?.generation_id
  // The engine's own no_thumbnail flag is trusted ONLY for models that must produce
  // something visual: an audio model can never wear the slashed-picture designation,
  // whatever a stray flag in the log says (three T2A cards wore it on 2026-08-24 after
  // an audio URL reached the preview checker).
  const siteProducedNothing = (mustBeVisual && result?.no_thumbnail === true)
    || (isSuccess && mustBeVisual && !localUsable && thumbUnusable)
    || (isSuccess && mustBeVisual && !localUsable && foundTheRecord
        && !resultThumb && !!runFinished)
  const weNeverFoundIt = isSuccess && mustBeVisual && !localUsable && !foundTheRecord
    && !!runFinished
  const producedNothing = siteProducedNothing || weNeverFoundIt
  // A 3D CARD WAITS FOR ITS MESH RENDER. Nothing stands in for it in the meantime.
  //
  // "I don't want to see the icon or the uploaded image file first, I only want to see that as
  // a very last resort as a fallback — the only thing that really should be shown first and
  // foremost are the mesh thumbnails."
  //
  // Both stand-ins were appearing EARLY and then being replaced in full view: the cube icon the
  // moment the result arrived, and the site's copy of our input photo just after. The render
  // itself lands a few seconds later, once the site has drawn the mesh and we have read it off
  // the history page — so the card visibly changed its mind twice before settling.
  //
  // So for a mesh, the picture area stays EMPTY until either the render arrives or we know one
  // is never coming: the backend's own verdict (no_thumbnail, decided at the end of the run) or
  // the run being over. Both of those are the "last resort" moment, and that is when the icon
  // and the uploaded photo are allowed to appear.
  //
  // Audio is untouched and deliberately so: it has no thumbnail by nature, so its music-note
  // icon is not a stand-in for anything — it IS the finished state, from the first moment.
  const meshRenderStillComing = is3DModel && !localThumb
    && result?.no_thumbnail !== true && !runFinished

  // A cached still that failed to load is not a picture, so it must stop counting as one
  // or the card renders an <img> that will never paint.
  const showLocalThumb = hasResultData && localUsable   // cached still → <img>
  // AND A FLAGGED RESULT BEATS THE SITE'S PICTURE, for both remote branches.
  //
  // Longcat Video (720p) came back with no_thumbnail set AND a thumbnail_url that the site had
  // marked usable — the two disagree, and the branch order let the url win, so the card tried to
  // draw a <video> of a generation that produced nothing while its own caption said so. Blank
  // card, tan warning underneath, and no crossed-out icon: exactly "why isn't this using the
  // fallback broken image icon".
  //
  // The end-of-run verdict is the more considered of the two signals — it is made after looking
  // at the finished job — so it wins over a url that merely exists. A cached still is left
  // alone deliberately: that one is a picture we captured ourselves, so it is evidence rather
  // than a claim.
  const showVideoThumb = hasResultData && !localUsable && !producedNothing && isVideoModel && !!resultThumb && !thumbUnusable
  // 3D is excluded here, not just delayed: for a mesh, the url the site gives us IS the model
  // file (.glb/.fbx/.ply), so rendering it as an <img> can only ever produce a broken image —
  // and when it is not the mesh it is our own input photo, which is the thing being kept back
  // for last. A mesh's picture only ever comes from localThumb, read off the site's own render.
  // A REMOTE STILL IS THE FULL GENERATION AT FULL SIZE, AND IT IS NEVER DRAWN AGAIN.
  //
  // Measured on the finished run of 31 August, on the dashboard itself, with the real log:
  //
  //     decoded          863.4 MB across sixteen pictures
  //     heaviest         664.9 MB   13202x13202   drawn at 171x130
  //                       64.0 MB    4096x4096    drawn at 171x130
  //                       46.2 MB    2448x4950    drawn at 171x130
  //
  // One result was 174 megapixels and cost 665 MB in a single allocation, to fill a card 171
  // pixels wide. That is the "Error code: Out of Memory" that killed a completed 165-model run.
  //
  // loading="lazy" was the guard and it cannot be one: it defers the FETCH, then the picture is
  // decoded and held for as long as the card is mounted. Scrolling the entire grid gave back
  // 60 MB of the 863. Nor can the card decide by size — naturalWidth is only knowable AFTER the
  // decode that does the damage, and one such picture is enough.
  //
  // WHAT REPLACES IT COSTS ALMOST NOTHING. The watcher caches a bounded 560px still for each
  // result AS IT CONFIRMS, during the run: 89 of this run's 95 successes had one. Those cards
  // are unaffected. The handful without a cached still now show their type icon until it
  // arrives, instead of pulling a full-resolution generation through a thumbnail-sized hole.
  //
  // The hover video is untouched. So is every cached still. This is the one branch that was
  // unbounded, and it was unbounded by a factor of four thousand. The flag that switched it
  // off went with the branch (C25): nothing here draws a remote still, and the suites that
  // pinned the flag now pin that no <img> is sourced from the site's thumbnail at all.
  // A SUCCEEDED AUDIO CARD HAS NO PICTURE AND NEVER WILL, so it must not wait for one.
  //
  // This required hasResultData — a thumbnail or a result link — before showing any icon at
  // all. An audio generation produces neither: there is nothing to make a thumbnail of, and
  // this run captured no link either, so `Bytedance - Seed Speech TTS v2` sat green, confirmed,
  // and completely blank. Reported as "why isnt this showing up as an audio icon?", and the
  // answer was that the icon was behind a gate audio can never pass.
  //
  // The two kinds that legitimately have no still are the two that get their own glyph below,
  // so a succeeded one earns its icon from its TYPE rather than from data it will never have.
  // Everything else keeps the old rule: a visual model with no picture yet is still loading,
  // and a generic icon there would claim a result that has not arrived.
  const iconIsTheWholePoint = isSuccess && (isAudioModel || is3DModel)
  const showIconThumb = (hasResultData || iconIsTheWholePoint)
    && !showLocalThumb && !showVideoThumb
    && !meshRenderStillComing                        // audio/3D icon; else generic
  // Whole-card click only when there's actually a link to open.
  // THE TITLE SIZES ITSELF TO FIT THE PLATE. "Shrink the text if you need to to be able to get
  // it all to fit."
  //
  // The plate is 38px tall, so what fits is a trade between size and line count. A long name
  // steps down a size and gains a line rather than being cut off with an ellipsis. Driven off
  // the name's own length — no measuring, no layout pass, nothing that can disagree with what
  // the browser then does.
  //
  // TWO STEPS NOW, NOT THREE, AND BOTH COME FROM THE TYPE SCALE. This read 10.5 / 9 / 8, which
  // was three sizes that existed nowhere else in the app and a bottom step below the reading floor
  // — the smallest thing a person had to read, on the busiest surface in the interface. The
  // sizes are pulled from the scale in index.css rather than written here, so re-tuning the
  // scale re-tunes the card titles with everything else instead of leaving them behind.
  //
  // The arithmetic has to hold against the plate, and the plate is what moved when the scale
  // stepped up. At the old sizes three lines came to 34.0px in a 36px plate; one step up they
  // come to 37.8px and a long name clips mid-word. tests/test_type_scale.py did that arithmetic
  // and failed the moment the scale changed, which is exactly what it is for — the plate is 38px
  // now: two lines of --text-ui-xs at 1.24 is 27.3px, three of --text-ui-2xs at 1.26 is 37.8px.
  //
  // Growing the plate costs two pixels of picture and nothing else. The alternative — keeping the
  // plate and letting the title stay small — is what the scale change existed to undo.
  const _title = displayName(model)
  const titleFit = _title.length <= 24
    ? { size: 'var(--text-ui-xs)',  lines: 2, lh: 1.24 }
    : { size: 'var(--text-ui-2xs)', lines: 3, lh: 1.26 }

  // A FAILURE IS OPENABLE TOO, and this is why it was not. The site never produced a result
  // for it, so there is no result_url, so every gate keyed on the link excluded it — down to
  // the click layer not being rendered. Clicking a failed card did nothing at all. It has no
  // link to follow, but it does have a place worth going: its Edit form. The server builds
  // that address from the model's name, since only the server knows which site we are on.
  //
  // AND SO IS A SUCCESS WITH NO LINK RECORDED, which is the same mistake one step along.
  // Reported with a screenshot of the crossed-out cursor: "why is it not letting me click on
  // these cards if it has successfully created a generation which i see that this one has".
  // The link is written by a separate lookup that runs after the confirmation, and anything
  // that stops that lookup — the watcher's browser dying mid-run, a poster still rendering —
  // leaves a perfectly real generation behind a card that refuses to be clicked. The card
  // never needed the link: the click already sends the model's name and the SERVER builds the
  // address, which is exactly how a failure gets opened. So a finished model is openable, full
  // stop, and a missing link costs the last step of the journey rather than the whole trip.
  const canOpen = isSuccess || isFailure
  // ONE LINE. The first version explained the whole mechanism — separate profile, one window,
  // why the site has no per-generation address — and came back as "WAY too wordy". A tooltip
  // says what the click does; the reasoning belongs in the code, where it already is.
  const openTip = isFailure
    ? 'Opens this failure on the site and brings up its Edit form.'
    : 'Opens this result on the site.'

  // When a card carries a result, drop the faded "done" dimming so the
  // thumbnail reads vividly.
  const cardClassBase = hasResultData ? cardClass.replace(/\bopacity-80\b/, '') : cardClass
  // TAN, NOT GREEN, when the site produced nothing to show ("have the card turn tan").
  //
  // Green says "all good, the picture is just slow", which is what made these invisible — a
  // card that succeeded and produced nothing looked identical to fourteen that had worked.
  // Tan is the same colour the unpublished pill already uses, so it reads as "look at this"
  // without joining the red failures: the run did everything right and the site said yes.
  // A complete literal string, like every other entry in the class tables above, because
  // Tailwind's scanner cannot see a composed one.
  const cardClassFinal = producedNothing
    ? 'border-unpublished/45 bg-unpublished/12'
    : cardClassBase

  // Skips the ring-flash below for this card's very first status — "the
  // instant status changes" has no meaningful prior state to flash FROM the
  // first time a card exists at all (going from "doesn't exist" to
  // "waiting" isn't a transition). Without this, every newly-added model
  // played a sharp 4px currentColor box-shadow ring expanding then
  // shrinking around its own edges on mount — user-confirmed via an
  // annotated screenshot as the "white lines" appearing only while actively
  // adding models, since that's the only time a card freshly mounts.
  //
  // Captured ONCE, synchronously, at this instance's first render — NOT via
  // a useEffect flipping a ref afterward. That was tried first and made
  // things WORSE: every card already on screen before a fresh page load
  // shares the same "next re-render after mount" (the first poll tick, or
  // any add action re-rendering the whole list), so all of their refs
  // flipped false at once, and conditionally-rendering the ring-flash div
  // based on that flip meant it got freshly INSERTED — and therefore
  // animated — on ALL of them simultaneously. Comparing live status against
  // a value fixed at true mount time has no such delayed/batched trigger:
  // it's just a plain equality check, true on this exact render or never.
  const initialStatusRef = useRef(status)
  const isRealStatusChange = status !== initialStatusRef.current

  // Freeze the stagger index at first render (see useFrozenIndex for the full
  // why — a live-re-evaluated CSS animation-delay would otherwise collapse the
  // cascade when a background poll re-renders mid-animation).
  const frozenIndex = useFrozenIndex(index)

  // Play the entrance cascade EXACTLY once, then drop the class. Left on
  // forever, `animate-card-in` (an opacity-0→1 `riseIn` keyframe) gets
  // RESTARTED by WebView2 every time a card REFLOWS — which happens constantly
  // during a drag-reorder, since the drop-gap opening and moving reflows every
  // card after it. That made half the grid flash out and back in mid-drag
  // (user-reported clash between the cascade and the drag animation). Once the
  // one real entrance finishes we remove the class, so there is nothing left to
  // retrigger; reverting to base CSS (opacity:1) is seamless because the
  // animation's `both` fill already held that exact final state. Gated to the
  // 'riseIn' keyframe so sibling animations (sheen, pop, ring-flash) don't trip it.
  // SEEDED FROM `animate`, so a card the window scrolled back into view is simply THERE. The
  // entrance is a one-off for the grid, not a thing every mount repeats — see the prop's note.
  const [entranceDone, setEntranceDone] = useState(!animate)

  return (
    // Original "Aero Glass" card, restored — with ONE deliberate difference
    // from the original: NO backdrop-blur/backdrop-saturate. That was the
    // proven root cause of the "white lines" hover glitch (WebView2's
    // compositor mis-sampled the shared backdrop texture when the hovered
    // card changed GPU layers, flashing artifacts on cards half a
    // grid-width away — user-confirmed fixed the moment backdrop-filter
    // came off). Everything else (hover hue hint, inset top highlight,
    // specular shine, 13px radius) was removed while CHASING that bug and
    // is innocent, so it all comes back. Do not reintroduce backdrop-filter
    // here, even though CLAUDE.md's styling guide suggests it — large
    // single panels (header/sidebar) are fine, a grid of hover-transformed
    // cards is not.
    //
    // min-w-0/w-full pin the card to its grid column's exact width. h-full
    // fixes cards defaulting to their own intrinsic height (a 1-line title
    // rendering visibly shorter than a 2-line title sharing the same row —
    // grid's align-items:stretch doesn't reliably resolve this for
    // auto-rows-min rows), forcing every card to fill its row's computed
    // height regardless.
    <div
      ref={rootRef}
      data-name={model.name}
      onMouseEnter={() => setHoverPlay(true)}
      onMouseLeave={() => setHoverPlay(false)}
      draggable={removable}
      // FOCUSABLE ONLY WHEN IT CAN ACTUALLY BE MOVED. A card mid-run is not reorderable, and a
      // tab stop that does nothing is worse than no tab stop.
      tabIndex={removable && onMoveCard ? 0 : undefined}
      onKeyDown={removable && onMoveCard ? (e) => {
        if (!e.altKey || e.ctrlKey || e.metaKey) return
        const delta = e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1
          : e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : 0
        if (!delta) return
        e.preventDefault()          // or the page scrolls under the card being moved
        onMoveCard(model.name, delta)
      } : undefined}
      onDragStart={removable ? () => onDragStartCard?.(model.name) : undefined}
      // dragend fires on the SOURCE element regardless of drop success or
      // failure (cancelled, dropped outside any valid target, etc.) — the
      // one guaranteed place to always clear Dashboard's drag state.
      onDragEnd={removable ? onDragEndCard : undefined}
      onAnimationEnd={(e) => { if (e.animationName === 'riseIn') setEntranceDone(true) }}
      style={{ '--stagger-index': frozenIndex } as React.CSSProperties}
      // isDragging → dimmed via a plain Tailwind class computed fresh on
      // every render from React state, not classList.add() reaching outside
      // React (the old approach — see Dashboard.tsx for why that caused a
      // real, shipped "stuck class" bug). A class driven by state can't get
      // stuck: the day this card renders with isDragging=false, React
      // writes that className and nothing else is possible.
      className={`group ${entranceDone ? '' : 'animate-card-in'} ${
        entranceDone && status !== 'running' && !isDragging
          // THE BREATHE ONLY WHERE IT IS SAFE. Fading the card fades the model name and its
          // plate together, and the plate is solved to clear the readability floor "with a
          // little margin and no more" against the worst picture — so on a card WITH a result
          // picture the pulse spends exactly that margin (measured: 4.18:1 dark, 3.45:1 light).
          // With no picture the title sits on the card surface at 18.3:1 / 9.2:1 and the same
          // pulse costs it nothing. See the note beside .card-float in index.css.
          ? (hasResultData ? 'card-float' : 'card-float card-breathe')
          : ''
      } ${status === 'waiting' ? 'card-corner-line' : ''} sheen relative min-w-0 w-full h-full min-h-qcard overflow-hidden rounded-card border select-none px-3 pt-inset pb-2.5 shadow-[var(--shadow-raised)] transition-shadow duration-150 ${
        isDragging ? 'opacity-30' : ''
      } ${
        canOpen ? 'cursor-pointer' : removable ? 'cursor-grab active:cursor-grabbing' : 'cursor-not-allowed'
      } ${hasResultData ? 'qcard-has-thumb' : ''} ${cardClassFinal}`}
    >
      {/* RESULT THUMBNAIL — fills the whole card behind the text at ~50% opacity
          when this success has a result. z-0 keeps it under the content (which
          is bumped to z-10). VIDEO results use a native <video> showing the
          first frame (their "thumbnail" is the mp4 itself); image results use
          <img>; audio gets a big icon. pointer-events-none so the full-card
          result link below still receives the click. */}
      {showLocalThumb ? (
        <img
          // Local cached still (server-hosted) — a plain image for EVERY result
          // type (videos were frame-grabbed to jpg during backfill), so it loads
          // instantly on toggle and animates smoothly under the float.
          src={withRetry(localThumb)}
          alt=""
          aria-hidden="true"
          // Retried rather than left blank — see thumbRetry.
          // The URL is passed so a picture that is genuinely gone is RECORDED as dead —
          // this was `null`, and retryThumb only records what it is handed, so a cached
          // file that was deleted, truncated or never written left the card permanently
          // blank: no picture, and no icon either, because it still believed it had one.
          onError={() => retryThumb(localThumb)}
          // A MESH RENDER IS DRAWN STRONGER. It is pale geometry on a pale ground, so the level
          // tuned for photographs left it a ghost — "look at how many confirmed queue cards are
          // blank thumbnails", of cards that all had their render. Only 3D takes the stronger
          // one; every other type keeps exactly what was settled.
          className={is3DModel ? MESH_THUMB_CLASS : THUMB_CLASS}
        />
      ) : showVideoThumb ? (
        <video
          // #t=0.1 seeks to the first frame so it renders as a still poster;
          // preload="metadata" fetches only enough for that frame (range
          // requests), NOT the whole file — a genuinely light-touch thumbnail,
          // no player library, just the browser's built-in <video>.
          src={`${withRetry(resultThumb) ?? ''}#t=0.1`}
          muted
          playsInline
          preload="metadata"
          aria-hidden="true"
          // Unplayable or missing → fall through to the type icon on the next render.
          onError={() => retryThumb(resultThumb)}
          className={THUMB_CLASS}
        />
      // THE FALLBACK FOR ANY MISSING PICTURE — a flagged result, one whose file would not
      // load, or one whose bounded still has not been cached yet. Whatever the reason, a card
      // that cannot show a picture says so here rather than sitting blank.
      ) : (producedNothing || localDead) ? (
        // A FLAGGED CARD SAYS SO AT THE TOP AS WELL. The warning was only in the caption, so a
        // card whose generation produced nothing showed the ordinary type icon — the same glyph
        // as a perfectly healthy audio or 3D result — and the two halves of the card disagreed:
        // "it's inconsistent to have a tan flag at the bottom but still nothing at the top."
        // A picture with a line through it, in the same tan as the caption, so the state reads
        // from the icon alone.
        <div className="qcard-shot pointer-events-none absolute inset-0 z-0 flex items-center justify-center text-unpublished opacity-55">
          <svg viewBox="0 0 24 24" className="h-14 w-14" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <rect x="3" y="3" width="18" height="18" rx="2" />
            <circle cx="8.5" cy="8.5" r="1.6" />
            <path d="M21 15.5 16.5 11 9 18.5" />
            <path d="m3 3 18 18" />
          </svg>
        </div>
      ) : showIconThumb ? (
        <div className={`qcard-shot pointer-events-none absolute inset-0 z-0 flex items-center justify-center opacity-40 ${statusTextClass}`}>
          <svg viewBox="0 0 24 24" className="h-14 w-14" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            {isAudioModel ? (
              <>
                <path d="M9 18V5l12-2v13" /><circle cx="6" cy="18" r="3" /><circle cx="18" cy="16" r="3" />
              </>
            ) : is3DModel ? (
              <>
                {/* 3D cube (isometric box) */}
                <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
                <path d="m3.27 6.96 8.73 5.05 8.73-5.05" /><path d="M12 22.08V12" />
              </>
            ) : isVideoModel ? (
              <>
                {/* Film frame + play triangle. A video result used to fall through to
                    the photo icon below, so a V2V card whose preview couldn't load
                    claimed to be an image. */}
                <rect x="2" y="4" width="20" height="16" rx="2" />
                <path d="M2 9h20M2 15h20M7 4v16M17 4v16" strokeOpacity="0.35" />
                <path d="m10.5 9.5 4.5 2.5-4.5 2.5z" />
              </>
            ) : (
              <>
                <rect x="3" y="3" width="18" height="18" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-3.5-3.5L9 20" />
              </>
            )}
          </svg>
        </div>
      ) : null}
      {/* FROSTED TITLE BAR — light mode, and only over a picture.
          The model name kept losing against busy thumbnails even in its own blue, so the top
          strip of the card gets a translucent plate that mutes the picture behind the title
          and nothing else. Asked for as "a transparent frosted looking top bar", and kept to
          "only the very top portion of the card".

          NO backdrop-filter, deliberately. A real frosted blur is exactly what caused the
          long-hunted white-lines glitch: WebView2's compositor mis-sampled the shared backdrop
          texture whenever a hovered card changed GPU layers, painting artifacts onto cards half
          a grid away. The standing rule from that hunt is that these cards never get
          backdrop-blur or saturate. Translucency plus a soft bottom fade gives the same frosted
          READ with none of that risk, and costs nothing to composite.

          z-[1] — above the picture (z-0), below the content (z-10). dark:hidden: light text on
          a 50% picture over a dark card already reads. */}
      {/* ON EVERY CARD, not only the ones with a picture behind them.
          It was drawn only where there was a thumbnail to mute, which is defensible on its own
          but wrong on a wall of cards: the audio models, the queued ones and anything whose
          result had no preview sat there plain while their neighbours wore a plate, so the grid
          looked half-finished rather than deliberate. The plate is a piece of the card now, so
          the title sits in the same place on all of them. */}
      <div
        aria-hidden="true"
        className="qcard-plate pointer-events-none absolute inset-x-0 top-0 z-[1] h-[38px] rounded-t-card"
      />
      {/* THE LOOP, only for the card under the pointer.
          Nothing is fetched until you actually hover, so a grid of sixty costs exactly what it
          did before. muted + playsInline are what let it autoplay at all. It sits directly over
          the still at the same opacity, so there is no flash and nothing moves when it appears.

          IT PLAYS THE LOCAL CLIP WHEN THERE IS ONE, and that is what makes it start at once.
          Reported as "the video files take a few seconds to start playing in the queue card,
          this used to start instantly" — and it is not a rendering problem: the source was a
          signed remote url for a whole multi-megabyte generation that nothing had touched yet,
          so hovering began a cold download and the card sat blank until enough of it arrived.
          The backfill now keeps the opening seconds beside the still (local_clip), so this
          plays off local disk. preload="auto" because a local file costs nothing to buffer and
          waiting for a play() round-trip is the very delay being removed here.

          The remote url stays as the fallback — an older run, a codec that would not remux, or
          a clip judged too big to keep all land here and behave exactly as they did before. */}
      {/* WHY THIS IS MOUNTED BEFORE THE POINTER ARRIVES, when everything above it is not.

          "The video isn't playing instantly on hover" has now been reported three times, and
          each previous fix made the DATA arrive sooner - a local clip instead of a signed
          remote url, then a 512px re-encode instead of a 1440p stream copy. Both were real
          (the clips are a 120 KB median off localhost now), and neither could finish the job,
          because the remaining delay is not fetching or decoding. It is that the <video>
          ELEMENT DID NOT EXIST until the mouse arrived: mounting it, handing it a src, standing
          up a decoder and painting a first frame all happened after the hover, in that order.
          No amount of making the file smaller removes a round of element creation.

          So the element for a LOCAL clip is mounted with the card, paused, invisible, and
          preloading only metadata - enough for the browser to have the first frame ready.
          Hover then does one thing: play(). That is a frame, not a beat.

          WHAT THIS COSTS, because the old comment's caution was right and still applies. Only
          LOCAL clips get this treatment, and a local clip exists only for a video that finished
          in THIS run - thirty of them today, not the eleven hundred cards in the catalogue. At
          preload="metadata" each one fetches a few KB and holds no full decoder. A REMOTE url
          is untouched and still mounts on hover exactly as before: those are whole
          multi-megabyte generations and pre-warming sixty of them is the thing not to do. */}
      {/* AND ONLY WHILE THE CARD IS ON SCREEN, which is the assumption above that expired.
          "thirty of them today" was true when it was written and is what the cost was weighed
          against; the run of 30 August finished 89 models, most of them video, and this mounted
          about eighty pre-warmed decoders at once. The renderer died with "Out of Memory" and a
          completed run could not be looked at.
          Nothing is lost by the gate: a pointer can only reach a card that is on screen, so
          pre-warming one that is not buys no frame. It mounts as the card scrolls in - and not at
          all while a drag has the grid unwindowed, when every card is built (C17). */}
      {isVideoModel && !!localClip && warm && (
        <video
          ref={warmVideo}
          key={localClip}
          src={localClip}
          loop
          muted
          playsInline
          preload="metadata"
          aria-hidden="true"
          onError={() => setHoverPlay(false)}
          className={`${THUMB_CLASS} transition-opacity duration-100 ${
            hoverPlay ? 'opacity-100' : 'pointer-events-none opacity-0'}`}
        />
      )}
      {/* The remote fallback, unchanged: hover-only, nothing fetched until then. */}
      {hoverPlay && isVideoModel && !localClip && !!hoverSrc && (
        <video
          key={hoverSrc}
          src={hoverSrc}
          autoPlay
          loop
          muted
          playsInline
          preload="none"
          aria-hidden="true"
          onError={() => setHoverPlay(false)}
          className={THUMB_CLASS}
        />
      )}
      {/* Specular shine — the Aero "light from above" top gradient. */}
      <div className="pointer-events-none absolute inset-x-0 top-0 z-[1] h-[38px] rounded-t-card bg-gradient-to-b from-white/20 to-transparent" />
      {/* Brief ring-flash the instant status changes — key={status} remounts
          just this decoration (not the whole card, which would replay the
          entrance animation and lose hover state) exactly once per real
          transition. isRealStatusChange skips it for this card's own first
          status — see that value's comment above. */}
      {isRealStatusChange && (
        <div key={status} className={`animate-ring-flash pointer-events-none absolute inset-0 z-[2] rounded-card ${statusTextClass}`} />
      )}

      <span key={status} className={`${isRealStatusChange ? 'animate-pop' : ''} absolute top-2 left-2 z-10 flex h-4 w-auto min-w-4 items-center justify-center rounded-full px-hair text-ui-2xs leading-none font-extrabold ${badgeClass}`}>
        {/* The nudge goes on the GLYPH, not on the badge — the badge is what the pop animation
            scales, and a transform there would fight it. */}
        <span style={{ transform: `translateX(${STATUS_ICON_NUDGE_PX[status] ?? 0}px)` }}>
          {transientRetry ? '↻' : STATUS_ICON[status]}
        </span>
      </span>

      {removable && (
        <button
          type="button"
          onClick={() => onRemove(model.name)}
          className="absolute top-[7px] right-2 z-30 text-[17px] leading-none font-light text-err opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100"
          title="Remove from queue"
        >×</button>
      )}
      {/* min-h reserves space for a full 2 lines (10.5px * 1.4 line-height =
          14.7px/line) regardless of whether THIS name actually needs one —
          h-full on the card root turned out not to reliably stretch inside
          this grid's content-sized (auto-rows-min) rows, so a 1-line name
          rendered visibly shorter than a 2-line name in the same row. This
          sidesteps that entirely: every card reserves identical title
          height up front, so total card height is uniform regardless of
          grid stretch behavior. */}
      <TruncationTip
        full={displayName(model)}
        width={220}
        // PINNED TO THE PLATE, not to the flow. The card carries 13px of top padding, so a
        // title laid out normally starts 13px down — its box ran from 13 to 49 while the plate
        // ran from 0 to 38, which is why the name sat below the glass instead of inside
        // it. Positioning it against the card's own top edge makes the two boxes identical, so
        // "centered" means centered in the plate on both axes.
        // THE SIDE PADDING IS WHAT KEEPS THE NAME OFF THE CORNER CONTROLS, and it was 22px while
        // the controls reached 26 and 30. The status mark starts 8px in and is 16px wide — but it
        // became a short PILL for the confirmed state (two ticks) and now reaches about 30px, and
        // the heart, when it was still up here, reached 26. The name is centred, so it grows
        // toward both edges at once and met them both.
        //
        // 30px now, and checked rather than eyeballed: tests/test_type_scale.py reads this padding
        // and the controls' own offsets and widths out of this file and compares them. The heart
        // has moved to the badge row entirely, so only the mark and the remove x are up here.
        className="absolute inset-x-0 top-0 z-10 flex h-[38px] items-center justify-center overflow-hidden px-[30px] text-center font-semibold text-card-title"
        style={{ fontSize: titleFit.size, lineHeight: titleFit.lh }}
      >
        <span
          style={{
            display: '-webkit-box',
            WebkitLineClamp: titleFit.lines,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
          }}
        >{_title}</span>
      </TruncationTip>
      {/* Badges NEVER shrink (flex-shrink-0); the status caption takes the
          remaining space (min-w-0 flex-1) and truncates inside it. Without
          this the caption grew to its content width and overflowed leftward
          ON TOP of the Type/unpublished badges (user-reported). */}
      {/* THEY WRAP NOW. Four badges — type, Unpublished, cost, duration — do not fit across
          a 172px card, and the row was `flex-shrink-0` inside an `overflow-hidden` card, so
          the last one or two were simply sliced off at the edge. Reported: "why are the
          badges being clipped when there is plenty of space on the cards to show all of this
          information." There is: the space is downward. The grid is `auto-rows-min`, so a
          row that needs two lines of badges gets them.

          `items-start` rather than `items-center` so a wrapped second line sits flush left
          under the first instead of floating. */}
      {/* z-30 — ABOVE the whole-card link overlay below, which is z-20 and covers the
          entire card. That overlay was swallowing every mouse event before it could reach
          a badge, so no badge tooltip could ever appear and the browser showed the
          overlay's own title instead. Reported precisely: the popups are missing "on cards
          that have thumbnails or have completed" — which is exactly the set of cards that
          gets the link overlay.

          Clicking a badge still opens the generation, so lifting the row above the overlay
          costs nothing: onClick below does what the overlay would have done. */}
      {/* The title is positioned in the plate above and takes no space in the flow, so this
          reserves the plate's height minus the card's own 13px top padding. Everything below
          then sits just under the glass, and nothing moved when the title did.

          38 - 13 = 25. This number is the plate's height in disguise, and there is nothing in
          the markup tying the two together — grow the plate and forget this and the badges sit
          under the glass. tests/test_type_scale.py now reads both and checks the subtraction. */}
      <div aria-hidden="true" className="h-[25px]" />
      <div
        // min-h reserves TWO rows of pills on every card, the same way the title reserves
        // two lines of text. Without it a card carrying an extra badge — "Unpublished" is
        // the common one — wraps to a second row and grows, and because the grid stretches
        // a row to its tallest card, ONE such card makes an entire row taller than the rows
        // below it. That is what "these queue cards are all different sizes now" is: not the
        // cards disagreeing, but two rows of six sized by their odd card out.
        // 12px per pill row + 4px gap = 28px.
        className="qcard-badges relative z-30 mt-2 flex min-h-[28px] flex-wrap content-start items-start gap-1"
        onClick={canOpen ? openResult : undefined}
        title={canOpen ? openTip : undefined}
        style={canOpen ? { cursor: "pointer" } : undefined}
        // "Open the generated result" was a click handler on a plain div with an inline
        // cursor:pointer — invisible to the keyboard, and announcing nothing about what it does.
        // When it CAN be opened it is a button and says so; when it cannot, it goes back to
        // being a row of badges rather than a control that does nothing.
        role={canOpen ? 'button' : undefined}
        tabIndex={canOpen ? 0 : undefined}
        aria-label={canOpen ? openTip : undefined}
        onKeyDown={canOpen ? (e => {
          if (e.key !== 'Enter' && e.key !== ' ') return
          if (e.target !== e.currentTarget) return
          e.preventDefault()
          openResult()
        }) : undefined}
      >
        {/* The same one control as the catalogue card, in the same slot, from the same file —
            so the two screens cannot drift apart on what a heart means. */}
        <FavoriteHeart
          isMyFav={isMyFav}
          isSiteFav={!!model.favorited}
          onToggle={() => onToggleMyFav(model.name)}
          className="z-30"
        />
        <TypeBadge type={model.type} />
        {model.unpublished && <UnpublishedBadge />}
        {/* THE SITE'S OWN MARKERS, which this card was missing entirely. The catalogue card has
            shown them for months; the queue card showed only the solid heart of your own list, so
            a model favourited on otoy.studio looked unmarked here and marked over there — the
            same model, two answers, on two screens you switch between.

            Reported directly: "there are not hollow hearts for the Favorites cards in the queue".

            Same glyphs, same colours and the same explanations as the catalogue card, because
            two surfaces disagreeing about what a mark means is worse than either wording. */}
        {model.popular && (
          <BadgeTip tip={"Popular on otoy.studio — the site marks this one, not you. Updated "
                         + "by 'Sync Popular & Favorites'."}>
            <span className="text-ui-2xs font-semibold text-i23d">★</span>
          </BadgeTip>
        )}
        {/* Last-measured cost (model_costs.json) — undefined for a model
            that's never been run, in which case nothing renders here (no
            fabricated placeholder). Matches TypeBadge's small-pill sizing. */}
        {estimatedCost != null && (
          <BadgeTip tip={`About ${estimatedCost.toLocaleString()} credits. This is what this `
                       + `model actually cost the last time it ran, not a published price — `
                       + `so it is an estimate, and a model that has never run shows no `
                       + `credit badge at all.`}>
            <span className="qcard-pill whitespace-nowrap rounded-tight px-snug py-px text-ui-2xs font-bold tracking-label text-secondary"
              // Opaque like the type badge — a 14% tint over nothing let the picture
              // through both the fill and the text. See --color-pill-ground. Published
              // as a variable only; .qcard-pill paints it, so the card can cancel it.
              style={{
                ['--pill-fill' as string]: 'color-mix(in srgb, var(--color-secondary) 14%, var(--color-pill-ground))',
              }}>
              ~{estimatedCost.toLocaleString()}cr
            </span>
          </BadgeTip>
        )}
        {/* Last-measured real generation time — same source/lifecycle as the
            cost badge above. */}
        {typicalDuration != null && (
          <BadgeTip tip={`Takes about ${formatDuration(typicalDuration)} to generate. Measured `
                       + `from the last time this model ran, so it is a guide rather than a `
                       + `promise — the site's own speed varies through the day.`}>
            <span className="qcard-pill whitespace-nowrap rounded-tight px-snug py-px text-ui-2xs font-bold tracking-label text-secondary"
              // Opaque like the type badge — a 14% tint over nothing let the picture
              // through both the fill and the text. See --color-pill-ground. Published
              // as a variable only; .qcard-pill paints it, so the card can cancel it.
              style={{
                ['--pill-fill' as string]: 'color-mix(in srgb, var(--color-secondary) 14%, var(--color-pill-ground))',
              }}>
              ~{formatDuration(typicalDuration)}
            </span>
          </BadgeTip>
        )}
      </div>

      {/* Status / error on its OWN full-width line BELOW the badges (user
          request) — sitting beside the badges it had almost no room and errors
          truncated to "Ple…"; here it uses the empty space under the badge row
          and reads far better. Full text still on hover via CardErrorTip. */}
      {/* z-30 WHENEVER THIS CAPTION HAS SOMETHING TO REVEAL — above the whole-card link
          overlay, which is z-20 and covers every pixel of the card.
          Reported: hovering "Success (2 of 2) — no thumbnail, may be a site issue" showed
          "Open your generations on the history page" instead of the message. The caption was
          at z-10, so the pointer never actually reached it; the link overlay swallowed the
          hover and offered its own title. The message was truncated to "no thumb…" with no way
          to read the rest — which is the one thing this caption exists to do.
          The badge row above solves this the same way and says so.
          Only raised when there IS a hover message: for an ordinary status line, leaving it
          under the overlay is what keeps the whole card clickable. When it is raised, the
          caption takes over the click itself so nothing is lost. */}
      <div className={`relative ${hasFullError || producedNothing || editSkipped ? 'z-30' : 'z-10'} mt-1 min-w-0`}>
        {editSkipped ? (
          // Says WHY it isn't running, with the full explanation (and the
          // first-run error, when there was one) on hover.
          <CardErrorTip
            text={`⊘ ${editSkipReason}`}
            error={editSkipTip}
            className={`qcard-text block w-full text-ui-2xs ${statusTextClass}`}
          />
        ) : hasFullError ? (
          <CardErrorTip
            // A PARKED MODEL SAYS SO IN ITS OWN WORDS. "Slight hiccup — retrying" is right for
            // the transient case, where the run is about to press again within seconds. This one
            // is waiting for the whole queue to empty first, which can be a long time, and a
            // caption promising an imminent retry would be its own small lie.
            text={parkedForRetry ? 'Failed once — retrying at the end of the run'
              : transientRetry ? `Slight hiccup — retrying${(() => {
                  // Six invisible retries look exactly like zero, so the caption carries
                  // the count the watcher now writes into the error ("2/6").
                  const m = /(\d+)\/(\d+)[^·]*will retry/.exec(result?.error ?? '')
                  return m ? ` (${m[1]}/${m[2]})` : ''
                })()}` : statusLabel(status, result)}
            error={result?.error ?? ''}
            className={`qcard-text block w-full text-ui-2xs ${statusTextClass}`}
          />
        ) : producedNothing ? (
          // ONE branch for both ways of having nothing to show. There used to be two, and
          // the other one ran first: it printed the ordinary status text and hid the reason
          // behind a hover, so a card with no picture looked exactly like a card whose
          // picture had not loaded yet. That is precisely the confusion this is for.
          //
          // The label now SAYS it on the card. Tan, not red — the run did everything right
          // and the site said yes; this is the site returning something undrawable, which is
          // the web team's to look at and must stay visible rather than be smoothed over.
          // The same fact is written into the run log by oa_dashboard, so it is legible in
          // both places (asked for explicitly, twice).
          <CardErrorTip
            text={weNeverFoundIt
              ? `${statusLabel(status, result)} — we could not find its picture`
              : `${statusLabel(status, result)} — no thumbnail, may be a site issue`}
            error={weNeverFoundIt
              // OURS, AND SAID SO. Nothing about this points at the site: the generation
              // very likely has a picture — the reported case had one open on screen beside
              // the card — and what failed is our own lookup for the record. Blaming the
              // site here sends somebody to the wrong team.
              ? "The generation succeeded, and we never managed to find its record on the "
                + "site — so there is no picture to show and no link to open. The generation "
                + "itself is probably fine and may well have a picture; this is our lookup "
                + "coming back empty, not the site failing. Worth telling me rather than the "
                + "web team."
              : result?.thumbnail_note
              ? `The site reported this generation as finished, but ${result.thumbnail_note}. `
                + `There might be something wrong with the site's generation, since it did not `
                + `create a thumbnail. Not called an error: some 3D results legitimately have `
                + `no render, so this is worth checking rather than proof of a fault. Worth `
                + `passing to the web team.`
              : "The site reported this generation as finished but produced no thumbnail for "
                + "it. There might be something wrong with the site's generation. Not called "
                + "an error: some 3D results legitimately have no render, so this is worth "
                + "checking rather than proof of a fault. Worth passing to the web team."}
            className="qcard-text block w-full text-ui-2xs text-unpublished"
            onClick={canOpen ? openResult : undefined}
            warn
          />
        ) : (
          <span className={`qcard-text block truncate text-ui-2xs ${statusTextClass}`}>
            {statusLabel(status, result)}
          </span>
        )}
      </div>

      {editResult ? (
        // FIXED one-line height + no wrapping: the real edit result text
        // ("Edit: ✓ Success (2 of 2) 45.3s") is longer than the spacer's
        // "Edit: —", so without whitespace-nowrap/truncate it wrapped to two
        // lines on narrow cards, making the original-view cards taller than the
        // edit-view cards. h-inset (13px) + nowrap pins this row to exactly one line
        // so every card is identical height in every view. Full text stays
        // available on hover for failures via CardErrorTip.
        <div className="relative z-10 mt-1 flex h-inset items-center gap-1 overflow-hidden whitespace-nowrap text-ui-2xs font-semibold">
          <span className="flex-shrink-0 text-muted">Edit:</span>
          {editResult.status === 'failed' && editResult.error ? (
            <CardErrorTip
              text={`${STATUS_ICON[editResult.status]} ${statusLabel(editResult.status, editResult)}`}
              error={editResult.error}
              className={`min-w-0 ${EDIT_STATUS_TEXT_CLASS[editResult.status] || STATUS_TEXT_CLASS[editResult.status]}`}
            />
          ) : (
            <span className={`min-w-0 truncate ${EDIT_STATUS_TEXT_CLASS[editResult.status] || STATUS_TEXT_CLASS[editResult.status]}`}>
              {STATUS_ICON[editResult.status]} {statusLabel(editResult.status, editResult)}
            </span>
          )}
        </div>
      ) : reserveEditRow ? (
        // Invisible spacer at the EXACT same fixed height as the edit line
        // above, so every card is uniform height while Edit Verification is on.
        <div className="relative z-10 mt-1 flex h-inset items-center gap-1 overflow-hidden whitespace-nowrap text-ui-2xs font-semibold invisible" aria-hidden="true">
          <span>Edit:</span><span>—</span>
        </div>
      ) : null}

      {/* Whole-card result link — a transparent overlay covering the entire card
          that opens the generation on click. z-20 sits above the thumbnail (z-0)
          and text (z-10) so a click anywhere opens the result, but BELOW the ♥/×
          buttons (z-30) so those still work. Signed link, expires ~3 days. */}
      {canOpen && (
        <a
          href={resultLink ?? undefined}
          // Inside the Tauri desktop shell a plain target=_blank link opens
          // nothing, so route the open through the server, which launches the
          // OS browser. preventDefault stops the (dead) in-app navigation.
          onClick={(e) => {
            e.preventDefault()
            openResult()
          }}
          aria-label={openTip}
          title={openTip}
          className="absolute inset-0 z-20 rounded-card"
        />
      )}
    </div>
  )
}

// Memoized: during a run the progress state updates constantly, re-rendering the
// grid. Without this, EVERY card re-rendered on every tick — pure main-thread work
// that periodically starved the compositor and made the ambient float hitch. With
// stable props (all callbacks are useCallback'd; the drag handler now takes a name
// instead of an inline closure), only the card whose result actually changed
// re-renders. General win on any machine — nothing GPU-specific.
export const QueueCard = memo(QueueCardBase)
