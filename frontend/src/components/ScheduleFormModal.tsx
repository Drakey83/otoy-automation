import { useEffect, useMemo, useRef, useState } from 'react'
import { apiGet, apiPost, apiPostOk } from '../api'
import type { Model, Schedule, ScheduleRepeat, ScheduleSource } from '../types'
import { Modal } from './Modal'
import { StatusDot } from './StatusDot'
import { InfoTip } from './InfoTip'
import { DateField } from './DateField'
import { TimeField } from './TimeField'
import { ENV_LABELS, REPEAT_LABELS, SOURCE_HELP, SOURCE_LABELS } from '../utils/scheduleLabels'
import { displayName } from '../utils/modelDisplayName'
import { fuzzyScore } from '../utils/fuzzySearch'
import { parseLocal, toDateKey } from '../utils/scheduleTime'
import { useWarningOptOut } from '../hooks/useWarningOptOut'
import { useScanProgress } from '../hooks/useScanProgress'
import { useWindowedRows } from '../hooks/useWindowedRows'
import { BTN, FIELD_LABEL } from '../ui'

interface Props {
  open: boolean
  /** The schedule being edited, or null when creating a new one. */
  editing: Schedule | null
  /** Pre-selected date ('YYYY-MM-DD') when opened by clicking a calendar day. */
  initialDate?: string
  models: Model[]
  myFavNames: Set<string>
  /** Environment keys in display order, from useEnvironments. */
  envOrder: string[]
  activeEnv: string
  /** Whether this machine has Slack credentials saved. A scheduled run reports to Slack,
   *  so scheduling one with Slack unset means the report goes nowhere — and nobody is
   *  watching an overnight run to notice. Warned about here until it's connected. */
  slackConfigured: boolean
  /** The ONE Claude switch — the same value the sidebar row and the Claude page show, owned by
   *  App so no two places can disagree: "these should both toggle on and off together!" Passed
   *  in rather than fetched again, which also keeps this component's state count under the
   *  budget that exists to stop it growing without anyone deciding to. */
  claudeOnRuns: boolean
  /** Flips that one switch, everywhere at once. */
  setClaudeOnRuns: (on: boolean) => void
  /** Opens the Slack setup dialog. Setup lives in the CALENDAR's Slack row, which is not
   *  where someone filling in this form is looking — so the warning below opens it
   *  directly rather than sending them off to find it. */
  onOpenSlackSetup: () => void
  onClose: () => void
  onSave: (sch: Schedule) => void
  onDelete: (id: string) => void
}

const SOURCES: ScheduleSource[] = [
  'active', 'popular', 'favorited', 'my_favorites', 'unpublished', 'snapshot', 'custom',
]
const REPEATS: ScheduleRepeat[] = ['once', 'daily', 'weekly']

/** Category filters for the custom-list picker — the same four Quick Groups the
 *  sidebar offers, plus "All". Keyed to the same model flags so a filter here and
 *  a Quick Group there always agree on membership. */
type GroupFilter = 'all' | 'popular' | 'favorited' | 'my_favorites' | 'unpublished'
const GROUP_FILTERS: { key: GroupFilter; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'popular', label: 'Popular' },
  { key: 'favorited', label: 'Favorites' },
  { key: 'my_favorites', label: 'My Favs' },
  { key: 'unpublished', label: 'Unpublished' },
]

/** Default time for a new schedule — 1 AM, since the overwhelming use case here
 *  is an unattended overnight run (the user's own habit, and what the team asked
 *  for). Easy to change, but a sensible starting point beats 00:00. */
const DEFAULT_TIME = '01:00'

/** The date a NEW schedule should start on: today if the default time hasn't happened yet,
 *  otherwise tomorrow. Defaulting to plain "today" meant opening the form after
 *  the default hour (i.e. nearly all day) produced an already-past date, which correctly
 *  disabled Save — so the form opened in an unusable state for no good reason. */
function defaultStartDate(now = new Date()): string {
  const [h, m] = DEFAULT_TIME.split(':').map(Number)
  const todayAt = new Date(now.getFullYear(), now.getMonth(), now.getDate(), h, m, 0, 0)
  const d = todayAt > now ? todayAt : new Date(todayAt.getTime() + 86_400_000)
  return toDateKey(d)
}

function newId() {
  return `sch_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`
}

/** "Schedule a Run" — the form behind a calendar day click or the sidebar's +.
 *  Doubles as the edit/delete surface for an existing schedule. */
export function ScheduleFormModal({
  open, editing, initialDate, models, myFavNames, envOrder, activeEnv,
  slackConfigured, onOpenSlackSetup, onClose, onSave, onDelete, claudeOnRuns, setClaudeOnRuns,
}: Props) {
  const [label, setLabel] = useState('')
  const [env, setEnv] = useState(activeEnv)
  const [date, setDate] = useState('')
  const [time, setTime] = useState(DEFAULT_TIME)
  const [repeat, setRepeat] = useState<ScheduleRepeat>('once')
  const [source, setSource] = useState<ScheduleSource>('active')
  const [picked, setPicked] = useState<string[]>([])
  const [enabled, setEnabled] = useState(true)
  // Per-schedule Edit Verification. Agreed to HERE, at setup, because a scheduled run
  // fires when nobody is present to answer a prompt.
  const [editVerify, setEditVerify] = useState(false)
  const [search, setSearch] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  // Custom-picker filters. Kept as plain state (not derived) so the chosen
  // category survives typing and clearing a search.
  const [groupFilter, setGroupFilter] = useState<GroupFilter>('all')
  const [typeFilter, setTypeFilter] = useState<string>('all')

  // Reset to either the schedule being edited or a fresh default every time the
  // dialog opens, so a cancelled edit never leaks into the next one.
  useEffect(() => {
    if (!open) return
    setConfirmDelete(false)
    setSearch('')
    setGroupFilter('all')
    setTypeFilter('all')
    if (editing) {
      setLabel(editing.label ?? '')
      setEnv(editing.env || activeEnv)
      setDate(editing.date || '')
      setTime(editing.time || DEFAULT_TIME)
      setRepeat(editing.repeat ?? 'once')
      setSource(editing.source ?? 'active')
      setPicked(editing.models ?? [])
      setEnabled(editing.enabled !== false)
      setEditVerify(editing.editVerification === true)
    } else {
      setLabel('')
      setEnv(activeEnv)
      setDate(initialDate || defaultStartDate())
      setTime(DEFAULT_TIME)
      setRepeat('once')
      setSource('active')
      setPicked([])
      setEnabled(true)
      setEditVerify(false)
    }
    // activeEnv is deliberately NOT a dependency. It is only ever read here as the
    // STARTING environment when the form opens, but listing it meant that the app's
    // environment changing while the form was open re-ran this whole block — and picking
    // an environment now changes it, by design, to sync that environment. So choosing
    // Beta-Prod silently reset the time you had already set back to 1:00, along with the
    // date, repeat and source. The one thing you did caused everything else to be undone.
  }, [open, editing, initialDate])   // eslint-disable-line react-hooks/exhaustive-deps

  // No `hidden` filtering anywhere in here: server.py's _get_model_catalog
  // already drops hidden models before the frontend ever sees them, precisely so
  // that no component needs its own hidden-awareness. Matches how Dashboard's
  // own activeModels is computed.
  const activeNames = useMemo(() => models.filter(m => m.active).map(m => m.name), [models])

  // Live counts so each source choice shows how many models it would actually
  // run — "Popular" alone doesn't tell you if that's 5 models or 500. Keyed to
  // the same model flags QuickGroups uses, so the numbers agree with the
  // sidebar's.
  // Counts for the SELECTED environment, not the one the app happens to be showing.
  //
  // These were computed from `models`, which is only ever the active environment's
  // catalog — so picking Production went on showing Development's numbers, with the
  // environment buttons sitting directly above them. Favourites alone reads 9 on Dev,
  // 39 on Beta-Prod and 0 on Production, so the figure was not just stale, it was
  // routinely wrong by a wide margin.
  //
  // Fetched as bare integers from /api/source-counts rather than by pulling the other
  // environment's catalog: that file is ~5.4 MB and this needs five numbers from it.
  // Picking an environment here only says which one THIS SCHEDULE targets. It does not
  // move the app, and deliberately so: run_scheduled.py already switches to the
  // schedule's environment when the run fires and switches back to whatever was active
  // before it, so setting up a schedule for Production has no business dragging the app
  // out of Development while you are working in it.
  //
  // This briefly did perform a real app-wide switch, to make the counts below truthful.
  // That was solving the right problem the wrong way — /api/source-counts reads the
  // target environment's own catalog directly, so the numbers can be correct without
  // anything being switched at all.
  const [envCounts, setEnvCounts] = useState<Record<string, number> | null>(null)
  // False when that environment has never been scanned: its catalog does not exist yet,
  // and "0 models" would be a very different claim from "not scanned".
  const [envScanned, setEnvScanned] = useState(true)

  // A SYNC IN FLIGHT IS REWRITING THE VERY FILE THESE COUNTS COME FROM.
  //
  // Reported against Production: the form said Favourites 0 while the site plainly had
  // dozens starred. It really does have 36 — the counts had been read mid-scan, before
  // the favourite flags were written back, and then never re-read, so a transient zero
  // became the permanent answer. Numbers taken from a half-written catalog are worse
  // than no numbers, because nothing about them looks provisional.
  //
  // So: while that environment is being scanned the figures are withheld rather than
  // guessed at, and re-read the moment the scan reports done.
  const scanProgress = useScanProgress()
  const [countsNonce, setCountsNonce] = useState(0)

  // LATCHED, not read live.
  //
  // This used to be `scanProgress.active && !scanProgress.done` straight from the poll.
  // That flag blips false between the scan's phases, so the "What to run" buttons went
  // grey, clickable, grey, clickable for the whole sync — which is worse than not
  // disabling them at all, because a blip is exactly long enough to click through.
  //
  // So it latches on when this form starts a sync and stays on until the scan reports it
  // has finished. It also survives the gap before the scan has even registered, which the
  // live flag did not: for the first second or so nothing is "active" yet.
  const [syncing, setSyncing] = useState(false)
  // Waits for a FRESH completion, not the one already sitting there.
  //
  // `done` stays true after a scan ends, including one that was cancelled. So latching on
  // and then clearing on `done` cleared instantly: start a sync, cancel it half way, open
  // the form again, pick an environment — the latch went on and straight back off, and the
  // buttons were never blocked the second time. Reported exactly that way.
  //
  // Arming first fixes it: the latch only listens for `done` once it has seen the scan
  // actually running (done false). Until then a leftover `done` from the previous scan is
  // ignored.
  const armed = useRef(false)
  useEffect(() => {
    if (!syncing) return
    if (!scanProgress.done) { armed.current = true; return }
    // `done` is the scan saying it is over — the point at which its browser closes and the
    // catalog it was rewriting is final. Only then are the counts worth reading again.
    if (armed.current) {
      setSyncing(false)
      setCountsNonce(n => n + 1)      // re-read now that the catalog is settled
    }
  }, [syncing, scanProgress.done])
  // Never leave it latched across a reopen: a form opened fresh must not inherit a
  // previous session's sync.
  useEffect(() => { if (open) { setSyncing(false); armed.current = false } }, [open])
  const scanning = syncing

  // An environment nobody has ever switched to has no catalog, so every count beside
  // "What to run" is zero and a schedule built against it would fire and find nothing.
  // The environment switch scan is what establishes which models are actually live
  // there, and it has to happen at least once. Offer to run it from here rather than
  // sending the user to the sidebar to do the same thing by hand.
  //
  // Only for a NEVER-SCANNED environment. Doing it on every pick would drag the app out
  // of whatever you are working in each time you glance at another environment, which is
  // the opposite of what a scheduled run needs — it switches at fire time and switches
  // back on its own.
  const { hidden: scanWarnHidden, hideFromNowOn } = useWarningOptOut('scheduleEnvScanHideWarning')
  const [scanPrompt, setScanPrompt] = useState<string | null>(null)
  const [dontAskScan, setDontAskScan] = useState(false)
  const [scanStarted, setScanStarted] = useState(false)
  const [scanRefused, setScanRefused] = useState<string | null>(null)
  // The environment the app was on when this form opened — the one the Dashboard's own
  // Environment button selected. That button owns where the app lives; this form only
  // borrows the environment while it is open, and hands it straight back on close.
  const homeEnv = useRef<string>(activeEnv)
  // True once this form has actually moved the app somewhere else, so the return trip
  // only does real work when there was a trip.
  const borrowed = useRef(false)
  useEffect(() => { if (open) { homeEnv.current = activeEnv; borrowed.current = false } }, [open])   // eslint-disable-line react-hooks/exhaustive-deps

  const runEnvScan = async (key: string) => {
    setScanRefused(null)
    setScanStarted(false)
    const data = await apiPost<{ started?: boolean; reason?: string; error?: string } | null>(
      '/api/switch-environment', { env: key }, null)
    // A switch is refused outright while a run or another scan is in flight. Saying so
    // matters: a refusal starts no scan, so it would otherwise be completely silent.
    if (data?.started) {
      setScanStarted(true)
      setSyncing(true)              // latch the controls off until the scan reports done
      borrowed.current = true       // we have moved the app; it must be put back
      // The app has moved to the environment being synced — same reason as above, the
      // sidebar has no other way to learn that until the scan finishes.
      window.dispatchEvent(new Event('otoy:environment-changed'))
    } else if (data) {
      setScanRefused(data.reason || data.error || 'the scan was refused')
    } else {
      setScanRefused('could not reach the app server')
    }
  }

  // Picking an environment here runs its full switch + sync scan, EVERY time rather than
  // only for one never scanned before. That is the point of doing it at scheduling time:
  // it establishes what Popular, Favourites and the rest actually are there right now, so
  // the counts you choose from are current rather than however they looked weeks ago —
  // and it forces the sign-in for that environment here, at your desk, instead of at 2am
  // when the run fires and finds it cannot log in.
  useEffect(() => {
    if (!open || env === homeEnv.current) { setScanPrompt(null); return }
    if (scanWarnHidden) { runEnvScan(env); return }
    setDontAskScan(false)
    setScanPrompt(env)
  }, [open, env, scanWarnHidden])   // eslint-disable-line react-hooks/exhaustive-deps

  // Closing the form hands the app back to whichever environment the Dashboard was on.
  // scan:false — you were in it moments ago and nothing has touched it since, so there is
  // nothing to rediscover. Re-running the reconcile would be minutes of work, and a
  // browser window in your face, for closing a dialog.
  //
  // KEEPS TRYING, because one attempt is not enough. A switch is refused outright while a
  // scan is running — and the scan in question is the one this form just started. Backing
  // out before it finishes meant the request was refused and silently dropped, leaving the
  // Dashboard sitting on Beta-Prod when the whole point is that it goes back to whatever
  // it was on. Reported exactly that way.
  useEffect(() => {
    if (open) return
    const home = homeEnv.current
    // Only when this form actually moved the app. Without this the return trip ran on
    // every close — including the very first render, when the form has never been opened
    // — and a page reload on a dialog nobody opened would be baffling.
    if (!home || !borrowed.current) return
    let alive = true

    // STOP THE SCAN THIS FORM STARTED, rather than waiting it out.
    //
    // Closing the dialog is the user saying they are done here. A reconcile scan runs for
    // minutes, and an environment switch is refused while one is in flight — so simply
    // asking to go home just retried, and retried, and the app sat on the borrowed
    // environment until the scan finished on its own. Reported as Cancel not exiting the
    // switch. Cancelling is what they asked for, so cancel it.
    //
    // /api/cancel-discovery is the existing mechanism the sidebar's own cancel uses: it
    // stops the scan AND rolls the active environment back, so this is not a new path.
    // Harmless if the scan has already finished — the stop flag is simply never read.
    void apiPostOk('/api/cancel-discovery')
    let attempts = 0
    const goHome = async () => {
      if (!alive) return
      attempts += 1
      const data = await apiPost<{ started?: boolean }>(
        '/api/switch-environment', { env: home, scan: false })
      if (data?.started) {
        // RELOAD, rather than firing an event and hoping every listener exists.
        //
        // Far more than the sidebar is scoped to the environment: the credit balance,
        // the model catalogue, per-model costs, the queue. Each reads it independently,
        // and an event only reaches whoever remembered to listen. That is exactly how
        // this failed twice - first the sidebar still showed the borrowed environment,
        // then it read "Development" while the credits beside it still said "(Beta)".
        // Every one of those is the app quietly describing an environment it is not in.
        //
        // A reload re-reads all of it at once and cannot miss a listener that does not
        // exist yet. It costs a fraction of a second in a webview, and it happens at a
        // natural boundary - a dialog closing - with no unsaved state to lose, since
        // the schedule is already written and run state lives on the server.
        window.location.reload()
        return                                  // home again
      }
      // A failed ask (server not up yet) just falls through — the retry below covers it.
      // A reconcile scan runs for minutes, so this has to outlast one. It stops the
      // moment it succeeds, and if the form is reopened the cleanup below cancels it —
      // there is no point dragging the app home while the user is choosing again.
      if (alive && attempts < 120) setTimeout(goHome, 5000)
    }
    goHome()
    return () => { alive = false }
  }, [open])
  useEffect(() => {
    if (!open || !env) return
    let alive = true
    // Null first, so a stale environment's numbers can never be shown against a new
    // selection while the answer is in flight.
    setEnvCounts(null)
    apiGet<{ counts?: Record<string, number>; scanned?: boolean } | null>(
      `/api/source-counts?env=${encodeURIComponent(env)}`, null)
      .then(d => {
        if (!alive || !d?.counts) return
        setEnvCounts(d.counts)
        setEnvScanned(d.scanned !== false)
      })
    return () => { alive = false }
  }, [open, env, countsNonce])

  const sourceCounts = useMemo<Record<ScheduleSource, number>>(() => {
    // Fall back to the loaded catalog until the answer arrives — correct for the
    // active environment, which is what the form opens on, so the common case shows
    // real numbers immediately rather than flashing zeroes.
    const c = envCounts
    return {
      active: c ? c.active : activeNames.length,
      popular: c ? c.popular : models.filter(m => m.popular).length,
      favorited: c ? c.favorited : models.filter(m => m.favorited).length,
      my_favorites: c ? c.my_favorites : models.filter(m => myFavNames.has(m.name)).length,
      unpublished: c ? c.unpublished : models.filter(m => m.unpublished).length,
      // These two are what the USER has picked in this form, so they never come from
      // a catalog and must not follow the environment.
      snapshot: activeNames.length,
      custom: picked.length,
    }
  }, [envCounts, models, myFavNames, activeNames, picked])

  // Every model type present in this environment's catalog, for the type filter.
  const types = useMemo(
    () => Array.from(new Set(models.map(m => m.type).filter(Boolean))).sort(),
    [models],
  )

  /** The custom picker's visible list: category filter, then type filter, then
   *  the same generous typo-tolerant search the rest of the app uses.
   *
   *  NO result cap. An earlier version sliced to 40, which silently hid ~1,000
   *  models in the one place whose whole job is "let me pick any model" — with no
   *  indication anything was missing. Everything is reachable now, and the count
   *  line below states exactly how many are shown out of how many exist so a
   *  filter can never hide models invisibly either. */
  // The picker must offer the SELECTED environment's models, not the app's.
  //
  // It used `models`, which is always the environment the app is currently in, so choosing
  // Production and building a custom list meant picking from Beta-Prod. Production holds
  // 1031 models against Beta-Prod's 1103, so a list could name models that do not exist
  // there — the run then reports them as not in the catalog and silently skips them. The
  // group filters below had it too, since they filter this same list.
  //
  // /api/env-models returns just the fields a picker needs (name, type, group flags), not
  // the ~5.4 MB full catalog.
  const [envModels, setEnvModels] = useState<Model[] | null>(null)
  useEffect(() => {
    if (!open || !env || env === activeEnv) { setEnvModels(null); return }
    let alive = true
    setEnvModels(null)
    apiGet<{ models?: Model[] } | null>(
      `/api/env-models?env=${encodeURIComponent(env)}&_=${countsNonce}`, null)
      .then(d => {
        const rows = d?.models
        if (alive && Array.isArray(rows)) setEnvModels(rows)
      })
    return () => { alive = false }
  }, [open, env, activeEnv, countsNonce])

  const filteredModels = useMemo(() => {
    // Fall back to the loaded catalog while the other environment's list is in flight, and
    // whenever the form's environment IS the app's — in which case they are the same thing.
    let list: Model[] = envModels ?? models
    if (groupFilter === 'popular') list = list.filter(m => m.popular)
    else if (groupFilter === 'favorited') list = list.filter(m => m.favorited)
    else if (groupFilter === 'my_favorites') list = list.filter(m => myFavNames.has(m.name))
    else if (groupFilter === 'unpublished') list = list.filter(m => m.unpublished)
    if (typeFilter !== 'all') list = list.filter(m => m.type === typeFilter)
    const q = search.trim()
    if (!q) return list
    return list
      .map(m => ({ m, score: fuzzyScore(q, displayName(m)) }))
      .filter(x => x.score > 0)
      .sort((a, b) => b.score - a.score)
      .map(x => x.m)
  }, [envModels, models, myFavNames, groupFilter, typeFilter, search])

  // WINDOWED, like both card grids and the run log. With no filter this list is every model
  // in the environment — about 1,200 rows into a box 196px tall that shows eight — and every
  // keystroke in the search box rebuilt all of them. The hook reserves the full scroll height
  // once it has measured, so the scrollbar and the count line are exactly what they were, and it
  // fails open until then. The key names the list's SHAPE (environment, filters, search), never
  // the window's own start — see the Catalog's note on why that must stay out of it.
  const win = useWindowedRows(
    filteredModels.length, `${env}|${groupFilter}|${typeFilter}|${search}|${filteredModels.length}`)
  const visibleModels = useMemo(
    () => filteredModels.slice(win.start, win.end), [filteredModels, win.start, win.end])

  // SETS, NOT `includes`. `includes` walks the array, and it was asked once per shown model in
  // `every`, once per model in the render map, and again in select-all — a full scan per row, on
  // every render, which for this modal means every keystroke in its search box.
  const pickedSet = useMemo(() => new Set(picked), [picked])
  const shownSet = useMemo(() => new Set(filteredModels.map(m => m.name)), [filteredModels])
  const allShownPicked = filteredModels.length > 0 && filteredModels.every(m => pickedSet.has(m.name))

  const parsed = parseLocal(date, time)
  const isPastOneTime = repeat === 'once' && parsed !== null && parsed <= new Date()
  const customEmpty = source === 'custom' && picked.length === 0
  // A source that matches nothing IN THE CHOSEN ENVIRONMENT cannot produce a run, and
  // saving it only buys a scheduled run that fires, finds nothing and stops.
  //
  // That happened: a Beta-Prod schedule was set to Favourites while the counts beside
  // it were still Development's, so it read 9. Beta-Prod has none. It fired on time,
  // resolved 0 models and stopped — looking, from the outside, exactly like a scheduler
  // that had failed to run. Now that the counts are the real ones, the form can simply
  // refuse instead of letting a run be scheduled that cannot do anything.
  //
  // Waits for envCounts: until the answer arrives the count shown is the loaded
  // catalog's, and blocking on that could refuse a perfectly valid combination.
  const sourceEmpty = envCounts !== null && source !== 'custom' && sourceCounts[source] === 0
  // Nor can it be SAVED mid-sync. Disabling the group buttons alone would still let a
  // selection made before the sync started be committed against counts that are about to
  // change — the environment is being re-read precisely because what is in it is not yet
  // known. A custom list is exempt: those models are named explicitly, so no count applies.
  const savingBlockedByScan = scanning
  const canSave = !!parsed && !isPastOneTime && !customEmpty && !sourceEmpty
    && !savingBlockedByScan

  const handleSave = () => {
    if (!canSave) return
    const entry: Schedule = {
      id: editing?.id ?? newId(),
      label: label.trim(),
      env,
      date,
      time,
      repeat,
      source,
      // Snapshot freezes the CURRENT active list at save time — that's the whole
      // point of the option, versus 'active' which re-reads it at run time.
      models: source === 'snapshot' ? activeNames : source === 'custom' ? picked : undefined,
      enabled,
      editVerification: editVerify,
      created_at: editing?.created_at ?? new Date().toISOString(),
    }
    onSave(entry)
  }

  const togglePick = (name: string) =>
    setPicked(p => (p.includes(name) ? p.filter(n => n !== name) : [...p, name]))

  if (!open) return null

  const inputCls =
    'w-full rounded-control border border-line-strong bg-input px-2.5 py-1.5 text-ui-sm text-primary'
  const pill = (on: boolean) =>
    `cursor-pointer rounded-control border px-2.5 py-1.5 text-ui-xs font-semibold transition-all duration-150 ${
      on
        ? 'border-line-accent bg-accent-dim text-accent'
        : 'border-line-strong bg-card text-secondary hover:border-line-accent'
    }`

  // Modal portals itself to <body>; a second portal around it placed nothing differently (C25).
  return (
    <Modal
      open={open}
      onClose={onClose}
      icon="⏰"
      title={editing ? 'Edit Scheduled Run' : 'Schedule a Run'}
      width={480}
      actions={
        <div className="flex flex-col gap-2">
          {/* SLACK NOT SET UP — shown every time until it is connected.
              A scheduled run's whole point is that nobody is watching it, so the Slack
              report IS the result. Scheduling one with Slack unconfigured means it runs
              and tells no one. Red rather than the amber used above because that amber
              means "you can't save yet"; this does not block saving, it warns that the
              run will be silent. Credentials are per-machine, so a fresh install has none
              even though the schedule itself looks fine. */}
          {!slackConfigured && (
            <div className="text-ui-xs leading-relaxed font-semibold"
                 style={{ color: 'var(--color-err)' }}>
              Slack isn't set up on this machine — this run will go ahead, but no report
              will be posted to Slack.{' '}
              <button
                type="button"
                onClick={onOpenSlackSetup}
                className="cursor-pointer font-bold underline decoration-dotted"
                style={{ color: 'var(--color-err)' }}
              >Set up Slack now</button>
            </div>
          )}
          {!canSave && (
            <div className="text-ui-xs leading-relaxed" style={{ color: 'var(--color-warn)' }}>
              {savingBlockedByScan
                ? `Waiting for ${ENV_LABELS[env] ?? env} to finish syncing — until it does, its model counts aren't known, so a run scheduled now could fire and find nothing to do.`
                : !parsed
                ? 'Pick a date and time first.'
                : isPastOneTime
                  ? "That date and time have already passed — pick a future one, or set it to repeat."
                  : sourceEmpty
                    ? `${SOURCE_LABELS[source]} has no models in ${ENV_LABELS[env] ?? env}, so this run would fire and find nothing to do. Pick a different group, or a different environment.`
                    : 'Pick at least one model for your custom list.'}
            </div>
          )}
          <div className="flex gap-2">
            {editing && (
              confirmDelete ? (
                <button
                  type="button"
                  onClick={() => onDelete(editing.id)}
                  className="rounded-control border border-err/50 bg-err/15 px-3 py-2 text-ui-xs font-bold text-[color:var(--color-err)]"
                >
                  Really delete?
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => setConfirmDelete(true)}
                  className="rounded-control border border-line-strong bg-card px-3 py-2 text-ui-xs font-semibold text-secondary transition-colors duration-150 hover:border-err/50 hover:text-[color:var(--color-err)]"
                >
                  Delete
                </button>
              )
            )}
            <button
              type="button"
              onClick={onClose}
              className={`flex-1 ${BTN.default}`}
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={!canSave}
              className={`flex-1 rounded-control border py-2 text-ui-xs font-bold transition-all duration-150 ${
                canSave
                  ? 'cursor-pointer border-line-accent bg-accent-dim text-accent'
                  : 'cursor-not-allowed border-line text-disabled'
              }`}
            >
              {editing ? 'Save Changes' : 'Schedule It'}
            </button>
          </div>
        </div>
      }
    >
      {/* Name */}
      <div>
        <label className={FIELD_LABEL} htmlFor="sch-label">Name <span className="text-muted normal-case">(optional)</span></label>
        <input
          id="sch-label"
          className={inputCls}
          value={label}
          onChange={e => setLabel(e.target.value)}
          placeholder="e.g. Nightly smoke test"
        />
      </div>

      {/* When */}
      <div className="flex gap-2">
        <div className="flex-1">
          <label className={FIELD_LABEL} htmlFor="sch-date">Date</label>
          {/* Custom fields, NOT <input type="date">/<input type="time">: a native one
              opens the browser engine's own popup, which cannot be themed at all and
              arrived as a white card with system-blue text inside a dark glass dialog.
              Same reason the Quick Groups dropdown isn't a native <select>. */}
          <DateField id="sch-date" value={date} onChange={setDate} />
        </div>
        <div className="w-[124px]">
          <label className={FIELD_LABEL} htmlFor="sch-time">Time</label>
          <TimeField id="sch-time" value={time} onChange={setTime} />
        </div>
      </div>

      {/* Repeat */}
      <div>
        <div className="mb-1 flex items-center gap-1">
          <span className={FIELD_LABEL.replace('mb-1 block', 'block')}>Repeat</span>
        </div>
        <div className="flex gap-1.5">
          {REPEATS.map(r => (
            <button key={r} type="button" onClick={() => setRepeat(r)} className={`flex-1 ${pill(repeat === r)}`}>
              {REPEAT_LABELS[r]}
            </button>
          ))}
        </div>
      </div>

      {/* Environment */}
      <div>
        <div className="mb-1 flex items-center gap-1">
          <span className={FIELD_LABEL.replace('mb-1 block', 'block')}>Environment</span>
          <InfoTip tip="Which environment this run points at. It does NOT move the app — when the run fires it switches to this environment on its own and switches back to whatever you were in afterwards. The counts below are read from this environment's own catalogue." />
        </div>
        <div className="flex gap-1.5">
          {envOrder.map(key => (
            <button key={key} type="button" onClick={() => setEnv(key)} className={`flex-1 ${pill(env === key)}`}>
              {ENV_LABELS[key] ?? key}
            </button>
          ))}
        </div>
        {(scanStarted || scanRefused || !envScanned) && (
          <div className="mt-1 text-ui-xs leading-relaxed" role={scanRefused ? 'alert' : undefined}
               style={{ color: scanRefused ? 'var(--color-err)' : 'var(--color-muted)' }}>
            {scanStarted
              ? `Syncing ${ENV_LABELS[env] ?? env} — progress is in the bar at the bottom, and it'll ask you to sign in there if you aren't already. The counts below update when it finishes. You'll be back on ${ENV_LABELS[homeEnv.current] ?? homeEnv.current} as soon as you close this.`
              : scanRefused
                ? `${ENV_LABELS[env] ?? env} can't be synced right now — ${scanRefused}. An environment can't be switched while a run or another scan is going.`
                : `${ENV_LABELS[env] ?? env} hasn't been synced yet, so nothing is known about its models. The counts below are zero because nothing is known, not because it's empty.`}
          </div>
        )}
      </div>

      <div className="hr-shadow-line -mx-6" />

      {/* What to run */}
      <div>
        <div className="mb-1 flex items-center gap-1">
          <span className={FIELD_LABEL.replace('mb-1 block', 'block')}>What to run</span>
          <InfoTip tip="The first options re-read the group when the run starts, so they stay current. The last two fix an exact list of models that won't change." />
        </div>
        <div className="grid grid-cols-2 gap-1.5">
          {SOURCES.map(s => (
            // Not selectable while the environment is being synced. The counts read "–"
            // until it finishes, so choosing here means choosing a group without knowing
            // whether it holds fifty models or none — and picking an empty one is exactly
            // how a schedule was created that fired on time and found nothing to do.
            // Wait the moment out and the numbers are real.
            // Custom is disabled too. It was exempt on the reasoning that its models are
            // named explicitly so no count applies — true, but beside the point: the models
            // it offers to pick FROM come from the same catalog being rewritten, so a list
            // built mid-sync can name models that are about to be hidden. And half a row of
            // live buttons among greyed ones just reads as a glitch.
            <button key={s} type="button" onClick={() => setSource(s)}
              disabled={scanning}
              data-tip={scanning
                ? `Waiting for ${ENV_LABELS[env] ?? env} to finish syncing — its model list isn't settled yet`
                : undefined}
              className={`hover-tip ${pill(source === s)} btn-no-scale-press flex items-center justify-between gap-1 ${
                scanning ? 'cursor-not-allowed text-disabled' : ''
              }`}>
              <span className="truncate">{SOURCE_LABELS[s]}</span>
              {/* A dash, not a number, while the catalog these come from is being
                  rewritten — see the note on `scanning`. "0 favourites" read off a
                  half-written file is a confident lie; a dash is honestly "not yet". */}
              <span className="shrink-0 font-mono text-ui-2xs text-muted">
                {scanning ? '–' : sourceCounts[s]}
              </span>
            </button>
          ))}
        </div>
        <div className="mt-1.5 text-ui-xs leading-relaxed text-muted">{SOURCE_HELP[source]}</div>

        {/* EDIT VERIFICATION, agreed to HERE rather than prompted for at run time.
            A scheduled run fires when nobody is present, so a confirmation dialog would
            either block the run or have to be clicked through afterwards. Ticking this is
            the agreement — the cost is stated on the line itself, which is the only place
            it can be read before the decision is made. */}
        <label className="mt-3 flex cursor-pointer items-start gap-2 rounded-control border border-line-strong bg-card px-2.5 py-2">
          <input
            type="checkbox"
            checked={editVerify}
            onChange={e => setEditVerify(e.target.checked)}
            className="mt-0.5 h-3 w-3 shrink-0 cursor-pointer accent-accent"
          />
          <span className="text-ui-xs leading-relaxed text-secondary">
            <b className="text-primary">Also run Edit Verification</b> — after the run
            finishes, every confirmed success is resubmitted through its Edit form with
            randomised settings. Roughly <b className="text-primary">doubles</b> the time
            and the credits. You won't be asked again when it fires.
          </span>
        </label>

        {/* AND CLAUDE, SWITCHED FROM HERE. It used to state the setting and point at the
            sidebar — "Turn it off beside the Claude row in the sidebar" — which was reported
            with an arrow drawn at it: "Should be able to turn on or off claude from this
            selection." Fair: this is the screen where somebody decides what a 1am run will
            cost, and being told where the switch lives is not the same as having it.

            ONE SETTING, NOT TWO. This ticks the SAME switch as the Claude page, deliberately —
            the Slack panel in this app already learned what two controls for one setting does:
            they disagree, and then neither can be trusted. So this is a second place to reach
            one switch, not a second switch, and it says so on the line. */}
        <label className="mt-2 flex cursor-pointer items-start gap-2 rounded-control border border-line-strong bg-card px-2.5 py-2">
          <input
            type="checkbox"
            checked={claudeOnRuns}
            onChange={e => setClaudeOnRuns(e.target.checked)}
            className="mt-0.5 h-3 w-3 shrink-0 cursor-pointer accent-accent"
          />
          <span className="text-ui-xs leading-relaxed text-secondary">
            <b className="text-primary">Claude</b> — the one switch, the same as the sidebar row
            and the Claude page: they all toggle together. On, this run asks Claude one question
            when it finishes, on your own Claude account, adding why each failure looks like the
            website&rsquo;s. Off, the run still writes its full report from the app&rsquo;s own
            rules.
          </span>
        </label>
      </div>

      {/* Custom list picker — every model in this environment is reachable here,
          narrowed by category, by type, and by search. */}
      {source === 'custom' && (
        <div>
          <div className="mb-1 flex items-center gap-1">
            <span className={FIELD_LABEL.replace('mb-1 block', 'block')}>Pick models</span>
            <InfoTip tip="Every model available in the selected environment. Narrow by category or type, search with typos, then tick the ones you want. Your picks are kept while you switch filters." />
            <span className="ml-auto font-mono text-ui-2xs text-muted">
              {picked.length} selected
            </span>
          </div>

          {/* Category row */}
          <div className="mb-1 flex flex-wrap gap-1">
            {GROUP_FILTERS.map(g => (
              <button
                key={g.key}
                type="button"
                onClick={() => setGroupFilter(g.key)}
                className={`cursor-pointer rounded-tight border px-1.5 py-hair text-ui-2xs font-semibold transition-all duration-150 ${
                  groupFilter === g.key
                    ? 'border-line-accent bg-accent-dim text-accent'
                    : 'border-line-strong bg-card text-secondary hover:border-line-accent'
                }`}
              >
                {g.label}
              </button>
            ))}
          </div>

          {/* Type row — driven by the catalog's own types, not a hardcoded list,
              so a new model type appears here automatically. */}
          <div className="mb-1.5 flex flex-wrap gap-1">
            <button
              type="button"
              onClick={() => setTypeFilter('all')}
              className={`cursor-pointer rounded-tight border px-1.5 py-hair text-ui-2xs font-semibold transition-all duration-150 ${
                typeFilter === 'all'
                  ? 'border-line-accent bg-accent-dim text-accent'
                  : 'border-line-strong bg-card text-secondary hover:border-line-accent'
              }`}
            >
              Any type
            </button>
            {types.map(t => (
              <button
                key={t}
                type="button"
                onClick={() => setTypeFilter(t)}
                className={`cursor-pointer rounded-tight border px-1.5 py-hair font-mono text-ui-2xs font-semibold transition-all duration-150 ${
                  typeFilter === t
                    ? 'border-line-accent bg-accent-dim text-accent'
                    : 'border-line-strong bg-card text-secondary hover:border-line-accent'
                }`}
              >
                {t}
              </button>
            ))}
          </div>

          <input
            className={`${inputCls} mb-1.5`}
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Search models…"
          />

          {/* Count + bulk actions. The count is explicit so a filter can never
              hide models without saying so. */}
          <div className="mb-1 flex items-center gap-2">
            <span className="text-ui-2xs text-muted">
              {/* OF THE LIST IT FILTERS - the chosen environment's - not the app's. With Production
                  chosen from Beta-Prod this read "1031 of 1103" (C19). */}
              Showing <span className="font-mono text-secondary">{filteredModels.length}</span> of{' '}
              <span className="font-mono text-secondary">{(envModels ?? models).length}</span>
            </span>
            {filteredModels.length > 0 && (
              <button
                type="button"
                onClick={() =>
                  setPicked(p =>
                    allShownPicked
                      ? p.filter(n => !shownSet.has(n))
                      : Array.from(new Set([...p, ...shownSet])),
                  )
                }
                className="ml-auto cursor-pointer text-ui-xs font-semibold text-secondary underline decoration-dotted hover:text-accent"
              >
                {allShownPicked ? 'Deselect shown' : 'Select all shown'}
              </button>
            )}
            {picked.length > 0 && (
              <button
                type="button"
                onClick={() => setPicked([])}
                className={`cursor-pointer text-ui-xs font-semibold text-secondary underline decoration-dotted hover:text-[color:var(--color-err)] ${
                  filteredModels.length > 0 ? '' : 'ml-auto'
                }`}
              >
                Clear all
              </button>
            )}
          </div>

          <div
            ref={win.scrollRef}
            // `relative` IS A PRECONDITION OF THE WINDOWER: it measures row zero with offsetTop, which
            // is relative to the nearest positioned ancestor. Same note as the Catalog's grid.
            className="relative max-h-[196px] overflow-y-auto rounded-control border border-line-strong bg-card/40 p-1"
          >
            {filteredModels.length === 0 ? (
              <div className="px-1.5 py-2 text-ui-xs text-muted">
                Nothing matches those filters. Try “All” / “Any type”, or clear the search.
              </div>
            ) : (
              <>
                {/* Row zero, always present: the hook measures the block's top from this spacer and
                    never from a row, which moves as the window does. */}
                <div ref={win.anchorRef} aria-hidden="true" style={{ height: win.padTop }} />
                {visibleModels.map((m, i) => {
                  const on = pickedSet.has(m.name)
                  return (
                    <button
                      key={m.name}
                      // The first built row gives its HEIGHT and nothing else.
                      ref={i === 0 ? win.probeRef : undefined}
                      type="button"
                      onClick={() => togglePick(m.name)}
                      className={`btn-no-scale-press flex w-full cursor-pointer items-center gap-2 rounded-tight px-1.5 py-1 text-left transition-colors duration-100 ${
                        on ? 'bg-accent-dim' : 'hover:bg-card-hover'
                      }`}
                    >
                      <span
                        className={`flex h-inset w-inset shrink-0 items-center justify-center rounded-tight border text-ui-2xs leading-none ${
                          on ? 'border-line-accent text-accent' : 'border-line-strong text-transparent'
                        }`}
                      >
                        ✓
                      </span>
                      <span className={`min-w-0 flex-1 truncate text-ui-xs ${on ? 'text-accent' : 'text-secondary'}`}>
                        {displayName(m)}
                      </span>
                      <span className="shrink-0 font-mono text-ui-2xs text-muted">{m.type}</span>
                    </button>
                  )
                })}
                <div aria-hidden="true" style={{ height: win.padBottom }} />
              </>
            )}
          </div>
        </div>
      )}

      {/* Snapshot note — spells out that the list is frozen NOW, since that's the
          whole difference from "whatever's active then" and is easy to miss. */}
      {source === 'snapshot' && (
        <div className="rounded-control border border-line-accent bg-accent-dim/40 px-3 py-2 text-ui-xs leading-relaxed text-secondary">
          Locks in the <b className="text-primary">{activeNames.length} models</b> active right now.
          Changing your queue later won't affect this schedule.
        </div>
      )}

      {/* Pause toggle — only offered when editing; a brand-new paused schedule
          would be a confusing thing to create. */}
      {editing && (
        <button
          type="button"
          onClick={() => setEnabled(v => !v)}
          className="btn-no-scale-press flex w-full cursor-pointer items-center gap-2 rounded-control border border-line-strong bg-card px-2.5 py-2 text-left transition-all duration-150 hover:border-line-accent"
        >
          <StatusDot color={enabled ? 'var(--color-ok)' : 'var(--color-muted)'} />
          <span className="flex-1 text-ui-xs text-secondary">
            {enabled ? <><b className="text-primary">Active</b> — this run will fire.</> : <><b className="text-primary">Paused</b> — kept, but won't fire.</>}
          </span>
          <span className="text-ui-xs font-semibold text-accent">{enabled ? 'Pause' : 'Resume'}</span>
        </button>
      )}
      {/* Nested inside the form's own Modal on purpose: it asks about a choice made in
          this form, so it sits above it — cancelling has to leave the half-filled
          schedule exactly as it was. */}
      <Modal
        open={scanPrompt !== null}
        onClose={() => setScanPrompt(null)}
        icon="🔎"
        title={`Sync ${scanPrompt ? (ENV_LABELS[scanPrompt] ?? scanPrompt) : ''} first?`}
        actions={
          <div className="flex gap-2">
            <button type="button" onClick={() => { setEnv(homeEnv.current); setScanPrompt(null) }}
              className={`flex-1 ${BTN.default}`}>Not now</button>
            <button type="button"
              onClick={() => {
                if (dontAskScan) hideFromNowOn()
                if (scanPrompt) runEnvScan(scanPrompt)
                setScanPrompt(null)
              }}
              className={`flex-1 ${BTN.primary}`}>Sync it</button>
          </div>
        }
      >
        <div className="text-ui-sm leading-relaxed text-secondary">
          To schedule against{' '}
          <b className="text-primary">{scanPrompt ? (ENV_LABELS[scanPrompt] ?? scanPrompt) : ''}</b>{' '}
          the app needs to look at it, so the Popular, Favourites and Unpublished counts
          you pick from are that environment's real ones right now — not however they
          looked the last time anyone checked.
          <br /><br />
          It checks what's actually live there and updates its model list. Nothing is
          deleted — anything not currently there is only hidden, and comes straight back
          if it reappears. It will also ask you to sign in to that environment if you
          aren't already, which is far better to sort out now than at 2am when the run
          fires.
          <br /><br />
          The app moves there while this form is open and{' '}
          <b className="text-primary">returns to {ENV_LABELS[homeEnv.current] ?? homeEnv.current} the moment you close it</b>,
          with no second sync — you were just there.
          <br /><br />
          <b className="text-primary">Not now</b> leaves your form exactly as it is; the
          counts just won't be trustworthy for this environment.
          <label className="mt-3 flex cursor-pointer items-center gap-2 text-ui-xs text-secondary">
            <input
              type="checkbox"
              checked={dontAskScan}
              onChange={e => setDontAskScan(e.target.checked)}
              className="h-3 w-3 cursor-pointer accent-accent"
            />
            Don't ask again — just scan an unknown environment
          </label>
        </div>
      </Modal>
    </Modal>
  )
}
