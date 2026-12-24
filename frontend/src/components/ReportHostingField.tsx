import { useState } from 'react'
import type { ReportHostingStatus } from '../types'
import { InfoTip } from './InfoTip'
import { StatusDot } from './StatusDot'
import { FIELD_LABEL } from '../ui'

/** Where the GitHub token for report download links gets pasted.
 *
 *  THE FEATURE, in the owner's words after two rounds of the wrong one being offered: "i want
 *  to auto upload it somewhere that can be downloaded from a hyperlink that is placed in the
 *  Slack message." The app uploads each run's LOG and FAILURES files to a GitHub repo of the
 *  team's own and writes real download links into the report — this field is the one-time
 *  setup for that.
 *
 *  ITS OWN COMPONENT, not more lines in SlackSetupModal: the dialog crossed the large-file
 *  ratchet the day this section was written inline, which is precisely the pressure that
 *  ratchet exists to apply. It lives inside that dialog because the links appear in the Slack
 *  message — one place to set up everything the report does.
 *
 *  THE TOKEN IS WRITE-ONLY, like every secret in this app: saved with a blank field keeps the
 *  stored one, nothing ever returns it, and the status line is how "it is saved" is said.
 */

interface Props {
  reportHosting: ReportHostingStatus
  onSaveHosting: (githubToken: string, repo: string) => Promise<{ configured?: boolean; error?: string }>
  /** The dialog's own input styling, passed in so the two fields cannot drift apart. */
  inputCls: string
}

export function ReportHostingField({ reportHosting, onSaveHosting, inputCls }: Props) {
  const [ghToken, setGhToken] = useState('')
  const [ghSaved, setGhSaved] = useState(false)

  return (
    <div className="rounded-control border border-line-strong bg-card px-2.5 py-2">
      <div className="mb-1 flex items-center gap-1">
        <span className={FIELD_LABEL.replace('mb-1 block', 'block')}>Report download links</span>
        <InfoTip tip="With this set, every Slack report carries download links to its full run log and failure write-up. The app uploads both files to a GitHub repo of your own and links them — nothing extra to click at run time. Paste a GitHub token that can write to one repo (github.com → Settings → Developer settings → Personal access tokens; give it Contents read and write). The repo is created for you if it doesn't exist." />
        <StatusDot
          className="ml-auto"
          color={reportHosting.configured ? 'var(--color-ok)' : 'var(--color-muted)'}
        />
        <span className="text-ui-2xs text-muted">
          {reportHosting.configured
            ? (reportHosting.repo ? `linking via ${reportHosting.repo}` : 'connected')
            : 'not set up'}
        </span>
      </div>
      <div className="flex gap-2">
        <input
          className={`${inputCls} font-mono`}
          type="password"
          value={ghToken}
          onChange={e => { setGhToken(e.target.value); setGhSaved(false) }}
          placeholder={reportHosting.configured
            ? 'Saved — paste a new token to replace it'
            : 'github_pat_… or ghp_…'}
          autoComplete="off"
          spellCheck={false}
        />
        <button
          type="button"
          disabled={ghToken.trim().length === 0}
          onClick={async () => {
            const res = await onSaveHosting(ghToken.trim(), '')
            if (!res.error) { setGhSaved(true); setGhToken('') }
          }}
          className={`shrink-0 rounded-control border px-3 text-ui-xs font-semibold transition-colors duration-150 ${
            ghToken.trim().length > 0
              ? 'cursor-pointer border-line-accent bg-accent-dim text-accent'
              : 'cursor-not-allowed border-line text-disabled'
          }`}
        >
          {ghSaved ? 'Saved' : 'Save'}
        </button>
      </div>
    </div>
  )
}
