import { useState, useRef, useEffect } from 'react'
import { useEscapeToClose } from '../hooks/useEscapeToClose'

interface Props {
  mainLabel: string
  runningLabel?: string
  running?: boolean
  onMainClick: () => void
  dropdownLabel: string
  onDropdownClick: () => void
  /** Hide the caret + dropdown entirely (e.g. a Dev-only action while on
   *  another environment) instead of letting it open and then fail. */
  showDropdown?: boolean
}

/** "Update New Models" + caret → destructive "Update All Models" dropdown item.
 *
 *  THE MOST DESTRUCTIVE ACTION IN THE APP SAT BEHIND THE LEAST ACCESSIBLE WIDGET IN IT.
 *  Five separate problems, each small, and together they made a re-scan of the entire
 *  catalogue reachable by accident and unreachable on purpose:
 *
 *   - The caret's whole accessible name was "▾". A screen reader announced a punctuation
 *     mark; nothing said what opening it would offer.
 *   - No `aria-haspopup`, no `aria-expanded`, no role on the panel — so nothing announced
 *     that a menu existed, or whether it was open.
 *   - Escape did nothing. The only way to dismiss it was a click elsewhere, and closing on a
 *     document CLICK rather than pointerdown meant a press that started inside and ended
 *     outside behaved differently from one that did the reverse.
 *   - Focus was never returned. Opening with the keyboard and closing left focus on nothing,
 *     which drops a keyboard user at the top of the document.
 *   - `disabled={running}` was on the main half ONLY. So during the very discovery run this
 *     conflicts with, the safe button was correctly disabled and the nuclear one beside it
 *     stayed live. That is the opposite of the intended protection and it is the reason this
 *     is a defect rather than a polish item.
 */
export function SplitButton({ mainLabel, runningLabel = 'Running in new window…', running, onMainClick, dropdownLabel, onDropdownClick, showDropdown = true }: Props) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const caret = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const firstItem = useRef<HTMLButtonElement>(null)

  // Escape closes this and nothing under it — the same one stack every other layer uses, so a
  // menu opened inside a dialog cannot close the dialog out from under itself.
  useEscapeToClose(open, () => { setOpen(false); caret.current?.focus() }, () => panel.current)

  // POINTERDOWN, not click. A press that begins inside the menu and finishes outside it used to
  // count as "outside" and dismiss the menu mid-interaction.
  useEffect(() => {
    if (!open) return
    const close = (e: PointerEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('pointerdown', close)
    return () => document.removeEventListener('pointerdown', close)
  }, [open])

  // Opening a menu puts focus on its first item; that is what makes it operable from the
  // keyboard at all, and it is what makes returning focus on close meaningful.
  useEffect(() => { if (open) firstItem.current?.focus() }, [open])

  return (
    <div ref={ref} className="relative ml-auto flex">
      <button
        type="button"
        onClick={onMainClick}
        disabled={running}
        className={`border border-line-accent bg-accent-dim px-3.5 py-1.5 text-ui-xs font-bold text-accent ${showDropdown ? 'rounded-l-control' : 'rounded-control'} ${running ? 'cursor-default text-disabled' : 'sheen cursor-pointer hover:shadow-[var(--shadow-glow)]'}`}
      >{running ? runningLabel : mainLabel}</button>
      {showDropdown && (
        <button
          ref={caret}
          type="button"
          onClick={() => setOpen(v => !v)}
          disabled={running}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label={`More actions for ${mainLabel}`}
          className={`rounded-r-control border border-l-0 border-line-accent bg-accent-dim px-2 text-ui-xs text-accent ${running ? 'cursor-default text-disabled' : 'cursor-pointer'}`}
        >▾</button>
      )}
      {open && showDropdown && (
        <div
          ref={panel}
          role="menu"
          aria-label={`More actions for ${mainLabel}`}
          className="absolute top-[calc(100%+6px)] right-0 z-30 min-w-[190px] rounded-panel border border-line-strong bg-panel p-1 shadow-panel backdrop-blur-xl [animation:dropIn_0.2s_var(--ease-smooth)]"
        >
          <button
            ref={firstItem}
            type="button"
            role="menuitem"
            onClick={() => { setOpen(false); caret.current?.focus(); onDropdownClick() }}
            className="flex w-full items-center gap-1.5 rounded-control px-2.5 py-2 text-left text-ui-xs font-semibold text-err hover:bg-err/12"
          >⚠ {dropdownLabel}</button>
        </div>
      )}
    </div>
  )
}
