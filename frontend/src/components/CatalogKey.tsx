/** What every marker on a catalogue card means, written out once above the grid.
 *
 *  A KEY RATHER THAN A TOOLTIP PER MARKER, and that was a deliberate call worth keeping: there are
 *  roughly two thousand of these markers across the grid, they sit a few pixels from its edges, and
 *  a bubble hung off one is clipped by the grid's own scroll box. Hundreds would have been
 *  unreadable. Stating it once costs one line and always works.
 *
 *  The markers themselves DO explain themselves on hover now — the portal bubble escapes the
 *  clipping that made this necessary — but the key stays, because they answer different questions.
 *  The key is what you read once to learn the system; the bubble is for when you have forgotten
 *  which heart is which.
 *
 *  Extracted from Catalog when the page crossed its size budget. The budget refused to be
 *  raised, which is the point of it: something had to come out, and a self-contained legend is a
 *  better thing to lift than a piece of the page's actual logic.
 */
export function CatalogKey() {
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-ui-xs text-muted">
      <span className="font-bold tracking-caps uppercase">Key</span>
      <span><b className="font-bold text-accent">✓</b> in the run queue</span>
      <span><b className="font-bold text-i23d">★</b> popular on otoy.studio</span>
      {/* ONE HEART SLOT, FOUR STATES — this describes the control rather than two separate
          markers, because there is only one of them. It sits in front of every type badge and its
          bubble says which state it is in. */}
      <span><b className="font-bold text-favorite">♥</b> your own list</span>
      <span><b className="font-bold text-i2i">♡</b> favorited on otoy.studio</span>
      <span>
        <b className="font-bold text-favorite" style={{ WebkitTextStroke: '0.6px var(--color-i2i)' }}>♥</b> both
      </span>
      <span>click a heart to add or remove your own</span>
      <span>hover a <b className="text-secondary">type code</b> above for what it means</span>
      <span>click a card to queue it · hover a card for its heart</span>
    </div>
  )
}
