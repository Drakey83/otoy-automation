import { useEffect, useMemo, useRef, useState } from 'react'
import type { Model, ModelResult, RunProgress } from '../types'
import { useRunLog } from './useRunLog'
import { displayName } from '../utils/modelDisplayName'
import { visibleInterval } from './useVisibleInterval'

/** One stable empty map, so "no log yet" does not hand the memo below a fresh {} on every
 *  render and recompute the whole progress figure for nothing (B38, 2026-09-10). */
const NO_RESULTS: Record<string, ModelResult> = {}

/** A result is a flat record of scalars (types.ts), so two are the same when every field is. */
function sameResult(a: ModelResult, b: ModelResult): boolean {
  const ka = Object.keys(a) as (keyof ModelResult)[]
  if (ka.length !== Object.keys(b).length) return false
  for (const k of ka) if (a[k] !== b[k]) return false
  return true
}

/** KEEP THE IDENTITY OF EVERY RESULT THAT DID NOT CHANGE (B38, 2026-09-10).
 *
 *  The run log arrives from its poll as freshly parsed JSON, so every model's result object is a
 *  new object on every changed poll - even the ~1,100 that did not move. QueueCard is memoised on
 *  its props, and its comment promises that "only the card whose result actually changed
 *  re-renders"; with fresh objects that was never true: every changed poll re-rendered every card.
 *  Reusing the previous object wherever the fields are equal makes the promise hold. The map
 *  itself is still new whenever anything changed, so the memos that depend on it recompute. */
function stabilise(next: Record<string, ModelResult>,
                   prior: Record<string, ModelResult>): Record<string, ModelResult> {
  const out: Record<string, ModelResult> = {}
  for (const name of Object.keys(next)) {
    const p = prior[name]
    out[name] = p && sameResult(p, next[name]) ? p : next[name]
  }
  return out
}

/** Cross-references the active queue against run_log.json's per-model
 *  results to derive aggregate progress — the backend has no such endpoint
 *  (see RunStatus in types.ts), so this replicates what the original
 *  dashboard.html computed client-side in renderMetrics()/renderStatusBar(). */
export function useRunProgress(models: Model[], automationRunning: boolean,
                               automationDraining = false): RunProgress {
  const { log } = useRunLog()
  const rawResults = log?.results ?? NO_RESULTS
  const priorResults = useRef<Record<string, ModelResult>>(NO_RESULTS)
  const results = useMemo(() => stabilise(rawResults, priorResults.current), [rawResults])
  useEffect(() => { priorResults.current = results }, [results])

  // A TICK, PURELY SO "IS THIS LOG STILL FRESH?" GETS ASKED AGAIN.
  //
  // The freshness test below compares the log's end_time against Date.now() INSIDE a memo.
  // That is fine while a run is alive, because the log changes every few seconds and the memo
  // recomputes. It is a trap the moment a run is killed: the log stops changing, so nothing in
  // the dependency list ever changes, so the memo never runs again — and `running` stays
  // frozen at whatever it was on the last computation. True, forever.
  //
  // Reported as: no Start Run button and a Cancel that cancels nothing, for the rest of the
  // session, after a run was killed. Restarting the app was the only way out.
  //
  // Ten seconds is well inside the two-minute staleness window, and this is a single integer
  // bump on an idle timer — the memo is pure arithmetic over data already in hand.
  // AND NOT WHILE NOTHING IS ON SCREEN. This hook is called from App, so each of these ticks
  // re-rendered the ENTIRE interface — every card, every panel — once every ten seconds, for the
  // whole length of a run, most of which is spent minimised.
  //
  // SAFE TO SKIP RATHER THAN SLOW, unlike the polls in pollSchedule, and the difference is worth
  // being exact about. Those FETCH: a skipped poll can miss a phase transition the end-of-run
  // popup keys off. This one fetches nothing. It re-evaluates arithmetic over a log that keeps
  // arriving on its own schedule, so nothing can be missed by not asking — and visibleInterval
  // fires the moment the window is looked at, which is the only moment the answer is read.
  //
  // The empty dependency list stays empty, and that is load-bearing rather than incidental: this
  // tick is what unlatches `running` after a run is killed, so gating it on `running` would be
  // circular. See tests/test_running_unlatches.py, which asserts exactly that.
  const [tick, setTick] = useState(0)
  useEffect(() => visibleInterval(() => setTick(t => t + 1), 10_000), [])

  return useMemo(() => {
    const active = models.filter(m => m.active)
    // WHICH MODELS THIS RUN IS ABOUT.
    //
    // These figures used to be counted against whatever was active in the queue right
    // now, which is only the same thing when the run was started by pressing Start Run.
    // A SCHEDULED run has its own list — the Quick Group or custom set chosen when the
    // schedule was made — and measuring one against the other was badly wrong in both
    // directions at once. A 9-model scheduled run, finished and fully successful, was
    // reported as "Total 15, Remaining 7" (six queue entries it was never asked to touch,
    // counted as still to do) AND as 8 successes rather than 9, because the ninth model
    // was not in the visible queue and so was invisible to the count. It read exactly like
    // a run that had died two-thirds of the way through.
    //
    // The run records the list it was given, so use that when it exists and fall back to
    // the queue only when nothing has run yet.
    const byName = new Map(models.map(m => [m.name, m]))

    // ...but only while that list still describes something that HAPPENED.
    //
    // A run that is killed outright leaves its list behind with every model still
    // 'waiting'. Going on reporting it means an idle dashboard showing "Total 67 ·
    // Remaining 67" over a queue of fifteen cards, with nothing running and nothing
    // that ever ran — it reads as 67 jobs still to do. So a recorded run only takes
    // over the figures once it has actually produced an outcome, or while it is live.
    // Otherwise these fall back to the queue, which is what pressing Start Run would do.
    const recorded = log?.model_list ?? []
    const producedOutcome = recorded.some(n => {
      const s = results[n]?.status
      return s === 'success' || s === 'success_pending' || s === 'failed'
    })
    const runNames = recorded.length && (automationRunning || producedOutcome)
      ? recorded
      : active.map(m => m.name)

    let succeeded = 0
    let confirmedSucceeded = 0
    let failed = 0
    let currentModel: string | null = null
    const failedNames: string[] = []

    for (const name of runNames) {
      const r = results[name]
      // success_pending counts toward `succeeded` too, so progress displays
      // don't regress now that a job spends time in an intermediate state —
      // `confirmedSucceeded` is the strict count for edit-rerun eligibility.
      if (r?.status === 'success' || r?.status === 'success_pending') {
        succeeded++
        if (r.status === 'success') confirmedSucceeded++
      }
      else if (r?.status === 'failed') { failed++; failedNames.push(name) }
      // A scheduled run can include a model that is not in the visible queue, so there
      // may be no Model object to read a display name from — fall back to the raw name
      // rather than showing nothing.
      else if (r?.status === 'running') {
        const m = byName.get(name)
        currentModel = m ? displayName(m) : name
      }
    }

    const total = runNames.length
    const remaining = Math.max(total - succeeded - failed, 0)

    // Credits-awareness: real credits spent = the balance drop between the
    // frozen run-start reading and the latest one — see the matching field
    // comment on RunProgress in types.ts for why this is a delta, not a sum.
    const creditBalance = log?.credit_balance ?? null
    const creditBalanceStart = log?.credit_balance_start ?? null
    const creditsSpent = creditBalance != null && creditBalanceStart != null
      ? Math.max(creditBalanceStart - creditBalance, 0)
      : null
    const creditBalanceEnv = log?.credit_balance_env ?? null
    const phase = log?.phase ?? 'main'

    // A RUN IS STILL A RUN WHILE IT IS CONFIRMING.
    //
    // `automationRunning` is the automation_running.flag file, and the automation DELETES
    // that flag before its confirmation/drain phase on purpose, so the dashboard's Running
    // indicator isn't held hostage by however long the last few confirmations take. The
    // side effect was that the header swapped Cancel for "Start Run" while generations
    // were still in flight — reported twice: a scheduled run opened from the tray was
    // visibly working with no way to stop it.
    //
    // The run log's own phase is the honest signal, so it is trusted too. Guarded by
    // freshness: the log's end_time advances on every save while anything is happening, so
    // a run that was killed mid-phase goes stale within two minutes and stops claiming to
    // be running — no need for the flag to be perfect.
    const activePhase = phase === 'main' || phase === 'draining'
      || phase === 'edit_running' || phase === 'edit_draining'
    const endedAt = log?.end_time ? Date.parse(log.end_time) : NaN
    const logIsFresh = Number.isFinite(endedAt) && (Date.now() - endedAt) < 120_000
    // AND THE LIVE DRAIN FLAG, because the freshness guard above rests on an assumption that
    // is not true. Its comment says end_time "advances on every save while anything is
    // happening" — but a save only happens when a model's STATUS changes, and during the drain
    // nothing changes for as long as the last generation takes. Sora v2 [Pro] ran for sixteen
    // minutes after the queue emptied: end_time froze at the last status change, the log went
    // stale two minutes later, and the header offered "Start Run" while a generation was still
    // in flight and the run still owned the browser. Pressing it then starts a second run.
    //
    // automation_draining is a FILE THE ENGINE HOLDS, checked by the server on every poll. It
    // cannot go stale while the process is alive, which is exactly the property the timestamp
    // was being asked for and does not have.
    const running = automationRunning || automationDraining || (activePhase && logIsFresh)

    return {
      running,
      currentModel,
      total,
      succeeded,
      confirmedSucceeded,
      failed,
      failedNames,
      remaining,
      hasLog: !!log,
      startTime: log?.start_time ?? null,
      endTime: log?.end_time ?? null,
      results,
      phase,
      editResults: log?.edit_results ?? {},
      editTotal: log?.edit_total ?? 0,
      editRoundFollows: log?.edit_round_follows === true,
      creditBalance,
      creditBalanceStart,
      creditsSpent,
      creditBalanceEnv,
    }
  // automationDraining IS read above (`running = ... || automationDraining || ...`) and was missing
  // here (the brief's C1, 2026-09-10): a memo whose input is not a dependency goes stale exactly
  // when that input changes - the header could offer Start Run while a generation was in flight.
  }, [models, results, log, automationRunning, automationDraining, tick])
}
