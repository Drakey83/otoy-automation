import { BadgeTip } from './BadgeTip'
/** The site's own "Unpublished" badge from the model picker card, read by
 *  "Sync Popular & Favorites" (see sync_popular_favorites.py) the same way
 *  Popular/Favorited are — the model is still in the catalog but may not
 *  actually be usable for a real generation. Tan (--color-unpublished) —
 *  tried amber (--color-warn) first (too close to --color-i2v's orange),
 *  then rose (too close to --color-t2v/t2a's pink); a muted, desaturated
 *  tan sits apart from every vivid model-type hue so it never gets
 *  mistaken for one, especially in the compact "U" monogram form.
 *
 *  `compact` swaps the full word for just "U", sized to sit flush next to a
 *  TypeBadge (AddModelsPanel's list rows are too narrow for the full word). */
export function UnpublishedBadge({ compact = false }: { compact?: boolean }) {
  // The native `title` was replaced: it waits about a second, renders in the OS style rather
  // than the app's, and cannot wrap a sentence worth reading. Same bubble as every other
  // badge now.
  return (
    <BadgeTip tip={"Unpublished — the site has not published this model yet, so it may not "
                 + "actually generate anything. Only Development and Beta-Prod have these; "
                 + "Production has none."}>
      <span className="qcard-pill whitespace-nowrap rounded-tight px-snug py-px text-ui-2xs font-bold tracking-label text-unpublished"
      // Opaque, for the same reason as the type badge — see --color-pill-ground.
      // Soft-edged like the type badge — the fill is drawn by .qcard-badges > *::before.
      // Published as a variable; the .qcard-pill rule paints it — see TypeBadge's note.
      style={{
        ['--pill-fill' as string]: 'color-mix(in srgb, var(--color-unpublished) 8%, var(--color-pill-ground))',
      }}>
        {compact ? 'U' : 'Unpublished'}
      </span>
    </BadgeTip>
  )
}
