import type { Model } from '../types'

/** The name to SHOW a user — always the model's real, unmodified name as it
 *  reads on the site itself. `model.name` is the app's internal identity key
 *  and sometimes carries a "[TYPE]" disambiguation suffix (see the Model
 *  type's own comment) so two entries that share a display name but differ
 *  by type can still be told apart everywhere that key matters (list keys,
 *  activate/toggle calls, CSV active-flags). Never use `model.name` directly
 *  in JSX text — always route through this. */
export function displayName(model: NamedLikeAModel): string {
  return model.platform_name ?? model.name
}

/** The two fields this rule reads, and nothing more. Widened from `Model` so the ranking helper
 *  can share the rule rather than re-deriving it: a search ranks rows that carry these two
 *  fields and need not be a whole Model. */
export type NamedLikeAModel = { name: string; platform_name?: string }

/** The exact input-type codes discovery appends to our internal names, and nothing else.
 *
 *  Measured against every catalog on this machine by taking each name minus its
 *  platform_name: only these ever occur. The last six are not present today but discovery can
 *  emit them, and a missing one silently sends our internal name to the site's search. */
const OUR_TYPE_SUFFIXES = [
  'I2V', 'V2V', 'I2I', 'T2V', 'A2A', 'T2A', 'I23D',
  'T2I', 'T23D', 'A2V', 'V2A', 'T2T', 'I2A',
]
const OUR_SUFFIX_RE = new RegExp(`\\s*\\[(?:${OUR_TYPE_SUFFIXES.join('|')})\\]\\s*$`, 'i')

/** What to type into the SITE's own search box to find this model's generations.
 *
 *  The site's name, never ours. `platform_name` is exactly what the website shows, so it is
 *  always preferred; the fallback strips the "[T2V]"-style suffix our internal key can carry,
 *  which the website has never displayed anywhere and which therefore matches nothing there.
 *
 *  ONLY OUR OWN SUFFIX IS STRIPPED, and the previous rule — any trailing bracket — got this
 *  wrong. The reasoning above it was right ("[Pro] really is part of the site's own name") but
 *  the example chosen, "Kling Video o3 [Pro] Reference to Video", only survived because its
 *  bracket is not at the end. A name that ENDS in a real one does not: "FLUX.2 [Dev]",
 *  "FLUX [Schnell]", "Bytedance - Seedance v2 [Mini]", "Stable Audio 3 [Medium]". 67 real site
 *  names were being truncated, so their cards filtered the history to every sibling variant at
 *  once instead of the model that actually ran.
 *
 *  Kept in step with _site_search_term in oa_dashboard.py, which had the identical bug. */
export function siteSearchTerm(model: Model): string {
  return displayName(model).replace(OUR_SUFFIX_RE, '').trim()
}

/** The stored result link, narrowed to just this model's generations.
 *
 *  WHY THIS IS DONE HERE AND NOT WHERE THE LINK IS WRITTEN. The backend saves the link onto
 *  the card at the moment the result arrives, so the address is frozen at run time. When the
 *  site gained URL-driven gallery filters, teaching the backend to write a filtered link fixed
 *  only FUTURE runs — every card already on the dashboard kept the old bare link and still
 *  opened the full usage history, which is exactly what came back as "it's only opening to the
 *  usage history just like it already was". Building it at click time instead means the cards
 *  you already have get it too, and it can never go stale again if the site's filters change.
 *
 *  Anything that isn't the history page is handed back untouched — a real per-generation deep
 *  link, if the site ever grows one, must not be rewritten into a search.
 *
 *  MERGED, BUT ONLY DEV HONOURS IT SO FAR (measured on all three, 2026-08-11): Beta-Prod and
 *  Production have not picked up the deploy yet and ignore the parameter, rendering the page
 *  unfiltered — which is what these links did before. Safe on every environment as it stands,
 *  and it improves on its own as the deploy reaches them; no gate needed, now or later. */
export function filteredResultLink(model: Model, storedUrl: string | null | undefined): string | null {
  if (!storedUrl) return null
  try {
    const u = new URL(storedUrl)
    if (!/\/(history|gallery)\/?$/.test(u.pathname)) return storedUrl
    const term = siteSearchTerm(model)
    if (!term) return storedUrl
    const params = new URLSearchParams(u.search)
    params.set('search', term)
    // URLSearchParams encodes a space as "+"; the site's own links use %20.
    return `${u.origin}${u.pathname}?${params.toString().replace(/\+/g, '%20')}`
  } catch {
    return storedUrl
  }
}
