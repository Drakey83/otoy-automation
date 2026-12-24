import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { GRID_LABEL } from '../ui'
import { useEscapeToClose } from '../hooks/useEscapeToClose'
import { usePopoverKeyboard } from '../hooks/usePopoverKeyboard'
import { createPortal } from 'react-dom'
import { parseTypedTime } from '../utils/parseTyped'

interface Props {
  /** 24-hour "HH:MM" — the format schedules are stored in. */
  value: string
  onChange: (value: string) => void
  id?: string
}

/** Themed time picker, replacing `<input type="time">`.
 *
 *  A native time input opens the engine's own popup with its own styling, and shows a
 *  system clock glyph that ignores the theme entirely.
 *
 *  Three snap-scrolling wheels — hour, minute, AM/PM — with the selection sitting in a
 *  highlighted band across the middle, the way a phone's time picker works. Two earlier
 *  shapes were worse: a flat list of every value is tall, ugly, and overhangs the dialog,
 *  and a short list of only every FIFTH minute leaves 56–59 impossible to pick at all. A
 *  wheel is compact AND complete — every minute is reachable.
 *
 *  Stores 24-hour "HH:MM" regardless of how it's displayed, because that's what
 *  schedules.json holds and what Windows Task Scheduler is given.
 */

const ROW = 28          // px per row
const VISIBLE = 5       // rows on show — odd, so exactly one row sits in the middle
const WHEEL_H = ROW * VISIBLE
const PAD = (WHEEL_H - ROW) / 2   // blank space so the first/last row can reach the middle

const HOURS = Array.from({ length: 12 }, (_, i) => i + 1)
const HOURS24 = Array.from({ length: 24 }, (_, i) => i)
// Remembered per machine. Some of the team are international and read 18:30, not 6:30 PM;
// the STORED value is 24-hour "HH:MM" either way (that is what Task Scheduler is given), so
// this only changes how the same time is shown and typed.
const H24_KEY = 'otoyTime24h'
const MINUTES = Array.from({ length: 60 }, (_, i) => i)
const MERIDIEM = ['AM', 'PM'] as const

export function TimeField({ value, onChange, id }: Props) {
  const [open, setOpen] = useState(false)
  const btnRef = useRef<HTMLButtonElement | null>(null)
  const panelRef = useRef<HTMLDivElement | null>(null)
  const [box, setBox] = useState<{ left: number; top: number } | null>(null)

  const { h24, minute } = useMemo(() => {
    const m = /^(\d{1,2}):(\d{2})$/.exec(value || '')
    return m ? { h24: Math.min(23, +m[1]), minute: Math.min(59, +m[2]) } : { h24: 1, minute: 0 }   // matches the form's own default
  }, [value])
  const isPM = h24 >= 12
  const h12 = h24 % 12 === 0 ? 12 : h24 % 12

  const commit = useCallback((nextH12: number, nextMin: number, pm: boolean) => {
    const hour = pm ? (nextH12 === 12 ? 12 : nextH12 + 12) : (nextH12 === 12 ? 0 : nextH12)
    onChange(`${String(hour).padStart(2, '0')}:${String(nextMin).padStart(2, '0')}`)
  }, [onChange])

  // THE FIX for "pick 6 for the hour, move to minutes, and the hour springs back to 1".
  //
  // Each wheel used to commit the OTHER two values as they stood in its own render. So the
  // minute wheel sent whatever hour it had captured — and if the hour's change had not yet
  // travelled up through onChange and back down as a new value, that capture was the OLD
  // hour. Landing on the minutes then rewrote the hour underneath the user. Nothing was
  // wrong with the hour wheel; it was overwritten a moment later by its neighbour.
  //
  // Committing a PATCH against the freshest values, held in a ref rather than read from a
  // render, removes the race entirely: a wheel can only ever change its own field.
  const latest = useRef({ h12, minute, isPM })
  useEffect(() => { latest.current = { h12, minute, isPM } }, [h12, minute, isPM])
  const commitPatch = useCallback(
    (patch: Partial<{ h12: number; minute: number; isPM: boolean; h24: number }>) => {
      // In 24-hour mode the wheel gives a whole hour, which carries AM/PM with it.
      const { h24: whole, ...rest } = patch
      const spread = whole === undefined ? rest
        : { ...rest, h12: whole % 12 === 0 ? 12 : whole % 12, isPM: whole >= 12 }
      const next = { ...latest.current, ...spread }
      latest.current = next
      commit(next.h12, next.minute, next.isPM)
    }, [commit])

  const [h24Mode, setH24Mode] = useState(() => {
    try { return localStorage.getItem(H24_KEY) === '1' } catch { return false }
  })
  const toggleH24 = () => setH24Mode(v => {
    const next = !v
    try { localStorage.setItem(H24_KEY, next ? '1' : '0') } catch { /* private mode */ }
    return next
  })

  // What's in the type-it-in box while it's being edited. null means "not editing", in
  // which case the box shows the current value — keeping the draft separate is what lets
  // a half-typed "11:5" survive without the wheels rewriting it mid-keystroke.
  const [typed, setTyped] = useState<string | null>(null)

  // ESCAPE WALKS OUT ONE LAYER AT A TIME. A half-typed value is the innermost layer of all: it
  // is abandoned first, and the panel stays open, so the box goes back to showing the real value
  // rather than the nonsense that was being typed. A second Escape closes the panel, a third
  // closes the dialog around it. That was always the intention — the branch in the input below
  // says so in a comment — and it had never once run, because the dialog was taking the key in
  // the capture phase before this component saw it.
  // The panel goes to the layer stack as well, so the dialog around this one knows to leave Tab
  // alone while the wheels are open — see isTopLayer.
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

  // Bumped whenever the value is set by TYPING, which is the one case where the wheels
  // must jump to a value they didn't produce themselves.
  const [syncNonce, setSyncNonce] = useState(0)
  const applyTyped = (raw: string) => {
    const parsed = parseTypedTime(raw, isPM)
    if (parsed) {
      onChange(parsed)
      setSyncNonce(n => n + 1)
    }
  }

  useEffect(() => {
    if (!open) return
    const place = () => {
      const r = btnRef.current?.getBoundingClientRect()
      if (!r) return
      const W = 190, H = 214
      const below = window.innerHeight - r.bottom
      // Flip above when there isn't room below, then clamp so it stays on screen either
      // way — the dialog can sit anywhere in the window.
      const top = Math.max(8, Math.min(
        below < H + 12 && r.top > H + 12 ? r.top - H - 6 : r.bottom + 6,
        window.innerHeight - H - 8))
      // Right-align to the field: this sits in a narrow column at the dialog's edge.
      const left = Math.min(Math.max(8, r.right - W), window.innerWidth - W - 8)
      // Same position → same object, so a scroll that doesn't move the field can't cause
      // a re-render. Fresh objects here made the wheels fight the user's scrolling.
      setBox(prev => (prev && prev.left === left && prev.top === top ? prev : { left, top }))
    }
    place()
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node
      if (btnRef.current?.contains(t) || panelRef.current?.contains(t)) return
      setOpen(false)
    }
    // Capture, so scrolling the dialog behind the panel keeps the panel attached to its
    // field — but a scroll INSIDE the panel is the wheels turning, and re-measuring on
    // every notch of that is what made them behave erratically.
    const onScroll = (e: Event) => {
      const t = e.target as Node | null
      if (t && panelRef.current?.contains(t)) return
      place()
    }
    window.addEventListener('resize', place)
    window.addEventListener('scroll', onScroll, true)
    document.addEventListener('mousedown', onDoc)
    return () => {
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', onScroll, true)
      document.removeEventListener('mousedown', onDoc)
    }
  }, [open])

  const label = h24Mode
    ? `${String(h24).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
    : `${h12}:${String(minute).padStart(2, '0')} ${isPM ? 'PM' : 'AM'}`

  return (
    <>
      <button
        id={id}
        ref={btnRef}
        type="button"
        onClick={() => setOpen(o => !o)}
        aria-haspopup="dialog"
        aria-expanded={open}
        className={`btn-no-scale-press flex w-full cursor-pointer items-center gap-1.5 rounded-control border bg-input px-2.5 py-1.5 text-left text-ui-sm text-primary transition-colors duration-150 ${
          open ? 'border-line-accent' : 'border-line-strong hover:border-line-accent'
        }`}
      >
        <span className="flex-1 truncate font-mono tabular-nums">{label}</span>
        <span className="flex-shrink-0 text-ui-xs text-muted">◷</span>
      </button>

      {open && box && createPortal(
        <div
          ref={panelRef}
          role="dialog"
          aria-label="Choose a time"
          style={{ left: box.left, top: box.top, width: 190 }}
          className="fixed z-[var(--z-picker)] rounded-panel border border-line-accent bg-panel p-2 shadow-[var(--shadow-panel)] backdrop-blur-xl backdrop-saturate-150 [animation:dropIn_0.14s_var(--ease-smooth)]"
        >
          <div className={`mb-1 flex gap-1 text-center ${GRID_LABEL}`}>
            <div className="flex-1">Hour</div>
            <div className="flex-1">Min</div>
            {!h24Mode && <div className="w-[42px]">AM/PM</div>}
          </div>

          <div className="relative" style={{ height: WHEEL_H }}>
            {/* The selection band. Behind the wheels and non-interactive, so it reads as
                part of the frame rather than as something to click. */}
            <div
              aria-hidden
              className="pointer-events-none absolute inset-x-0 rounded-tight border border-line-accent bg-accent-dim"
              style={{ top: PAD, height: ROW }}
            />
            <div className="relative flex h-full gap-1">
              <Wheel
                open={open}
                syncNonce={syncNonce}
                items={(h24Mode ? HOURS24 : HOURS).map(
                  hh => ({ key: hh, label: h24Mode ? String(hh).padStart(2, '0') : String(hh) }))}
                index={h24Mode ? h24 : h12 - 1}
                onIndex={i => (h24Mode ? commitPatch({ h24: HOURS24[i] })
                                       : commitPatch({ h12: HOURS[i] }))}
                ariaLabel="Hour"
                className="flex-1"
              />
              <Wheel
                open={open}
                syncNonce={syncNonce}
                items={MINUTES.map(mm => ({ key: mm, label: String(mm).padStart(2, '0') }))}
                index={minute}
                onIndex={i => commitPatch({ minute: MINUTES[i] })}
                ariaLabel="Minute"
                className="flex-1"
              />
              {!h24Mode && (
                <Wheel
                  open={open}
                  syncNonce={syncNonce}
                  items={MERIDIEM.map(ap => ({ key: ap, label: ap }))}
                  index={isPM ? 1 : 0}
                  onIndex={i => commitPatch({ isPM: i === 1 })}
                  ariaLabel="AM or PM"
                  className="w-[42px]"
                />
              )}
            </div>
          </div>

          {/* The same value as a box you can just type into, for anyone who would rather
              key in 11:55 pm than spin three wheels to it. Deliberately forgiving about
              format — see parseTypedTime. */}
          <div className="mt-1.5 flex items-center gap-2 border-t border-line pt-1.5">
            <input
              aria-label="Type a time"
              value={typed ?? label}
              onChange={e => setTyped(e.target.value)}
              onBlur={() => {
                if (typed !== null) applyTyped(typed)
                setTyped(null)
              }}
              onKeyDown={e => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  if (typed !== null) applyTyped(typed)
                  setTyped(null)
                  setOpen(false)
                }
                // Escape is not handled here — see the useEscapeToClose call above. It was,
                // and it never ran once: a capture-phase listener on document had already
                // closed the whole dialog before the key reached this input.
              }}
              placeholder="e.g. 11:55 pm"
              spellCheck={false}
              className={`min-w-0 flex-1 rounded-tight border bg-input px-1.5 py-hair font-mono text-ui-xs tabular-nums text-primary outline-none transition-colors duration-150 ${
                typed !== null && parseTypedTime(typed, isPM) === null
                  ? 'border-err'          // says so rather than silently ignoring it
                  : 'border-line-strong focus:border-line-accent'
              }`}
            />
            {/* 12h/24h, remembered per machine — some of the team read 18:30, not 6:30 PM.
                The title also states the one fact the UI cannot imply: a schedule is a plain
                wall-clock time on THIS machine with no zone stored. That is what you want for a
                team across zones (everyone's schedules follow their own clock) but it means a
                time is not portable between them. Placed in this existing row on purpose — its
                own row pushed the panel past the height test_time_wheel pins. */}
            <button
              type="button"
              onClick={toggleH24}
              aria-pressed={h24Mode}
              aria-label={h24Mode ? 'Switch to 12-hour time' : 'Switch to 24-hour time'}
              data-tip={(h24Mode ? 'Showing 24-hour time — click for 12-hour (AM/PM).'
                              : 'Showing 12-hour time — click for 24-hour.')
                     + ' Times follow this computer\'s own clock; no time zone is stored.'}
              className="key-cap hover-tip shrink-0 text-muted transition-colors duration-150 hover:border-line-accent hover:text-primary"
            >
              {h24Mode ? '24h' : '12h'}
            </button>
            <button
              type="button"
              onClick={() => {
                if (typed !== null) applyTyped(typed)
                setTyped(null)
                setOpen(false)
              }}
              className="shrink-0 cursor-pointer text-ui-xs font-semibold text-accent underline decoration-dotted underline-offset-2"
            >Done</button>
          </div>
        </div>,
        document.body,
      )}
    </>
  )
}

interface WheelProps {
  open: boolean
  /** Changes when the value was set from outside the wheel (typed in), which is the only
   *  time the wheel should reposition itself after opening. */
  syncNonce: number
  items: Array<{ key: string | number; label: string }>
  index: number
  onIndex: (index: number) => void
  ariaLabel: string
  className?: string
}

/** How much accumulated wheel movement counts as "one row".
 *
 *  The mouse wheel is handled here rather than left to the browser, and that is the whole
 *  point of this constant. A single notch of a mouse wheel reports about 100px, which is
 *  three and a half rows — so a notch would jump three values, and mandatory snapping
 *  would then drag it back to a row it had already passed. That is exactly the "either
 *  sticks or skips three" behaviour: you could never land on the value you wanted.
 *
 *  A trackpad is the opposite problem: it sends a stream of tiny deltas, so those have to
 *  add up before they count. This threshold serves both — well under one mouse notch, far
 *  enough that a trackpad needs a deliberate push. */
const WHEEL_STEP_PX = 22

/** One column of the picker.
 *
 *  Movement comes from four places, all of which land on exactly one row: a wheel notch,
 *  an arrow key, a click on a visible row, and dragging. Dragging is the only one left to
 *  the browser (CSS snap handles it); the rest set the position directly, one row at a
 *  time, so a value can always be reached precisely.
 *
 *  The position is only ever written when the change came from OUTSIDE a drag — writing it
 *  during a drag would fight the gesture that caused it, which is what made an earlier
 *  version jump around under the cursor. */
function Wheel({ open, syncNonce, items, index, onIndex, ariaLabel, className = '' }: WheelProps) {
  const ref = useRef<HTMLDivElement | null>(null)
  const settle = useRef<number | undefined>(undefined)
  const centred = useRef(false)
  const lastNonce = useRef(syncNonce)
  const lastLen = useRef(items.length)
  const wheelAcc = useRef(0)

  // Where the wheel is heading, updated the instant a step is taken rather than waiting for
  // the re-render. Without this, several notches in quick succession would all measure from
  // the same stale row and only advance one between them — the wheel would feel like it was
  // dropping input under a fast spin.
  const target = useRef(index)
  useEffect(() => { target.current = index }, [index])

  // True while a scroll THIS WHEEL started is still travelling — see onScroll, which must
  // not mistake our own smooth scroll for the user landing on a row. Declared above the
  // centring effect because that effect is also a scroll this wheel started.
  const programmatic = useRef(false)

  // Centre the current value on opening, and again when the value came from somewhere other
  // than this wheel: the type-it-in box, or the list itself changing length. `index` is
  // deliberately NOT a trigger — it also changes as a result of dragging, and repositioning
  // then would fight the drag.
  //
  // The length case is switching between 12- and 24-hour mode, and leaving it out was a real
  // bug: at 19:42 in 24-hour mode this wheel sits scrolled to row 19, and switching back to
  // 12-hour leaves only 12 rows to sit on. The browser clamps the position to the last row,
  // that clamp arrives as an ordinary scroll, and the wheel dutifully commits it — 19:42
  // came back as 12:42 PM instead of 7:42 PM. Repositioning first means the settle reads the
  // row it is already on and commits nothing.
  useEffect(() => {
    if (!open) { centred.current = false; return }
    const fromOutside = syncNonce !== lastNonce.current || items.length !== lastLen.current
    lastNonce.current = syncNonce
    lastLen.current = items.length
    if ((centred.current && !fromOutside) || !ref.current) return
    // AND IT CANCELS WHAT THE CLAMP ALREADY QUEUED. Repositioning is not enough on its own:
    // the browser clamps the old position the moment the list gets shorter, that clamp arrives
    // as an ordinary scroll, and onScroll has already queued a commit of the row it landed on.
    // Normally this effect runs first and the queued commit reads the right row and does
    // nothing — but the two are only ordered by how busy the machine is. On a loaded one the
    // queued commit won, and 19:42 came back as 6:42 AM. Found by the full sweep, where the
    // machine was busy enough for it to happen; the suite passes on an idle machine every time.
    //
    // A wrong hour on a scheduled run is not a cosmetic bug — it fires at 6:42 in the morning
    // instead of 7:42 in the evening — so the position this effect knows to be right is made
    // the authority: cancel the pending commit, and mark the move as ours so its own scroll
    // event cannot commit either.
    // Cancelling a commit the clamp already queued helps only when this effect wins the race,
    // and the race is the whole problem — so it is a tidy-up, not the fix. The fix is in
    // onScroll: a settle whose list length disagrees with the last one this effect saw cannot
    // commit, whichever of the two runs first.
    window.clearTimeout(settle.current)
    ref.current.scrollTop = Math.max(0, index * ROW)
    centred.current = true
  }, [open, syncNonce, index, items.length])

  useEffect(() => () => window.clearTimeout(settle.current), [])

  const clamp = (i: number) => Math.max(0, Math.min(items.length - 1, i))

  /** Move by whole rows and take the position with us. */
  const stepBy = (delta: number) => {
    const next = clamp(target.current + delta)
    if (next === target.current) return
    target.current = next
    onIndex(next)
    programmatic.current = true
    ref.current?.scrollTo({ top: next * ROW, behavior: 'smooth' })
  }

  // Non-passive listener, because the browser's own wheel scrolling has to be prevented
  // for this to work at all — and React's onWheel is registered as passive, where
  // preventDefault is ignored.
  useEffect(() => {
    const el = ref.current
    if (!el || !open) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      // deltaMode 1 is lines and 2 is pages; normalise both to pixels.
      const px = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? WHEEL_H : 1)
      wheelAcc.current += px
      if (Math.abs(wheelAcc.current) < WHEEL_STEP_PX) return
      const dir = wheelAcc.current > 0 ? 1 : -1
      wheelAcc.current = 0       // discard the remainder: one notch means one row, always
      stepBy(dir)
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [open, index, items.length])

  const onScroll = () => {
    const el = ref.current
    if (!el) return
    // Drags and our own smooth scrolls reach here (wheel movement is handled above and
    // never scrolls natively). Snap points sit on exact multiples of ROW, so this reads
    // where the drag came to rest rather than guessing, debounced so rows merely passed
    // over aren't committed one after another.
    window.clearTimeout(settle.current)
    settle.current = window.setTimeout(() => {
      const i = clamp(Math.round(el.scrollTop / ROW))
      // A scroll we started ourselves has ALREADY committed the value it is travelling
      // to, so reading a row along the way and committing that too is just wrong. It
      // showed up as clicking 30 and the label flashing 6:31 before settling back to
      // 6:30: the debounce fired during the smooth scroll, committed the row it happened
      // to be passing, and only corrected itself once the scroll finished. Ignore these
      // until the position actually arrives.
      if (programmatic.current) {
        if (i === target.current) programmatic.current = false
        return
      }
      // THE LIST JUST CHANGED LENGTH AND THIS WHEEL HAS NOT BEEN REPOSITIONED YET.
      //
      // Switching 24-hour mode off leaves this wheel scrolled to row 19 with only 12 rows to
      // sit on. The browser clamps the position the instant the DOM has fewer rows, that clamp
      // arrives here as an ordinary scroll, and 110ms later this would commit the row it landed
      // on. `items.length` here is this render's — the one that already has the shorter list —
      // while lastLen is what the centring effect last saw. They disagree for exactly the window
      // between the list changing and the wheel being put where it belongs, and nothing the
      // browser does to our scroll position inside that window is a choice anybody made.
      //
      // WHAT IS PROVEN AND WHAT IS NOT, because the difference matters here. A full sweep saw
      // "19:42 reads as 7:42 PM" come back 6:42 AM — a scheduled run at twenty to seven in the
      // MORNING — and that observation is real. What could NOT be reproduced is the ordering
      // behind it: on an idle machine the centring effect always runs first, even with the
      // thread deliberately blocked past the commit's own deadline, so the commit is always
      // cancelled before it fires. tests/test_time_wheel fires the clamp at the exact moment
      // the browser does (a MutationObserver callback, after the DOM shrinks and before the
      // paint) and the value survives with or without this line.
      //
      // It is kept anyway, as the one guard that does not depend on which side wins, and it
      // cannot cost a real action: inside that window a scroll is either the browser's clamp or
      // a drag on a wheel whose contents changed underneath it. The suite now records all three
      // wheels when that check fails, so the next occurrence says which one moved instead of
      // leaving it to be reasoned about.
      if (items.length !== lastLen.current) return
      if (i !== index) onIndex(i)
    }, 110)
  }

  return (
    <div
      ref={ref}
      role="listbox"
      aria-label={ariaLabel}
      tabIndex={0}
      onScroll={onScroll}
      // A real gesture always outranks a scroll we started: touching the wheel while one
      // of our smooth scrolls is still travelling cancels it, so the drag that follows is
      // committed normally instead of being swallowed as if it were our own.
      onPointerDown={() => { programmatic.current = false }}
      onKeyDown={e => {
        // Arrow keys are the most precise way of all to land on one value.
        const by = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1
          : e.key === 'PageDown' ? VISIBLE : e.key === 'PageUp' ? -VISIBLE : 0
        if (!by) return
        e.preventDefault()
        stepBy(by)
      }}
      className={`hide-scrollbar snap-y snap-mandatory overflow-y-auto overscroll-contain rounded-tight outline-none focus-visible:ring-1 focus-visible:ring-accent ${className}`}
      style={{
        height: WHEEL_H,
        paddingTop: PAD,
        paddingBottom: PAD,
        // Fade the rows away from the middle — the standard wheel cue that the list
        // carries on past what's shown.
        maskImage: 'linear-gradient(to bottom, transparent, #000 24%, #000 76%, transparent)',
        WebkitMaskImage: 'linear-gradient(to bottom, transparent, #000 24%, #000 76%, transparent)',
      }}
    >
      {items.map((it, i) => (
        <button
          key={it.key}
          type="button"
          role="option"
          aria-selected={i === index}
          tabIndex={-1}
          onClick={() => {
            onIndex(i)
            target.current = i
            programmatic.current = true
            ref.current?.scrollTo({ top: i * ROW, behavior: 'smooth' })
          }}
          className={`flex w-full snap-center cursor-pointer items-center justify-center font-mono text-ui-sm tabular-nums transition-colors duration-100 ${
            i === index ? 'font-bold text-accent' : 'font-semibold text-secondary hover:text-primary'
          }`}
          style={{ height: ROW }}
        >
          {it.label}
        </button>
      ))}
    </div>
  )
}
