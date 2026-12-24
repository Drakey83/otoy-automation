import { useState } from 'react'
import { Modal } from './Modal'
import { BTN } from '../ui'

const STORAGE_KEY = 'otoy_welcomed'

export function WelcomeModal() {
  const [dismissed, setDismissed] = useState(() => localStorage.getItem(STORAGE_KEY) === '1')

  const close = () => {
    localStorage.setItem(STORAGE_KEY, '1')
    setDismissed(true)
  }

  return (
    <Modal
      open={!dismissed}
      onClose={close}
      icon="👋"
      title="Welcome to OTOY Automation!"
      width={420}
      closeOnBackdrop={false}
      actions={
        <button type="button" onClick={close} className={`w-full ${BTN.sidebar}`}>Got it</button>
      }
    >
      <div className="text-left text-ui-sm leading-relaxed text-secondary">
        To get started, you'll need to sign into your <b className="text-primary">otoy.studio</b> account.
        <br /><br />
        When you run your first automation, a browser window will open — log in there and your session will be saved automatically. You won't be asked again.
      </div>
    </Modal>
  )
}
