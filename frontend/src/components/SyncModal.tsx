import type { SyncResult } from '../types'
import { Modal } from './Modal'

interface Props {
  result: SyncResult | null
  onClose: () => void
}

function StatBox({ icon, value, label }: { icon: string; value: number; label: string }) {
  return (
    <div className="flex flex-col items-center gap-1 rounded-panel border border-line-strong bg-card px-2 py-3">
      <span className="text-[16px]">{icon}</span>
      <span className="font-mono text-ui-display font-bold text-primary">{value}</span>
      <span className="text-ui-xs text-muted">{label}</span>
    </div>
  )
}

export function SyncModal({ result, onClose }: Props) {
  return (
    <Modal open={!!result} onClose={onClose} icon="✅" title="Sync Complete">
      {result && (
        <>
          <div className="text-center text-ui-sm text-muted">
            Popular &amp; Favorites updated from OTOY Studio.
          </div>
          <div className="grid grid-cols-4 gap-2">
            <StatBox icon="★" value={result.popular}   label="Popular"  />
            <StatBox icon="♡" value={result.favorited} label="Favorited" />
            <StatBox icon="↺" value={result.updated}   label="Updated"  />
            <StatBox icon="⊙" value={result.total}     label="Scanned"  />
          </div>
          <button
            type="button"
            onClick={onClose}
            className="w-full cursor-pointer rounded-panel border border-line-accent bg-accent-dim py-roomy text-ui-md font-semibold text-accent transition-all duration-150"
          >Got it!</button>
        </>
      )}
    </Modal>
  )
}
