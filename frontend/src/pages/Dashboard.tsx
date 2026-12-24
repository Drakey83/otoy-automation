import { useMemo, useRef, useEffect, useLayoutEffect, useCallback, useState } from 'react'
import type { Model, RunProgress } from '../types'
import { AppHead, BrandBlock } from '../components/AppHead'
import { QueueCard } from '../components/QueueCard'
import { RunControls } from '../components/RunControls'
import { MinimizeToTrayButton } from '../components/MinimizeToTrayButton'
import { QuickGroups } from '../components/QuickGroups'
import { QuickGroupsCompact } from '../components/QuickGroupsCompact'
import { SyncButton } from '../components/SyncButton'
import { StatusBar } from '../components/StatusBar'
import { MetricsRow } from '../components/MetricsRow'
import { useWindowedRows } from '../hooks/useWindowedRows'
import { useWarmViewer } from '../hooks/useWarmViewer'
import { GridMessage, gridState } from '../components/GridMessage'
import { AddModelsPanel } from '../components/AddModelsPanel'
import { RunLogPanel } from '../components/RunLogPanel'
import { InfoTip } from '../components/InfoTip'
import { StatusLegend } from '../components/StatusLegend'
import { EditVerificationToggle } from '../components/EditVerificationToggle'
import { Modal } from '../components/Modal'
import { EnvironmentSelector } from '../components/EnvironmentSelector'
import { ScheduleMiniCalendar } from '../components/ScheduleMiniCalendar'
import { ScheduleCalendarModal } from '../components/ScheduleCalendarModal'
import { ScheduleFormModal } from '../components/ScheduleFormModal'
import { useWarningOptOut } from '../hooks/useWarningOptOut'
import { SlackSetupModal } from '../components/SlackSetupModal'
import { useSchedules } from '../hooks/useSchedules'
import { useSlackManualReport } from '../hooks/useSlackManualReport'
import { ClaudeRow } from '../components/ClaudeRow'
import { SlackReportToggle } from '../components/SlackReportToggle'
import { useArrivalSweep } from '../hooks/useArrivalSweep'
import { useSidebarDensity } from '../hooks/useSidebarDensity'
import { useEnvironments } from '../hooks/useEnvironments'
import type { Schedule } from '../types'
import type { ModelCostEntry } from '../hooks/useModelCosts'
import { BTN, BUSY, DISABLED, SECTION_LABEL } from '../ui'

/** Floor for the queue grid, which is the main column's only stretchy section and so
 *  the only one that can give up height when the window is short.
 *
 *  220px is 2.5 rows of real cards and is the right floor on a normal window. On a
 *  SHORT one it is too generous: at 640x688 (1080p at 150% scaling, snapped to half a
 *  screen) holding 220px here pushed "Add Models to Queue" and the Run Log's controls
 *  off the bottom of the window, where the column's overflow-hidden simply clipped
 *  them — measured 63px past the edge. Below 820px tall the floor drops to ~1.5 rows,
 *  which still shows queue cards (the grid scrolls internally anyway) and keeps every
 *  control reachable. A height media query, so it tracks the WINDOW rather than
 *  needing JS. */
const GRID_FLOOR = 'min-h-[220px] [@media(max-height:820px)]:min-h-[130px]'

interface Props {
  /** The one Claude switch, owned by App so the tab bar, the sidebar row, the Claude page
   *  and the schedule dialog cannot disagree — "these should both toggle on and off
   *  together!" */
  claudeSwitches: { enabled: boolean; setEnabled: (on: boolean) => void }
  models: Model[]
  /** Still fetching the catalogue — see the empty-state comment in the grid below. */
  loading: boolean
  myFavNames: Set<string>
  progress: RunProgress
  syncRunning: boolean
  // Explicit-intent activation for AddModelsPanel's "+" — always means "make
  // this active" (see useModels.ts's setModelActive for why this can't be a
  // generic bidirectional toggle).
  onActivateModel: (name: string) => void
  onToggleMyFav: (name: string) => void
  onStart: () => Promise<{ started: boolean; reason?: string }>
  onStop: () => void | Promise<boolean | void>
  onRetry: () => void
  onReset: () => void
  onReloadModels: () => void
  // onSyncDone is GONE on purpose: the sync result now arrives through the app's shared
  // /api/status poll, which is the only reader of a value that endpoint deletes as it
  // serves it. See App.tsx's sync_result effect.
  onReplaceQueue: (group: 'popular' | 'favorited' | 'my_favorites' | 'unpublished') => void
  onReorderActive: (orderedNames: string[]) => void
  onRemoveFromQueue: (name: string) => void
  // Lifted to App.tsx (not owned here) — the auto-rerun effect there needs
  // the exact same pref state; two independent useEditVerificationPref()
  // calls would desync the moment either one changed it (this bit us once
  // already with StatusLegend).
  editVerificationEnabled: boolean
  setEditVerificationEnabled: (enabled: boolean) => void
  // Per-model estimated-cost cache (lifted to App.tsx alongside RunCostEstimate's
  // identical need, so both read the same single poll instead of duplicating it).
  modelCosts: Record<string, ModelCostEntry>
  // Environment switching moved here from the header (2026-07-10) — disabled
  // while any run/discovery/sync is active, same guard the header version used.
  envDisabled: boolean
}

export function Dashboard({
  claudeSwitches,
  models, loading, myFavNames, progress, syncRunning,
  onActivateModel, onToggleMyFav, onStart, onStop, onRetry, onReset,
  onReloadModels, onReplaceQueue,
  onReorderActive, onRemoveFromQueue,
  editVerificationEnabled, setEditVerificationEnabled,
  modelCosts, envDisabled,
}: Props) {
  const activeModels = useMemo(() => models.filter(m => m.active), [models])
  const results = progress.results
  const editResults = progress.editResults

  // Optimistic "Starting…" — running only flips true once the next 2s
  // status poll sees automation_running.flag.
  const [starting, setStarting] = useState(false)
  // A refusal used to be swallowed here: the button went back to "Start Run" and nothing
  // else happened, which reads as a broken button. The backend now refuses for reasons
  // worth knowing — a previous run still confirming its results with a browser open, or a
  // scheduled run holding the machine — so say which.
  const [startRefused, setStartRefused] = useState<string | null>(null)
  useEffect(() => { if (progress.running) setStarting(false) }, [progress.running])

  useWarmViewer(results)   // see the hook: the first click was 6.8s, now 2.4s
  const doStart = useCallback(async () => {
    setStarting(true)
    const res = await onStart()
    if (!res.started) {
      setStarting(false)
      if (res.reason && res.reason !== 'already running') setStartRefused(res.reason)
    }
  }, [onStart])

  // ── Scheduled runs ────────────────────────────────────────────────────────
  // Owned here rather than in App.tsx: the agenda, the calendar, and the form
  // are all Dashboard-only surfaces (same reasoning as EnvironmentSelector —
  // Catalog has no sidebar to host them).
  const { schedules, slack, claude, reportHosting, saveSchedule, deleteSchedule,
          clearAllSchedules, saveSlackConfig, testSlack, saveClaudeKey,
          saveReportHosting } = useSchedules()
  // Owned here rather than lifted to App.tsx: the sidebar switch is the only
  // reader, so there's no second copy to desync (contrast editVerificationEnabled
  // above, which bit us exactly that way).
  const slackReport = useSlackManualReport()
  // The automation clears the armed flag once the run it belongs to has finished,
  // so re-read it the instant a run ends. Without this the switch would keep
  // showing ON while the stored value had already gone OFF — a control that lies
  // about its own state is worse than no control.
  const wasRunningRef = useRef(false)
  useEffect(() => {
    if (wasRunningRef.current && !progress.running) slackReport.reload()
    wasRunningRef.current = progress.running
  }, [progress.running, slackReport.reload])
  // Reused read-only, for the form's environment picker — useEnvironments is a
  // plain fetch-on-mount hook, so a second consumer costs one extra GET.
  const { order: envOrder, active: activeEnv } = useEnvironments()
  // Calendar open-state carries the day the mini calendar was clicked on (if
  // any) so the full view can land on that month with the day highlighted.
  const [calendarOpen, setCalendarOpen] = useState<{ focus?: string } | null>(null)
  const [slackOpen, setSlackOpen] = useState(false)
  // null = closed. `editing` null with a date = creating on that day.
  const [scheduleForm, setScheduleForm] = useState<{ editing: Schedule | null; date?: string } | null>(null)

  // Non-null when Windows refused to register a saved schedule. The schedule is
  // still saved; it just cannot fire, and the user has to be told that plainly
  // rather than discovering it when a run never happens.
  const [scheduleTaskError, setScheduleTaskError] = useState<string | null>(null)

  const handleSaveSchedule = useCallback(async (sch: Schedule) => {
    const res = await saveSchedule(sch)
    setScheduleForm(null)
    if (res && res.task_registered === false) {
      setScheduleTaskError(res.task_message || 'Windows would not accept the scheduled task.')
    }
  }, [saveSchedule])

  const handleDeleteSchedule = useCallback(async (id: string) => {
    await deleteSchedule(id)
    setScheduleForm(null)
  }, [deleteSchedule])

  const handleClearAllSchedules = useCallback(async () => {
    const res = await clearAllSchedules()
    setScheduleForm(null)
    // Windows can refuse to remove a task on a managed machine. Saying nothing would
    // leave the user believing everything is cleared while tasks still fire.
    if (res?.task_failures?.length) {
      setScheduleTaskError(
        'The schedules were cleared, but Windows would not remove '
        + `${res.task_failures.length} of the tasks behind them, so they may still fire: `
        + res.task_failures.join('; '),
      )
    }
  }, [clearAllSchedules])

  // ── Adaptive sidebar ──────────────────────────────────────────────────────
  // The sidebar must never scroll and must never drop a control, so it compacts
  // itself by MEASURING rather than by guessing from the viewport height — the
  // content's height depends on runtime state (Edit Verification grows the
  // Status Key), which a media query can't see. contentKey re-triggers the
  // measurement whenever something that affects height changes.
  // Lifted out of QuickGroupsCompact on purpose: that component is unmounted and
  // remounted whenever the measured density crosses its threshold (or the sidebar
  // re-measures after a resize), which reset its internal selection back to
  // "Popular" and made the dropdown look like it wasn't remembering choices.
  const [quickGroupSel, setQuickGroupSel] = useState<'popular' | 'favorited' | 'my_favorites' | 'unpublished'>('popular')
  const sidebarRef = useRef<HTMLDivElement | null>(null)
  // The third argument holds the spacing still while a run is on — see the hook.
  const density = useSidebarDensity(sidebarRef, `${editVerificationEnabled}:${schedules.length}`,
                                    progress.running)

  // Edit verification roughly doubles the run's time and credit cost (every
  // confirmed success gets resubmitted through its Edit form automatically,
  // with no per-run prompt to opt out) — warn before committing to that,
  // rather than let it happen silently just because the toggle was left on
  // from an earlier session.
  const [confirmEditStart, setConfirmEditStart] = useState(false)
  // "Don't warn me again", remembered in ui_prefs.json like the app's other opt-outs so it
  // survives a reinstall. Its own key: this is the per-START warning, separate from the
  // one shown when the setting is first turned on.
  const { hidden: editStartWarningHidden, hideFromNowOn: hideEditStartWarning } =
    useWarningOptOut('editVerifyStartHideWarning')
  const [dontWarnEditStart, setDontWarnEditStart] = useState(false)
  const handleStart = useCallback(() => {
    if (editVerificationEnabled && !editStartWarningHidden) {
      setDontWarnEditStart(false)   // never carry a previous session's tick into a new one
      setConfirmEditStart(true)
    }
    else doStart()
  }, [editVerificationEnabled, editStartWarningHidden, doStart])

  // Same pattern for Cancel — the click writes a stop flag the automation
  // process only notices on its next poll (up to a few seconds), so without
  // this the button looked unresponsive even though the click registered.
  const [stopping, setStopping] = useState(false)
  useEffect(() => { if (!progress.running) setStopping(false) }, [progress.running])
  const handleStop = useCallback(() => {
    setStopping(true)
    onStop()
  }, [onStop])

  const [addModelsOpen, setAddModelsOpen] = useState(false)

  // Whether the Queue grid is currently showing Phase-2 (edit-test) results
  // instead of the original run's. Auto-flips on the moment Phase 2 starts
  // (so the grid visually replays waiting→running→pending→confirmed for
  // the edit-test pass, same as the main run), then stays wherever the user
  // leaves it afterward — no forced revert once edit_complete, since they
  // may want to keep reviewing the edit results right after they land.
  const [viewingEditResults, setViewingEditResults] = useState(false)
  const hasEditResults = Object.keys(progress.editResults).length > 0
  useEffect(() => {
    // Auto-flip TO edit view when Phase 2 starts. Auto-flip BACK to the
    // Original view when a fresh MAIN run begins (phase === 'main') — otherwise
    // the edit view left over from a previous edit-test pass stays pinned and
    // the new main run's live card/metric updates are invisible (they'd render
    // the empty edit_results instead). After edit_complete we still leave the
    // view wherever the user put it (they may be reviewing edit results).
    if (progress.phase === 'edit_running') setViewingEditResults(true)
    else if (progress.phase === 'main') setViewingEditResults(false)
  }, [progress.phase])

  // Whether the queue's initial cascading reveal has already happened.
  // .animate-card-in's delay is `min(index, 20) * 35ms` with fill-mode
  // `both`, which holds the PRE-animation state (opacity: 0) for the entire
  // delay — great for the one-time "everything cascades in" moment on first
  // load, but every card added afterward is ALSO a "first appearance" by
  // definition, so it got the same treatment: a model landing at index 26
  // rendered fully invisible for up to 700ms after being added, before
  // finally fading in — read as "the card didn't get added / got deleted,
  // then corrected itself" once the delay elapsed. (A per-name "seen" set
  // was tried first and didn't fix this — a freshly-added model is ALWAYS
  // unseen, so it never skipped the delay.) Flipped true after the first
  // render that actually HAD cards — not after the first render, full stop:
  // models load async, so render #1 is an empty grid, and flipping there
  // killed the load cascade entirely (the flag was already true by the time
  // any card existed). Every card added after the first populated render
  // gets index 0 (no delay) regardless of its position.
  // ONE LATCH PER GRID, FOR THE PAGE — not a ref that dies with the mount. App.tsx renders the
  // page as <main key={tab}>, so switching to the Catalog and back REMOUNTS this, and a ref
  // reset to false made the whole grid "never swept" again: every card the window mounted from
  // then on came in at opacity 0, and scrolling during that window is what leaves a hole. See
  // useArrivalSweep for why the flag has to outlive the mount rather than every remount path
  // being hunted down.
  // The queue's arrival is finished the moment it has any cards at all — they all mount in one
  // render, unlike the catalogue's thousand, which is why the two grids keep their own condition
  // and share only the latch.
  //
  // AND THE NAMES-KEY THIS REPLACED IS GONE, deliberately. It existed to be an effect's
  // dependency: the flag used to be set in a useEffect, and keying that on the count alone
  // missed a Quick Groups "Replace" that swapped a same-size set (twelve favourites for twelve
  // popular) — the flag stayed stuck and every later single add cascaded. There is no effect
  // now; the latch is read during render and Replace resets it explicitly, so the dependency it
  // was built for does not exist. Keeping it would have meant a memo computed every render for
  // nothing, and the first draft of this line kept it alive with `activeNamesKey.length >= 0` —
  // a condition that is always true, which is worse than deleting it because it reads as though
  // it means something.
  const [hasRevealed, resetArrivalSweep] = useArrivalSweep('queue', activeModels.length > 0)

  // Quick Groups "Replace" swaps the ENTIRE active set in one shot — worth
  // the same cascading reveal as the initial page load (a dozen+ cards
  // landing at once), not the instant no-delay treatment single adds get.
  // Resetting the ref here forces the next render (the one that actually
  // shows the replaced set) to compute real stagger indices; the effect
  // above flips it back true right after, so any single add immediately
  // following stays instant.
  //
  // replaceGen is folded into every QueueCard's key below. Reason: if the
  // new set overlaps the old one (e.g. a favorited model was already
  // active), React matches that card's key across the swap and keeps its
  // EXISTING dom node — it just moves position, it never remounts, so it
  // never plays the entrance animation at all. Meanwhile genuinely new
  // names DO mount fresh and DO cascade. The result was some cards popping
  // in with stagger while others snapped instantly, at seemingly arbitrary
  // positions — reported as "random and out of order." Bumping this counter
  // changes every card's key at once, forcing a full remount of the entire
  // queue on Replace specifically, so the whole set cascades together
  // uniformly. Untouched by drag-reorder or single add/remove — the counter
  // only changes here, so those keep their normal key-preserving behavior.
  const [replaceGen, setReplaceGen] = useState(0)
  const handleReplaceQueue = useCallback((group: 'popular' | 'favorited' | 'my_favorites' | 'unpublished') => {
    resetArrivalSweep()
    setReplaceGen(g => g + 1)
    onReplaceQueue(group)
  }, [onReplaceQueue])

  const gridRef = useRef<HTMLDivElement>(null)

  // Drag-reorder state lives in React state now, not a ref mutated by raw
  // addEventListener callbacks reaching into the DOM via classList.add/
  // remove. That imperative approach is what caused a real, shipped bug:
  // onDragStart added 'border-dashed' but no cleanup path ever removed it
  // (onDragEnd/onDrop only ever cleared 'opacity-30' and the shadow
  // classes), so any drag — including one accidentally started by a pixel
  // of real-mouse jitter crossing the browser's own drag-initiation
  // threshold, which never happens with a scripted click — left that card
  // with a permanent dashed border no future render would ever clear,
  // since React only rewrites a className when its OWN computed value
  // changes. Driving every visual from state removes the entire class of
  // bug: there is no "stuck" possible, because nothing is ever mutated
  // outside of what gets computed fresh on the next render.
  const [dragging, setDragging] = useState<{ name: string; target: string | null; before: boolean } | null>(null)

  // ── Smooth reorder (FLIP) ────────────────────────────────────────────────
  // Without this, inserting/moving the drop-gap reflows the CSS grid and every
  // other card SNAPS to its new cell instantly — the "glitching around" the
  // user disliked. FLIP fixes it: remember each card's last screen position,
  // let the browser move it, then animate it FROM the old position TO the new
  // one via a transform transition, so it glides. `flipActive` is true during a
  // drag and for a short beat after the drop; while it's on we freeze the
  // ambient card-float (a CSS transform animation) so it can't override the
  // inline FLIP transform (a running animation always wins over inline style).
  const [flipActive, setFlipActive] = useState(false)
  const flipPrev = useRef<Map<string, { left: number; top: number }>>(new Map())
  const flipEndTimer = useRef<number | undefined>(undefined)
  const endFlipSoon = useCallback(() => {
    if (flipEndTimer.current) window.clearTimeout(flipEndTimer.current)
    // keep float frozen until the drop's glide finishes, then resume it
    flipEndTimer.current = window.setTimeout(() => setFlipActive(false), 320)
  }, [])


  const handleCardDragStart = useCallback((name: string) => {
    if (flipEndTimer.current) window.clearTimeout(flipEndTimer.current)
    setFlipActive(true)
    setDragging({ name, target: null, before: true })
  }, [])
  // dragend fires on the source element no matter how the drag concluded —
  // dropped on a valid target, dropped nowhere, or cancelled with Escape —
  // so this is the one place guaranteed to run and clear state. Compare to
  // the old code's onDragEnd, which also had to remember to clear the ref
  // AND every possible stuck class by hand.
  const handleCardDragEnd = useCallback(() => { setDragging(null); endFlipSoon() }, [endFlipSoon])

  const handleGridDragOver = useCallback((e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    if (!dragging) return
    const card = (e.target as HTMLElement).closest<HTMLElement>('[data-name]')
    if (!card || card.dataset.name === dragging.name || card.getAttribute('draggable') !== 'true') return
    const rect = card.getBoundingClientRect()
    const before = e.clientY < rect.top + rect.height / 2
    const target = card.dataset.name ?? null
    // Bail out of the state update when nothing actually changed — dragover
    // fires continuously as the pointer moves, and setState-to-an-equal-
    // value still schedules a render; this keeps a stationary drag from
    // re-rendering the whole grid every few milliseconds for no reason.
    setDragging(prev => (prev && prev.target === target && prev.before === before) ? prev : (prev ? { ...prev, target, before } : prev))
  }, [dragging])

  const handleGridDrop = useCallback((e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    const current = dragging
    setDragging(null)
    endFlipSoon()  // keep float frozen so the dropped card's glide-into-place completes
    if (!current || !current.target || current.name === current.target) return

    const order = activeModels.map(m => m.name)
    const fromIdx = order.indexOf(current.name)
    if (fromIdx === -1) return
    order.splice(fromIdx, 1)
    const targetIdx = order.indexOf(current.target)
    if (targetIdx === -1) return
    order.splice(current.before ? targetIdx : targetIdx + 1, 0, current.name)
    onReorderActive(order)
  }, [dragging, activeModels, onReorderActive, endFlipSoon])

  // MOVING A CARD WITHOUT A POINTER. Same rebuild the drop above produces, so there is one
  // definition of what reordering means and the two cannot drift apart.
  //
  // ALT+ARROW rather than a bare arrow: an unmodified arrow on a focused card is how somebody
  // expects to move BETWEEN cards, and taking it for "move the card itself" would break
  // navigation to fix ordering. The app's shortcut layer ignores anything with a modifier, so
  // Alt is free.
  const moveCard = useCallback((name: string, delta: number) => {
    const order = activeModels.map(m => m.name)
    const from = order.indexOf(name)
    const to = from + delta
    if (from === -1 || to < 0 || to >= order.length) return
    order.splice(to, 0, order.splice(from, 1)[0])
    onReorderActive(order)
    // Keep the keyboard on the card that moved, or a second press acts on whatever slid into
    // its place — which reads as the card jumping around on its own.
    requestAnimationFrame(() => {
      const el = document.querySelector<HTMLElement>(`[data-name="${CSS.escape(name)}"]`)
      el?.focus()
    })
  }, [activeModels, onReorderActive])

  // The visible "gap" — user-requested replacement for the old thin accent
  // line: instead of just highlighting the target card's edge, an actual
  // empty placeholder slot is inserted into the grid at the drop position,
  // so the surrounding cards visibly reflow to make room for it (CSS grid
  // repositions automatically whenever the child list changes). The
  // dragged card itself stays mounted at its own original position — same
  // key, same DOM node — just dimmed via isDragging, both because removing
  // a draggable element from the DOM mid-drag risks the browser cancelling
  // the native drag operation outright, and because React only ever needs
  // to move/restyle an existing node here, never create or destroy one.
  type QueueDisplayItem = { kind: 'card'; model: Model } | { kind: 'gap' }
  const displayItems = useMemo<QueueDisplayItem[]>(() => {
    const items: QueueDisplayItem[] = activeModels.map(m => ({ kind: 'card', model: m }))
    if (!dragging?.target) return items
    const targetIdx = items.findIndex(it => it.kind === 'card' && it.model.name === dragging.target)
    if (targetIdx === -1) return items
    items.splice(dragging.before ? targetIdx : targetIdx + 1, 0, { kind: 'gap' })
    return items
  }, [activeModels, dragging])

  // THE SAME WINDOWING AS THE CATALOGUE, and it is the same problem: a full queue is every
  // model in the catalogue, so this grid builds eleven hundred cards and keeps them all mounted
  // for the length of a run that lasts hours. The catalogue was windowed and this was not, which
  // is the harder half of the two — a queue card carries a result picture, a status plate and a
  // live countdown, so its cost per card is higher, and it is the screen someone actually sits
  // and watches.
  //
  // EXCEPT WHILE DRAGGING, and that exception is load-bearing rather than cautious. Reordering
  // is a native HTML drag, and removing the dragged element from the DOM mid-drag makes the
  // browser cancel the operation outright — which is why the dragged card deliberately stays
  // mounted at its original position instead of being moved. Windowing removes elements from the
  // DOM by design, so a drag that scrolls far enough would drop the card being dragged. While a
  // drag is live the whole list renders; a drag lasts seconds and the frames it costs are frames
  // nobody is measuring.
  const queueWin = useWindowedRows(displayItems.length, `${replaceGen}|${displayItems.length}`)
  const windowing = !dragging
  const visibleItems = windowing
    ? displayItems.slice(queueWin.start, queueWin.end)
    : displayItems

  // THE GLIDE, and two things it was doing on every single render of this screen.
  //
  // It had NO DEPENDENCY ARRAY, so it ran after every Dashboard render — a querySelectorAll over
  // the whole grid plus an offsetLeft/offsetTop read per card, forcing a synchronous layout, on
  // renders that had nothing to do with card positions. It only needs to run when the list, the
  // drag, or the glide state changes.
  //
  // And it interleaved reads with writes: measure a card, style a card, measure the next. Each
  // write invalidates the layout the next read needs, so the browser recomputes it once per card
  // — the textbook thrash, at its worst during exactly the drag it exists to make smooth. Now
  // measured in one pass and written in a second.
  useLayoutEffect(() => {
    const grid = gridRef.current
    if (!grid) return
    const cards = Array.from(grid.querySelectorAll<HTMLElement>('[data-name]'))

    // PASS ONE — read only.
    const next = new Map<string, { left: number; top: number }>()
    const measured: { el: HTMLElement; name: string; left: number; top: number }[] = []
    for (const el of cards) {
      const name = el.dataset.name
      if (!name) continue
      // LAYOUT position (offsetLeft/Top), NOT getBoundingClientRect: layout coords are
      // independent of scrolling AND of any in-progress FLIP transform, so measuring them can't
      // compound into cards flying around when the grid auto-scrolls mid-drag or a glide hasn't
      // finished yet.
      const left = el.offsetLeft
      const top = el.offsetTop
      next.set(name, { left, top })
      measured.push({ el, name, left, top })
    }

    // PASS TWO — write only. Nothing below reads a layout property.
    if (flipActive) {
      for (const { el, name, left, top } of measured) {
        // Don't glide the card being dragged — it stays put (dimmed) under the cursor.
        if (dragging && name === dragging.name) continue
        const prev = flipPrev.current.get(name)
        if (!prev) continue
        const dx = prev.left - left
        const dy = prev.top - top
        if (!dx && !dy) continue
        // Sanity clamp: a real reorder move is at most a few rows/cols; anything huge means a
        // layout jump we shouldn't animate (avoids any fly-across).
        if (Math.abs(dx) > 2000 || Math.abs(dy) > 2000) continue
        el.style.transition = 'none'
        el.style.transform = `translate(${dx}px, ${dy}px)`
        requestAnimationFrame(() => {
          el.style.transition = 'transform 260ms cubic-bezier(0.2, 0.8, 0.2, 1)'
          el.style.transform = ''
        })
      }
    }
    flipPrev.current = next
  }, [displayItems, flipActive, dragging])

  const handleRemove = useCallback((name: string) => onRemoveFromQueue(name), [onRemoveFromQueue])

  const navpill = 'rounded-control border px-3 py-1.5 text-ui-xs font-semibold transition-all duration-150'

  return (
    <div className="flex h-full overflow-hidden">

      {/* Sidebar — full height, left of the header (mockup .sidebar). Raised
          above the main content (z-10) so its right-edge drop shadow bleeds
          over it instead of being painted underneath. */}
      {/* No scrolling, period (2026-07-10, explicit user request: "I want
          no scroll left and right, and only use this area"). Environments
          is pinned to the BOTTOM of the sidebar (mt-auto below, user
          request: "move it to the bottom of the sidebar") — it grows
          upward into whatever space is left below the other sections
          instead of needing to hide them (an earlier collapse-with-
          placeholder-message attempt was explicitly rejected). */}
      {/* data-sidebar: App.tsx measures this edge to decide whether the centred
          header pill has room beside it, or needs a row of its own. */}
      <div ref={sidebarRef} data-sidebar style={{ gap: 'var(--sidebar-gap, 10px)' }}
        className="relative z-10 flex w-[228px] flex-shrink-0 flex-col overflow-x-hidden overflow-y-auto bg-panel px-3.5 py-2.5 shadow-[var(--shadow-bar-right)] backdrop-blur-xl backdrop-saturate-135">
        <BrandBlock eyebrow="Generation Pipeline" title="Automation Monitor" env={activeEnv ?? undefined} />
        <div className="hr-shadow-line sb-divider -mx-3.5" />
        <RunControls progress={progress} onStop={onStop} onRetry={onRetry} models={models} modelCosts={modelCosts} />
        <div className="hr-shadow-line sb-divider -mx-3.5" />
        {/* Responsive hide (2026-07-10, user correction: "only hide the
            other fields [when] my screen shrinks to a smaller size" — NOT
            tied to whether an environment is being edited). A real CSS media
            query on the window's actual height, so it reacts to resizing
            the app window directly, no JS/state involved. Thresholds are
            measured, not guessed: with an Edit URL panel open, the sidebar
            needs ~1059px with everything shown, ~843px with Quick Groups
            hidden, ~721px with Quick Groups + Status Key both hidden. */}
        {/* Quick Groups COLLAPSES rather than disappearing (user request: a
            dropdown when space is tight beats removing the feature). Which form
            is used comes from MEASURING the sidebar, not from a viewport
            threshold — a threshold both collapsed this while 90px of empty space
            was still available and, tuned with Edit Verification OFF, let the
            column overflow and clip the tray button once it was ON. */}
        {/* QUICK GROUPS COMPACT FIRST now, at density 1 — the Status Key follows at 2.
            The old order collapsed the Status Key first, on the reasoning that it is purely
            informational. But turning Edit Verification ON is what makes the sidebar run out
            of room, and it does that by ADDING two rows to the Status Key — so the first
            thing that happened was the key collapsing and hiding the very rows just switched
            on. Compacting here loses nothing either: all four groups stay present and
            selectable, which is the same never-hide guarantee. */}
        {density < 1 ? (
          <QuickGroups models={models} myFavNames={myFavNames} onReplaceQueue={handleReplaceQueue} />
        ) : (
          <QuickGroupsCompact
            models={models}
            myFavNames={myFavNames}
            onReplaceQueue={handleReplaceQueue}
            selected={quickGroupSel}
            onSelect={setQuickGroupSel}
          />
        )}
        {/* No divider before Sync: it acts ON the Quick Groups above it (it's what
            refreshes Popular and Favorites), so a separator between them read as
            splitting apart two halves of one thing. */}
        <div className="sb-tight"><SyncButton syncRunning={syncRunning} /></div>
        <div className="hr-shadow-line sb-divider -mx-3.5" />
        {/* NOTHING in this sidebar is ever hidden — every section only ever
            COMPACTS (user requirement: "you cant just hide something without a
            way to unhide it"). The Status Key compacts at density 2 — AFTER Quick Groups —
            because Edit Verification's two extra rows land here, and collapsing this first
            hid exactly what had just been turned on. Its rows become one row of swatches that
            still name and explain each colour on hover. */}
        <StatusLegend editVerificationEnabled={editVerificationEnabled} compact={density >= 2} />
        <div className="hr-shadow-line sb-divider -mx-3.5" />
        <EditVerificationToggle editVerificationEnabled={editVerificationEnabled} setEditVerificationEnabled={setEditVerificationEnabled} />
        <div className="hr-shadow-line sb-divider -mx-3.5" />
        {/* Moved here from the header (2026-07-10) — Catalog has no
            persistent sidebar, so environment-switching is Dashboard-only by
            explicit user choice (it's more a setup action than something
            done while browsing models). Sits in normal flow right after
            Edit Verification (2026-07-10 — NOT pinned to the bottom with
            mt-auto: that left a large dead gap when collapsed; the user
            wants it positioned here and to grow downward when a panel
            opens, not anchored to the window's bottom edge). */}
        <div>
          <div className={`mb-2 ${SECTION_LABEL}`}>
            Environments
          </div>
          {/* Switching environments also RESETS the run log. The results on screen
              belong to the environment you just left — same model names, different
              environment, different outcomes — so leaving them up reads as if they
              describe the new one. Reset is also what unlocks queue drag-reorder,
              which would otherwise stay locked by the old run's cards. */}
          <EnvironmentSelector
            disabled={envDisabled}
            onSwitched={() => { void onReset(); onReloadModels() }}
          />
        </div>
        {/* Scheduled Runs mini calendar — fills the sidebar's empty stretch
            between Environments and the bottom-anchored tray button. Last to go
            (density 3), and only if compacting everything above still isn't
            enough for the window. */}
        <div className="hr-shadow-line sb-divider -mx-3.5" />
        <ScheduleMiniCalendar
          schedules={schedules}
          onOpenCalendar={dateKey => setCalendarOpen({ focus: dateKey })}
          onNewSchedule={() => setScheduleForm({ editing: null })}
          compact={density >= 3}
        />
        {/* Grouped WITH Scheduled Runs, no divider between them: both are about
            reporting to Slack, so the user reads them as one subject even though
            this switch governs runs started by hand and scheduled runs always
            report. Sitting beside Edit Verification implied it was a run setting. */}
        {/* gap-1.5: the two rows sat in this wrapper with nothing between them, so their
            borders touched and read as one squashed control. sb-tight pulls the GROUP up
            toward the section above; it says nothing about the space inside it. */}
        <div className="sb-tight flex flex-col gap-1.5">
        {/* WITH the Slack row and not on its own: both answer "what happens to this run's
            results once it finishes" — one posts them to the team, the other decides how well
            the failure write-up is written. Grouped so they read as one subject, and one line
            each because the sidebar's fit is measured and tight. */}
        <ClaudeRow claude={claude} onSaveKey={saveClaudeKey}
                   enabled={claudeSwitches.enabled}
                   setEnabled={claudeSwitches.setEnabled} />
        <SlackReportToggle
          enabled={slackReport.enabled}
          setEnabled={slackReport.setEnabled}
          slackConfigured={slack.configured}
          onOpenSlackSetup={() => setSlackOpen(true)}
        />
        </div>
        {/* ANCHORED to the very bottom of the sidebar (mt-auto pushes it down
            past any empty space), with a divider above it. Renders nothing
            outside the desktop shell.

            No mt-auto: it absorbed every pixel of surplus into this one gap,
            which is what produced the large empty pocket above this button — and
            worse, it hid the surplus from the fit measurement (scrollHeight then
            equals clientHeight no matter how much room there is), so the sidebar
            could never tell that it had space to un-compact. Spare space is now
            shared evenly across all the gaps instead.

            shrink-0 on the wrapper is load-bearing: as the LAST flex child of an
            overflow-hidden column, this button is the first thing to be squashed
            or clipped when the sidebar runs even slightly over — which is exactly
            what happened when Edit Verification was switched on (user-reported
            2026-07-28: the button disappeared entirely). It must never be the
            thing that yields; the collapsible Quick Groups above yields instead. */}
        {/* The tray button reaching the sidebar's FOOT on a tall screen is the even-spread's
            job (useSidebarDensity distributes every spare pixel into the gaps, so the last
            child ends at the bottom edge) — NOT mt-auto's, which is the documented old bug
            above. The 4K "everything at the top with a void underneath" was the spread
            FROZEN mid-run at a smaller window's value: see the availChanged unfreeze in
            useSidebarDensity (2026-08-22). */}
        {/* IN NORMAL FLOW, LAST — nothing fancier. Reaching the sidebar's bottom at every
            height is the spacing distributor's job (useSidebarDensity spreads every spare
            pixel into the gaps, so the last child ends at the bottom edge; the mid-run
            freeze that broke this on 4K is fixed by its availChanged unfreeze). Two
            fancier ideas both failed in front of the owner the same day (2026-08-22):
            mt-auto blinds the fit measurement (documented above), and a sticky footer
            fought the distributor — it floated mid-air with a void below when the column
            fit, and its translucent glass let a divider show through the button as "a
            line running through it". The plain version has neither failure mode. */}
        <div className="hr-shadow-line sb-divider -mx-3.5 shrink-0" />
        <div className="shrink-0">
          <MinimizeToTrayButton />
        </div>
      </div>

      {/* Main area. Run Log is now a genuine shrinkable flex item (see its
          wrapper below and RunLogPanel itself), so pushing its slider high
          makes it compress to fit instead of overflowing — back to
          overflow-hidden since there's nothing that still needs to scroll. */}
      <div className="flex flex-1 flex-col overflow-hidden">
        <AppHead eyebrow="Generation Pipeline" title="Automation Monitor" showBrand={false}>
          <button
            type="button"
            onClick={onReset}
            disabled={progress.running}
            className={`hover-tip ${navpill} border-line bg-card text-secondary hover:border-line-accent hover:bg-card-hover ${DISABLED}`}
            data-tip="Clear run history — also unlocks completed cards for drag-reorder"
          >↺ Reset</button>
          {progress.running ? (
            <button
              type="button"
              onClick={handleStop}
              disabled={stopping}
              className={`${navpill} border-err/30 bg-err/12 text-err ${BUSY}`}
            >{stopping ? '■ Stopping…' : '■ Cancel'}</button>
          ) : (
            <button
              type="button"
              onClick={handleStart}
              disabled={activeModels.length === 0 || starting}
              className={`${navpill} sheen border-line-accent bg-accent-dim text-accent hover:shadow-[var(--shadow-glow)] ${DISABLED}`}
            >{starting ? '▶ Starting…' : `▶ Start Run (${activeModels.length})`}</button>
          )}
        </AppHead>

        <StatusBar progress={progress} viewingEditResults={viewingEditResults} />
        <div className="hr-shadow-line flex-shrink-0" />
        <MetricsRow progress={progress} viewingEditResults={viewingEditResults} />

        <div className="flex flex-shrink-0 items-baseline gap-2 px-4 pb-2">
          <span className="text-ui-lg font-light tracking-label text-primary">Model Status</span>
          <span className="text-ui-xs text-secondary">· drag queued cards to reorder, or focus one and hold Alt with the arrow keys — completed/running/failed cards can't move</span>
          {hasEditResults && (
            <div className="ml-auto flex items-center gap-1.5">
              <div className="flex items-center gap-1 rounded-control border border-line-strong bg-card p-0.5 text-ui-2xs font-semibold">
                <button
                  type="button"
                  onClick={() => setViewingEditResults(false)}
                  className={`rounded-tight px-2 py-1 transition-colors duration-150 ${!viewingEditResults ? 'bg-accent-dim text-accent' : 'text-secondary'}`}
                >Original</button>
                <button
                  type="button"
                  onClick={() => setViewingEditResults(true)}
                  className={`rounded-tight px-2 py-1 transition-colors duration-150 ${viewingEditResults ? 'bg-accent-dim text-accent' : 'text-secondary'}`}
                >Edit Test</button>
              </div>
              <InfoTip tip="Two independent result sets for this same run — Edit Test reruns each confirmed success through its Edit form with randomized settings. Not a history of past runs." />
            </div>
          )}
        </div>

        {/* flex-1 + min-h so this is the ONE flexible region: Add Models
            (open/closed) and Run Log (its row slider) are content-sized and
            anchor to the bottom, encroaching on this space as they grow —
            but never below ~3.5 rows of cards, guaranteed by min-h.
            A plain box-shadow (inset or not) is painted BEHIND the cards —
            their opaque backgrounds cover it, so it only ever showed in the
            thin gap below the last row. The gradient overlay below paints in
            front of the cards instead (pointer-events-none keeps drag/click
            working). FIX: it used to be `sticky` inside the scrolling grid,
            which only "sticks" once the grid actually needs to scroll — with
            room to spare (Add Models collapsed, Run Log small) the cards fit
            without scrolling, sticky fell back to static, and the overlay
            landed right after the last card instead of the true bottom edge,
            leaving a gap before the line. Now it's `absolute` on a wrapper
            OUTSIDE the scrolling element, so it's always pinned to the
            wrapper's true bottom edge — touching the line below — no matter
            whether the grid is scrolled, and spans the full wrapper width
            (no padding on the wrapper) instead of needing negative margins. */}
        {/* flex-[0_100_100%] — basis:100% is large/unambiguous (flex-1's 0%
            basis contributed ZERO shrink weight; flex-auto's "auto" resolves
            an overflow-y-auto element to a small intrinsic size, not real
            content height — both tried and failed earlier). shrink:100 (not
            the default 1) makes Queue's shrink weight dominate Run Log's and
            Add Models' by ~100x, so with proportional CSS shrink math, Queue
            absorbs virtually the entire deficit FIRST, converging on its
            220px floor before Run Log gives up anything — matching "Run Log
            gets whatever it asks for (up to its own max), Queue gets what's
            left, down to 2.5 rows." Below the floor, browsers clamp Queue at
            min-h and redistribute remaining deficit to Run Log automatically
            (verified: Queue lands ~229px with Run Log maxed, i.e. Run Log
            keeps ~all of its 514px ask). grow:0 — irrelevant either way,
            since basis:100% already exceeds available space, so this is
            always in shrink mode, never grow. 220px = measured 2.5 rows of
            real queue cards (76px card + 10px gap → 210px of grid content)
            + the grid's own pb-2.5 (10px). */}
        {/* An empty list and a list that has not arrived are DIFFERENT STATES. Testing only
            `length === 0` meant a cold start announced "No models in queue" and then replaced
            it with a full grid — telling the operator to go and fix something that was never
            wrong. Both sentences live in GridMessage now, shared with the catalogue. */}
        {gridState(loading, activeModels.length) !== 'ready' ? (
          <div className={`flex ${GRID_FLOOR} flex-[0_100_100%] flex-col ${
            loading ? '' : 'shadow-[inset_0_-14px_16px_-12px_rgba(0,0,0,0.55)]'}`}>
            {gridState(loading, activeModels.length) === 'loading'
              ? <GridMessage title="Loading the catalogue…" />
              : <GridMessage icon="◻" title="No models in queue"
                             hint="Switch to Catalog to select models" />}
          </div>
        ) : (
          // Faint accent tint while viewing edit-test results — a subtle,
          // always-visible cue that this isn't the original run's data,
          // distinct from the color/wording changes in StatusBar/MetricsRow.
          <div className={`relative ${GRID_FLOOR} flex-[0_100_100%] ${viewingEditResults ? 'bg-accent-dim/25' : ''}`}>
            <div
              ref={(el) => { gridRef.current = el; queueWin.scrollRef(el) }}
              onDragOver={handleGridDragOver}
              onDrop={handleGridDrop}
              // overflow-y-scroll (not -auto) forces the scrollbar track to
              // be permanently present, even when content doesn't need to
              // scroll yet — belt-and-suspenders alongside scrollbar-gutter:
              // stable below. The failure mode this guards against: the
              // moment a new card pushes content past the visible height,
              // an auto scrollbar appears and eats ~15px of width — right at
              // that threshold, auto-fill's computed column count can drop
              // by one for a single frame before layout settles, flashing
              // an empty "phantom" gap where the dropped column used to be.
              // scrollbar-gutter:stable alone should prevent this, but it's
              // a newer property with engine-specific quirks (confirmed:
              // reproduces in the packaged app's WebView2 but not in a
              // vanilla Chromium test build) — forcing the scrollbar itself
              // present is the older, universally-supported mechanism that
              // guarantees available width never shifts, on every engine.
              // Column MINIMUM shrinks with the window, so cards get smaller instead
              // of fatter. auto-fill fits as many columns as the minimum allows and
              // then 1fr stretches them to fill the row — so when the column is
              // narrow, FEWER columns fit and each one balloons: at 1080p snapped to
              // half a screen the same card went from ~177px to ~245px wide, which is
              // what "why are these so huge" was about. Lowering the minimum lets one
              // more column fit, which is what actually makes each card smaller.
              // Above 1200px nothing changes, so a normal window looks exactly as
              // before.
              // `relative` SO THE WINDOWER MEASURES AGAINST THIS BOX rather than against
              // whatever happens to be positioned above it. offsetTop is relative to the nearest
              // POSITIONED ancestor, and getting that wrong feeds the scroll distance into the
              // measurement of where row zero is.
              className={`relative grid h-full auto-rows-min content-start gap-2.5 overflow-y-scroll [scrollbar-gutter:stable] px-4 pb-2.5 pt-snug [grid-template-columns:repeat(auto-fill,minmax(172px,1fr))] [@media(max-width:1200px)]:[grid-template-columns:repeat(auto-fill,minmax(142px,1fr))] [@media(max-width:900px)]:[grid-template-columns:repeat(auto-fill,minmax(124px,1fr))] ${flipActive ? 'dragging-active' : ''} ${progress.running ? 'run-active' : ''}`}
            >
              {/* THE ANCHOR IS THIS SPACER, NOT THE FIRST CARD. It is always present and always
                  at row zero; the first built card sits BELOW it, so its position already
                  contains how far we have scrolled — measuring from it makes the measurement
                  depend on its own output. */}
              <div
                ref={queueWin.anchorRef}
                aria-hidden="true"
                className="col-[1/-1]"
                style={{ height: windowing ? queueWin.padTop : 0 }}
              />
              {(() => {
                let cardIndex = 0
                return visibleItems.map((item) => {
                  if (item.kind === 'gap') {
                    // The actual "gap that opens up" — an empty placeholder
                    // grid cell at the drop position. Its presence in the
                    // DOM is what makes the surrounding cards reflow to
                    // make room; it renders nothing else and can't be
                    // dropped on itself (dragover/drop are handled once, on
                    // the grid container, via event delegation).
                    return (
                      <div
                        key="__drop-gap"
                        aria-hidden
                        className="min-h-[85px] rounded-card border-2 border-dashed border-accent/40 bg-accent/5"
                      />
                    )
                  }
                  const m = item.model
                  const thisIndex = cardIndex++
                  return (
                    <QueueCard
                      key={`${replaceGen}:${m.name}`}
                      // The first built card gives its HEIGHT and nothing else. Where the block
                      // starts comes from the spacer above, which cannot move.
                      rootRef={thisIndex === 0 ? queueWin.probeRef : undefined}
                      model={m}
                      index={hasRevealed ? 0 : thisIndex}
                      // Once the grid has done its arrival sweep, a card the window
                      // scrolls back into view must not replay it — the animation
                      // starts at opacity 0, so replaying it is what blanked cards
                      // during scrolling.
                      animate={!hasRevealed}
                      result={viewingEditResults ? editResults?.[m.name] : results?.[m.name]}
                      editResult={viewingEditResults ? undefined : editResults?.[m.name]}
                      // Only in the Edit Test view: lets a card with no edit
                      // result explain WHY (it failed / was never confirmed in
                      // the first run) instead of sitting on "Queued" forever.
                      originalResult={viewingEditResults ? results?.[m.name] : undefined}
                      isEditView={viewingEditResults}
                      estimatedCost={modelCosts[m.name]?.estimated}
                      runFinished={progress.phase === 'complete'
                                   || progress.phase === 'edit_complete'}
                      typicalDuration={modelCosts[m.name]?.duration}
                      isMyFav={myFavNames.has(m.name)}
                      onToggleMyFav={onToggleMyFav}
                      onRemove={handleRemove}
                      isDragging={dragging?.name === m.name}
                      // No pre-warmed decoders while the grid is unwindowed for a drag (C17).
                      warm={windowing}
                      onMoveCard={moveCard}
                      onDragStartCard={handleCardDragStart}
                      onDragEndCard={handleCardDragEnd}
                    />
                  )
                })
              })()}
              {/* ALWAYS RENDERED, EVEN AT ZERO HEIGHT — this is what stops the pop-back.
                 Both spacers are full-width grid rows, so each one costs a row GAP as well as
                 its own height. Dropping this element when its height reached zero therefore
                 took a 10px gap with it, and the grid got 10px shorter at exactly the moment
                 the scroll reached the bottom — so the browser clamped the position back up.
                 Measured: 3291px everywhere else, 3281px at the end. The top spacer is already
                 unconditional for the same reason; this one was not. */}
              {windowing && (
                <div aria-hidden="true" className="col-[1/-1]"
                     style={{ height: queueWin.padBottom }} />
              )}
            </div>
            <div className="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-black/20 via-black/8 to-transparent" />
          </div>
        )}

        {/* Add Models sits centered between two full-bleed lines (edge-to-edge
            within the main content column, matching the header/sidebar
            shadow reach — not inset by the content gutter like before). */}
        <div className="hr-shadow-line flex-shrink-0" />

        {/* Floor must match AddModelsPanel's own max-h exactly (210px) plus
            this wrapper's py-2.5 (20px) — anything less and overflow-hidden
            clips the panel's bottom border/radius off instead of the panel
            settling inside it. Closed floor (56px) matches the bar's real
            ~37px content + this wrapper's own 20px padding. */}
        <div className={`px-4 py-2.5 ${addModelsOpen ? 'overflow-hidden min-h-[230px]' : 'min-h-[56px]'}`}>
          <AddModelsPanel
            models={models}
            open={addModelsOpen}
            onToggleOpen={() => setAddModelsOpen(v => !v)}
            onActivate={onActivateModel}
          />
        </div>

        <div className="hr-shadow-line flex-shrink-0" />

        {/* min-h-0 (no flex-shrink-0) — lets this compress below RunLogPanel's
            slider-requested height when the page doesn't have room, instead
            of forcing the page to overflow. */}
        <div className="min-h-0 px-4 pt-2.5 pb-3.5">
          <RunLogPanel />
        </div>
      </div>

      {confirmEditStart && (
        <Modal
          open
          onClose={() => setConfirmEditStart(false)}
          icon="⏳"
          title="Edit Verification Is On"
          tone="danger"
          actions={
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setConfirmEditStart(false)}
                className={`flex-1 ${BTN.sidebar}`}
              >Cancel</button>
              <button
                type="button"
                onClick={() => {
                  if (dontWarnEditStart) hideEditStartWarning()
                  setConfirmEditStart(false)
                  doStart()
                }}
                className="flex-1 rounded-control border border-line-accent bg-accent-dim py-2 text-ui-sm font-semibold text-accent"
              >Start Anyway</button>
            </div>
          }
        >
          <div className="text-center text-ui-sm text-muted">
            Every confirmed success will automatically be resubmitted through its Edit form with randomized settings once this run finishes. That roughly doubles both the time this run takes and the credits it spends.
          </div>
          {/* Dismissable for good. This fires on EVERY start while the setting is on, and
              once you know what the setting does, being told again each time is just a
              second click between you and a run. Only offered on "Start Anyway" — ticking
              it and then cancelling should not silence a warning you just backed out of.
              Stored in ui_prefs.json like the other opt-outs, so it survives a reinstall. */}
          <label className="mt-3 flex cursor-pointer items-center justify-center gap-2 text-ui-xs text-secondary">
            <input
              type="checkbox"
              checked={dontWarnEditStart}
              onChange={e => setDontWarnEditStart(e.target.checked)}
              className="h-3 w-3 cursor-pointer accent-accent"
            />
            Don't warn me again
          </label>
        </Modal>
      )}

      {startRefused && (
        <Modal
          open
          onClose={() => setStartRefused(null)}
          icon="⏳"
          title="Not just yet"
          width={380}
          actions={
            <button
              type="button"
              onClick={() => setStartRefused(null)}
              className={`w-full ${BTN.sidebar}`}
            >Got it</button>
          }
        >
          <div className="text-ui-sm leading-relaxed text-secondary">
            This run didn't start because <b className="text-primary">{startRefused}</b>.
          </div>
          <div className="text-ui-sm leading-relaxed text-secondary">
            Only one thing can drive the browser at a time. Try again once it has finished —
            or press <b className="text-primary">Cancel</b> to end it now.
          </div>
        </Modal>
      )}

      {scheduleTaskError && (
        <Modal
          open
          onClose={() => setScheduleTaskError(null)}
          icon="⚠️"
          title="Saved, but it won't fire"
          tone="danger"
          width={380}
          actions={
            <button
              type="button"
              onClick={() => setScheduleTaskError(null)}
              className={`w-full ${BTN.sidebar}`}
            >Got it</button>
          }
        >
          <div className="text-ui-sm leading-relaxed text-secondary">
            Your schedule was saved, but <b className="text-primary">Windows refused to
            register it</b>, so it won't start on its own. This usually means company
            policy on this computer blocks creating scheduled tasks.
          </div>
          <div className="rounded-control border border-line-strong bg-card/50 px-3 py-2 font-mono text-ui-xs leading-relaxed text-muted">
            {scheduleTaskError}
          </div>
          <div className="text-ui-sm leading-relaxed text-secondary">
            You can still start runs by hand with <b className="text-primary">Start Run</b>.
          </div>
        </Modal>
      )}

      {/* Scheduling surfaces. Each portals to <body> itself, so their placement
          here (inside the flex shell) has no bearing on how they render. */}
      <ScheduleCalendarModal
        open={calendarOpen !== null}
        schedules={schedules}
        focusDate={calendarOpen?.focus}
        slackConfigured={slack.configured}
        onClose={() => setCalendarOpen(null)}
        onPickDay={dateKey => setScheduleForm({ editing: null, date: dateKey })}
        onEditSchedule={sch => setScheduleForm({ editing: sch })}
        onDeleteSchedule={handleDeleteSchedule}
        onClearAll={handleClearAllSchedules}
        onOpenSlackSetup={() => setSlackOpen(true)}
      />
      <ScheduleFormModal
        // THE ONE CLAUDE SWITCH, the same one the sidebar row and the Claude page show —
        // "these should both toggle on and off together!" Ticking it here is flipping it
        // everywhere.
        claudeOnRuns={claudeSwitches.enabled}
        setClaudeOnRuns={claudeSwitches.setEnabled}
        open={scheduleForm !== null}
        editing={scheduleForm?.editing ?? null}
        initialDate={scheduleForm?.date}
        models={models}
        myFavNames={myFavNames}
        envOrder={envOrder}
        activeEnv={/* the form's seed, not a claim on screen */ activeEnv ?? 'dev'}
        slackConfigured={slack.configured}
        // The form stays open underneath, so nothing typed so far is lost.
        onOpenSlackSetup={() => setSlackOpen(true)}
        onClose={() => setScheduleForm(null)}
        onSave={handleSaveSchedule}
        onDelete={handleDeleteSchedule}
      />
      <SlackSetupModal
        open={slackOpen}
        slack={slack}
        reportHosting={reportHosting}
        onClose={() => setSlackOpen(false)}
        onSave={saveSlackConfig}
        onTest={testSlack}
        onSaveHosting={saveReportHosting}
      />
    </div>
  )
}
