import { memo, useCallback } from 'react'
import type { Model } from '../types'
import { TypeBadge } from './TypeBadge'
import { UnpublishedBadge } from './UnpublishedBadge'
import { TruncationTip } from './TruncationTip'
import { displayName } from '../utils/modelDisplayName'
import { useFrozenIndex } from '../hooks/useFrozenIndex'
import { BadgeTip } from './BadgeTip'
import { FavoriteHeart } from './FavoriteHeart'

interface Props {
  model: Model
  isMyFav: boolean
  onToggleActive: (name: string) => void
  onToggleMyFav: (name: string) => void
  /** Batch-delete selection — independent of `active`; only Catalog uses this. */
  checked?: boolean
  onToggleChecked?: (name: string) => void
  // Position within its section — staggers the one-time entrance animation.
  // The CSS clamps the delay at 20 cards deep, so a 1000+ catalog doesn't
  // turn into a multi-second cascade — everything past that pops in together.
  index?: number
  /** Play the entrance animation. False while a search is filtering — see Catalog. */
  animate?: boolean
  /** The windower measures itself from a real card: its height and its position are the two
   *  numbers everything else is derived from. Only the first built card gets this. */
  rootRef?: (el: HTMLElement | null) => void
}

export const ModelCard = memo(function ModelCard({
  model,
  rootRef,
  isMyFav,
  onToggleActive,
  onToggleMyFav,
  checked = false,
  onToggleChecked,
  index = 0,
  animate = true,
}: Props) {
  // Freeze the stagger index at first render (see useFrozenIndex for why).
  const frozenIndex = useFrozenIndex(index)

  const handleCardClick = useCallback(() => {
    onToggleActive(model.name)
  }, [model.name, onToggleActive])

  const handleCheckClick = useCallback((e: React.MouseEvent) => {
    e.stopPropagation()
    onToggleChecked?.(model.name)
  }, [model.name, onToggleChecked])

  return (
    // min-w-0/h-full are load-bearing — see the identical comment in
    // QueueCard.tsx: min-w-0 stops content from forcing a wider grid column;
    // h-full forces every card to fill its row's computed height explicitly
    // (a 1-line name would otherwise render visibly shorter than a 2-line
    // name sharing the same row — grid's default stretch doesn't reliably
    // equalize this for content-sized rows).
    // backdrop-blur REMOVED (was backdrop-blur-md): many grid cards with
    // backdrop-filter + a hover transform (-translate-y here) is the exact
    // combination proven to cause the WebView2 compositor "white lines"
    // glitch on the Dashboard queue cards — this card had the same latent
    // setup. The `sheen` hover sweep (transform-only, see index.css) gives
    // back the glassy feel on hover, and the inset top highlight below
    // gives it back at REST too — sheen only paints on hover, so a static
    // card had nothing left reading as "glass" once the blur came off.
    //
    // min-h-[64px] is a hard floor, on top of h-full's stretch-to-tallest-
    // sibling request: `.sheen` bundles overflow:hidden (needed to clip the
    // shine sweep to the rounded-tight corners), which turned a previously-latent
    // issue into a visible one — if the grid's implicit row sizing ever
    // resolves shorter than this card's own content (name + badge footer),
    // the footer used to just spill visibly past the border; now it gets
    // silently clipped instead. The floor guarantees enough room for
    // padding + 2-line name + badge row regardless of row-sizing edge cases.
    <div
      ref={rootRef}
      style={{ '--stagger-index': frozenIndex } as React.CSSProperties}
      // EVERY item carries the entrance, including those past the cap.
      //
      // Stripping the class from later items made them appear INSTANTLY while the first forty
      // were still waiting their turn, so the grid filled in from the bottom up with a hole at
      // the top — reported live on Catalog. The stagger is capped, not the animation: items
      // past the cap share the 40th's delay and arrive with it, never before it.
      // NAMED PROPERTIES, NOT A BARE `transition`. In Tailwind v4 the bare form watches
      // eleven animatable properties — transform, filter and backdrop-filter among them —
      // on every one of 1,147 permanently-mounted cards, when three of them ever change.
      className={`group ${animate ? 'animate-card-in' : ''} sheen relative min-w-0 h-full min-h-[64px] cursor-pointer rounded-panel border px-2.5 pt-roomy pb-2 shadow-[var(--edge-highlight)] transition-[border-color,background-color,transform] duration-150 select-none hover:-translate-y-px ${
        checked ? 'outline-2 outline-queued -outline-offset-1' : ''
      } ${model.active
        ? 'border-line-accent bg-card-active'
        : 'border-line bg-panel hover:border-line-accent hover:bg-card-hover'}`}
      onClick={handleCardClick}
      // A CARD IS A BUTTON. Clicking it adds or removes a model from the queue — the primary
      // action of this whole screen — and for 1,147 of them the only way to do it was a mouse.
      // A bare <div onClick> is invisible to the keyboard and announces nothing to a screen
      // reader; only the nested heart and checkbox were reachable, which is the tab order
      // arriving at a card's decorations and skipping the card.
      //
      // The focus ring already existed and simply had nothing to attach to (index.css scopes it
      // to real roles and [tabindex] rather than to *), so this lights it up for free.
      //
      // Space is preventDefault-ed because on a focused element it scrolls the page — the grid
      // would jump a screen every time somebody queued a model.
      role="button"
      tabIndex={0}
      aria-pressed={model.active}
      onKeyDown={e => {
        if (e.key !== 'Enter' && e.key !== ' ') return
        if (e.target !== e.currentTarget) return   // the heart and the checkbox own their keys
        e.preventDefault()
        handleCardClick()
      }}
    >
      {/* Batch-delete checkbox — hover-revealed, always visible once checked.
          Active tick takes the same corner when the card is active and not
          hovered/checked, so the two never compete for attention at once. */}
      {onToggleChecked && (
        <button
          type="button"
          onClick={handleCheckClick}
          className={`absolute top-1.5 left-[7px] z-10 flex h-3.5 w-3.5 items-center justify-center rounded-tight border-[1.5px] text-ui-2xs leading-none transition-opacity duration-150 ${
            checked
              ? 'border-queued bg-queued text-white opacity-100'
              : 'border-secondary bg-black/20 text-transparent opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100'
          }`}
        >{checked ? '✓' : ''}</button>
      )}
      <span
        className={`absolute top-1.5 left-[7px] text-ui-xs font-bold text-accent transition-opacity duration-150 ${
          model.active && !checked ? 'opacity-100 group-hover:opacity-0 group-focus-within:opacity-0 focus-visible:opacity-100' : 'opacity-0'
        }`}
      >✓</span>


      {/* Name — min-h reserves a full 2 lines regardless of whether this name needs one, so a
          1-line name doesn't render visibly shorter than a 2-line name in the same row (see the
          identical fix + full explanation in QueueCard.tsx).

          AND THIS NUMBER WENT STALE WHEN THE TYPE SCALE MOVED. It was 27px, from 10px type at
          1.35 line-height — two lines of 13.5px. The scale stepped up and --text-ui-xs became
          11px, so two lines now need 29.7px and a long name was being clipped by three pixels,
          or the box grew and its neighbours in the row grew with it.

          The queue card's version of this arithmetic was checked and failed loudly the moment
          the scale changed. This one was not checked at all, and said nothing. It is checked
          now, in tests/test_type_scale.py, from the same values on both sides. */}
      <TruncationTip
        full={displayName(model)}
        width={220}
        className="min-h-[30px] overflow-hidden px-3 text-ui-xs leading-card font-semibold text-primary [display:-webkit-box] [-webkit-line-clamp:2] [-webkit-box-orient:vertical]"
      >{displayName(model)}</TruncationTip>

      {/* Footer: type badge + indicators */}
      <div className="mt-1 flex flex-wrap items-center gap-1">
        {/* ONE HEART, IN FRONT OF THE TYPE BADGE, in the same slot on every card and every
            screen. It used to be two: a button in the corner for your own list and a marker down
            here for the site's. Two hearts, two places, two mechanics — "why does this card have
            two heart icons?" is the correct question to ask about that. */}
        <FavoriteHeart
          isMyFav={isMyFav}
          isSiteFav={!!model.favorited}
          onToggle={() => onToggleMyFav(model.name)}
        />
        <TypeBadge type={model.type} />
        {model.unpublished && <UnpublishedBadge />}
        {/* THESE HAD NO HOVER EXPLANATION AT ALL, and the reason recorded here was that a CSS
            bubble hung off one would be clipped by the grid's own scroll box — true, and it
            stopped being the whole story once BadgeTip existed. BadgeTip renders to <body> and
            escapes the clipping entirely, which is exactly why it was written.

            The written key above the grid stays: it is what you read once to learn the system.
            The bubbles are what you use when you have forgotten which heart is which, which is
            the question that actually gets asked — reported as "why are there no pop up bubbles
            on the hover over the favorites and popular icons?" */}
        {model.popular && (
          <BadgeTip tip={"Popular on otoy.studio — the site marks this one, not you. Updated "
                         + "by 'Sync Popular & Favorites'."}>
            <span className="text-ui-2xs font-semibold text-i23d">★</span>
          </BadgeTip>
        )}
      </div>
    </div>
  )
})
