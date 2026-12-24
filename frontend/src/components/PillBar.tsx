interface Props {
  types: string[]
  active: string | null
  onChange: (type: string | null) => void
  /** Unpublished — a STATUS pill, sitting in the same row as the type pills but not one of them.
   *
   *  Every other pill here answers "what does this model DO", and exactly one can be chosen
   *  at a time because a model has exactly one type. Unpublished is a different question —
   *  "is this model live on the site yet" — and a model is both things at once: Development
   *  has 124 unpublished models and every one of them is also a T2I or a V2V.
   *
   *  So it TOGGLES alongside the type instead of replacing it. ALL + Unpublished shows all
   *  124, which is what a plain tenth pill would have done; T2V + Unpublished shows the
   *  unpublished video models, which a plain tenth pill could never have shown at all.
   *  Nothing is lost and the simple case behaves exactly as it looks like it should.
   *
   *  SPELLED OUT, unlike every other pill. The type codes are shortened because they are a
   *  set — nine of them in a row, all the same shape, where "T2V" reads as one item in a
   *  series. This one is not in that series, and "UNPUB" made it look like a tenth code the
   *  reader had failed to learn. The full word is the cue that it is a different kind of
   *  thing, and it is the only pill with room to be one.
   *
   *  Optional: a caller that has no use for it just leaves these out and the pill is absent.
   *  Both callers use that to hide it in Production, which has no unpublished models at all. */
  unpublishedOn?: boolean
  onToggleUnpublished?: () => void
  /** How many models in THIS list are unpublished — for the hover text only. No number on the
   *  pill itself: the type pills carry none, and one pill wearing a count reads as the odd one
   *  out rather than as the useful one. */
  unpublishedCount?: number
}

// Every possible resolved class string must exist here as a literal — Tailwind's
// scanner only recognizes complete strings in source, not ones built at runtime
// via interpolation (e.g. `border-${type}` would silently generate no CSS).
const ACTIVE_CLASS: Record<string, string> = {
  ALL:  'border-line-accent bg-accent-dim text-accent',
  T2I:  'border-t2i bg-t2i/20 text-t2i',
  I2I:  'border-i2i bg-i2i/20 text-i2i',
  T2V:  'border-t2v bg-t2v/20 text-t2v',
  I2V:  'border-i2v bg-i2v/20 text-i2v',
  V2V:  'border-v2v bg-v2v/20 text-v2v',
  I23D: 'border-i23d bg-i23d/20 text-i23d',
  T2A:  'border-t2a bg-t2a/20 text-t2a',
  A2A:  'border-a2a bg-a2a/20 text-a2a',
  T2T:  'border-t2t bg-t2t/20 text-t2t',
  // Same tan as the Unpublished badge on the cards (--color-unpublished), deliberately: the
  // pill and the badge are the same fact, so they should be the same colour. The tan was
  // chosen precisely because it sits apart from every vivid model-type hue — see
  // UnpublishedBadge for the two colours that were tried and rejected for colliding.
  UNPUB: 'border-unpublished bg-unpublished/20 text-unpublished',
}
const INACTIVE_CLASS = 'border-line-strong bg-card text-secondary'

/** What each code MEANS. These are opaque unless you already know the convention —
 *  "I23D" and "A2A" tell a newcomer nothing — so every pill explains itself on hover
 *  rather than relying on the reader to have learnt the shorthand. */
const TYPE_TIP: Record<string, string> = {
  T2I:  'Text to Image — describe something in words, get a picture.',
  I2I:  'Image to Image — feed in a picture and get a changed version back (edits, restyling, background removal).',
  T2V:  'Text to Video — describe something in words, get a video clip.',
  I2V:  'Image to Video — feed in a still picture and get it animated into a clip.',
  V2V:  'Video to Video — feed in a video and get a changed version back (restyle, upscale, remove the background).',
  I23D: 'Image to 3D — feed in a picture and get a 3D model or mesh back.',
  T2A:  'Text to Audio — describe something in words, get sound or music.',
  A2A:  'Audio to Audio — feed in a sound file and get a changed version back (voice conversion, cleanup).',
  T2T:  'Text to Text — text in, text out.',
}
const PILL_BASE = 'rounded-tight border px-2 py-hair text-ui-xs font-bold tracking-label transition-all duration-150 cursor-pointer'

/** Single-select category pill row: ALL + one pill per type. Shared by the
 *  Catalog grid and the Add Models panel so both filter identically. */
export function PillBar({ types, active, onChange,
                          unpublishedOn, onToggleUnpublished, unpublishedCount }: Props) {
  return (
    <div className="tip-row flex flex-wrap gap-1">
      {/* --below on every bubble: this row sits high in the window, and one growing
          upward would be drawn above the top edge and simply not appear. */}
      <button
        type="button"
        onClick={() => onChange(null)}
        // WHICH FILTER IS ON was carried by colour and nothing else on ten of these eleven
        // buttons. The Unpublished pill immediately to their right has said so properly since
        // it was written — so this was drift, and the inconsistency reads worse than the plain
        // omission would.
        aria-pressed={active === null}
        data-tip="Show every kind of model. Click a code to narrow the list to just that kind."
        className={`hover-tip hover-tip--below ${PILL_BASE} ${active === null ? ACTIVE_CLASS.ALL : INACTIVE_CLASS}`}
      >ALL</button>
      {types.map(t => (
        <button
          key={t}
          type="button"
          onClick={() => onChange(active === t ? null : t)}
          aria-pressed={active === t}
          data-tip={TYPE_TIP[t] ?? `${t} models.`}
          className={`hover-tip hover-tip--below ${PILL_BASE} ${active === t ? (ACTIVE_CLASS[t] ?? ACTIVE_CLASS.T2T) : INACTIVE_CLASS}`}
        >{t}</button>
      ))}
      {onToggleUnpublished && (
        <button
          type="button"
          onClick={onToggleUnpublished}
          aria-pressed={!!unpublishedOn}
          data-tip={
            `Unpublished — models the site has not published yet, so they may not actually `
            + `generate. This one TOGGLES: leave a type code selected to see just that kind.`
            + (typeof unpublishedCount === 'number' ? ` ${unpublishedCount} here.` : '')
          }
          className={`hover-tip hover-tip--below ${PILL_BASE} ${
            unpublishedOn ? ACTIVE_CLASS.UNPUB : INACTIVE_CLASS}`}
        >Unpublished</button>
      )}
    </div>
  )
}
