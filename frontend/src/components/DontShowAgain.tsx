interface Props {
  checked: boolean
  onChange: (checked: boolean) => void
}

/** The "Don't show this again" row for a confirmation dialog.
 *
 *  A <label> wrapping the input on purpose, so the words are part of the hit target
 *  — a 13px box alone is a fiddly thing to hit. `btn-no-scale-press` opts the row
 *  out of the app's press-shrink effect: on a wide target that shrink moves the
 *  element out from under a stationary cursor between mousedown and mouseup, and the
 *  click is then never delivered. That has already cost this codebase a round of
 *  "these buttons don't work" bug reports. */
export function DontShowAgain({ checked, onChange }: Props) {
  return (
    <label className="btn-no-scale-press flex cursor-pointer items-center gap-2 rounded-control border border-line-strong bg-card/50 px-2.5 py-2 text-ui-xs text-secondary select-none hover:border-line-accent">
      <input
        type="checkbox"
        checked={checked}
        onChange={e => onChange(e.target.checked)}
        className="h-[13px] w-[13px] flex-shrink-0 cursor-pointer accent-accent"
      />
      <span>Don't show this again</span>
    </label>
  )
}
