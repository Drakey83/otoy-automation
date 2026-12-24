import { useState, useRef, useEffect } from 'react'
import { DISABLED } from '../ui'
import { InfoTip } from './InfoTip'

interface Props {
  url: string
  /** True only for dev (the sole environment behind HTTP Basic Auth). When
   *  set, the panel also offers a one-time login you save into your own
   *  credentials.json so the browser's native sign-in dialog stops appearing. */
  needsBasicAuth?: boolean
  /** Whether a usable credentials.json is already saved (shows "saved ✓"). */
  hasCredentials?: boolean
  onSaveUrl: (url: string) => Promise<{ error?: string } | void>
  onSaveCredentials?: (username: string, password: string) => Promise<{ error?: string } | void>
  /** A run or a scan is using this environment right now. The ADDRESS is then frozen —
   *  changing it under a live run points the browser at a different site mid-queue — but the
   *  LOGIN is not, because a run parked on a refused password is exactly when it has to be
   *  replaced, and it is the one field that can rescue the run rather than derail it. */
  busy?: boolean
  onClose: () => void
}

/** Inline Edit URL panel for one environment — renders in normal document
 *  flow right after its EnvironmentButton (see EnvironmentSelector.tsx),
 *  pushing the buttons below it down instead of floating on top of them.
 *  Replaces the earlier portaled/fixed-position popover (2026-07-10, user
 *  request: "I said I wanted it to drop down into a field inside the
 *  sidebar and move the other environment buttons up or down out of the
 *  way") — that version needed viewport-overflow math (flip-above-if-it-
 *  would-clip-the-bottom) to avoid rendering off-page; inline layout has no
 *  such problem since the sidebar's own flow just grows to fit it.
 *  Sized tight (2026-07-10, user request) — this is the PRIMARY fix for the
 *  sidebar's no-scroll fit requirement, not hiding unrelated sections. */
export function EnvironmentEditPanel({ url, needsBasicAuth, hasCredentials, onSaveUrl, onSaveCredentials, onClose, busy }: Props) {
  const [draftUrl, setDraftUrl] = useState(url)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [credUser, setCredUser] = useState('')
  const [credPass, setCredPass] = useState('')
  const [credSaving, setCredSaving] = useState(false)
  const [credError, setCredError] = useState<string | null>(null)
  const [credSaved, setCredSaved] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) onClose()
    }
    // Deferred by one tick: the toggle button that opens this panel lives in
    // a SIBLING component (EnvironmentButton), not inside this panel's own
    // ref — so attaching synchronously lets this same listener catch the
    // very click that just opened the panel (React's state update, re-
    // render, and this effect's mount all happen synchronously within that
    // click's bubble phase, before the native event finishes propagating to
    // document), closing the panel the instant it opens. Confirmed live: a
    // real click flipped editingKey to the target key for exactly one
    // render, then straight back to null on the next.
    const id = setTimeout(() => document.addEventListener('click', close), 0)
    return () => { clearTimeout(id); document.removeEventListener('click', close) }
  }, [onClose])

  const handleSave = async () => {
    setSaving(true)
    setSaveError(null)
    const res = await onSaveUrl(draftUrl)
    setSaving(false)
    if (res && 'error' in res && res.error) setSaveError(res.error)
    else onClose()
  }

  const handleSaveCredentials = async () => {
    if (!onSaveCredentials) return
    setCredSaving(true)
    setCredError(null)
    setCredSaved(false)
    const res = await onSaveCredentials(credUser.trim(), credPass)
    setCredSaving(false)
    if (res && 'error' in res && res.error) setCredError(res.error)
    else { setCredSaved(true); setCredPass('') }  // never keep the password in state after save
  }

  return (
    <div
      ref={ref}
      className="mt-1 w-full rounded-panel border border-line-strong bg-overlay p-2 shadow-panel backdrop-blur-xl [animation:slideUp_0.22s_var(--ease-spring)]"
    >
      <div className="mb-1 flex items-center gap-1.5 text-ui-2xs font-bold text-secondary">
        Edit URL
        <InfoTip
          className="info-tip--below info-tip--left-anchor"
          tip="Changing this only updates where this environment points — it does not by itself trigger a scan. The scan runs the next time you switch to this environment."
        />
      </div>
      <input
        type="text"
        value={draftUrl}
        onChange={e => setDraftUrl(e.target.value)}
        placeholder="https://..."
        className="mb-1 w-full min-w-0 rounded-tight border border-line-strong bg-input px-2 py-1 text-ui-xs text-primary outline-none focus:border-line-accent"
      />
      <div className="mb-1.5 flex items-start gap-1 rounded-tight border border-warn/30 bg-warn/15 px-1.5 py-1 text-ui-2xs leading-tight text-warn">
        <span className="shrink-0">⚠️</span>
        <span className="min-w-0">{busy
          ? 'The address is locked while this environment is busy — a run is using it. The login below can still be changed.'
          : 'Only change this if the URL actually changed — a wrong one breaks this environment.'}</span>
      </div>
      {saveError && <div className="mb-1 text-ui-2xs text-err">{saveError}</div>}
      <div className="flex gap-1.5">
        <button type="button" onClick={onClose} className="flex-1 rounded-tight border border-line-strong bg-card py-0.5 text-ui-2xs font-semibold text-secondary">Cancel</button>
        <button
          type="button"
          onClick={handleSave}
          disabled={saving || !!busy}
          className={`flex-1 rounded-tight border border-line-accent bg-accent-dim py-0.5 text-ui-2xs font-bold text-accent ${DISABLED}`}
        >{saving ? 'Saving…' : 'Save'}</button>
      </div>

      {/* Dev-only: HTTP Basic Auth login. Saved once into this user's own
          credentials.json so the browser's native sign-in popup never
          appears again (betaprod/prod aren't behind basic auth, so this
          block never renders for them). */}
      {needsBasicAuth && onSaveCredentials && (
        <div className="mt-1.5 border-t border-line pt-1.5">
          <div className="mb-1 flex items-center gap-1.5 text-ui-2xs font-bold text-secondary">
            Dev login
            {hasCredentials && !credSaved && <span className="text-ui-2xs font-semibold text-ok">saved ✓</span>}
            <InfoTip
              className="info-tip--below info-tip--left-anchor"
              tip="Development sits behind a username/password prompt. Enter it once here and it's saved to your own credentials.json — the automation fills it in automatically from then on, so the browser's sign-in popup never appears again. Stored only on this machine; never shared."
            />
          </div>
          <input
            type="text"
            value={credUser}
            onChange={e => { setCredUser(e.target.value); setCredSaved(false) }}
            placeholder="Username"
            autoComplete="off"
            className="mb-1 w-full min-w-0 rounded-tight border border-line-strong bg-input px-2 py-1 text-ui-xs text-primary outline-none focus:border-line-accent"
          />
          <input
            type="password"
            value={credPass}
            onChange={e => { setCredPass(e.target.value); setCredSaved(false) }}
            placeholder="Password"
            autoComplete="off"
            className="mb-1 w-full min-w-0 rounded-tight border border-line-strong bg-input px-2 py-1 text-ui-xs text-primary outline-none focus:border-line-accent"
          />
          {credError && <div className="mb-1 text-ui-2xs text-err">{credError}</div>}
          {credSaved && <div className="mb-1 text-ui-2xs text-ok">Login saved — sign-in popup won't reappear.</div>}
          <button
            type="button"
            onClick={handleSaveCredentials}
            disabled={credSaving || !credUser.trim()}
            className={`w-full rounded-tight border border-line-accent bg-accent-dim py-0.5 text-ui-2xs font-bold text-accent ${DISABLED}`}
          >{credSaving ? 'Saving…' : hasCredentials ? 'Update login' : 'Save login'}</button>
        </div>
      )}
    </div>
  )
}
