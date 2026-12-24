import type { DiscoveryResult, SyncResult } from '../types'
import { SECTION_LABEL_STRONG } from '../ui'
import { Modal } from './Modal'
import { TypeBadge } from './TypeBadge'

interface Props {
  result: DiscoveryResult | null
  // Set only when this popup is reporting an ENVIRONMENT SWITCH's combined
  // result — the switch triggers discovery, then automatically chains a
  // Popular/Favorites sync (server.py's verify_catalog_deep) — so both results
  // are shown together in one popup instead of two separate ones landing
  // back-to-back. Absent for the plain "Update New Models" button, which
  // never chains a sync and keeps showing just the discovery side.
  syncResult?: SyncResult | null
  // The environment's display label (e.g. "Beta-Prod") — only set for an
  // environment-switch result, so the "nothing changed" case can say WHICH
  // environment was checked instead of a generic, easily-misread "your
  // catalog," which read as if it were comparing against wherever you
  // switched FROM (it isn't — every check is scoped to this one
  // environment's own history, live vs. its own last known state).
  envLabel?: string
  onClose: () => void
}

function SyncStat({ icon, value, label }: { icon: string; value: number; label: string }) {
  return (
    <div className="flex flex-col items-center gap-0.5 rounded-control border border-line-strong bg-card px-2 py-2">
      <span className="text-[13px] leading-none">{icon}</span>
      <span className="font-mono text-ui-lg font-bold text-primary">{value}</span>
      <span className="text-ui-2xs text-muted">{label}</span>
    </div>
  )
}

// No more confirm-before-delete here — discovery never deletes anything.
// A model missing from the site just gets hidden (data kept, filtered out of
// every list/card/count), and that needs no confirmation since nothing is
// destroyed. The only ways a model's data is ever actually erased are the
// manual per-model delete button and "Update All Models" (the Dev-only
// nuclear wipe) — neither goes through this modal.
export function DiscoveryResultModal({ result, syncResult, envLabel, onClose }: Props) {
  const cancelled = result?.cancelled ?? false
  const newlyHidden = result?.newly_hidden ?? []
  const hasNewlyHidden = newlyHidden.length > 0
  const newlyShown = result?.newly_shown ?? []
  const hasNewlyShown = newlyShown.length > 0
  const bootstrap = result?.bootstrap ?? false
  const hasDiscoveryChange = !!result && (result.new_models > 0 || hasNewlyHidden || hasNewlyShown)
  const hasSync = !!syncResult

  if (!result && !hasSync) return null

  const title = cancelled
    ? 'Discovery ended early'
    : bootstrap
    ? 'Catalog initialized'
    : envLabel ?? 'Discovery complete'

  return (
    <Modal
      open={!!result || hasSync}
      onClose={onClose}
      title={title}
      width={360}
      actions={
        <button type="button" onClick={onClose} className="sheen w-full rounded-control border border-line-accent bg-accent-dim py-2 text-ui-sm font-semibold text-accent transition-shadow duration-150 hover:shadow-[var(--shadow-glow)]">Got it!</button>
      }
    >
      {/* New models added (only shown when there are any) */}
      {result && result.new_models > 0 && (
        <>
          <div className="text-center text-ui-sm text-muted">
            {cancelled
              ? "We stopped before finishing, but here's what we found so far!"
              : bootstrap
              ? "This is the first time this environment's catalog has been built — most of these were copied straight from the master catalog, not freshly scanned. Future switches will only report genuine changes."
              : 'We found these new models and catalogued all of their settings!'}
          </div>
          <div className="text-center text-[22px] leading-none">{bootstrap ? '📦' : '🎉'}</div>
          <div className="text-center text-ui-md font-semibold text-accent">
            {bootstrap
              ? `Initialized with ${result.new_models} model${result.new_models !== 1 ? 's' : ''}`
              : `${result.new_models} new model${result.new_models !== 1 ? 's' : ''} added`}
          </div>
          {result.names.length > 0 && (
            <div className="flex max-h-[120px] flex-col gap-1 overflow-y-auto">
              {result.names.map(n => (
                <div key={n.name} className="flex items-center gap-1.5 rounded-control bg-card px-2 py-1.5 text-ui-xs">
                  {n.type && <TypeBadge type={n.type} />}
                  <span className="truncate text-primary">{n.name}</span>
                </div>
              ))}
            </div>
          )}
        </>
      )}

      {/* Models hidden this run — informational only, no buttons. Their
          full profile is kept, just filtered out of every list/count. */}
      {hasNewlyHidden && (
        <>
          <div className="text-center text-ui-sm text-secondary">
            Hid {newlyHidden.length} model{newlyHidden.length !== 1 ? 's' : ''} <b className="text-primary">no longer available</b> in this environment — nothing was deleted, they're just not selectable here right now.
          </div>
          <div className="flex max-h-[120px] flex-col gap-1 overflow-y-auto">
            {newlyHidden.map(s => (
              <div key={s.name} className="flex items-center gap-1.5 rounded-control border border-line bg-card px-2 py-1.5 text-ui-xs">
                {s.type && <TypeBadge type={s.type} />}
                <span className="truncate text-primary">{s.name}</span>
              </div>
            ))}
          </div>
        </>
      )}

      {/* Previously-hidden models that are showing again — restored
          instantly, no rescan needed. */}
      {hasNewlyShown && (
        <>
          <div className="text-center text-ui-sm text-secondary">
            {newlyShown.length} previously-hidden model{newlyShown.length !== 1 ? 's are' : ' is'} <b className="text-ok">back</b>.
          </div>
          <div className="flex max-h-[120px] flex-col gap-1 overflow-y-auto">
            {newlyShown.map(s => (
              <div key={s.name} className="flex items-center gap-1.5 rounded-control border border-ok/25 bg-ok/10 px-2 py-1.5 text-ui-xs">
                {s.type && <TypeBadge type={s.type} />}
                <span className="truncate text-primary">{s.name}</span>
              </div>
            ))}
          </div>
        </>
      )}

      {/* Nothing changed for discovery specifically — scoped to THIS
          environment's own history, not a comparison against wherever you
          switched from (two environments can legitimately have very
          different catalogs while each is individually "unchanged"). */}
      {result && !hasDiscoveryChange && (
        <div className="text-center text-ui-sm text-muted">
          {envLabel ?? 'This environment'} is already up to date — nothing new or changed here since it was last checked.
        </div>
      )}

      {/* Popular/Favorites sync — only present when this popup is reporting
          an environment switch's combined result (see the syncResult prop). */}
      {hasSync && (
        <>
          {result && <div className="border-t border-line" />}
          <div className={`text-center ${SECTION_LABEL_STRONG}`}>
            Popular &amp; Favorites synced
          </div>
          <div className="grid grid-cols-4 gap-1.5">
            <SyncStat icon="★" value={syncResult!.popular}   label="Popular" />
            <SyncStat icon="♡" value={syncResult!.favorited} label="Favorited" />
            <SyncStat icon="↺" value={syncResult!.updated}   label="Updated" />
            <SyncStat icon="⊙" value={syncResult!.total}     label="Scanned" />
          </div>
        </>
      )}
    </Modal>
  )
}
