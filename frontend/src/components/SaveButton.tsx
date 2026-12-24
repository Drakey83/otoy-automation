/** A small "save this to a file" button that confirms for a moment afterwards - or says it failed.
 *
 *  WHY IT EXISTS: there are two of them side by side in the run-log footer — the run log
 *  itself, and the failure write-up — and they were the same twenty lines of markup twice.
 *  The size ratchet caught the second copy going in, which is what that ratchet is for: the
 *  answer to a file crossing its budget is to find the duplication, not to raise the number.
 *
 *  THE CONFIRMATION IS THE POINT. A browser gives no visible cue inside the app shell when a
 *  download starts, so without this a press looks like nothing happened and people press it
 *  again. Each button owns its OWN flag — two buttons sharing one would both light up when
 *  either was pressed, which tells you something saved and not which. */
import { useState } from 'react'
import { DISABLED } from '../ui'

type Props = {
  /** Does the saving. May be async — the confirmation waits for it to settle. */
  onSave: () => void | Promise<void>
  /** The word on the button when idle. "Log", "Failures". */
  label: string
  /** Hover text: say what the file IS, and that it is a .txt. */
  tip: string
  ariaLabel: string
  disabled?: boolean
}

export function SaveButton({ onSave, label, tip, ariaLabel, disabled }: Props) {
  const [shown, setShown] = useState<'idle' | 'saved' | 'failed'>('idle')

  const press = async () => {
    // A FAILURE IS SAID, NOT SWALLOWED. This returned quietly when onSave threw, and the failure
    // write-up's own fetch swallowed everything before it got here - so the button said Saved
    // over a download that never happened, in an app whose purpose is that breakage fails
    // loudly. The cue is as brief as the Saved one and in the warning colour; nothing is thrown
    // at the run itself (C20).
    let next: 'saved' | 'failed' = 'saved'
    try {
      await onSave()
    } catch {
      next = 'failed'
    }
    setShown(next)
    setTimeout(() => setShown('idle'), 1800)
  }

  return (
    <button
      type="button"
      onClick={press}
      disabled={disabled}
      data-tip={tip}
      aria-label={ariaLabel}
      className={`hover-tip flex items-center gap-1 rounded-tight border px-1.5 py-0.5 text-ui-2xs font-semibold uppercase tracking-label transition-colors ${DISABLED} ${
        shown === 'saved'
          ? 'border-ok/50 bg-ok/15 text-ok'
          : shown === 'failed'
            ? 'border-warn/50 bg-warn/15 text-warn'
            : 'border-line-strong bg-card text-muted hover:border-line-accent hover:text-primary'
      }`}
    >
      {shown === 'saved' ? (
        <>
          <svg viewBox="0 0 24 24" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="m5 12 5 5L20 7" />
          </svg>
          Saved
        </>
      ) : shown === 'failed' ? (
        <>
          <svg viewBox="0 0 24 24" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M18 6 6 18" /><path d="m6 6 12 12" />
          </svg>
          Failed
        </>
      ) : (
        <>
          <svg viewBox="0 0 24 24" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M12 3v12" /><path d="m7 11 5 5 5-5" /><path d="M5 21h14" />
          </svg>
          {label}
        </>
      )}
    </button>
  )
}
