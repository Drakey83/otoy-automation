import { BadgeTip } from './BadgeTip'

/** The one heart. Two facts, one control, four states — and the same everywhere it appears.
 *
 *  THERE USED TO BE TWO HEARTS ON A CARD, in two different places, and that is what prompted this:
 *  "why does this card have two heart icons?" One was a button in the top-right corner meaning
 *  "on your own list"; the other was a marker in the badge row meaning "favourited on
 *  otoy.studio". Both hearts, both red-ish, different places, different mechanics — the reader has
 *  to learn which corner means which before either is useful, and there is nowhere on the card
 *  that answers "what is the favourite situation with this model" in one look.
 *
 *  ONE SLOT, ALWAYS IN THE SAME PLACE, always the same size:
 *
 *      neither          an empty heart-shaped space; the heart appears faintly on hover
 *      yours only       a solid red heart
 *      the site's only  a hollow pink heart
 *      both             a solid red heart with a hollow ring around it
 *
 *  The space is reserved in all four states on purpose. A marker that appears and disappears
 *  shifts everything after it along the row, so a grid of cards would have its type badges in
 *  slightly different places depending on a fact that has nothing to do with them.
 *
 *  CLICKING ALWAYS MEANS "YOUR LIST", and never the site's — the site's favourite is set on
 *  otoy.studio and arrives here through Sync, so it is something this app reports rather than
 *  something it owns. That is the one thing about this control that could be misread, so the
 *  bubble says it in every state rather than only when it is relevant.
 *
 *  The ring is -webkit-text-stroke rather than two stacked glyphs. Stacking needs the two hearts
 *  centred on each other at every font size and drifts by a pixel the moment one of them changes;
 *  a stroke is the same glyph wearing an outline and cannot come apart.
 */
type Props = {
  /** On the user's own list — the thing this control toggles. */
  isMyFav: boolean
  /** Favourited on otoy.studio. Read-only here; set on the site, arrives via Sync. */
  isSiteFav: boolean
  onToggle: () => void
  /** Extra classes for the trigger, e.g. a z-index where the card has an overlay. */
  className?: string
}

const MY = 'var(--color-favorite)'          // the solid red of your own list
const SITE = 'var(--color-i2i)' // the hollow pink of the site's, matching the Catalog key

/** What the bubble says, given what is and is not set. Written out per state rather than
 *  assembled from fragments: four sentences a person can read beats one sentence with three
 *  conditionals in it. */
function tipFor(isMyFav: boolean, isSiteFav: boolean): string {
  if (isMyFav && isSiteFav) {
    return 'On your own list, and favourited on otoy.studio. Click to take it off your list — '
      + 'the site\'s own favourite is set on otoy.studio and only changes when you Sync.'
  }
  if (isMyFav) {
    return 'On your own list. Click to take it off. Not favourited on otoy.studio.'
  }
  if (isSiteFav) {
    return 'Favourited on otoy.studio, but not on your own list. Click to add it to yours — '
      + 'the site\'s favourite is set on the site and only changes when you Sync.'
  }
  return 'Not on either list. Click to add it to your own list. Favourites on otoy.studio are '
    + 'set on the site and arrive here when you Sync.'
}

export function FavoriteHeart({ isMyFav, isSiteFav, onToggle, className = '' }: Props) {
  const filled = isMyFav
  const style: React.CSSProperties = filled
    ? {
        color: MY,
        // The ring, for "on both lists". A stroke on the same glyph, so the two can never
        // drift apart the way two stacked hearts would.
        ...(isSiteFav ? { WebkitTextStroke: `0.6px ${SITE}` } : {}),
      }
    : { color: isSiteFav ? SITE : 'currentColor' }

  return (
    <BadgeTip tip={tipFor(isMyFav, isSiteFav)}>
      <button
        type="button"
        onClick={(e) => { e.stopPropagation(); onToggle() }}
        aria-pressed={isMyFav}
        aria-label={tipFor(isMyFav, isSiteFav)}
        // A FIXED BOX IN EVERY STATE. w-[13px] is the widest the glyph gets; without it the empty
        // state collapses and the type badge beside it moves.
        className={`inline-flex w-[13px] shrink-0 items-center justify-center text-ui-sm leading-none
                    transition-opacity duration-150 ${
          isMyFav || isSiteFav
            ? 'opacity-100'
            : 'text-secondary opacity-0 group-hover:opacity-60 group-focus-within:opacity-60 focus-visible:opacity-100'
        } ${className}`}
        style={style}
      >{filled ? '♥' : '♡'}</button>
    </BadgeTip>
  )
}
