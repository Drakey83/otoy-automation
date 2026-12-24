import { useMemo, useState } from 'react'
import type { Model } from '../types'

/** The Unpublished pill's state, and its gate. One copy for both pill rows - the Catalog's and
 *  the Add-models panel's carried this block twice, comment and all (C23).
 *
 *  WHETHER TO OFFER THE PILL AT ALL is asked of the WHOLE catalogue for this environment, never
 *  of what is left to add or show. Production has no unpublished models - none, not a few - so
 *  the pill there is a control that can only ever return an empty grid; Development has 124 and
 *  Beta-Prod 78. Read from the data rather than by naming environments, so it stays right on its
 *  own if that ever changes. And asked of the whole catalogue because queueing every unpublished
 *  model would otherwise make the pill VANISH mid-session - the filter disappearing at the exact
 *  moment it was used.
 *
 *  THE EFFECTIVE FILTER is gated too, and that is the reason there are two names here rather than
 *  one: switch from Development to Production with the filter on and the pill disappears while the
 *  state stays true - every model filtered away, and no visible control left to turn it back off.
 *  Gating the filter itself means the environment switch simply drops it. */
export function useUnpublishedFilter(models: Model[]) {
  const [unpubOnly, setUnpubOnly] = useState(false)
  const envHasUnpublished = useMemo(() => models.some(m => m.unpublished), [models])
  const unpubActive = envHasUnpublished && unpubOnly
  return { envHasUnpublished, unpubOnly, setUnpubOnly, unpubActive }
}
