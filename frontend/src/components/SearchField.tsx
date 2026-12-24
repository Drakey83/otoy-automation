import { useRef } from 'react'
import { useShortcuts } from '../hooks/useShortcuts'

interface Props {
  value: string
  onChange: (v: string) => void
  /** What a screen reader announces. NOT optional — see below. */
  label: string
  placeholder: string
  /** Longer explanation, revealed on hover and on focus. */
  tip?: string
  /** Whether `/` from anywhere in the app puts focus here. At most one field should say yes. */
  focusOnSlash?: boolean
  className?: string
}

/** The app's two search boxes, which were two hand-written boxes that had drifted apart.
 *
 *  WHY IT TAKES A `label` RATHER THAN DEFAULTING TO THE PLACEHOLDER. Both boxes used to be
 *  labelled by their placeholder alone, and a placeholder vanishes the moment you type — so the
 *  field's name disappeared exactly when you might want to check what you were typing into. The
 *  parameter is required so the next search box cannot repeat that by omission.
 *
 *  The magnifier is part of the component rather than a prop: the catalogue's box had one and the
 *  add-to-queue box did not, which is drift rather than a decision — they do the same job in the
 *  same app. It is `aria-hidden`, being decoration that the label already covers.
 *
 *  THE `/` BINDING LIVES HERE, with the ref it needs, rather than in whichever page happens to
 *  own the state. A page that wants the shortcut says so in one word and cannot get the wiring
 *  half-right; and there is no ref to thread down through a page to an input three levels in. */
export function SearchField({
  value, onChange, label, placeholder, tip, focusOnSlash = false, className = '',
}: Props) {
  const input = useRef<HTMLInputElement>(null)
  useShortcuts(focusOnSlash ? { onFocusSearch: () => input.current?.focus() } : {})

  return (
    <div className={`hover-tip hover-tip--below relative ${className}`} data-tip={tip}>
      {/* THE GLYPH AND THE TEXT'S CLEARANCE COME FROM ONE PAIR OF TOKENS, and the clearance
          lives in the stylesheet rather than here. A `pl-[26px]` utility on this input is
          silently discarded: the base rule for inputs is `input:not([type="range"])`, which
          outscores any single class, so the field asked for 26px, got 10px, and the magnifier
          sat on the first letter of the placeholder — in both search boxes, since they are
          this one component. See --search-icon-clear in index.css. */}
      <span
        aria-hidden
        className="pointer-events-none absolute top-1/2 -translate-y-1/2 text-ui-sm text-muted"
        style={{ left: 'var(--search-icon-x)' }}
      >⌕</span>
      <input
        ref={input}
        type="text"
        aria-label={label}
        placeholder={placeholder}
        value={value}
        onChange={e => onChange(e.target.value)}
        className="search-field-input w-full"
      />
    </div>
  )
}
