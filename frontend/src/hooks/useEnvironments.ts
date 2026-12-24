import { useCallback, useEffect, useRef, useState } from 'react'
import { apiGet, apiPost } from '../api'
import { useSharedPoll } from './sharedPoll'
import { useScanProgress } from './useScanProgress'

export interface EnvironmentConfig {
  label: string
  base_url: string
  models_file: string
  hints_file: string
  needs_basic_auth: boolean
  is_master: boolean
  /** Whether this env's catalog is already populated. False = first switch
   *  after an Update All (catalog was wiped) → the switch copies everything
   *  from master and runs longer. Undefined on an older backend response. */
  populated?: boolean
}

interface EnvironmentsState {
  environments: Record<string, EnvironmentConfig>
  active: string
  order: string[]
  // Whether a usable credentials.json (dev HTTP Basic Auth login) is saved.
  // Drives the env selector's "Login saved ✓" vs "Set login" affordance.
  has_credentials?: boolean
}

/** Multi-environment (Development / Beta-Prod / Production) selection —
 *  a simple fetch-on-mount hook, plus the two actions the environment
 *  selector needs: switching (which also triggers that environment's
 *  reconcile scan server-side) and editing a URL. */
export function useEnvironments() {
  // ONE POLL, HOWEVER MANY CALLERS — the same rule useRunLog already follows, and for the same
  // reason. This hook is mounted THREE times (the environment selector, the Dashboard and the
  // Catalog) and each instance had its own five-second timer and its own fetch, so the same
  // endpoint was asked three times over every five seconds for the whole life of the app.
  //
  // useSharedPoll keeps one timer and one request per URL, hands a late subscriber the answer
  // already in hand rather than a blank first paint, and drops an unchanged response without
  // re-rendering anybody. It also skips while the window is hidden, via the same helper.
  const polled = useSharedPoll<EnvironmentsState>('/api/environments', 5000)
  const [state, setState] = useState<EnvironmentsState | null>(polled)
  // The poll is the source of truth; local setState below is only ever an optimistic guess that
  // the next poll confirms or corrects.
  useEffect(() => { if (polled) setState(polled) }, [polled])

  const reload = useCallback(() => {
    void apiGet<EnvironmentsState | null>('/api/environments', null)
      .then(s => { if (s) setState(s) })
  }, [])

  useEffect(() => { reload() }, [reload])

  const switchEnvironment = useCallback(async (env: string) => {
    const data = await apiPost<{ started?: boolean; reason?: string; error?: string }>(
      '/api/switch-environment', { env })
    if (data?.started) {
      // Reflect the new active environment immediately — the reconcile scan
      // itself runs in the background and its result surfaces through the
      // same DiscoveryResultModal plumbing "Update New Models" already uses.
      // This is optimistic and can be WRONG: if the scan fails or the user
      // closes its browser windows, server.py reverts the active environment
      // back server-side (see _watch_scan_completion's failure branch) — the
      // reload() below, firing once that same scan reports done, is what
      // catches that and corrects this optimistic guess.
      setState(s => (s ? { ...s, active: env } : s))
    }
    return data ?? {}
  }, [])

  // Re-sync with the server's actual active environment once an env-switch
  // scan finishes — catches a server-side revert (scan failed, or the user
  // closed its browser windows) that the optimistic setState above can't
  // know about on its own. Edge-triggered (only reload on false→true) so
  // this doesn't refetch on every 1s poll tick while a scan just sits done.
  const scanProgress = useScanProgress()
  const wasDone = useRef(false)
  useEffect(() => {
    const justFinished = scanProgress.kind === 'env_switch' && scanProgress.done && !wasDone.current
    wasDone.current = scanProgress.kind === 'env_switch' ? !!scanProgress.done : false
    if (justFinished) reload()
  }, [scanProgress.kind, scanProgress.done, reload])

  // A scan finishing is not the only way the environment changes.
  //
  // The schedule form hands the app back to the environment it borrowed from, and that
  // switch runs WITHOUT a scan on purpose — you were just there, so there is nothing to
  // rediscover. No scan meant no reload, so the sidebar went on highlighting the borrowed
  // environment while the server had already moved back. Reported as "it stayed in prod";
  // the server was on dev the whole time and only this display was wrong, which is the
  // more confusing failure of the two — everything you do next silently targets an
  // environment other than the one shown.
  useEffect(() => {
    const onChanged = () => reload()
    window.addEventListener('otoy:environment-changed', onChanged)
    return () => window.removeEventListener('otoy:environment-changed', onChanged)
  }, [reload])

  // And poll, because the most important change of all comes from ANOTHER PROCESS.
  //
  // A scheduled run switches the environment to its target, runs, and switches back. It
  // is a separate process fired by Windows, so there is no event it could send and no
  // reload it could trigger — if the app happens to be open, nothing here would ever
  // learn that the environment moved underneath it. The dashboard would go on naming one
  // environment while every action targeted another.
  //
  // Every attempt at this so far has been "tell the listeners", and it failed twice
  // because it only reaches listeners that exist. Asking the server directly cannot be
  // out of date by more than one interval, whoever made the change and however they made
  // it. The request is a few bytes and the poll stops when the window is hidden.
  // The five-second timer that used to live here is gone: useSharedPoll above owns it now, so
  // three mounts share one. reload() remains for the edge-triggered re-syncs below, which are
  // about a specific event having happened rather than about the passage of time.

  const setEnvironmentUrl = useCallback(async (env: string, url: string) => {
    const data = await apiPost<{ environment?: EnvironmentConfig; error?: string }>(
      '/api/set-environment-url', { env, url }) ?? { error: 'request failed' }
    if (!data.error) reload()
    return data
  }, [reload])

  // Save the dev HTTP Basic Auth login to this user's own credentials.json.
  // Once saved, the automation feeds it to the browser on every run, so the
  // native sign-in dialog never appears again (matches a dev checkout that
  // already has credentials.json). Reloads so has_credentials refreshes.
  const saveCredentials = useCallback(async (username: string, password: string) => {
    const data = await apiPost<{ saved?: boolean; has_credentials?: boolean; error?: string }>(
      '/api/save-credentials', { username, password }) ?? { error: 'request failed' }
    if (!data.error) reload()
    return data
  }, [reload])

  return {
    environments: state?.environments ?? null,
    // NULL UNTIL WE KNOW, and this is the one default in the app worth arguing about.
    //
    // It used to fall back to 'dev', so between mount and the first response the interface
    // said DEV with total confidence - the badge, the selector's highlighted button, and every
    // piece of copy that names the environment. If the active environment was actually prod,
    // the screen was wrong about where the next run would spend credits, which is the single
    // most consequential fact it displays. Betaprod and prod are nearly out of credits and dev
    // is unlimited, so the WRONG direction to be wrong in is exactly the direction it guessed.
    //
    // A guess that is usually right is worse than no answer here: it looks settled, so nobody
    // waits. AppHead already renders no badge when it has no environment, and a selector with
    // nothing highlighted for one frame reads as loading rather than as a claim.
    active: state?.active ?? null,
    order: state?.order ?? ['dev', 'betaprod', 'prod'],
    hasCredentials: state?.has_credentials ?? false,
    switchEnvironment,
    setEnvironmentUrl,
    saveCredentials,
    reload,
  }
}
