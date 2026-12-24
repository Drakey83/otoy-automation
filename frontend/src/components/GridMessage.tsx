interface Props {
  /** A single glyph, shown large and faint. Omitted for transient states. */
  icon?: string
  title: string
  hint?: string
}

/** What a card grid says when it has no cards to show.
 *
 *  ONE COMPONENT FOR BOTH GRIDS, because they had drifted into two unrelated treatments of the
 *  same idea one screen apart: the queue rendered a centred column with a 28px glyph, a heading,
 *  a line of guidance and an inset shadow; the catalogue rendered a single bare line of text.
 *  Nothing decided that — they were written at different times.
 *
 *  AND IT COVERS LOADING AS WELL AS EMPTY, which is the more important half. Both grids used to
 *  test only `length === 0`, so on a cold start — before the catalogue has arrived — the queue
 *  announced "No models in queue. Switch to Catalog to select models" and the catalogue
 *  announced "No models match the current filters". Both sentences are false, both send the
 *  reader off to fix something that was never wrong, and both are replaced by a full grid a
 *  moment later. An empty list and a list that has not arrived are different states and must not
 *  share a sentence.
 */
export function GridMessage({ icon, title, hint }: Props) {
  return (
    <div className="col-[1/-1] flex flex-col items-center justify-center gap-2.5 py-10
                    text-center text-muted">
      {icon && <div className="text-[28px] opacity-40">{icon}</div>}
      <div className="text-ui-md">{title}</div>
      {hint && <div className="text-ui-sm text-muted">{hint}</div>}
    </div>
  )
}

/** WHICH OF THE THREE STATES A GRID IS IN, decided once.
 *
 *  The component above unified what the two grids SAY. It did not unify when they say it, and
 *  the two pages asked the question in opposite orders: the queue tested emptiness first and
 *  loading second, the catalogue tested loading first and emptiness second. Both happened to
 *  behave the same in the common cases, which is exactly why it survived - and the component's
 *  own docstring claimed they had been unified, so nobody looked.
 *
 *  Two orders for one question is a coin-flip about which page gets the next edit right. The
 *  order is written here now, once:
 *
 *    nothing has arrived yet          -> 'loading'   (never an empty message)
 *    it arrived and there is nothing  -> 'empty'
 *    otherwise                        -> 'ready'
 *
 *  `total` is what the server sent; `shown` is what survives the filters. They are separate
 *  arguments because 'no models at all' and 'none match your search' are different sentences,
 *  and collapsing them is how the catalogue came to tell people to clear a search box they had
 *  never typed in.
 */
export function gridState(loading: boolean, total: number, shown: number = total):
    'loading' | 'empty' | 'ready' {
  if (loading && total === 0) return 'loading'
  if (shown === 0) return 'empty'
  return 'ready'
}
