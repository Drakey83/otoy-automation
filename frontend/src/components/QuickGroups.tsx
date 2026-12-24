import { useMemo } from 'react'
import { SECTION_LABEL } from '../ui'
import type { Model } from '../types'
import { InfoTip } from './InfoTip'

interface Props {
  models: Model[]
  myFavNames: Set<string>
  onReplaceQueue: (group: 'popular' | 'favorited' | 'my_favorites' | 'unpublished') => void
}

/** Compact one-line group row (mockup .qg-row): icon · name · ⓘ · count · Replace */
function GroupRow({
  icon, label, tip, count, iconClassName, onReplace, disabled,
}: {
  icon: string; label: string; tip: string; count: number
  iconClassName: string; onReplace: () => void; disabled: boolean
}) {
  return (
    // EVERY ROW GIVES ITS LABEL THE SAME WIDTH, and it did not. Measured in the running app:
    // "Unpublished" needed 67px and had 49; "My Favorites" needed 68 and had 62 — both cut to
    // "Unpubl…" and "My Favor…". The room went two ways. The type scale went up and the gaps
    // did not follow it, and the COUNT is variable-width, so the row with 127 in it had 13px
    // less for its label than the row with 9. A row punished for the size of its own number is
    // the "spacing never came back after the font grew" complaint exactly.
    //
    // 26px reclaimed — the four gaps, the button's sides, the row's own sides and a count box
    // sized to the three digits it can actually hold — and the count made fixed-width so all
    // four labels are measured against the same edge. Re-measured in the running app after
    // the first 16: both labels still nine pixels short, which is why there is a second
    // round here rather than a guess that it was probably enough.
    <div className="flex items-center gap-1.5 rounded-panel border border-line bg-card px-1.5 py-2">
      <span className={`flex-shrink-0 text-[12px] leading-none ${iconClassName}`}>{icon}</span>
      <span className="flex-1 truncate text-ui-xs leading-none font-semibold text-primary">{label}</span>
      <span className="w-5 flex-shrink-0 text-right font-mono text-ui-2xs leading-none tabular-nums text-secondary">{count}</span>
      <button
        type="button"
        onClick={onReplace}
        disabled={disabled}
        className={`flex-shrink-0 rounded-tight border px-1 py-1 text-ui-2xs font-bold transition-all duration-150 ${
          disabled
            ? 'cursor-not-allowed border-line text-disabled'
            : 'cursor-pointer border-line bg-transparent text-accent hover:border-line-accent'
        }`}
      >Replace</button>
      {/* Trailing position (not between label/count) — keeps this icon at the
          same right-edge spot every row, so .info-tip::after (grows leftward
          from the icon) always lands within the sidebar's own bounds. */}
      <InfoTip tip={tip} />
    </div>
  )
}

export function QuickGroups({ models, myFavNames, onReplaceQueue }: Props) {
  const popularCount     = useMemo(() => models.filter(m => m.popular).length, [models])
  const favoritedCount   = useMemo(() => models.filter(m => m.favorited).length, [models])
  const myFavCount       = myFavNames.size
  const unpublishedCount = useMemo(() => models.filter(m => m.unpublished).length, [models])

  return (
    <div>
      <div className={`mb-2 ${SECTION_LABEL}`}>
        Quick Groups
      </div>
      <div className="flex flex-col gap-1.5">
        <GroupRow
          icon="★"
          label="Popular"
          tip="Models trending on the platform based on usage. Updated by 'Sync Popular & Favorites'."
          count={popularCount}
          iconClassName="text-i23d"
          onReplace={() => onReplaceQueue('popular')}
          disabled={popularCount === 0}
        />
        <GroupRow
          icon="♡"
          label="Favorites"
          tip="Models you've starred on OTOY Studio. Updated by 'Sync Popular & Favorites'."
          count={favoritedCount}
          iconClassName="text-i2i"
          onReplace={() => onReplaceQueue('favorited')}
          disabled={favoritedCount === 0}
        />
        <GroupRow
          icon="♥"
          label="My Favorites"
          tip="Your own personal list. Toggle models with the ♥ on each card. Never changed by Sync. This list isn't environment-specific, so a favorited model marked Unpublished may not show up if you switch environments."
          count={myFavCount}
          iconClassName="text-err"
          onReplace={() => onReplaceQueue('my_favorites')}
          disabled={myFavCount === 0}
        />
        <GroupRow
          icon="◐"
          label="Unpublished"
          tip="Models flagged Unpublished on the platform — not yet visible to the public. Verified during catalog scans."
          count={unpublishedCount}
          iconClassName="text-secondary"
          onReplace={() => onReplaceQueue('unpublished')}
          disabled={unpublishedCount === 0}
        />
      </div>
    </div>
  )
}
