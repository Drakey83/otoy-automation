import { useState, useCallback, useEffect, useLayoutEffect, useRef, useMemo } from 'react'
import { apiPostOk } from './api'
import { watchTipPlacement } from './utils/tipPlacement'
import { DISABLED } from './ui'
import { useTheme } from './hooks/useTheme'
import { useDevicePixelRatio } from './hooks/useDevicePixelRatio'
import { useCrispHairlines } from './hooks/useCrispHairlines'
import { useModels } from './hooks/useModels'
import { useMyFavorites } from './hooks/useMyFavorites'
import { useRunStatus } from './hooks/useRunStatus'
import { useRunProgress } from './hooks/useRunProgress'
import { useEditVerificationPref } from './hooks/useEditVerificationPref'
import { useClaudeSwitches } from './hooks/useClaudeSwitches'
import { useScanProgress } from './hooks/useScanProgress'
import { ThemeToggle } from './components/ThemeToggle'
import { AnimationsToggle } from './components/AnimationsToggle'
import { useAnimations } from './hooks/useAnimations'
import { useCascadeCap } from './hooks/useCascadeCap'
import { CreditBalance } from './components/CreditBalance'
import { CreditIcon } from './components/CreditIcon'
import { RunCostEstimate } from './components/RunCostEstimate'
import { useModelCosts } from './hooks/useModelCosts'
import { computeQueueCostEstimate } from './utils/queueCostEstimate'
import { ShortcutSheet } from './components/ShortcutSheet'
import { SyncModal } from './components/SyncModal'
import { DiscoveryResultModal } from './components/DiscoveryResultModal'
import { WelcomeModal } from './components/WelcomeModal'
import { useRunLog } from './hooks/useRunLog'
import { useShortcuts } from './hooks/useShortcuts'
import { OfflineBanner } from './components/OfflineBanner'
import { ScanProgressBar } from './components/ScanProgressBar'
import { RunCompleteModal } from './components/RunCompleteModal'
import { CredentialsRefusedModal } from './components/CredentialsRefusedModal'
import { Dashboard } from './pages/Dashboard'
import { Catalog } from './pages/Catalog'
import { ClaudePage } from './pages/ClaudePage'
import { useEnvironments } from './hooks/useEnvironments'
import { NavExtraContext } from './hooks/navExtra'
import type { SyncResult, DiscoveryResult } from './types'
import { visibleInterval } from './hooks/useVisibleInterval'

// A THIRD PAGE THAT ONLY EXISTS WHEN CLAUDE IS ON, asked for in as many words: "maybe make it
// a 3rd page that we can go to (thats hidden if claude isnt connected)". Everything works
// normally without it — the tab is not rendered, and nothing on the other two pages changes.
type Tab = 'dashboard' | 'catalog' | 'claude'

export default function App() {
  const { theme, toggle } = useTheme()
  // WHICH SITE IS SELECTED, for the Claude page's own header — every answer it gives is about
  // that site. The hook keeps one poll however many callers it has, so asking here costs
  // nothing on top of the Dashboard and Catalog already asking.
  // `environments` and `saveCredentials` come from the same call because a parked run needs
  // both: the environment's own label for the dialog, and the one saver every other part of the
  // app already writes credentials through.
  const { active: claudeEnv, environments: allEnvs, saveCredentials } = useEnvironments()
  // Publishes --dpr so hairline rules can be sized in DEVICE pixels, then snaps every
  // divider onto a physical pixel. Without both, 1px lines render inconsistently on a
  // scaled display — some thin and flat, others thicker with a visible shadow.
  useDevicePixelRatio()
  useCrispHairlines()
  const { animationsEnabled, toggleAnimations } = useAnimations()
  // Keeps the cascade's stagger matched to what fits on screen — a 4K monitor shows
  // far more cards at once than a laptop, and a fixed cap is wrong on one or the other.
  useCascadeCap()
  // useTheme already applies data-theme to <html> — no extra useEffect needed
  const { models, loading, error: catalogError, reload, toggleActive, activateModel, deactivateModel, setAllActive, reorderActive, deleteModels } = useModels()
  const { myFavNames, toggleMyFav } = useMyFavorites()
  const { status, error, startRun, stopRun, runDiscovery, runDiscoveryFull } = useRunStatus()
  const progress = useRunProgress(models, status?.automation_running ?? false,
                                  status?.automation_draining ?? false)
  const { editVerificationEnabled, setEditVerificationEnabled } = useEditVerificationPref()
  const scanProgress = useScanProgress()
  const modelCosts = useModelCosts()
  const queueCost = useMemo(() => computeQueueCostEstimate(models, modelCosts), [models, modelCosts])

  // THE ONE CLAUDE SWITCH, owned here so the tab bar, the sidebar row, the Claude page and
  // the schedule dialog cannot disagree about whether Claude is on. Off by default — see
  // useClaudeSwitches.
  const claudeSwitches = useClaudeSwitches()
  const claudeTabShown = claudeSwitches.available && claudeSwitches.enabled

  const [tab, setTab] = useState<Tab>('dashboard')
  // TURNING CLAUDE OFF WHILE STANDING ON ITS PAGE: the tab disappears from the bar, so the
  // page must not stay on screen with no tab pointing at it. One switch controls both now,
  // and the page carries that switch, so this is reachable in one click.
  useEffect(() => {
    if (tab === 'claude' && !claudeTabShown) setTab('dashboard')
  }, [tab, claudeTabShown])
  const [showShortcuts, setShowShortcuts] = useState(false)
  // FREE TO ASK FOR. Every caller of this hook shares one timer and one request, so reading the
  // log here to tell the completion popup what happened to the recordings adds no polling at all.
  const { log: runLog } = useRunLog()
  // 1 and 2 switch pages, ? lists what exists. Nothing here starts or cancels a run: those
  // spend real credits and must stay a deliberate press of a visible button.
  useShortcuts({
    onGoDashboard: () => setTab('dashboard'),
    onGoCatalog: () => setTab('catalog'),
    onShowHelp: () => setShowShortcuts(true),
  })
  const [syncModal, setSyncModal] = useState<SyncResult | null>(null)

  // Vertically center the floating nav box on the page HEADER bar behind it.
  // A hardcoded top drifts whenever the header's height changes (brand block
  // shown vs not, offline banner, font metrics), which is exactly what the
  // user saw — the pills sat a couple px above the bar's true center. We
  // measure the header's layout center instead: sum offsetTop up the
  // offsetParent chain to the app root (immune to the content wrapper's
  // riseIn entrance TRANSFORM, which would poison getBoundingClientRect), then
  // add half the header height. Re-runs on view/banner/load changes.
  const rootRef = useRef<HTMLDivElement>(null)
  const [navTop, setNavTop] = useState(27)
  /** Whether the centre bar is currently on its own row. A ref, not state: the measurement below
   *  reads it to apply hysteresis, and reading state there would use a stale value from the render
   *  that scheduled it — the thing that let it oscillate in the first place. */
  const stackedRef = useRef(false)
  // True when the pill has been given its own row because it can't fit beside the
  // header's other content. Used to relax its no-wrap rule at that point.
  const [navStacked, setNavStacked] = useState(false)
  // THE HEADER'S EXTRA BOTTOM PADDING, as state the header renders for itself (C22). The ref
  // mirrors what the DOM currently HAS - synced after each commit - because the measurement
  // subtracts it from the header's height to find row one, and must subtract what is painted,
  // not what was just asked for.
  const [navExtra, setNavExtra] = useState(0)
  const navExtraRef = useRef(0)
  useLayoutEffect(() => { navExtraRef.current = navExtra }, [navExtra])
  // Horizontal centre for the pill, measured rather than assumed.
  const [navLeft, setNavLeft] = useState<number | null>(null)
  // Credits widget: collapsed by default (icon + live cost estimate), forced
  // open while a run is active so progress is visible without a click, and
  // otherwise toggled manually. See the header cluster JSX below.
  const [creditsManualOpen, setCreditsManualOpen] = useState(false)
  useLayoutEffect(() => {
    const root = rootRef.current
    if (!root) return

    /** Place the centred pill, giving it its own row when it can't fit beside the
     *  header's other content.
     *
     *  The pill is centred on the WINDOW and is a fixed ~500px wide, but the space
     *  it has is bounded by the sidebar on the left and the Reset/Start buttons on
     *  the right. Below roughly 960px of window width that space is smaller than the
     *  pill, so it sat on top of both — measured: at 768px wide it overlapped the
     *  sidebar AND the buttons. 1080p at 125% scaling snapped to half a screen is
     *  exactly 768px, so this is an ordinary window size, not an extreme.
     *
     *  When it doesn't fit, the header is given extra bottom padding and the pill is
     *  placed in that space: two rows, nothing overlapping, and the content below
     *  shifts down because the header is genuinely taller. Measured rather than
     *  driven by a width breakpoint — the pill's width depends on whether the
     *  credits panel is expanded, and the buttons' width on the run state. */
    const place = () => {
      const head = document.querySelector('[data-apphead]') as HTMLElement | null
      const pill = document.querySelector('.hd-center-box') as HTMLElement | null
      if (!head) return

      // Offset of the header within the app root. Summing offsetTop up the
      // offsetParent chain (rather than using rects) keeps this immune to the
      // content wrapper's riseIn entrance TRANSFORM, which would poison
      // getBoundingClientRect while it plays.
      let y = 0
      for (let el: HTMLElement | null = head; el && el !== root;
           el = el.offsetParent as HTMLElement | null) y += el.offsetTop

      // Row 1 is the header's height WITHOUT any padding we previously added.
      const prevExtra = navExtraRef.current
      const row1 = head.offsetHeight - prevExtra

      if (!pill) {
        setNavExtra(0)
        setNavTop(Math.round(y + row1 / 2))
        setNavStacked(false)
        return
      }

      // The pill's natural SINGLE-LINE width: the sum of its items plus the gaps and
      // its own padding.
      //
      // Deliberately not scrollWidth. Once the pill is allowed to wrap, scrollWidth
      // reports the WRAPPED width — so the decision "is it too wide to sit inline?"
      // was being made from a number that the decision itself had changed. It
      // oscillated: too wide, wrap, now narrow enough, unwrap, too wide again. Item
      // widths and gaps don't change when a row wraps, so this figure is stable.
      const pcs = getComputedStyle(pill)
      const pillGap = parseFloat(pcs.columnGap || pcs.gap || '') || 0
      let pillW = (parseFloat(pcs.paddingLeft) || 0) + (parseFloat(pcs.paddingRight) || 0)
      const pillItems = Array.from(pill.children) as HTMLElement[]
      pillItems.forEach((c, i) => {
        pillW += c.getBoundingClientRect().width + (i ? pillGap : 0)
      })
      const pillH = pill.offsetHeight
      const headRect = head.getBoundingClientRect()

      // Left obstacle: the sidebar (absent on Catalog). Right obstacle: the
      // left-most header child that sits in the right half.
      const sidebar = document.querySelector('[data-sidebar]') as HTMLElement | null
      let leftLimit = sidebar ? sidebar.getBoundingClientRect().right : headRect.left
      let rightLimit = headRect.right
      const mid = headRect.left + headRect.width / 2
      for (const k of Array.from(head.children) as HTMLElement[]) {
        if (k === pill || k.contains(pill)) continue          // never treat itself as an obstacle
        const r = k.getBoundingClientRect()
        if (!r.width) continue
        if (r.left > mid && r.left < rightLimit) rightLimit = r.left
        // The LEFT side was only ever guarded by the sidebar — and Catalog has no sidebar, so
        // any other header item on the left had nothing stopping the bar from being centred right
        // on top of it. Mirror the right-hand rule instead of special-casing the sidebar.
        if (r.right < mid && r.right > leftLimit) leftLimit = r.right
      }

      // Centre it in the space it ACTUALLY has — between the sidebar and the header's
      // right-hand controls — rather than on the window. Centring on the window is
      // what put it on top of the sidebar: at 768px wide the sidebar alone claims
      // 228px of each side, so no amount of clamping can keep a ~500px pill clear.
      // On a wide screen the two centres differ by ~16px, which is not perceptible,
      // so this costs nothing where the old behaviour worked.
      const GUTTER = 10
      const regionL = leftLimit + GUTTER

      // Row 1 if it fits beside the controls; otherwise its own row, where only the
      // sidebar constrains it.
      const row1Region = (rightLimit - GUTTER) - regionL
      // HYSTERESIS, and it is the whole fix for the bar bobbing up and down.
      //
      // This decision feeds itself: dropping to its own row adds paddingBottom to the header,
      // that padding is part of what gets measured next time, and `top` is animated
      // (transition-[top]), so a flip is a visible glide. Sitting exactly on the threshold — which
      // is what happens during a run, when the credits pill expands — it flipped stacked /
      // unstacked on every recompute and slid up and down forever.
      //
      // So the threshold differs by direction: once stacked it takes a clear 24px of extra room to
      // come back up, and it only drops down when it genuinely does not fit. A boundary that a
      // small measurement wobble cannot cross both ways. Same treatment the sidebar density hook
      // already uses for its own flip-flop (see EXPAND_MARGIN there).
      const UNSTACK_MARGIN = 24
      const stacked = stackedRef.current
        ? pillW > row1Region - UNSTACK_MARGIN      // stay stacked unless there is real room
        : pillW > row1Region                       // only drop down when it truly does not fit
      stackedRef.current = stacked
      const regionR = (stacked ? headRect.right : rightLimit) - GUTTER
      const regionW = Math.max(120, regionR - regionL)
      const centre = regionL + regionW / 2

      if (stacked) {
        const extra = pillH + 12
        setNavExtra(extra)
        setNavTop(Math.round(y + row1 + extra / 2))
      } else {
        setNavExtra(0)
        setNavTop(Math.round(y + row1 / 2))
      }
      setNavStacked(stacked)
      // NEVER OFF THE WINDOW. When the pill is wider than its region, centring it clips
      // both ends — seen live on a ~1054px-wide window during a run (2026-08-22): the
      // credits figure and its collapse chevron ran past the right edge. Clamp to the
      // window with the left edge winning when both cannot fit (the nav tabs live there,
      // and an overlap onto the sidebar's edge is still clickable; a clipped control is
      // not). The numeral compaction in CreditBalance is what makes this rare.
      const winW = document.documentElement.clientWidth
      const clamped = Math.max(Math.min(centre, winW - GUTTER - pillW / 2), GUTTER + pillW / 2)
      setNavLeft(Math.round(clamped))
    }

    place()
    // Must re-run on RESIZE, which the old version didn't: moving or resizing the
    // window left the pill measured for the previous size.
    const ro = new ResizeObserver(place)
    ro.observe(root)
    // AND THE PILL ITSELF. The root only resizes with the window, but the pill grows on
    // its own — the credits cluster expands the moment a run starts — and a grown pill
    // that nothing re-measures sits in row 1 overlapping the Reset button until the 4s
    // backstop timer happens to fire (seen at 1054px wide, 2026-08-22). Watching the
    // pill closes that window to a frame.
    const pillEl = document.querySelector('.hd-center-box')
    if (pillEl) ro.observe(pillEl)
    window.addEventListener('resize', place)
    // Skipped while hidden, and slower: the observer and the resize listener above catch
    // everything that moves this; the timer is the backstop for what they cannot see.
    const stopTimer = visibleInterval(place, 4000)
    return () => {
      ro.disconnect()
      window.removeEventListener('resize', place)
      stopTimer()
    }
  }, [tab, error, loading])

  // The backend deletes discovery_result.json/sync_result.json the moment
  // /api/status reads them, so status.discovery_result/sync_result are only
  // non-null for a single ~2s poll — latch them here so a modal can stay
  // open until the user dismisses it.
  //
  // An environment switch chains discovery THEN a Popular/Favorites sync
  // (see server.py's verify_catalog_deep) — discovery finishes and writes its result
  // well before the chained sync even starts, so showing DiscoveryResultModal
  // the instant discovery_result appears used to pop the "Discovery complete"
  // dialog mid-chain, before the sync had even run. Instead: for an
  // env-switch (scanProgress.kind === 'env_switch'), stash both results as
  // they arrive and hold the popup until scanProgress.done confirms the
  // WHOLE chain (both scripts) has actually finished, then show one combined
  // popup. The plain "Update New Models" button (no chained sync) keeps
  // showing its popup immediately, unchanged.
  const [discoveryResult, setDiscoveryResult] = useState<DiscoveryResult | null>(null)
  const [envSwitchResult, setEnvSwitchResult] = useState<{ discovery: DiscoveryResult | null; sync: SyncResult | null; label: string } | null>(null)
  // Pending env-switch results are STATE (not refs) so the show-effect below
  // re-fires when they arrive. scan-progress is polled every 1s but the result
  // files every 2s, so `done:true` is almost always seen BEFORE the discovery
  // result — a done-only trigger fired with nothing captured and never re-ran,
  // silently dropping the popup. Keying the effect on the pending state fixes it.
  const [pendingDiscovery, setPendingDiscovery] = useState<DiscoveryResult | null>(null)
  const [pendingSync, setPendingSync] = useState<SyncResult | null>(null)
  const envSwitchShownRef = useRef(false)

  // EVERY HOVER BUBBLE IS PLACED WHERE IT WILL FIT, from one listener for the whole app.
  //
  // Nothing opts in. There are forty-odd of these and the complaint was that fixing them one at
  // a time keeps missing some — a control near the top of the window grew its bubble upward into
  // the title bar and got cut in half, and a pill on the right of a row showed its explanation on
  // the far left. Both were placement decided from the markup rather than from where the trigger
  // actually is. A trigger that appears later, inside a modal or a menu, is covered too.
  useEffect(() => watchTipPlacement(), [])

  // Re-arm the once-guard whenever a NEW env-switch starts.
  useEffect(() => {
    if (scanProgress.kind === 'env_switch' && scanProgress.active && !scanProgress.done) {
      envSwitchShownRef.current = false
    }
  }, [scanProgress.kind, scanProgress.active, scanProgress.done])

  useEffect(() => {
    if (!status?.discovery_result) return
    if (scanProgress.kind === 'env_switch') {
      setPendingDiscovery(status.discovery_result)
    } else {
      setDiscoveryResult(status.discovery_result)
    }
  }, [status?.discovery_result, scanProgress.kind])

  useEffect(() => {
    if (!status?.sync_result) return
    if (scanProgress.kind === 'env_switch') {
      setPendingSync(status.sync_result)
      return
    }
    // STANDALONE SYNC IS HANDLED HERE NOW, and it has to be.
    //
    // SyncButton used to run its OWN 2-second poll of /api/status alongside this one. That
    // endpoint is destructive by design — it hands back sync_result.json and deletes it in the
    // same breath, so the result reaches exactly one reader. Two pollers on a one-shot is a
    // coin toss: about half the time this poll won the race, SyncButton saw sync_running false
    // with sync_result null, and the completion popup never appeared while the result was
    // already gone. Nothing errored; the sync simply seemed to finish silently, sometimes.
    //
    // One reader. This one, because it is the shared poll every other result already comes
    // through, and it runs whether or not the button that started the sync is still mounted.
    setSyncModal(status.sync_result)
    reload()
  }, [status?.sync_result, scanProgress.kind, reload])

  useEffect(() => {
    // Show the switch popup once it's done AND we've captured the discovery
    // result. Discovery ALWAYS writes a result for a switch (even with zero
    // changes), so this shows "even if there's nothing to report." Depending on
    // the pending STATE means it fires no matter which arrives last.
    if (scanProgress.kind === 'env_switch' && scanProgress.done && pendingDiscovery && !envSwitchShownRef.current) {
      envSwitchShownRef.current = true
      // scanProgress.label is "Switching to X" (right for the in-progress bar) —
      // strip to just "X" for the completed popup's title.
      const envName = scanProgress.label?.replace(/^Switching to /, '') ?? 'This environment'
      setEnvSwitchResult({ discovery: pendingDiscovery, sync: pendingSync, label: envName })
      setPendingDiscovery(null)
      setPendingSync(null)
    }
  }, [scanProgress.kind, scanProgress.done, scanProgress.label, pendingDiscovery, pendingSync])

  // Run-complete modal — fires on the running:true → false edge, capturing
  // stats at that instant (progress keeps recomputing afterward as run_log.json
  // is reused by the next run, so we can't just read progress.succeeded later).
  const [runComplete, setRunComplete] = useState<{ succeeded: number; failed: number; total: number; remaining: number; isEditRound?: boolean; mainRun?: { succeeded: number; failed: number; total: number } } | null>(null)

  // Latches true once we've actually WATCHED the automation run this session.
  // Every "run finished" effect below requires it, so opening the app on a stale
  // run_log.json that's already at 'complete' can NEVER be mistaken for a fresh
  // completion and auto-launch a run (the bug where reopening instantly kicked
  // off the automation). A genuine live run flips `running` true → this latches
  // → real completions still fire. It never resets, so back-to-back runs in one
  // session keep working.
  const hasSeenRunningRef = useRef(false)
  useEffect(() => { if (progress.running) hasSeenRunningRef.current = true }, [progress.running])

  // Which run we've already announced, remembered ACROSS RELOADS.
  //
  // THE BUG this fixes: the completion popup used to require that this window had
  // watched `running` go true. But the running flag clears when the QUEUE finishes,
  // while the run isn't `complete` until the confirmation drain ends — 32 minutes
  // later on the user's 67-model run. Reload the dashboard anywhere in that gap (which
  // is exactly what picking up a new UI build asks you to do) and the popup became
  // permanently impossible: the run ended, Slack posted, and nothing on screen ever
  // said so. Keyed by the run's start_time so it fires once per run and never twice.
  const ANNOUNCED_KEY = 'otoy-announced-run'
  const announcedRef = useRef<string | null>(
    (() => { try { return localStorage.getItem(ANNOUNCED_KEY) } catch { return null } })(),
  )
  const announceRun = useCallback((key: string, payload: Parameters<typeof setRunComplete>[0]) => {
    if (!key || announcedRef.current === key) return false
    announcedRef.current = key
    try { localStorage.setItem(ANNOUNCED_KEY, key) } catch { /* private mode */ }
    setRunComplete(payload)
    // AND MAKE THE TASKBAR BUTTON LIGHT UP, because this dialog is drawn INSIDE this window and
    // a finished run is precisely the moment nobody is looking at it. Reported as "why isn't the
    // run giving me the success pop up?" — it had: this fired at the minute the run ended and
    // the dialog was still open, behind a maximised browser on another monitor.
    //
    // Posted to the server rather than invoke()d: Tauri 2 blocks IPC from the http:// origin
    // this interface loads over, which is why the two window commands in the shell have no
    // callers at all. The server drops a flag the shell's watcher thread already ticks for.
    //
    // Fire-and-forget on purpose — a failed flash must never turn a finished run into an error.
    void apiPostOk('/api/flash-taskbar').catch(() => { /* cosmetic; never fatal */ })
    return true
  }, [])
  /** True when the log's own end_time is within the last few minutes — i.e. this run
   *  finished just now, even if we weren't watching when it started. */
  const endedJustNow = useCallback(() => {
    if (!progress.endTime) return false
    const t = Date.parse(progress.endTime)
    return Number.isFinite(t) && (Date.now() - t) < 5 * 60 * 1000
  }, [progress.endTime])

  // ONE EFFECT FOR BOTH KINDS OF RUN (C28). This was two effects - the plain run's and the edit
  // run's - each with its own phase ref, the same seeding trap explained twice, the same early
  // return written once in each direction, and two dependency lists kept equal by hand.
  //
  // Non-edit runs: fire the completion popup only when the run is TRULY done -
  // phase === 'complete', i.e. AFTER the background confirmation drain - NOT
  // when the running flag clears at the main-queue boundary. The running flag
  // intentionally clears early (so the "Running" indicator isn't held hostage
  // by slow confirmations - see otoy_automation.py's "clear the running-flag
  // HERE" comment), but firing the popup then declared "success" while a model
  // was still only tentatively confirmed ("1 of 2") - and a job still
  // confirming can even resolve to failed. Waiting for 'complete' makes the
  // popup's counts reflect CONFIRMED (2-of-2) results.
  //
  // Edit-verification runs: the completion popup waits for whichever actually happens -
  // either phase 'complete' with nothing eligible (no edit round ever starts, so this is the
  // real end) or phase 'edit_complete' (the edit round itself genuinely finished). Either way
  // this is keyed off `phase`, not the running flag, because the running flag clears at the
  // *queue-submission* boundary for each phase, not the "is this round truly done" boundary -
  // using it here would pop the "success" modal with Phase 1's numbers before the edit round
  // the user is actually waiting on has even started.
  //
  // Seeded UNDEFINED, not with the current phase.
  //
  // The guard below only fires on a live 'main'/'draining' -> 'complete' edge, and its comment
  // said a cold load is safe because "prevPhase is the initial undefined". It was not:
  // useRunProgress defaults phase to 'main' when there is no log yet (`log?.phase ?? 'main'`),
  // so seeding the ref from it made the FIRST observed transition look like a live edge. Open
  // the app on a finished run_log.json and the completion popup fired for a run that ended
  // hours ago, with that run's numbers.
  //
  // An explicit undefined restores the intent: the first poll only ever ESTABLISHES the phase,
  // it can never be half of an edge.
  const wasPhase = useRef<typeof progress.phase | undefined>(undefined)
  useEffect(() => {
    const prevPhase = wasPhase.current
    wasPhase.current = progress.phase
    // A SCHEDULED run carries Edit Verification on the schedule, not on this toggle, so
    // the run itself reports whether a second half is coming. Without this the toggle was
    // the only signal and a scheduled edit run announced "all succeeded" at half time - and,
    // the other way round, got the early popup and then no proper one at all.
    const editMode = editVerificationEnabled || progress.editRoundFollows
    if (!editMode) {
      // Only on a LIVE draining->complete edge we watched this session. Gating on an
      // ACTIVE prior phase (not just "!= complete") stops a stale run_log.json read
      // on app startup - where prevPhase is the initial undefined - from looking
      // like a fresh completion and firing on load.
      const liveEdge = (prevPhase === 'main' || prevPhase === 'draining')
      // Fire on a live edge as before, OR when the log says this run finished moments
      // ago - the latter is what survives a reload during the drain. announceRun keys on
      // the run's start_time, so a run already announced stays announced and an old
      // finished run on a cold start can't trigger it.
      // ONE popup, at the very end - never one per half.
      //
      // With Edit Verification coming, the main run finishing is not the end: every confirmed
      // success is about to be re-run, which takes minutes more. Announcing here as well as at
      // edit_complete gave two popups, the first claiming a completion while half the work was
      // still ahead. That is the same thing the user objected to earlier, just moved.
      //
      // So this stays quiet whenever an edit round is coming, and the edit_complete branch
      // below is the single announcement. Matched to the Slack report, which holds itself for
      // the same reason - the popup and the message should describe the same moment.
      //
      // `confirmedSucceeded` is the right test, not `succeeded`: an edit round only re-runs
      // CONFIRMED successes, so if there are none then nothing is coming and this really is
      // the end.
      const editRoundComing = (editVerificationEnabled || progress.editRoundFollows)
        && progress.confirmedSucceeded > 0
      if (progress.phase === 'complete' && progress.hasLog
          && (progress.succeeded + progress.failed) > 0
          && !editRoundComing
          && (liveEdge || hasSeenRunningRef.current || endedJustNow())) {
        announceRun(progress.startTime ?? '', {
          succeeded: progress.succeeded, failed: progress.failed,
          total: progress.total, remaining: progress.remaining,
        })
      }
      return
    }

    // THE EDIT ROUND IS NO LONGER LAUNCHED FROM HERE.
    //
    // It used to be, and it depended on this page being open and watching at the exact
    // instant the phase went 'draining' -> 'complete'. Refresh during the drain, or lose
    // the connection for a moment, and that instant passed with nobody looking: the run
    // finished and the second half simply never happened. On a scheduled run with the app
    // open it went the other way and ran TWICE - once from here, once from the scheduler -
    // two browsers on one profile, double the credits, and this copy did not carry the
    // schedule's environment, so it could re-run the whole pass against a paid account.
    //
    // The backend now starts it when the run's own process ends (server.py,
    // _watch_run_for_edit_round). What stays here is only the POPUP decision.
    if (hasSeenRunningRef.current &&
        (prevPhase === 'main' || prevPhase === 'draining') && progress.phase === 'complete') {
      const names = Object.entries(progress.results)
        .filter(([, r]) => r.status === 'success')
        .map(([name]) => name)
      if (names.length === 0 && progress.hasLog && (progress.succeeded + progress.failed) > 0) {
        // No confirmed success to rerun - no edit round is coming, so this
        // main-run popup is the real completion signal after all.
        announceRun(progress.startTime ?? '', {
          succeeded: progress.succeeded, failed: progress.failed,
          total: progress.total, remaining: progress.remaining,
        })
      }
    }

    // Same durability for the edit round's popup: a reload during ITS drain must not
    // swallow the only signal that the round finished. Keyed with an ':edit' suffix so
    // the main-run announcement and the edit-round announcement are separate events for
    // the same run.
    const editLiveEdge = (prevPhase === 'edit_running' || prevPhase === 'edit_draining')
    if (progress.phase === 'edit_complete'
        && (editLiveEdge || hasSeenRunningRef.current || endedJustNow())) {
      const editVals = Object.values(progress.editResults)
      const editSucceeded = editVals.filter(r => r.status === 'success' || r.status === 'success_pending').length
      const editFailed = editVals.filter(r => r.status === 'failed').length
      // Planned size, same as the metrics row - so a model that produced no result at
      // all still counts as unfinished rather than vanishing from the total.
      const editTotal = progress.editTotal || editVals.length
      if (editTotal > 0) {
        announceRun(`${progress.startTime ?? ''}:edit`, {
          succeeded: editSucceeded,
          failed: editFailed,
          total: editTotal,
          remaining: Math.max(editTotal - editSucceeded - editFailed, 0),
          isEditRound: true,
          // Include Phase 1 (main run) so the pop-up reports BOTH phases -
          // how the original run went AND how the edit verification went.
          mainRun: { succeeded: progress.succeeded, failed: progress.failed, total: progress.total },
        })
      }
    }
  }, [progress.phase, progress.hasLog, progress.succeeded, progress.failed, progress.total,
      progress.remaining, progress.startTime, progress.confirmedSucceeded, progress.results,
      progress.editResults, progress.editTotal,
      editVerificationEnabled, progress.editRoundFollows, announceRun, endedJustNow])

  const handleReplaceQueue = useCallback((group: 'popular' | 'favorited' | 'my_favorites' | 'unpublished') => {
    let names: string[]
    if (group === 'popular')            names = models.filter(m => m.popular).map(m => m.name)
    else if (group === 'favorited')     names = models.filter(m => m.favorited).map(m => m.name)
    else if (group === 'unpublished')   names = models.filter(m => m.unpublished).map(m => m.name)
    else                                 names = [...myFavNames]
    setAllActive(names)
  }, [models, myFavNames, setAllActive])

  // No dedicated retry endpoint exists anywhere (not even in the old
  // dashboard.html) — "retry failed" is implemented as its own real
  // operation: point the active queue at just the failed names, then run.
  // Awaits the save before starting — otherwise run-automation could fire
  // against the backend's still-old active set (save-models is async).
  // "Something has the browser open." automation_draining is in here deliberately: a run
  // that has submitted every model still spends up to forty minutes with a browser open
  // confirming results, and switching environment underneath it points that browser at a
  // different site mid-run. automation_running alone goes false at the submission
  // boundary, so it cannot answer this question on its own.
  const busyWithBrowser = (status?.automation_running || status?.automation_draining
                           || status?.discovery_running || status?.sync_running) ?? false

  // Tell the backend AT LAUNCH TIME whether a second half is coming, because the backend
  // is what starts it now. Launch time is also the honest moment to read the switch: it is
  // what the switch said when Start was pressed, not whatever it was flipped to while the
  // run was going.
  const handleStart = useCallback(
    () => startRun({ editRound: editVerificationEnabled }),
    [startRun, editVerificationEnabled])

  const handleRetryFailed = useCallback(async () => {
    if (!progress.failedNames.length) return
    await setAllActive(progress.failedNames)
    await handleStart()
  }, [progress.failedNames, setAllActive, handleStart])

  // Reset = clear run_log.json. Cards lock while they carry a result from the
  // last run (completed/running/failed can't be dragged), so this is also what
  // unlocks queue drag-reorder after a finished run — mirrors the mockup's
  // "↺ Reset → Run history cleared" header action.
  const handleReset = useCallback(async () => {
    await apiPostOk('/api/clear-run-log') // poll picks up state either way
  }, [])

  const syncRunning = status?.sync_running ?? false
  const creditsExpanded = progress.running || creditsManualOpen

  return (
    <div ref={rootRef} className="relative flex h-screen flex-col overflow-hidden">

      {/* Centered header cluster — anchored to the whole app frame (not each
          page's header) so it sits in the same spot on both views; Dashboard's
          header is narrower (sidebar eats 228px). ALWAYS centered — pinning
          this to the screen's right edge (an earlier attempt) directly
          overlapped Dashboard's own Start Run/Reset buttons and made Start
          Run unclickable. Centered has no such collision risk. */}
      {/* ALWAYS a single line. Letting it wrap when space was tight turned it into a
          three-row block floating over the content, which looked broken. When it
          can't sit beside the header's buttons it gets its own row and tightens up
          instead (see the compact styling below) — a slim toolbar rather than a
          blob. */}
      <div
        className="absolute z-20 flex -translate-x-1/2 -translate-y-1/2 items-center justify-center gap-3 whitespace-nowrap transition-[top] duration-150"
        style={{ top: navTop, left: navLeft ?? '50%' }}
      >
        {/* ONE merged pill (2026-07-10, user request: "combine these two
            buttons") — nav tabs, theme toggle, then the credits widget
            nested right after the toggle in the same box. Credits: collapses
            to an icon + the live cost estimate, expanding (click, or
            automatically whenever a run is active) to the full balance view.
            Environment lives in Dashboard's sidebar, not here (Catalog has
            no persistent sidebar, so environment-switching is Dashboard-only
            by explicit user choice). */}
        {/* Tightens up rather than wrapping when it has its own row: smaller gaps and
            no separator rules, which claws back ~60px and keeps it one slim line.
            Wrapping instead produced a three-row block floating over the content. */}
        <div className={`hd-center-box flex items-center rounded-panel py-snug ${
          navStacked ? 'gap-1.5 px-1.5' : 'gap-2.5 px-2'
        }`}>
          <nav className="flex gap-1">
            {(claudeTabShown
              ? (['dashboard', 'catalog', 'claude'] as Tab[])
              : (['dashboard', 'catalog'] as Tab[])).map(t => {
              const isActive = tab === t
              return (
                <button
                  key={t}
                  type="button"
                  onClick={() => setTab(t)}
                  // Which page you are on was carried by colour and nothing else, so it did not
                  // exist for anyone not looking at the colour.
                  aria-current={isActive ? 'page' : undefined}
                  // The two tabs are the whole navigation and neither said what it leads to.
                  data-tip={t === 'dashboard'
                    ? 'Dashboard — the run itself: the queue, Start and Stop, live progress, and a card per model as it finishes.'
                    : t === 'catalog'
                    ? 'Catalog — the catalogue: browse every model the site has and choose which ones the run will use.'
                    : 'Claude — ask about this run in plain words. It reads what the app is looking at and answers; it cannot change anything.'}
                  className={`hover-tip rounded-control font-semibold capitalize transition-all duration-150 ${
                    navStacked ? 'px-2 py-1 text-ui-xs' : 'px-3 py-1.5 text-ui-xs'
                  } ${isActive ? 'bg-accent-dim text-accent' : 'text-secondary'}`}
                >{t}</button>
              )
            })}
          </nav>
          {/* Separator rules are the first thing dropped when space is tight: each one
              costs its own width plus two gaps, and the grouping is still readable
              without them. Together with the tighter padding above this claws back
              ~60px, which is the difference between a slim single-line toolbar and
              something that has to wrap. */}
          {!navStacked && <div className="hd-divider h-5 w-px" />}
          <ThemeToggle theme={theme} onToggle={toggle} />
          {!navStacked && <div className="hd-divider h-5 w-px" />}
          <AnimationsToggle enabled={animationsEnabled} onToggle={toggleAnimations} />
          {loading && <span className="text-ui-xs text-muted">…</span>}
          {!navStacked && <div className="hd-divider h-5 w-px" />}
          {creditsExpanded ? (
            <>
              {progress.creditBalance != null && (
                <>
                  <CreditBalance balance={progress.creditBalance} spent={progress.creditsSpent} env={progress.creditBalanceEnv} />
                  <div className="hd-divider h-5 w-px" />
                </>
              )}
              <RunCostEstimate models={models} costs={modelCosts} balance={progress.creditBalance} editVerificationEnabled={editVerificationEnabled} />
              <button
                type="button"
                onClick={() => setCreditsManualOpen(false)}
                disabled={progress.running}
                data-tip={progress.running ? 'Stays open while a run is active' : 'Collapse'}
                className={`hover-tip text-ui-sm leading-none text-muted transition-colors duration-150 hover:text-primary ${DISABLED}`}
              >‹</button>
            </>
          ) : (
            <button
              type="button"
              onClick={() => setCreditsManualOpen(true)}
              // THE COLLAPSED CREDITS BUTTON, which is what a person sees most of the time and
              // which explained nothing at all. It is easy to mistake for the balance — it is
              // the estimated COST OF THE QUEUE, a different number entirely — so saying which
              // one it is matters more here than on most controls.
              data-tip={queueCost.known === 0 && queueCost.unknown === 0
                ? 'What the queue will cost to run. Nothing is queued yet — click to open the credits panel.'
                : `Estimated cost of everything queued${editVerificationEnabled ? ', doubled because Edit Verification runs each model twice' : ''}`
                  + `${queueCost.unknown > 0 ? ` — ${queueCost.unknown} model${queueCost.unknown === 1 ? ' has' : 's have'} never run, so ${queueCost.unknown === 1 ? 'its' : 'their'} cost is not counted yet` : ''}`
                  + '. This is the QUEUE cost, not your balance. Click to open the credits panel.'}
              className="hover-tip flex items-center gap-1.5 rounded-control px-2 py-1.5 text-secondary transition-colors duration-150 hover:bg-accent-dim/40"
            >
              {/* Sized up well past the balance row's icon (text-ui-md) — the
                  size jump itself is the "this expands" affordance, so no
                  separate chevron is needed (user request 2026-07-10).
                  Padding added to the button itself (not just the icon) so the
                  actual click target grows along with the bigger icon — the
                  icon alone had grown but the hit box hadn't (user report
                  2026-07-10: "the expand hit box is WAY too small"). */}
              <CreditIcon className="text-[19px]" />
              {/* Empty queue — just the icon, no "—" placeholder text (user
                  request 2026-07-10) */}
              {!(queueCost.known === 0 && queueCost.unknown === 0) && (
                <span className="font-mono text-ui-xs font-bold tabular-nums text-primary">
                  {queueCost.known === 0
                    ? 'cost unknown'
                    : `${(editVerificationEnabled ? queueCost.total * 2 : queueCost.total).toLocaleString()} cr`}
                </span>
              )}
            </button>
          )}
        </div>
      </div>

      {/* BOTH ERRORS, and the second one is the reason this is worth a comment. OfflineBanner's
          own docstring takes credit for surfacing a value that "was already computed but never
          rendered anywhere" — and it was wired to the run-status hook only. useModels computed
          an error the same way and nothing read it, so a failure to load the catalogue (the
          5.4 MB file BOTH pages are built from) rendered as "No models in queue" on one page and
          "No models match the current filters" on the other. Both sentences are false and both
          send the operator to fix a filter. The catalogue's error is the more serious of the
          two, so it wins when both are set. */}
      <OfflineBanner error={catalogError ?? error} />
      <ShortcutSheet open={showShortcuts} onClose={() => setShowShortcuts(false)} />

      {/* Main content — each view renders its own AppHead. key={tab} forces a
          fresh mount on every tab switch so the incoming page always replays
          its brief entrance fade instead of just snapping into view — there's
          no exit animation (the old page unmounts instantly), which keeps
          this cheap and matches Apple's HIG guidance to keep feedback brief
          and avoid animating frequent, everyday navigation heavily. */}
      {/* NO LANDMARKS AND NO HEADINGS EXISTED IN THE WHOLE INTERFACE. A screen reader's two
          fastest ways around a page are its landmark list and its heading list, and both were
          empty here: there was no <main>, no <h1>, nothing to jump to. Every visit meant tabbing
          in from the top of the document through the header cluster, every time.

          The heading is visually hidden rather than drawn, because the app's own name is already
          on the window frame and printing it again would be a worse design for the people who
          can see it. `sr-only` is the standard way to say something to one audience and not the
          other; it is a real element in the accessibility tree, not display:none. */}
      <h1 className="sr-only">OTOY Automation — {tab === 'catalog' ? 'Catalog' : 'Dashboard'}</h1>
      <NavExtraContext.Provider value={navExtra}>
      <main key={tab} className="flex flex-1 flex-col overflow-hidden [animation:riseIn_0.28s_var(--ease-smooth)_both]">
        {tab === 'claude' ? (
          <ClaudePage
            // WHERE THE FLOATING NAV PILL ENDS. The pill is absolutely positioned and centred on
            // the window, and this page's content is centred too — so its first card landed
            // underneath the pill, with the nav buttons and the credits widget sitting on top of
            // the heading and its first sentence. Reported with a picture: "lotta clipping going
            // on". The two other pages do not collide because their top content sits at the left,
            // clear of a centred pill.
            //
            // Passed rather than guessed at: the pill moves down when the header has to stack,
            // so a fixed padding would be right at one window size and wrong at another.
            // WHICH SITE IS SELECTED, on the page's own header. Every answer is about that
            // site, so it belongs where the Catalog puts it rather than nowhere.
            env={claudeEnv ?? undefined}
            // THE SERVER'S OWN STATUS - the same object the sidebar row shows - not a made-up
            // one asserting a connection nothing had checked (C18). Blank until the first read.
            claude={{ route: null, available: claudeSwitches.available, key_saved: false, detail: '',
                      ...claudeSwitches.claude, enabled: claudeSwitches.enabled }}
            // THE SAME SWITCH AS THE SIDEBAR'S — "these should both toggle on and off
            // together!" There is one Claude switch; this page shows it too.
            onRuns={claudeSwitches.enabled}
            setOnRuns={claudeSwitches.setEnabled}
          />
        ) : tab === 'catalog' ? (
          <Catalog
            models={models}
            loading={loading}
            myFavNames={myFavNames}
            onToggleActive={toggleActive}
            onToggleMyFav={toggleMyFav}
            onSetAllActive={setAllActive}
            onDeleteModels={deleteModels}
            discoveryRunning={status?.discovery_running ?? false}
            onRunDiscovery={runDiscovery}
            onRunDiscoveryFull={runDiscoveryFull}
          />
        ) : (
          <Dashboard
            claudeSwitches={claudeSwitches}
            models={models}
            loading={loading}
            myFavNames={myFavNames}
            progress={progress}
            syncRunning={syncRunning}
            onActivateModel={activateModel}
            onToggleMyFav={toggleMyFav}
            onStart={handleStart}
            onStop={stopRun}
            onRetry={handleRetryFailed}
            onReset={handleReset}
            onReloadModels={reload}
            onReplaceQueue={handleReplaceQueue}
            onReorderActive={reorderActive}
            onRemoveFromQueue={deactivateModel}
            editVerificationEnabled={editVerificationEnabled}
            setEditVerificationEnabled={setEditVerificationEnabled}
            modelCosts={modelCosts}
            envDisabled={busyWithBrowser}
          />
        )}
      </main>
      </NavExtraContext.Provider>

      {/* Rendered at the App level (not inside Catalog) so the discovery-
          complete popup shows regardless of which tab is active when the scan
          finishes — a user who switched to Dashboard while waiting still sees it.
          discoveryResult and envSwitchResult are mutually exclusive (see the
          effects above) — whichever fired supplies the props, the other stays
          null/undefined and DiscoveryResultModal falls back to its normal
          single-discovery wording. */}
      <DiscoveryResultModal
        result={discoveryResult ?? envSwitchResult?.discovery ?? null}
        syncResult={envSwitchResult?.sync ?? null}
        envLabel={envSwitchResult?.label}
        onClose={() => { setDiscoveryResult(null); setEnvSwitchResult(null) }}
      />

      {/* A RUN STOPPED DEAD ON A REFUSED LOGIN. Rendered at the App level like the two above,
          because a parked run is not a property of whichever tab happens to be open, and it
          stays up until the engine clears the flag — which it does the moment a new login is
          saved. The label comes from the ACTIVE environment because that is the one the run is
          on; it falls back to the plain word rather than showing an empty gap on the one poll
          before the environment list has arrived. */}
      <CredentialsRefusedModal
        open={Boolean(status?.credentials_refused)}
        envLabel={(claudeEnv && allEnvs?.[claudeEnv]?.label) || 'This environment'}
        onSave={saveCredentials}
      />

      <SyncModal result={syncModal} onClose={() => setSyncModal(null)} />
      <WelcomeModal />
      {/* Same reasoning as DiscoveryResultModal above — rendered once at the
          App level so it shows on both Dashboard and Catalog and keeps
          polling/updating no matter which tab is active. */}
      <ScanProgressBar />
      {runComplete && (
        <RunCompleteModal
          open
          succeeded={runComplete.succeeded}
          failed={runComplete.failed}
          total={runComplete.total}
          remaining={runComplete.remaining}
          isEditRound={runComplete.isEditRound}
          mainRun={runComplete.mainRun}
          videos={runLog?.videos}
          onClose={() => setRunComplete(null)}
        />
      )}
    </div>
  )
}
