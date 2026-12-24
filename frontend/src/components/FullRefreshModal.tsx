import { Modal } from './Modal'
import { BTN } from '../ui'

interface Props {
  open: boolean
  onClose: () => void
  onConfirm: () => void
}

/** The true nuclear option — the ONLY thing that ever actually deletes model
 *  data outside the per-model delete button. Everyday "this one model
 *  changed" needs are covered by that button instead (delete it, it gets
 *  relearned automatically next time anything scans it) — nobody should
 *  need to reach for this just to refresh one model. This is only for
 *  genuinely wanting to start the entire catalog over from scratch. */
export function FullRefreshModal({ open, onClose, onConfirm }: Props) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      icon="⚠"
      title="Update All Models?"
      tone="danger"
      actions={
        <div className="flex gap-2">
          <button type="button" onClick={onClose} className={`flex-1 ${BTN.default}`}>Cancel</button>
          <button type="button" onClick={onConfirm} className={`flex-1 ${BTN.danger}`}>Yes, wipe &amp; re-scan everything</button>
        </div>
      }
    >
      <div className="text-ui-sm leading-relaxed text-secondary">
        <b className="text-primary">This wipes EVERYTHING</b> — not just Development, but the master catalog and Beta-Prod's and Production's lists too — then rebuilds from a fresh scan of Development. This cannot be undone.
        <br /><br />
        <b className="text-primary">Beta-Prod and Production will show zero models</b> right after this finishes, until you separately switch to each one (that's what repopulates them — it doesn't happen automatically).
        <br /><br />
        With 1000+ models across 8 categories — each one fully deep-scanned, and the list keeps growing — expect the Development scan alone to take <b className="text-primary">roughly 4–5 hours</b> (longer as the catalog grows or if the site is running slow) in a new browser window. Don't close it until it finishes.
        <br /><br />
        Just need to refresh one model that changed? Delete it individually instead — it'll relearn itself automatically, without touching anything else.
      </div>
    </Modal>
  )
}
