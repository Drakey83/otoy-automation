/** Whether Claude is connected on this machine, and where a teammate puts their key.
 *
 *  ASKED, once the write-up was working: "where will my teammates put in their key? also where
 *  is an indicator that lets us know that Claude is connected?" Neither existed — the server
 *  accepted a key and reported the route, and nothing on screen said so or offered a field.
 *
 *  MOST PEOPLE WILL NEVER TOUCH THIS. If the Claude command line is installed and signed in,
 *  the app uses it: nothing to enter, nothing extra to pay for, and no credential stored here.
 *  So the row's ordinary state is a green dot and one sentence, and the key field only appears
 *  for somebody who needs it.
 *
 *  AND IT NEVER ASKS FOR A CLAUDE EMAIL AND PASSWORD, because those cannot be used to make
 *  requests on somebody's behalf. A field collecting them would be collecting something
 *  unusable, which is worse than not offering it.
 *
 *  ONE LINE, like the Slack row beside it. The sidebar's fit is measured and tight (see
 *  useSidebarDensity) and a second full-height card here pushes the Status Key into its compact
 *  form on the owner's own screen, which they asked not to happen. */
import { useState } from 'react'
import { InfoTip } from './InfoTip'
import { Modal } from './Modal'
import { apiPost } from '../api'
import { BTN, SECTION_LABEL, SIDEBAR_ROW } from '../ui'
import type { ClaudeStatus } from '../types'

interface Props {
  claude: ClaudeStatus
  /** Saves this machine's own key. Returns whether it took. */
  onSaveKey: (key: string) => Promise<boolean>
  /** Whether this machine may use Claude at all — the switch asked for in as many words:
   *  "i also want there to be an on and off button for clause because some people might not
   *  want to spend their credits on every automated run." Off hides the Claude page and stops
   *  anything asking Claude anything. */
  enabled: boolean
  setEnabled: (on: boolean) => void
}

export function ClaudeRow({ claude, onSaveKey, enabled, setEnabled }: Props) {
  const [open, setOpen] = useState(false)
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)

  // WHAT THE LAST PRESS OF "TEST CONNECTION" FOUND. Held here rather than pushed into the
  // polled status because it is an answer to something the person just did: it must appear the
  // moment it lands, and it must be able to say "testing…" while it is waiting, which a value
  // that only refreshes on the next poll cannot.
  const [testing, setTesting] = useState(false)
  const [tested, setTested] = useState<{ ok: boolean; detail?: string } | null>(null)

  const testConnection = async () => {
    setTesting(true)
    setTested(null)
    try {
      const r = await apiPost<{ ok: boolean; detail?: string }>('/api/claude-test', {}, undefined)
      // An endpoint that could not be reached is not a Claude failure — say that, rather than
      // reporting it as "Claude cannot answer" and sending somebody after the wrong thing
      // again, which is the exact mistake this whole change exists to undo.
      setTested(r ? { ok: !!r.ok, detail: r.detail }
                  : { ok: false, detail: 'The app could not run the test on this machine.' })
    } finally {
      setTesting(false)
    }
  }

  const save = async () => {
    setBusy(true)
    try {
      await onSaveKey(key)
    } finally {
      setBusy(false)
      // ALWAYS CLEARED. The field cannot be pre-filled with a secret the server will not return,
      // so leaving the typed key on screen invites somebody to save it again by accident — and a
      // blank save is deliberately a no-op for exactly that reason.
      setKey('')
      setOpen(false)
    }
  }

  // FOUR STATES, AND THE FOURTH IS THE ONE THAT MATTERS. "Connected" used to mean only that
  // the `claude` command line exists on this machine — so somebody who installed Claude Code
  // and never signed in got a green light from something that cannot answer. A status that is
  // wrong in the reassuring direction is worse than none, so a route that has never actually
  // been used says "Found" and waits for a run to prove it, and one that failed says so.
  const failed = claude.last === 'failed'
  const proven = claude.last === 'ok'
  const dot = !claude.available ? 'bg-muted'
    : failed ? 'bg-warn'
    : proven ? 'bg-ok'
    : 'bg-accent'
  const word = !claude.available ? 'Not connected'
    : failed ? 'Check sign-in'
    : proven ? 'Connected'
    : (claude.route === 'cli' ? 'Found' : 'Key saved')

  return (
    <>
      {/* tip-row: anchors the tip bubble to the ROW. Without it the bubble grows leftward from
          mid-row and is clipped by the sidebar's left edge — the same fix the Slack row needed. */}
      <div className={SIDEBAR_ROW}>
        <span className={SECTION_LABEL}>Claude</span>
        <InfoTip
          className="info-tip--anchor-row"
          // LEADS WITH THE STATE, because the row no longer has space to print it beside the
          // switch. Without this the state would exist only as a colour and an aria-label.
          tip={`${word} — ${claude.detail || 'Claude reads a finished run and writes up the failures that look like the website’s.'}`}
        />
        <div className="flex-1" />
        {/* THE STATUS IS THE BUTTON that opens setup — and when the switch is there, it is the
            DOT alone. Measured, after the row was reported clipped: the sidebar gives this row
            200px, and the label, the tip, the word and an Off/On pair need 216. The longest word
            ("Check sign-in") needs 236. There is no trimming of padding that fits all four; one
            of them has to go.
            The word is the one that can, because it has somewhere else to be — the tip beside
            the label leads with it, and the button's own aria-label carries it, so it is still
            read out and still one hover away. What cannot move is the switch that was asked for
            or the label saying what the row is.
            When there is nothing connected there is no switch, so the word stays: that is the
            case where it matters most and there is room for it. */}
        <button
          type="button"
          onClick={() => setOpen(true)}
          // AND IT SAYS SO ON HOVER. Reported with an arrow pointing at the dot: "there is no
          // hover over speech bubble telling you what this is and that its clickable". Fair —
          // when the word moved out of the row to make space for the switch, the only thing left
          // was a coloured dot with an aria-label, which a sighted person never hears. The state
          // and the fact that it opens something both belong here, in the same bubble every
          // other control in this app uses.
          className="hover-tip hover-tip--below flex shrink-0 cursor-pointer items-center gap-1 whitespace-nowrap rounded-tight px-1 text-ui-2xs font-semibold text-secondary transition-colors duration-150 hover:text-primary"
          data-tip={`${word} — ${claude.detail} Click to open Claude setup.`}
          // Not colour alone: the tip and the button's own name both state it, so it reads the
          // same to somebody who cannot tell the two greens apart.
          aria-label={`Claude: ${word}. Open Claude setup`}
        >
          <span className={`h-1.5 w-1.5 rounded-full ${dot}`} aria-hidden="true" />
          {claude.available ? '' : word}
        </button>
        {claude.available ? (
          <div className="flex shrink-0 gap-1">
            {(['Off', 'On'] as const).map(w => {
              const active = (w === 'On') === enabled
              return (
                <button
                  key={w}
                  type="button"
                  onClick={() => setEnabled(w === 'On')}
                  className={`btn-no-scale-press cursor-pointer rounded-tight border px-1.5 py-hair text-ui-2xs font-semibold transition-colors duration-150 ${
                    active
                      ? 'border-line-accent bg-accent-dim text-accent'
                      : 'border-line-strong bg-card text-secondary hover:border-line-accent hover:text-primary'
                  }`}
                >{w}</button>
              )
            })}
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setOpen(true)}
            // NOWRAP AND ONE WORD. "Add key" wrapped onto two lines, which made the row taller
            // than the Slack row beside it and ate the space the Status Key needs.
            className="btn-no-scale-press shrink-0 cursor-pointer whitespace-nowrap rounded-tight border border-line-strong bg-card px-2 py-hair text-ui-2xs font-semibold text-secondary transition-colors duration-150 hover:border-line-accent hover:text-primary"
          >
            Key
          </button>
        )}
      </div>

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="Connect Claude"
        actions={
          <div className="grid grid-cols-2 gap-2">
            <button type="button" className={BTN.default} onClick={() => setOpen(false)}>
              Cancel
            </button>
            <button
              type="button"
              className={BTN.primary}
              onClick={save}
              disabled={busy || !key.trim()}
            >
              {busy ? 'Saving…' : 'Save key'}
            </button>
          </div>
        }
      >
        <div className="flex flex-col gap-3 text-ui-sm text-secondary">
          {/* REWORDED once the write-up's real shape settled. The first version described a
              vague "reading of the failures", which was true of nothing in particular. What
              the file actually contains is two lists and a ticket per website bug, and a
              teammate deciding whether to connect anything should be told that. */}
          <p>
            Every run ends by writing a text file: <b>two lists</b> — what failed because of
            the app, and what failed because of the website — and then each website bug
            written up as a QA ticket you can paste straight into your tracker, with a short
            screen recording of it failing.
          </p>
          <p>
            Claude does the two parts a rule cannot: it says <i>why</i> a failure looks like
            the website&rsquo;s, and it writes the ticket in plain words. Without it you still
            get both lists and the tickets &mdash; produced by the app&rsquo;s own rules, just
            plainer.
          </p>
          {claude.route === 'cli' ? (
            /* IT USED TO ASSERT "installed and signed in" WHATEVER THE STATE WAS — while the
               row two inches away said it could not answer and told them to go and sign in.
               One of the two was always wrong. The status line is the one that knows. */
            <p className={failed ? 'text-warn' : 'text-primary'}>
              {failed
                ? claude.detail
                : `This machine has Claude Code installed, so the app uses that. Nothing to
                   enter, nothing extra to pay for, and no key is stored here.`}
            </p>
          ) : claude.route === 'api' ? (
            <p className="text-primary">
              This machine is using a saved Anthropic key. Replace it below if it needs
              changing.
            </p>
          ) : (
            <p>Two ways to connect, and the first costs nothing extra:</p>
          )}

          {/* THE TWO THINGS A PERSON LOOKING AT A RED LIGHT ACTUALLY WANTS.
              Asked for directly: "isnt there a way we can add a sign in button that brings you
              to the correct url or screen or whatever for wenever this happens again?"

              Test connection is the one that matters most often, and it did not exist at all:
              whether Claude works was only ever discovered when a RUN finished, so one ask that
              ran past its clock left the sidebar saying "could not answer last time" for days —
              beside advice to go and sign in, when the sign-in was fine the whole time. There
              was no way to ask "is that still true".

              Sign in is second because it is the rarer cause. There is no URL to send anybody
              to — Claude Code authenticates through its own command line, which opens the
              browser itself — so the button opens a terminal already running `claude`. */}
          {claude.route === 'cli' && (
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  className={`${BTN.default} px-3`}
                  onClick={testConnection}
                  disabled={testing}
                >
                  {testing ? 'Testing…' : 'Test connection'}
                </button>
                <button
                  type="button"
                  className={`${BTN.default} px-3`}
                  onClick={() => apiPost('/api/claude-sign-in', {}, undefined)}
                >
                  Sign in
                </button>
              </div>
              {testing && (
                <p className="text-ui-2xs text-muted">
                  Asking Claude one short question. This takes a few seconds.
                </p>
              )}
              {tested && (
                <p className={`text-ui-2xs ${tested.ok ? 'text-ok' : 'text-warn'}`}>
                  {tested.ok
                    ? 'Claude answered — the connection works.'
                    : tested.detail || 'Claude still could not answer.'}
                </p>
              )}
              <p className="text-ui-2xs text-muted">
                Sign in opens a terminal running <code>claude</code>; sign in there, then press
                Test connection. Claude Code has no sign-in web page &mdash; it opens your
                browser itself when it needs to.
              </p>
            </div>
          )}

          <ul className="ml-4 list-disc">
            <li>
              Install Claude Code and sign in with your own Claude account, then reopen this
              app &mdash; it will find it.
            </li>
            <li>
              Or paste an Anthropic API key below. That is billed per use and is a separate
              thing from a Claude subscription.
            </li>
          </ul>
          <label className="flex flex-col gap-1">
            <span className={SECTION_LABEL}>Anthropic API key</span>
            <input
              type="password"
              value={key}
              onChange={e => setKey(e.target.value)}
              placeholder={claude.key_saved ? 'A key is saved — type to replace it' : 'sk-ant-…'}
              className="w-full rounded-control border border-line-strong bg-input px-2.5 py-1.5 font-mono text-ui-sm text-primary"
              autoComplete="off"
              spellCheck={false}
            />
          </label>
          <p className="text-ui-2xs text-muted">
            Stored on this machine only. It is never committed, never included in the installer,
            and no part of the app will show it back to you &mdash; the setup can overwrite it,
            never read it. Leaving the box empty and saving changes nothing.
          </p>
        </div>
      </Modal>
    </>
  )
}
