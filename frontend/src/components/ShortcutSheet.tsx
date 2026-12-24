import { Modal } from './Modal'
import { BTN } from '../ui'

/** What `?` opens: the four keys that exist, and Escape.
 *
 *  A SHORTCUT NOBODY CAN DISCOVER IS NOT A FEATURE. There is no menu bar to hang a hint off and
 *  no onboarding beyond the welcome dialog, so without this the keys would be known only to
 *  whoever wrote them. It is deliberately the whole list rather than a selection — a partial list
 *  is worse than none, because it teaches you to stop looking.
 *
 *  Its own file rather than another block inside App, which is already one of the largest files
 *  in the interface and is watched by a ratchet that says so. */
const KEYS: ReadonlyArray<readonly [string, string]> = [
  ['/', 'Focus the model search'],
  ['1', 'Go to the Dashboard'],
  ['2', 'Go to the Catalog'],
  ['Alt + ←/→', 'Move the focused queue card along the queue'],
  ['?', 'Show this list'],
  ['Esc', 'Close whatever is open, one layer at a time'],
]

export function ShortcutSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      icon="⌨"
      title="Keyboard shortcuts"
      width={340}
      actions={<button type="button" className={BTN.default} onClick={onClose}>Close</button>}
    >
      <div className="flex flex-col gap-1.5 text-ui-sm text-secondary">
        {KEYS.map(([key, what]) => (
          <div key={key} className="flex items-center gap-2.5">
            <kbd className="key-cap min-w-[26px] text-center">{key}</kbd>
            <span>{what}</span>
          </div>
        ))}
      </div>
    </Modal>
  )
}
