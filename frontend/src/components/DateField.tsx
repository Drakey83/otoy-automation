import { useEffect, useMemo, useRef, useState } from 'react'
import { GRID_LABEL } from '../ui'
import { useEscapeToClose } from '../hooks/useEscapeToClose'
import { usePopoverKeyboard } from '../hooks/usePopoverKeyboard'
import { createPortal } from 'react-dom'
import { monthGrid, toDateKey } from '../utils/scheduleTime'
import { MONTHS, parseTypedDate } from '../utils/parseTyped'

// The weekday header — display only, so it stays with the thing that draws it.
const DOW = ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa']

interface Props {
  /** YYYY-MM-DD, or '' for empty. */
  value: string
  onChange: (value: string) => void
  id?: string
  className?: string
}

/** Themed date picker, replacing `<input type="date">`.
 *
 *  A native date input opens the BROWSER's own popup, which is drawn by the engine and
 *  cannot be styled at all — it arrived as a white card with system-blue text in the
 *  middle of a dark glass dialog. Same reason the Quick Groups dropdown was replaced
 *  with a custom one. This shares monthGrid/toDateKey with the sidebar calendar, so the
 *  grid maths and the week layout can't drift between the two.
 *
 *  Portaled, because the panel has to escape the modal's own clipping and stacking.
 */
export function DateField({ value, onChange, id, className = '' }: Props) {
  const [open, setOpen] = useState(false)
  const btnRef = useRef<HTMLButtonElement | null>(null)
  const panelRef = useRef<HTMLDivElement | null>(null)
  const [box, setBox] = useState<{ left: number; top: number } | null>(null)

  const selected = useMemo(() => {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || '')
    return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null
  }, [value])
  const [view, setView] = useState<Date>(() => selected ?? new Date())
  // WHICH CELL OWNS THE TAB STOP. Null means "the selected day, or today" - deliberately not
  // seeded to a value, so opening the picker in a different month does not strand the stop on
  // a day that is no longer on screen.
  const [roving, setRoving] = useState<string | null>(null)
  const grid = useRef<HTMLDivElement | null>(null)
  useEffect(() => { if (selected) setView(selected) }, [value])   // follow an external change

  const cells = useMemo(() => monthGrid(view), [view])
  const todayKey = toDateKey(new Date())
  const selectedKey = selected ? toDateKey(selected) : ''

  useEffect(() => {
    if (!open) return
    const place = () => {
      const r = btnRef.current?.getBoundingClientRect()
      if (!r) return
      const PANEL_W = 232, PANEL_H = 276
      // Flip above the field when there isn't room below, and keep it on screen
      // horizontally — the dialog can sit anywhere in the window.
      const below = window.innerHeight - r.bottom
      const top = below < PANEL_H + 12 && r.top > PANEL_H + 12
        ? r.top - PANEL_H - 6
        : r.bottom + 6
      const left = Math.min(Math.max(8, r.left), window.innerWidth - PANEL_W - 8)
      // Same position -> same object, so a scroll that doesn't actually move the field
      // can't cause a re-render (see TimeField: that churn made its columns erratic).
      setBox(prev => (prev && prev.left === left && prev.top === top ? prev : { left, top }))
    }
    place()
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node
      if (btnRef.current?.contains(t) || panelRef.current?.contains(t)) return
      setOpen(false)
    }
    // Capture, so scrolling the dialog behind the panel keeps it attached to its field —
    // but a scroll INSIDE the panel must not re-measure the thing being scrolled.
    const onScroll = (e: Event) => {
      const t = e.target as Node | null
      if (t && panelRef.current?.contains(t)) return
      place()
    }
    window.addEventListener('resize', place)
    window.addEventListener('scroll', onScroll, true)
    // The panel is portaled OUTSIDE the button, so both must count as "inside" or
    // pressing a day would register as a click-away and close before it registers.
    document.addEventListener('mousedown', onDoc)
    return () => {
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', onScroll, true)
      document.removeEventListener('mousedown', onDoc)
    }
  }, [open])

  const label = selected
    ? selected.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })
    : 'Pick a date'
  // The type-it-in box shows the plain numeric form, since that's the shape people type
  // back — "Fri, Jul 31, 2026" is for reading, "7/31/2026" is for editing.
  const shortLabel = selected
    ? `${selected.getMonth() + 1}/${selected.getDate()}/${selected.getFullYear()}`
    : ''

  // Draft text while the box is being edited; null means "not editing", so the box
  // otherwise mirrors the chosen date.
  const [typed, setTyped] = useState<string | null>(null)

  // ESCAPE WALKS OUT ONE LAYER AT A TIME. A half-typed value is the innermost layer of all: it
  // is abandoned first, and the panel stays open, so the box goes back to showing the real value
  // rather than the nonsense that was being typed. A second Escape closes the panel, a third
  // closes the dialog around it. That was always the intention — the branch in the input below
  // says so in a comment — and it had never once run, because the dialog was taking the key in
  // the capture phase before this component saw it.
  // The panel goes to the layer stack as well, so the dialog around this one knows to leave Tab
  // alone while the calendar is open — see isTopLayer.
  useEscapeToClose(open, () => {
    if (typed !== null) {
      setTyped(null)
      return
    }
    setOpen(false)
  }, () => panelRef.current)

  // ...and this is what makes the arrow-key handling below reachable at all. It has been written
  // and correct for the life of the component, and no keyboard could get to it.
  // `open && !!box` and not just `open`: the panel is only rendered once the trigger has
  // been measured, which is a tick later, so on the render that opens it there is no panel
  // to focus into yet. It is the same condition the JSX below uses to render it at all.
  usePopoverKeyboard(open && !!box, panelRef, btnRef)

  /** Returns whether the text was understood, so Enter only closes on a real date. */
  const applyTyped = (raw: string) => {
    const parsed = parseTypedDate(raw)
    if (parsed) onChange(parsed)
    return parsed !== null
  }

  const step = (months: number) =>
    setView(v => new Date(v.getFullYear(), v.getMonth() + months, 1))

  const navBtn = 'btn-no-scale-press flex h-[18px] w-[18px] cursor-pointer items-center justify-center rounded-tight text-ui-sm leading-none text-secondary transition-colors duration-150 hover:bg-card-hover hover:text-accent'

  return (
    <>
      <button
        id={id}
        ref={btnRef}
        type="button"
        onClick={() => setOpen(o => !o)}
        aria-haspopup="dialog"
        aria-expanded={open}
        className={`btn-no-scale-press flex w-full cursor-pointer items-center gap-2 rounded-control border bg-input px-2.5 py-1.5 text-left text-ui-sm text-primary transition-colors duration-150 ${
          open ? 'border-line-accent' : 'border-line-strong hover:border-line-accent'
        } ${className}`}
      >
        <span className="flex-1 truncate">{label}</span>
        <span className="flex-shrink-0 text-ui-xs text-muted">▦</span>
      </button>

      {open && box && createPortal(
        <div
          ref={panelRef}
          role="dialog"
          aria-label="Choose a date"
          style={{ left: box.left, top: box.top, width: 232 }}
          className="fixed z-[var(--z-picker)] rounded-panel border border-line-accent bg-panel p-2 shadow-[var(--shadow-panel)] backdrop-blur-xl backdrop-saturate-150 [animation:dropIn_0.14s_var(--ease-smooth)]"
        >
          <div className="mb-1.5 flex items-center gap-1">
            <button type="button" onClick={() => step(-1)} className={navBtn} aria-label="Previous month">‹</button>
            <div className="min-w-0 flex-1 text-center text-ui-xs font-bold text-primary">
              {MONTHS[view.getMonth()]} {view.getFullYear()}
            </div>
            <button type="button" onClick={() => step(1)} className={navBtn} aria-label="Next month">›</button>
          </div>

          <div className="mb-0.5 grid grid-cols-7 gap-px">
            {DOW.map(d => (
              <div key={d} className={`text-center ${GRID_LABEL}`}>{d}</div>
            ))}
          </div>

          {/* A GRID, AND IT NOW BEHAVES LIKE ONE.

              Forty-two buttons, every one a tab stop, and no arrow keys: reaching the 28th of
              the month from the keyboard meant twenty-eight presses of Tab, and Tab was also
              the only way OUT, so a person who opened the picker by accident had to walk the
              whole month to leave it. That is the standard roving-tabindex case - one stop for
              the whole grid, arrows to move within it, Tab to leave.

              The stop lands on the SELECTED day, or on today when nothing is selected, so
              arrowing starts from where the eye already is. */}
          <div
            role="grid"
            aria-label="Choose a day"
            className="grid grid-cols-7 gap-px"
            onKeyDown={e => {
              const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7,
                             PageUp: -28, PageDown: 28 }[e.key]
              if (step === undefined) return
              e.preventDefault()
              const from = cells.findIndex(c => toDateKey(c) === (roving ?? selectedKey ?? todayKey))
              const at = Math.min(cells.length - 1, Math.max(0, (from < 0 ? 0 : from) + step))
              setRoving(toDateKey(cells[at]))
              grid.current?.querySelectorAll<HTMLButtonElement>('button')[at]?.focus()
            }}
            ref={grid}
          >
            {cells.map((d, i) => {
              const key = toDateKey(d)
              const inMonth = d.getMonth() === view.getMonth()
              const isToday = key === todayKey
              const isSelected = key === selectedKey
              return (
                <button
                  key={`${key}-${i}`}
                  type="button"
                  role="gridcell"
                  // ROVING TABINDEX. Exactly one cell is reachable by Tab; the arrow handler on
                  // the grid moves both the focus and which cell that is.
                  tabIndex={key === (roving ?? selectedKey ?? todayKey) ? 0 : -1}
                  onClick={() => { onChange(key); setOpen(false) }}
                  aria-label={d.toLocaleDateString(undefined, { dateStyle: 'full' })}
                  aria-current={isSelected ? 'date' : undefined}
                  className={`btn-no-scale-press flex h-[26px] cursor-pointer items-center justify-center rounded-tight border text-ui-xs transition-colors duration-100 ${
                    isSelected
                      ? 'border-line-accent bg-accent-dim font-bold text-accent'
                      : isToday
                        ? 'border-line-active font-bold text-accent hover:bg-card-hover'
                        : 'border-transparent font-semibold text-secondary hover:bg-card-hover hover:text-primary'
                  } ${inMonth ? '' : 'opacity-35'}`}
                >
                  {d.getDate()}
                </button>
              )
            })}
          </div>

          {/* Type it in, in whatever format comes naturally — see parseTypedDate. */}
          <div className="mt-1.5 border-t border-line pt-1.5">
            <input
              aria-label="Type a date"
              value={typed ?? (selected ? shortLabel : '')}
              onChange={e => setTyped(e.target.value)}
              onBlur={() => { if (typed !== null) applyTyped(typed); setTyped(null) }}
              onKeyDown={e => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  const hit = typed !== null ? applyTyped(typed) : true
                  setTyped(null)
                  if (hit) setOpen(false)
                }
                // Escape is not handled here — see the useEscapeToClose call above, and the
                // note in TimeField for why this branch never ran.
              }}
              placeholder="e.g. 7/30/2026"
              spellCheck={false}
              className={`w-full rounded-tight border bg-input px-1.5 py-hair font-mono text-ui-xs tabular-nums text-primary outline-none transition-colors duration-150 ${
                typed !== null && parseTypedDate(typed) === null
                  ? 'border-err'
                  : 'border-line-strong focus:border-line-accent'
              }`}
            />
            <div className="mt-1.5 flex items-center gap-2">
              <button
                type="button"
                onClick={() => { onChange(toDateKey(new Date())); setOpen(false) }}
                className="cursor-pointer text-ui-xs font-semibold text-accent underline decoration-dotted underline-offset-2"
              >Today</button>
              <div className="flex-1" />
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="cursor-pointer text-ui-xs font-semibold text-secondary underline decoration-dotted underline-offset-2 hover:text-primary"
              >Close</button>
            </div>
          </div>
        </div>,
        document.body,
      )}
    </>
  )
}
