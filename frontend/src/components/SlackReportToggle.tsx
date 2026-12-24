import { useState } from 'react'
import { InfoTip } from './InfoTip'
import { Modal } from './Modal'
import { DontShowAgain } from './DontShowAgain'
import { useWarningOptOut } from '../hooks/useWarningOptOut'
import { BTN, SECTION_LABEL, SIDEBAR_ROW } from '../ui'

interface Props {
  enabled: boolean
  setEnabled: (enabled: boolean) => void
  /** Whether Slack credentials exist on this machine. Without them the switch
   *  can still be armed, but nothing can post, so say so rather than letting the
   *  user wait for a message that will never arrive. */
  slackConfigured: boolean
  /** Opens Slack setup. The warning below is useless without a way to act on it, and setup
   *  lives in the calendar's Slack row — not somewhere you would look from here. */
  onOpenSlackSetup: () => void
}

/**
 * Arms the CURRENT run to post its results to Slack. Scheduled runs always
 * report; this is only for runs started by hand.
 *
 * One line rather than the two-row card EditVerificationToggle uses, on purpose:
 * the sidebar's fit is measured and tight (see useSidebarDensity), and a second
 * full-height card here would push the Status Key into its compact form on the
 * user's own screen — which they explicitly asked not to happen.
 */
export function SlackReportToggle({ enabled, setEnabled, slackConfigured, onOpenSlackSetup }: Props) {
  const { hidden: warningHidden, hideFromNowOn } = useWarningOptOut('slackManualReportHideWarning')
  const [warnOpen, setWarnOpen] = useState(false)
  const [dontAsk, setDontAsk] = useState(false)

  const requestOn = () => {
    if (enabled) return
    if (warningHidden) { setEnabled(true); return }
    setDontAsk(false)          // never carry a previous session's tick into a new one
    setWarnOpen(true)
  }
  const confirmOn = () => {
    if (dontAsk) hideFromNowOn()
    setEnabled(true)
    setWarnOpen(false)
  }

  const base = 'btn-no-scale-press rounded-tight border px-2 py-hair text-center text-ui-2xs font-semibold transition-colors duration-150 cursor-pointer'
  const active = 'border-line-accent bg-accent-dim text-accent'
  const idle = 'border-line-strong bg-card text-secondary hover:border-line-accent hover:text-primary'

  return (
    <>
      {/* tip-row: the Off/On pair holds the right edge, so this row's InfoTip
          can't sit there. Without anchoring the bubble to the ROW it grows leftward
          from mid-row and is clipped by the sidebar's left edge. */}
      <div className={SIDEBAR_ROW}>
        {/* ONE WORD, LIKE THE CLAUDE ROW BESIDE IT. "Send to Slack" needed 94px in a box
            that gives it 84, so it wrapped onto two lines and this row stood taller than its
            neighbour — the pair reads as broken, which is what "the spacing looks awful since
            the text got bigger" is pointing at. The two rows are the same shape now, and what
            the switch DOES is in the tip beside it, where the longer sentence belongs. */}
        <span className={SECTION_LABEL}>
          Slack
        </span>
        <InfoTip
          className="info-tip--anchor-row"
          tip={
            slackConfigured
              ? "Posts THIS run's results to Slack when it finishes — pass/fail counts plus any failures and their error messages. It switches itself back off afterwards, so each run is a deliberate choice. Scheduled runs always report and aren't affected by this."
              : "Slack isn't set up on this computer yet, so nothing can post. Open the calendar and use the Slack row to enter your bot token and channel ID first. Scheduled runs always report once it's connected."
          }
        />
        <div className="ml-auto flex shrink-0 gap-1">
          <button
            type="button"
            onClick={() => enabled && setEnabled(false)}
            className={`${base} ${!enabled ? active : idle}`}
          >
            Off
          </button>
          <button
            type="button"
            onClick={requestOn}
            className={`${base} ${enabled ? active : idle}`}
          >
            On
          </button>
        </div>
      </div>

      <Modal
        open={warnOpen}
        onClose={() => setWarnOpen(false)}
        icon="💬"
        title="This posts one run, then switches off"
        width={420}
        actions={
          <div className="flex flex-col gap-2">
            <DontShowAgain checked={dontAsk} onChange={setDontAsk} />
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setWarnOpen(false)}
                className={`flex-1 ${BTN.default}`}
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={confirmOn}
                className={`flex-1 ${BTN.primary}`}
              >
                Got it — turn it on
              </button>
            </div>
          </div>
        }
      >
        <div className="text-ui-sm leading-relaxed text-secondary">
          When this run finishes, its results get posted to your Slack channel — the pass/fail
          counts, and any failures with their real error messages.
        </div>
        <div className="text-ui-sm leading-relaxed text-secondary">
          Then the switch <b className="text-primary">turns itself back off</b>. That's deliberate:
          it means a quick test can never quietly end up in the team channel weeks later because
          someone left it on. Flip it on again whenever you want the next run reported.
        </div>
        {!slackConfigured && (
          <div className="rounded-control px-3 py-2 text-ui-xs leading-relaxed font-semibold"
               style={{ color: 'var(--color-err)',
                        border: '1px solid color-mix(in srgb, var(--color-err) 45%, transparent)',
                        background: 'color-mix(in srgb, var(--color-err) 12%, transparent)' }}>
            Slack isn't set up on this computer, so nothing will actually post.{' '}
            <button
              type="button"
              onClick={() => { setWarnOpen(false); onOpenSlackSetup() }}
              className="cursor-pointer font-bold underline decoration-dotted"
              style={{ color: 'var(--color-err)' }}
            >Set up Slack now</button>
          </div>
        )}
        <div className="text-ui-xs leading-relaxed text-muted">
          Scheduled runs always post a report on their own — this switch doesn't change that.
        </div>
      </Modal>
    </>
  )
}
