import { useEffect, useMemo, useRef, useState, memo } from 'react'
import { SaveButton } from './SaveButton'
import { GRID_LABEL, SECTION_LABEL } from '../ui'
import { useWindowedRows } from '../hooks/useWindowedRows'
import { useRunLog } from '../hooks/useRunLog'
import { useRunLogHeight, RUNLOG_MIN_HEIGHT, RUNLOG_MAX_HEIGHT } from '../hooks/useRunLogHeight'
import { STATUS_ICON, STATUS_TEXT_CLASS } from '../utils/statusMeta'
import { TypeBadge } from './TypeBadge'
import type { RunLogEntry } from '../types'

/** One stable empty list, so "no log yet" doesn't hand out a fresh array every render
 *  and defeat the memoisation below before it can do anything. */
const NO_ENTRIES: RunLogEntry[] = []

/** THE ROWS, RENDERED APART FROM THE PANEL THAT SIZES ITSELF.
 *
 *  This is what makes the Rows slider smooth, and it is not a micro-optimisation: the
 *  slider's height lives in this panel's own state, so every frame of a drag re-rendered
 *  the panel — and the rows were rendered inline, so React re-rendered all of them too.
 *  A finished 67-model run leaves 218 entries, each one carrying a TypeBadge, and each
 *  badge is a component with its own hover state and a portal tooltip. That is roughly
 *  650 components rebuilt sixty times a second while the pointer moves, for a list whose
 *  content did not change at all.
 *
 *  It reads as "the slider got jerky again" and it scales with how long the run was —
 *  which is why it looked fine on an empty log and bad after a full run, and why nothing
 *  about the earlier glow/blur work had come undone.
 *
 *  Split out and memoised, a height change re-renders one <div> with a new pixel value
 *  and touches nothing inside it. The rows only rebuild when the log genuinely changes
 *  (which the poll already suppresses when the file is unchanged) or the order is flipped. */
const LogRows = memo(function LogRows({ entries, modelTypes, start, probeRef }: {
  entries: RunLogEntry[]
  modelTypes?: Record<string, string>
  /** Index of the first entry in this slice, so keys stay stable as the window moves. */
  start: number
  probeRef: (el: HTMLElement | null) => void
}) {
  if (entries.length === 0) {
    return <div className="py-3 text-center text-secondary">No runs yet.</div>
  }
  return (
    <>
      {entries.map((e, i) => {
        const modelType = modelTypes?.[e.model]
        return (
          <div
            key={`${e.time}-${e.model}-${start + i}`}
            // The first built row is the height probe. Rows here are one line each, so any of
            // them would do; the first is the one guaranteed to exist.
            ref={i === 0 ? probeRef : undefined}
            className={`flex items-center gap-2 ${STATUS_TEXT_CLASS[e.status]}`}
          >
            <span className="flex-shrink-0 text-muted">{e.time}</span>
            {modelType && <TypeBadge type={modelType} size="sm" />}
            <span>{STATUS_ICON[e.status]} {e.phase === 'edit' ? '[edit] ' : ''}{e.model}{e.duration != null ? ` · ${e.duration.toFixed(1)}s` : ''}{e.error ? ` · ${e.error}` : ''}</span>
          </div>
        )
      })}
    </>
  )
})

export function RunLogPanel() {
  const { log } = useRunLog()
  const { height, setHeight } = useRunLogHeight()

  /** Marks the page as actively resizing while the slider moves. That holds the
   *  aurora still. NOTE, and it undercuts the sentence this replaced: that sentence said the
 *  ~70 queue cards each hold a backdrop blur which stays cached. They hold no backdrop blur
 *  at all — it is forbidden on cards. What actually benefits is the two blurred PANELS, and
 *  whether it is worth 50 lines has not been measured since the glow stopped being a live
 *  filter. tests/measure_rows_drag.py exists to answer that. Until it does, this stays
   *  of re-blurring every frame — see data-resizing in index.css. A blur can only be
   *  cached while what sits behind it holds still, which is exactly why the drag was
   *  smooth with animations off and choppy with them on.
   *
   *  The mark clears a moment after the last movement, so a drag made of many events
   *  doesn't flicker in and out of it. */
  const resizingTimer = useRef<number | undefined>(undefined)
  const dragging = useRef(false)

  /** Held for the WHOLE pointer drag. A timeout-based mark flickered off and on
   *  mid-drag (measured: on/off/on/on/off across a single sweep), which defeats the
   *  point — the quiet moments are exactly when the expensive work returns. The
   *  timeout is kept only as the fallback for keyboard arrows, where there is no
   *  pointer down/up to bracket. */
  const markResizing = () => {
    document.documentElement.setAttribute('data-resizing', 'true')
    if (dragging.current) return
    window.clearTimeout(resizingTimer.current)
    resizingTimer.current = window.setTimeout(
      () => document.documentElement.removeAttribute('data-resizing'), 220)
  }
  const startDrag = () => {
    dragging.current = true
    window.clearTimeout(resizingTimer.current)
    document.documentElement.setAttribute('data-resizing', 'true')
  }
  /** Store the final size once the drag ends, so it persists and survives a
   *  re-render. React writes the same pixel value back, so nothing moves. */
  const commitHeight = () => {
    dragging.current = false
    window.clearTimeout(resizingTimer.current)
    document.documentElement.removeAttribute('data-resizing')
    if (raf.current) {
      cancelAnimationFrame(raf.current)
      raf.current = 0
      if (pendingHeight.current != null) setHeight(pendingHeight.current)
      pendingHeight.current = null
    }
  }

  /** At most ONE resize per frame.
   *
   *  A range input fires as fast as the pointer moves, which during a quick sweep is
   *  several times per frame — and each one changes the panel's height, which re-lays out
   *  the whole card grid above it. Doing that three times for one painted frame is work
   *  thrown away. Keeping only the newest value per frame costs nothing visually (the
   *  intermediate positions were never going to be drawn) and removes the surplus layouts. */
  const raf = useRef(0)
  const pendingHeight = useRef<number | null>(null)
  const slide = (next: number) => {
    markResizing()
    pendingHeight.current = next
    if (raf.current) return
    raf.current = requestAnimationFrame(() => {
      raf.current = 0
      if (pendingHeight.current != null) setHeight(pendingHeight.current)
      pendingHeight.current = null
    })
  }

  // Never leave the page marked as resizing if this unmounts mid-drag.
  useEffect(() => {
    // Releasing outside the slider (or losing the window) must still end the drag,
    // or the page would stay in its quiet state indefinitely.
    const end = () => {
      if (!dragging.current) return
      dragging.current = false
      window.clearTimeout(resizingTimer.current)
      document.documentElement.removeAttribute('data-resizing')
    }
    window.addEventListener('pointerup', end)
    window.addEventListener('blur', end)
    return () => {
      window.removeEventListener('pointerup', end)
      window.removeEventListener('blur', end)
      window.clearTimeout(resizingTimer.current)
      document.documentElement.removeAttribute('data-resizing')
    }
  }, [])
  // log.log is stored oldest-first; default display is newest-first (reversed).
  // The footer's "newest/oldest first" toggle flips this.
  const [newestFirst, setNewestFirst] = useState(true)
  // The "Saved ✓" confirmation each download button shows now belongs to SaveButton, which
  // owns one flag per button — see its own note on why they must not be shared.
  const raw = log?.log ?? NO_ENTRIES
  // Memoised for the same reason the rows are: reversing builds a NEW array, and a new array
  // is a new prop, which would re-render every row on each frame of a slider drag no matter
  // how well the row list itself is memoised.
  const entries = useMemo(
    () => (newestFirst ? [...raw].reverse() : raw), [raw, newestFirst])

  // End-of-run summary numbers, written into the DOWNLOADED log file's header.
  // Passed = confirmed success OR success-pending (same as the metrics row /
  // completion pop-up); failed = confirmed failures.
  // Re-measured whenever the number of rows changes, which is what resetKey is for.
  const win = useWindowedRows(entries.length, entries.length)
  // THE SLICE IS MEMOISED TOO (B38, 2026-09-10). `entries.slice(...)` written inline in the JSX below
  // built a fresh array on every render of this panel - and the panel re-renders on every frame
  // of a Rows-slider drag, because the height is its own state. memo(LogRows) compares props by
  // identity, so the memo the comment above LogRows promises never hit once: every frame rebuilt
  // the visible rows. The window's bounds move only when the height crosses a row boundary, so
  // this recomputes exactly when the visible rows could have changed.
  const visibleEntries = useMemo(
    () => entries.slice(win.start, win.end), [entries, win.start, win.end])

  // COUNTED ONCE PER LOG, NOT ONCE PER RENDER. These six passes over every result — up to 1,147
  // of them — ran on every single render of this panel. That includes every frame of dragging
  // the Rows slider, which is a drag over an unmemoised six-pass scan of the whole run.
  //
  // One pass now, and only when the log itself changes. The log is replaced wholesale by its
  // poll (unchanged answers are dropped upstream), so this recomputes exactly when the numbers
  // could have moved and never otherwise.
  const counts = useMemo(() => {
    const tally = (rs: { status?: string }[]) => {
      let pass = 0, fail = 0
      for (const r of rs) {
        if (r?.status === 'success' || r?.status === 'success_pending') pass++
        else if (r?.status === 'failed') fail++
      }
      return { pass, fail, total: rs.length }
    }
    const main = tally(Object.values(log?.results ?? {}))
    const edit = tally(Object.values(log?.edit_results ?? {}))
    return { passed: main.pass, failed: main.fail, mainTotal: main.total,
             editPassed: edit.pass, editFailed: edit.fail, editTotal: edit.total,
             hasEdit: edit.total > 0 }
  }, [log])
  const { passed, failed, editPassed, editFailed, hasEdit } = counts
  // Wall-clock duration between run start and last activity.
  const durationStr = (() => {
    if (!log?.start_time || !log?.end_time) return ''
    const ms = new Date(log.end_time).getTime() - new Date(log.start_time).getTime()
    if (!(ms > 0)) return ''
    const s = Math.floor(ms / 1000), m = Math.floor(s / 60), h = Math.floor(m / 60)
    return h > 0 ? `${h}h ${m % 60}m ${s % 60}s` : m > 0 ? `${m}m ${s % 60}s` : `${s}s`
  })()
  // Real credits spent = starting balance − ending balance (same basis as the
  // "Credits Spent" metric); null when we couldn't read both.
  const creditsUsed = (log?.credit_balance_start != null && log?.credit_balance != null)
    ? log.credit_balance_start - log.credit_balance
    : null

  // THE FAILURE WRITE-UP, fetched from the server rather than built here — the run wrote it at
  // the moment it finished, from records the interface never sees (the site's own words on each
  // failure, the forensic ledger, and Claude's reading where one was available). Rebuilding any
  // of that in the browser would be a second, poorer version of the same file.
  //
  // Asked for in exactly this shape: "a pre written TXT file to review that I could download,
  // review, and then copy and paste if i agree that they are a bug."
  const downloadWriteup = async () => {
    // raw fetch on purpose: reads a text body and the Content-Disposition header — see api.ts's header
    const r = await fetch('/api/failure-writeup')
    // A SERVER ERROR IS NOT A WRITE-UP. fetch resolves on a 500, so without this the error
    // page was saved as the .txt and the button said Saved. Nothing is caught here: the
    // SaveButton owns the outcome and says which it was (C20).
    if (!r.ok) throw new Error(`failure write-up: HTTP ${r.status}`)
    const text = await r.text()
    // The server names the file after the RUN it describes, not the clock, so the name is
    // taken from its header rather than made up here — two write-ups downloaded on the same
    // day would otherwise be indistinguishable.
    const cd = r.headers.get('Content-Disposition') || ''
    const m = cd.match(/filename="([^"]+)"/)
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    a.download = m ? m[1] : 'otoy-failure-writeup.txt'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  // Download the run log as a readable .txt (always chronological, oldest→newest,
  // regardless of the on-screen sort). Client-side Blob → browser download; no
  // backend round-trip, works offline, and produces a clean shareable file.
  const downloadLog = () => {
    if (!raw.length) return
    const line = (e: typeof raw[number]) => {
      let s = `[${e.time}] ${e.phase === 'edit' ? '[edit] ' : ''}${e.status.toUpperCase().padEnd(16)} ${e.model}`
      if (e.duration != null) s += ` · ${e.duration.toFixed(1)}s`
      if (e.error) s += ` · ${e.error}`
      return s
    }
    const header = [
      'OTOY Automation — Run Log',
      '='.repeat(64),
      log?.credit_balance_env ? `Environment:  ${log.credit_balance_env}` : '',
      log?.start_time ? `Started:      ${new Date(log.start_time).toLocaleString()}` : '',
      log?.end_time ? `Ended:        ${new Date(log.end_time).toLocaleString()}` : '',
      durationStr ? `Duration:     ${durationStr}` : '',
      counts.mainTotal ? `Result:       ${passed} passed, ${failed} failed of ${counts.mainTotal}` : '',
      hasEdit ? `Edit pass:    ${editPassed} passed, ${editFailed} failed of ${counts.editTotal}` : '',
      creditsUsed != null ? `Credits used: ${creditsUsed.toLocaleString()}` : '',
      log?.phase ? `Phase:        ${log.phase}` : '',
      '='.repeat(64),
    ].filter(Boolean)
    const text = [...header, ...raw.map(line)].join('\n')
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    const ts = new Date().toISOString().replace(/[:T]/g, '-').replace(/[:.].*$/, '').slice(0, 19)
    a.download = `otoy-run-log-${ts}.txt`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    // The "Saved ✓" cue is SaveButton's now — it shows one after whatever it was given
    // settles, so both files confirm the same way without either knowing about the other.
  }

  return (
    // FIX: the Dashboard wrapper around this panel correctly shrinks via
    // flexbox when the page is tight on space — but a plain block element
    // with a fixed `height` doesn't care that its parent got smaller, it
    // just renders at the full requested height and overflows the (now
    // shrunk) wrapper anyway. maxHeight: '100%' caps this at whatever the
    // wrapper actually has room for, so it prefers the slider's target
    // height but never exceeds the space really available.
    <div
      className="flex min-h-0 flex-col overflow-hidden rounded-panel border border-line bg-card"
      style={{ height, maxHeight: '100%' }}
    >
      {/* (The end-of-run pass/fail summary lives in the DOWNLOADED log file's
          header now — see downloadLog — not as an on-screen strip up here.) */}
      {/* Log entries first, control bar last — the bar (with the Rows
          slider) sits fixed at the panel's bottom edge instead of its top.
          Since this panel grows upward (bottom-anchored) as its height
          increases, a top-docked slider used to shift position in real time
          under the cursor mid-drag; anchored to the bottom, it never moves. */}
      {/* WINDOWED, like both card grids. Six entries per model means a full catalogue run is
          about seven thousand rows here, and roughly thirty are ever on screen. The hook reserves
          the full scroll height from the first frame, so the scrollbar is exactly the length it
          would be with every row built and nothing about scrolling back through a long run
          changes. It also fails open — until it has measured, and any time the numbers look
          wrong, it returns the whole list. */}
      <div
        ref={win.scrollRef}
        // `relative` IS A PRECONDITION OF THE WINDOWER, not decoration — the Catalog's grid
        // carries the same class with the same note. offsetTop is measured against the nearest
        // POSITIONED ancestor, so without this the anchor's position included the ~830px of page
        // above this panel, and the window placed its rows that far up. The right rows were
        // chosen and drawn where you could not see them.
        className="relative flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto px-inset py-1.5 font-mono text-ui-xs"
      >
        {/* Row zero, always present even at zero height — the hook measures the block's top from
            this rather than from the first row, which moves as the window does. */}
        {/* shrink-0 IS LOAD-BEARING. These are flex children in a column, so the browser is free
            to shrink them along the main axis — and a spacer has no content to stop it, so both
            collapsed to nothing. The rows still windowed correctly and the scrollbar was 176px
            for six thousand rows: exactly the "the list stops being all there" failure the
            windowing hook is written to avoid. Caught by the browser test, not by reading. */}
        <div ref={win.anchorRef} className="shrink-0" style={{ height: win.padTop }} aria-hidden />
        <LogRows
          entries={visibleEntries}
          modelTypes={log?.model_types}
          start={win.start}
          probeRef={win.probeRef}
        />
        <div className="shrink-0" style={{ height: win.padBottom }} aria-hidden />
      </div>
      <div className="flex flex-shrink-0 items-center gap-2.5 border-t border-line px-inset py-1.5">
        <span className={SECTION_LABEL}>
          Run Log ·{' '}
          <button
            type="button"
            onClick={() => setNewestFirst(v => !v)}
            data-tip="Click to flip the log order"
            className="hover-tip cursor-pointer font-bold uppercase tracking-caps text-secondary underline decoration-dotted underline-offset-2 transition-colors hover:text-primary"
          >
            {newestFirst ? 'newest first' : 'oldest first'}
          </button>
        </span>
        {/* Two files, side by side, because they answer different questions: the log is
            everything that happened, the write-up is only what FAILED and whose problem each
            one is — the site's failures already written up to send, the app's own listed
            apart. Together because both are "get this out of the app and into something I can
            hand to somebody". */}
        <SaveButton
          onSave={downloadLog}
          disabled={entries.length === 0}
          label="Log"
          tip="Download this run log (.txt)"
          ariaLabel="Download run log"
        />
        <SaveButton
          onSave={downloadWriteup}
          label="Failures"
          tip="Download the failures, sorted by whose problem they are (.txt)"
          ariaLabel="Download failure write-up"
        />
        <div className="flex-1" />
        <span className={GRID_LABEL}>Rows</span>
        {/* markResizing quiets the aurora for the duration of the drag; see its
            comment above for why that is what makes this smooth. */}
        <input
          type="range"
          min={RUNLOG_MIN_HEIGHT}
          max={RUNLOG_MAX_HEIGHT}
          step={10}
          value={height}
          onChange={e => slide(Number(e.target.value))}
          onPointerDown={startDrag}
          onPointerUp={commitHeight}
          onPointerCancel={commitHeight}
          onKeyUp={commitHeight}
          onBlur={commitHeight}
          className="hover-tip h-1 w-20 accent-accent"
          aria-label="Run log rows"
          data-tip="Drag to resize how many run log rows are visible"
        />
      </div>
    </div>
  )
}
