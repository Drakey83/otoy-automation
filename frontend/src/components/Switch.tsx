interface Props {
  /** The state the switch is IN, which is also what `aria-pressed` reports. */
  on: boolean
  onToggle: () => void
  /** Announced name. Required — a switch whose only child is a knob has no text to fall back on. */
  label: string
  /** Hover text. Defaults to the label, which is right for most switches. */
  tip?: string
}

/** The one sliding switch. Two existed, byte-for-byte identical in every pixel.
 *
 *  Both the theme switch and the animations switch declared `h-[27px] w-[54px]`, a knob of
 *  `h-[21px] w-[21px]`, and a travel of `translateX(27px)` — six raw dimensions written out
 *  twice, in two files, with no way to change one without knowing about the other. They sit
 *  side by side in the same pill, so any drift between them would be visible at a glance and
 *  yet impossible to prevent.
 *
 *  The geometry is a set: 54 wide holds a 21 knob with 2px of clearance at each end, and 27 of
 *  travel is exactly what carries it from one end to the other. Changing any one of them without
 *  the others gives a knob that overhangs or stops short — which is the argument for one
 *  definition rather than a comment asking people to keep two in step.
 *
 *  WHY translateX AND NOT `left`. A `left` transition runs on the main thread and stutters
 *  against the whole-app style recalculation the theme swap fires at the same instant.
 *  translateX is composited. It is written as an arbitrary `[transform:…]` property rather than
 *  `translate-x-*` because v4 maps that utility to the separate `translate` property, which
 *  `transition: transform` does not animate.
 */
export function Switch({ on, onToggle, label, tip }: Props) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-label={label}
      aria-pressed={on}
      data-tip={tip ?? label}
      className={`hover-tip relative h-switch w-switch rounded-full border transition-colors ${
        on ? 'border-line-accent bg-accent-dim' : 'border-line-strong bg-input'
      }`}
    >
      <span
        className={`absolute left-0.5 top-0.5 h-switch-knob w-switch-knob rounded-full bg-white shadow-md will-change-transform [transition:transform_0.3s_var(--ease-spring)] ${
          on ? '[transform:translateX(var(--switch-travel))]' : '[transform:translateX(0px)]'
        }`}
      />
    </button>
  )
}
