import type { Model } from '../types'
import { Modal } from './Modal'
import { TypeBadge } from './TypeBadge'
import { displayName } from '../utils/modelDisplayName'
import { BTN } from '../ui'

interface Props {
  open: boolean
  names: string[]
  models: Model[]
  onClose: () => void
  onConfirm: () => void
}

/** Verbatim warning copy from the real catalog.html batch-delete confirm modal. */
export function BatchDeleteModal({ open, names, models, onClose, onConfirm }: Props) {
  const byName = new Map(models.map(m => [m.name, m]))
  return (
    <Modal
      open={open}
      onClose={onClose}
      icon="🗑"
      title="Delete these models permanently?"
      tone="danger"
      actions={
        <div className="flex gap-2">
          <button type="button" onClick={onClose} className={`flex-1 ${BTN.default}`}>Cancel</button>
          <button type="button" onClick={onConfirm} className={`flex-1 ${BTN.danger}`}>Delete Forever</button>
        </div>
      }
    >
      <div className="text-ui-sm text-secondary">
        🗑 {names.length} model{names.length !== 1 ? 's' : ''} will be permanently deleted
      </div>
      <div className="flex max-h-[180px] flex-col gap-1 overflow-y-auto">
        {names.map(n => {
          const m = byName.get(n)
          return (
            <div key={n} className="flex items-center gap-1.5 rounded-control bg-card px-2 py-1.5 text-ui-xs">
              <TypeBadge type={m?.type ?? '?'} />
              <span className="truncate text-primary">{m ? displayName(m) : n}</span>
            </div>
          )
        })}
      </div>
      <div className="text-ui-sm leading-relaxed text-secondary">
        These models will be <b className="text-err">removed from your catalog forever</b> and from the dashboard queue. Run <b className="text-primary">Update New Models</b> to rediscover them.
      </div>
    </Modal>
  )
}
