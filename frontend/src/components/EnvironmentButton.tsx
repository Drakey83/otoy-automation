interface Props {
  label: string
  isActive: boolean
  disabled: boolean
  isEditing: boolean
  onSelect: () => void
  onToggleEdit: () => void
}

/** One environment's button — a split button (left = select, right chevron =
 *  toggle the inline edit panel rendered by the parent EnvironmentSelector
 *  right after this component, in normal document flow). The edit FORM
 *  itself lives in EnvironmentEditPanel.tsx, not here — this component only
 *  owns the button pair, so the parent can slot the panel in wherever it
 *  needs to (2026-07-10 redesign: inline-in-sidebar instead of a floating
 *  popover, per user request).
 *
 *  Active: highlighted with a smooth transition (Apple-style ease, not an
 *  abrupt snap). Inactive: muted but still fully clickable — kept a hover
 *  brighten so it doesn't read as disabled (muted ≠ disabled). */
export function EnvironmentButton({ label, isActive, disabled, isEditing, onSelect, onToggleEdit }: Props) {
  return (
    // w-full + flex-1 on the label button (below) — each of the 3 stacked rows
    // (Dev/Beta-Prod/Production) now stretches to the SAME total width and
    // centers its text, instead of sizing to its own label length ("Development"
    // vs "Beta-Prod" vs "Production" previously rendered 3 different widths,
    // which read as visually inconsistent — user feedback 2026-07-10).
    <div className="relative flex w-full">
      {/* All three same size (2026-07-10 — simplified back from the
          prominent-active/compact-inactive accordion experiment); isActive
          only changes color/glow, not size. */}
      <button
        type="button"
        onClick={onSelect}
        disabled={disabled}
        data-tip={disabled ? 'Switching is disabled while a run or discovery is active' : undefined}
        className={`hover-tip flex-1 rounded-l-control border px-3 py-1.5 text-center text-ui-xs font-semibold transition-all duration-300 [transition-timing-function:var(--ease-spring)] ${
          isActive
            ? 'border-line-accent bg-accent-dim text-accent shadow-[var(--shadow-glow)]'
            : 'border-line-strong bg-card text-muted hover:text-secondary'
        } ${disabled ? 'cursor-not-allowed hover:text-disabled' : 'cursor-pointer'}`}
      >{label}</button>
      {/* NOT DISABLED WITH THE ROW (2026-09-11). Switching environments mid-run is refused for
          good reason, and this button used to be refused along with it — so the one panel that
          holds the site login was unreachable during a run, which is the exact moment a refused
          login has to be replaced. The run is parked, the person has the new password, and the
          app said no. Switching is still blocked; opening the panel is not, and the URL inside
          it carries its own guard. */}
      <button
        type="button"
        onClick={onToggleEdit}
        aria-label="Edit this environment's address and login"
        data-tip="Address and login"
        className={`hover-tip rounded-r-control border border-l-0 px-1.5 text-ui-2xs transition-all duration-300 [transition-timing-function:var(--ease-spring)] ${
          isActive ? 'border-line-accent bg-accent-dim text-accent' : 'border-line-strong bg-card text-disabled hover:text-secondary'
        } cursor-pointer ${isEditing ? 'opacity-100' : ''}`}
      >▾</button>
    </div>
  )
}
