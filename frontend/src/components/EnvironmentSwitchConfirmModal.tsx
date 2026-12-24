import { createPortal } from 'react-dom'
import { Modal } from './Modal'
import { BTN } from '../ui'

interface Props {
  open: boolean
  targetLabel: string
  /** True only when the target env's catalog is empty (first switch after an
   *  Update All) — shows a note that THIS switch runs longer, then speeds up. */
  firstSwitch?: boolean
  onClose: () => void
  onConfirm: () => void
}

/** Mandatory gate before switching environments — per design, there is no way
 *  to switch WITHOUT accepting that a reconcile scan will run (add/hide
 *  models based on what's actually live there). Only OK or Cancel; Cancel
 *  leaves the active environment untouched. Nothing is ever deleted by this
 *  — a model missing here just gets hidden, full profile kept, restored
 *  instantly if it reappears (see discover_models.py's reconcile rewrite).
 *

 *  Portals to document.body: this modal is rendered from EnvironmentSelector,
 *  which lives inside App.tsx's `hd-center-box` header pill — that pill uses
 *  a CSS transform (to center itself), and per spec a transformed ancestor
 *  becomes the containing block for any descendant `position: fixed` element.
 *  Modal.tsx's full-screen overlay is `fixed inset-0`, so without this portal
 *  it was being sized/positioned relative to that small header pill instead
 *  of the real viewport — no backdrop dimming, tiny mispositioned card,
 *  other header buttons visibly showing through. */
export function EnvironmentSwitchConfirmModal({ open, targetLabel, firstSwitch, onClose, onConfirm }: Props) {
  if (!open) return null
  return createPortal(
    <Modal
      open={open}
      onClose={onClose}
      icon="🔄"
      title={`Switch to ${targetLabel}?`}
      actions={
        <div className="flex gap-2">
          <button type="button" onClick={onClose} className={`flex-1 ${BTN.default}`}>Cancel</button>
          <button type="button" onClick={onConfirm} className={`flex-1 ${BTN.primary}`}>OK, Switch</button>
        </div>
      }
    >
      <div className="text-ui-sm leading-relaxed text-secondary">
        This will scan <b className="text-primary">{targetLabel}</b> and automatically
        add any models found in this environment, and <b className="text-primary">hide
        any that aren't available here</b> — nothing is ever deleted, and no further
        confirmation is needed.
      </div>
      <div className="text-ui-sm leading-relaxed text-secondary">
        The queue will point at {targetLabel} for every run until you switch again.
      </div>
      {firstSwitch && (
        <div className="rounded-control border border-line-accent bg-accent-dim/40 px-3 py-2 text-ui-xs leading-relaxed text-secondary">
          <b className="text-accent">Heads up:</b> this is the first switch to {targetLabel} since
          the last <b className="text-primary">Update All Models</b>, so it rebuilds {targetLabel}'s
          list from scratch — <b className="text-primary">this one takes a while</b>. Every switch
          after this is quick.
        </div>
      )}
    </Modal>,
    document.body,
  )
}
