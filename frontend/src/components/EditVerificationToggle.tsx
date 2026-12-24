import { useState } from 'react'
import { InfoTip } from './InfoTip'
import { Modal } from './Modal'
import { DontShowAgain } from './DontShowAgain'
import { useWarningOptOut } from '../hooks/useWarningOptOut'
import { BTN, SECTION_LABEL } from '../ui'

interface Props {
  editVerificationEnabled: boolean
  setEditVerificationEnabled: (enabled: boolean) => void
}

/**
 * Live Off/On toggle for the edit-verification pass. When ON, the automation
 * auto-runs Phase 2 after each completed run: it clicks the Edit button on every
 * confirmed success, randomizes, and resubmits — tracked separately as a two-part
 * "Edit" result. Turning it on also reveals the edit counters + edit-state key
 * entries elsewhere in the UI (gated on this same pref).
 */
export function EditVerificationToggle({ editVerificationEnabled, setEditVerificationEnabled }: Props) {
  // The cost warning shows EVERY time this is armed until the user deliberately
  // opts out. It was previously suppressed after one acknowledgement, remembered in
  // localStorage — which the webview does not keep reliably, so in practice it
  // reappeared on every turn-on with no way to stop it. Now it's an explicit choice
  // stored with the rest of the settings. Given this roughly doubles a run's credit
  // cost, a warning that persists until dismissed on purpose is the right default.
  const { hidden: warningHidden, hideFromNowOn } = useWarningOptOut('editVerifyHideWarning')
  const [warnOpen, setWarnOpen] = useState(false)
  const [dontAsk, setDontAsk] = useState(false)

  const requestOn = () => {
    if (editVerificationEnabled) return
    if (warningHidden) { setEditVerificationEnabled(true); return }
    setDontAsk(false)   // never carry a previous tick into a fresh dialog
    setWarnOpen(true)
  }
  const confirmOn = () => {
    if (dontAsk) hideFromNowOn()
    setEditVerificationEnabled(true)
    setWarnOpen(false)
  }
  const turnOff = () => { if (editVerificationEnabled) setEditVerificationEnabled(false) }

  const base = 'flex-1 rounded-tight border py-1 text-center text-ui-xs font-semibold transition-colors duration-150 cursor-pointer'
  const active = 'border-line-accent bg-accent-dim text-accent'
  const idle = 'border-line-strong bg-card text-secondary hover:border-line-accent hover:text-primary'

  return (
    <>
      <div className="rounded-panel border border-line-strong bg-card px-2.5 py-2 shadow-[var(--edge-highlight)]">
        <div className="flex items-center gap-1.5">
          <span className={SECTION_LABEL}>Edit Verification</span>
          <InfoTip
            className="ml-auto"
            tip="When ON, after a run finishes every confirmed success is re-opened through its Edit button, its settings randomized, and resubmitted — tracked separately as a two-part 'Edit' result (Started → Confirmed) so it never overwrites the original. Roughly doubles the run's credit cost. Turning it on also shows the edit counters and edit-state key."
          />
        </div>
        <div className="mt-1.5 flex gap-1.5">
          <button type="button" onClick={turnOff} className={`${base} ${!editVerificationEnabled ? active : idle}`}>
            Off
          </button>
          <button type="button" onClick={requestOn} className={`${base} ${editVerificationEnabled ? active : idle}`}>
            On
          </button>
        </div>
      </div>

      <Modal
        open={warnOpen}
        onClose={() => setWarnOpen(false)}
        icon="⚠"
        title="Turn on Edit Verification?"
        tone="danger"
        actions={
          <div className="flex flex-col gap-2">
            <DontShowAgain checked={dontAsk} onChange={setDontAsk} />
            <div className="flex gap-2">
              <button type="button" onClick={() => setWarnOpen(false)} className={`flex-1 ${BTN.default}`}>
                Cancel
              </button>
              <button type="button" onClick={confirmOn} className={`flex-1 ${BTN.danger}`}>
                Turn on — I understand the cost
              </button>
            </div>
          </div>
        }
      >
        <div className="text-ui-sm leading-relaxed text-secondary">
          After a run finishes, every <b className="text-primary">confirmed-successful</b> generation is re-opened via its Edit button, its settings randomized, and resubmitted — a second generation per success.
          <br /><br />
          <b className="text-primary">⚠ This roughly DOUBLES the credits this run will cost.</b>
        </div>
      </Modal>
    </>
  )
}
