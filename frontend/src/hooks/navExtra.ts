import { createContext } from 'react'

/** How much extra bottom padding the app header is carrying to make room for the centred nav
 *  pill when it cannot fit beside the header's other content - 0 when it fits.
 *
 *  A CONTEXT, NOT A STYLE WRITTEN ONTO THE HEADER. App.tsx measures and decides; the header is
 *  rendered by each page's AppHead. The measurement used to reach into the DOM and set
 *  head.style.paddingBottom and a data attribute on an element React owns - the pattern
 *  Dashboard.tsx documents as having shipped a permanent dashed border, with the conclusion
 *  "driving every visual from state removes the entire class of bug". A header remounted on a
 *  tab switch also arrived without its padding until the next measurement. The header reads this
 *  and renders the padding itself; there is nothing left for React not to clean up (C22). */
export const NavExtraContext = createContext(0)
