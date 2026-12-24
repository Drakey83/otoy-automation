import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import type { ReportHostingStatus, SlackStatus } from '../types'
import { Modal } from './Modal'
import { InfoTip } from './InfoTip'
import { StatusDot } from './StatusDot'
import { ReportHostingField } from './ReportHostingField'
import { BTN, FIELD_LABEL } from '../ui'

interface Props {
  open: boolean
  slack: SlackStatus
  /** Whether the report files get download links in the message — see the section at the
   *  bottom of the dialog. Same write-only handling as the bot token. */
  reportHosting: ReportHostingStatus
  onClose: () => void
  onSave: (botToken: string, channelId: string) => Promise<{ configured?: boolean; error?: string }>
  onTest: (botToken?: string, channelId?: string) => Promise<{ sent?: boolean; detail?: string; error?: string }>
  onSaveHosting: (githubToken: string, repo: string) => Promise<{ configured?: boolean; error?: string }>
}

type TestState =
  | { kind: 'idle' }
  | { kind: 'sending' }
  | { kind: 'ok' }
  | { kind: 'fail'; message: string }

/** Slack Setup — where each user enters THEIR OWN credentials.
 *
 *  Deliberately per-user rather than shipped in the build: a bot token is a
 *  password, so baking one into the app would hand every install the same
 *  identity and expose the token to anyone who has the files. Each teammate
 *  pastes the pair their Slack admin gives them; it's saved only on their own
 *  machine (slack_config.json), and the app never sends it back to the UI. */
export function SlackSetupModal({ open, slack, reportHosting, onClose, onSave, onTest,
                                  onSaveHosting }: Props) {
  const [token, setToken] = useState('')
  const [channel, setChannel] = useState('')
  const [showToken, setShowToken] = useState(false)
  const [test, setTest] = useState<TestState>({ kind: 'idle' })
  const [saved, setSaved] = useState(false)

  // The channel ID isn't secret so it can be pre-filled; the token deliberately
  // can't be (the server never returns it), so it starts blank with the saved
  // state communicated by the status line instead.
  useEffect(() => {
    if (!open) return
    setChannel(slack.channel_id ?? '')
    setToken('')
    setShowToken(false)
    setTest({ kind: 'idle' })
    setSaved(false)
  }, [open, slack.channel_id])

  const hasTypedPair = token.trim().length > 0 && channel.trim().length > 0
  // Testable either with a freshly typed pair, or against already-saved
  // credentials when the user just wants to re-verify an existing connection.
  const canTest = hasTypedPair || (slack.configured && channel.trim().length > 0)
  const canSave = hasTypedPair || (slack.configured && channel.trim() !== slack.channel_id)

  const handleSave = async () => {
    setSaved(false)
    const res = await onSave(token.trim(), channel.trim())
    if (!res.error) {
      setSaved(true)
      setToken('')            // don't leave the secret sitting in the field
      setShowToken(false)
    }
  }

  const handleTest = async () => {
    setTest({ kind: 'sending' })
    const res = hasTypedPair
      ? await onTest(token.trim(), channel.trim())
      : await onTest()
    if (res.sent) setTest({ kind: 'ok' })
    else setTest({ kind: 'fail', message: res.detail || res.error || 'Could not send the test message.' })
  }

  const handleDisconnect = async () => {
    await onSave('', '')
    setToken('')
    setChannel('')
    setTest({ kind: 'idle' })
    setSaved(false)
  }

  if (!open) return null

  const inputCls =
    'w-full rounded-control border border-line-strong bg-input px-2.5 py-1.5 text-ui-sm text-primary'

  return createPortal(
    <Modal
      open={open}
      onClose={onClose}
      icon="💬"
      title="Slack Reports"
      width={440}
      actions={
        <div className="flex flex-col gap-2">
          {test.kind === 'ok' && (
            <div className="rounded-control border border-line-accent px-3 py-2 text-ui-xs leading-relaxed" style={{ background: 'color-mix(in srgb, var(--color-ok) 10%, transparent)', color: 'var(--color-ok)' }}>
              <b>Test message sent.</b> Check your channel — if you see it, you're all set.
            </div>
          )}
          {test.kind === 'fail' && (
            <div className="rounded-control border border-err/40 bg-err/10 px-3 py-2 text-ui-xs leading-relaxed" style={{ color: 'var(--color-err)' }}>
              {test.message}
            </div>
          )}
          {saved && test.kind === 'idle' && (
            <div className="text-ui-xs" style={{ color: 'var(--color-ok)' }}>Saved.</div>
          )}
          <div className="flex gap-2">
            <button
              type="button"
              onClick={handleTest}
              disabled={!canTest || test.kind === 'sending'}
              className={`flex-1 rounded-control border py-2 text-ui-xs font-semibold transition-all duration-150 ${
                canTest && test.kind !== 'sending'
                  ? 'cursor-pointer border-line-strong bg-card text-secondary hover:border-line-accent hover:text-accent'
                  : 'cursor-not-allowed border-line text-disabled'
              }`}
            >
              {test.kind === 'sending' ? 'Sending…' : 'Send Test Message'}
            </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={!canSave}
              className={`flex-1 rounded-control border py-2 text-ui-xs font-bold transition-all duration-150 ${
                canSave
                  ? 'cursor-pointer border-line-accent bg-accent-dim text-accent'
                  : 'cursor-not-allowed border-line text-disabled'
              }`}
            >
              Save
            </button>
          </div>
          <button
            type="button"
            onClick={onClose}
            className={BTN.default}
          >
            Close
          </button>
        </div>
      }
    >
      {/* Current state */}
      <div className="flex items-center gap-2 rounded-control border border-line-strong bg-card/60 px-2.5 py-2">
        {/* The fifth hand-typed dot, missed when StatusDot took the other four (C24). */}
        <StatusDot color={slack.configured ? 'var(--color-ok)' : 'var(--color-muted)'} />
        <span className="flex-1 text-ui-xs text-secondary">
          {slack.configured ? (
            <><b className="text-primary">Connected</b> — posting to <span className="font-mono text-ui-xs">{slack.channel_id}</span></>
          ) : (
            <><b className="text-primary">Not connected</b> — nothing is being posted yet.</>
          )}
        </span>
        {slack.configured && (
          <button
            type="button"
            onClick={handleDisconnect}
            className="cursor-pointer text-ui-xs font-semibold text-secondary underline decoration-dotted hover:text-[color:var(--color-err)]"
          >
            Disconnect
          </button>
        )}
      </div>

      <div className="text-ui-xs leading-relaxed text-secondary">
        When a run finishes, the app posts a pass/fail summary to your Slack channel — including
        any failures and their error messages. Enter the two values your Slack admin gives you.
        They're saved <b className="text-primary">only on this computer</b>.
      </div>

      {/* Explains what posts, but is NOT a control. The only choice — whether a
          run you started reports — belongs on the sidebar's "Slack" switch, in the
          sidebar, where you are when you start a run. Two controls for one thing
          can disagree, and then neither can be trusted. */}
      <div className="rounded-control border border-line-strong bg-card px-2.5 py-2 text-ui-xs leading-relaxed text-muted shadow-[var(--edge-highlight)]">
        <b className="text-secondary">Scheduled runs always post</b> — nobody's watching them, so a
        quiet channel should never be mistakable for a run that didn't happen. For a run you start
        yourself, use the <b className="text-secondary">Slack</b> switch in the sidebar; it
        posts that one run, then turns itself back off.
      </div>

      {/* Token */}
      <div>
        <div className="mb-1 flex items-center gap-1">
          <span className={FIELD_LABEL.replace('mb-1 block', 'block')}>Bot Token</span>
          <InfoTip tip="A password-like string that lets the app post as your Slack bot. Usually starts with xoxb-. Ask whoever set up the Slack app for it." />
          <button
            type="button"
            onClick={() => setShowToken(v => !v)}
            className="ml-auto cursor-pointer text-ui-xs font-semibold text-secondary underline decoration-dotted hover:text-accent"
          >
            {showToken ? 'Hide' : 'Show'}
          </button>
        </div>
        <input
          className={`${inputCls} font-mono`}
          type={showToken ? 'text' : 'password'}
          value={token}
          onChange={e => { setToken(e.target.value); setTest({ kind: 'idle' }); setSaved(false) }}
          placeholder={slack.configured ? 'Saved — type a new token to replace it' : 'xoxb-…'}
          autoComplete="off"
          spellCheck={false}
        />
      </div>

      {/* Channel */}
      <div>
        <div className="mb-1 flex items-center gap-1">
          <span className={FIELD_LABEL.replace('mb-1 block', 'block')}>Channel ID</span>
          <InfoTip tip="Which channel to post in. In Slack, right-click the channel → View channel details, and the ID is at the very bottom. Looks like C01AB2CD3EF." />
        </div>
        <input
          className={`${inputCls} font-mono`}
          value={channel}
          onChange={e => { setChannel(e.target.value); setTest({ kind: 'idle' }); setSaved(false) }}
          placeholder="C01AB2CD3EF"
          autoComplete="off"
          spellCheck={false}
        />
      </div>

      {/* The download links the report carries — see ReportHostingField for the whole story.
          Inside THIS dialog because the links appear in the Slack message: one place to set up
          everything the report does. */}
      <ReportHostingField
        reportHosting={reportHosting}
        onSaveHosting={onSaveHosting}
        inputCls={inputCls}
      />

      <div className="rounded-control border border-line-strong bg-card/40 px-3 py-2 text-ui-xs leading-relaxed text-muted">
        <b className="text-secondary">Don't have these?</b> Whoever manages your Slack workspace
        creates a bot app once and shares the token — the same pair works for everyone on the team,
        and each person enters it here on their own machine. The bot also has to be
        <b className="text-secondary"> added to the channel</b> before it can post.
      </div>
    </Modal>,
    document.body,
  )
}
