import { useState } from 'react'
import { createPortal } from 'react-dom'
import { Modal } from './Modal'
import { BTN, DISABLED } from '../ui'

interface Props {
  /** The engine has parked a run because this environment's gate refused the saved login. */
  open: boolean
  /** The environment the run is on — "Development", almost always. */
  envLabel: string
  onSave: (username: string, password: string) => Promise<{ error?: string } | void>
}

/** The saved username and password for an environment stopped being accepted, so a run is
 *  parked. This offers the new one where the person actually is.
 *
 *  WHY THIS IS A DIALOG AND NOT A MESSAGE. The gate sits in FRONT of the site, so what the
 *  automation browser is showing is the web server's bare "Authentication required" page.
 *  Nothing can be typed there — anything typed into a page the gate served goes to the gate —
 *  and the browser's own overlay can therefore only explain. The boxes have to be in this
 *  window, and putting them here rather than pointing at the Environments panel is the whole
 *  point: the person is already looking at a stopped run and should not have to go hunting.
 *
 *  NO WAY TO DISMISS IT, deliberately, and no Escape (Modal's onClose is a no-op here). Every
 *  other dialog in the app is dismissable because the app is still usable behind it. This one
 *  is on screen because a run is stopped dead and cannot take a single step until the login is
 *  replaced; a Cancel would only hide the one thing that says what is wrong, and the run would
 *  still be sitting there. It closes when the engine clears the flag, which happens the moment
 *  it sees the new login — so closing is the receipt that it worked.
 *
 *  It does NOT ask the run to restart. The engine is watching the saved login and reopens its
 *  browser itself, because a Chromium is handed its credentials when it is created and keeps
 *  them for life. */
export function CredentialsRefusedModal({ open, envLabel, onSave }: Props) {
  const [user, setUser] = useState('')
  const [pass, setPass] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  if (!open) return null

  async function handleSave() {
    setSaving(true)
    setError('')
    const res = await onSave(user.trim(), pass)
    setSaving(false)
    if (res && 'error' in res && res.error) { setError(res.error); return }
    // The password never stays in state after a save, the same rule the Environments panel
    // follows. The dialog itself is closed by the engine clearing the flag, not by this.
    setPass('')
  }

  return createPortal(
    <Modal
      open={open}
      onClose={() => { /* nothing to close to — see the note above the component */ }}
      icon="🔒"
      title={`${envLabel} refused the saved login`}
      actions={
        <button
          type="button"
          onClick={handleSave}
          disabled={saving || !user.trim()}
          className={`w-full ${BTN.primary} ${DISABLED}`}
        >{saving ? 'Saving…' : 'Save and continue the run'}</button>
      }
    >
      <div className="text-ui-sm leading-relaxed text-secondary">
        <b className="text-primary">{envLabel}</b> sits behind a username and password, and the
        one saved on this machine is no longer accepted — it has most likely been changed.
      </div>
      <div>
        <input
          type="text"
          value={user}
          onChange={e => { setUser(e.target.value); setError('') }}
          placeholder="Username"
          autoComplete="off"
          aria-label="Username"
          className="mb-1.5 w-full min-w-0 rounded-tight border border-line-strong bg-input px-2 py-1 text-ui-xs text-primary outline-none focus:border-line-accent"
        />
        <input
          type="password"
          value={pass}
          onChange={e => { setPass(e.target.value); setError('') }}
          placeholder="Password"
          autoComplete="off"
          aria-label="Password"
          className="w-full min-w-0 rounded-tight border border-line-strong bg-input px-2 py-1 text-ui-xs text-primary outline-none focus:border-line-accent"
        />
      </div>
      {error && <div role="alert" className="text-ui-xs text-err">{error}</div>}
      <div className="text-ui-xs leading-relaxed text-muted">
        The run is paused and carries on by itself once this is saved — nothing needs restarting.
        Stored only on this machine, and never shared.
      </div>
    </Modal>,
    document.body,
  )
}
