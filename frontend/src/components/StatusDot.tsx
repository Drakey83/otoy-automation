/** The 7px state dot that sits at the head of a status row.
 *
 *  ONE OWNER FOR THE GEOMETRY. This exact span — a 7px dot (h-cozy w-cozy, the ladder's step) with a
 *  state colour — was typed out in four places (the Slack dialog twice, the calendar's Slack
 *  row, the schedule form's active row), which is four chances for the fifth one to come out
 *  6px. The dimension-literal ratchet counts every one; owning it here counts it once.
 *
 *  The COLOUR stays at the call site, deliberately: what the dot means is the caller's
 *  knowledge — green/grey is "connected or not", but the calendar's Slack row is green/RED
 *  because an unheard scheduled run is a failure mode, not an absence. A component that baked
 *  in "off is grey" would quietly argue with that decision.
 */

interface Props {
  /** A CSS colour — almost always `var(--color-ok)`, `var(--color-muted)` or
   *  `var(--color-err)`. */
  color: string
  className?: string
}

export function StatusDot({ color, className = '' }: Props) {
  return (
    <span
      aria-hidden="true"
      className={`h-cozy w-cozy shrink-0 rounded-full ${className}`}
      style={{ background: color }}
    />
  )
}
