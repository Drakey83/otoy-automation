export interface ModelSetting {
  type: 'button_group' | 'slider' | 'combobox' | 'checkbox' | string
  label: string
  options?: string[]
  detected_as?: string | null
  min?: number
  max?: number
  step?: number
  default_value?: number | string
  current_value?: string
}

export interface Model {
  name: string
  // Set only when `name` carries a disambiguation suffix (e.g. "Alibaba -
  // Happy Horse [I2V]") because this same model also exists under a
  // DIFFERENT type — see discover_models.py's _build_entry. `platform_name`
  // is the model's real, unmodified name exactly as it reads on the site
  // itself; `name` stays the identity key everywhere (list keys, activate/
  // toggle calls, CSV active-flags) since two entries can share a
  // platform_name but never a name. Use displayName() from
  // utils/modelDisplayName.ts for anything user-facing.
  platform_name?: string
  type: string        // T2I | I2I | T2V | I2V | V2V | I23D | T2A | A2A | T2T | …
  active: boolean
  profile: string
  // NOT SENT TO THE INTERFACE, and optional for that reason. `settings` is every widget the
  // scanner found on this model's form — label, options, min, max, step, default, detected type
  // — which is about 170 of the 174 lines per model and 95% of the catalog's size. `url_path` is
  // where the engine submits. Neither is read by anything that renders. The endpoint sends a
  // projection of the fields below instead: 3.82 MB became 0.18 MB.
  url_path?: string
  settings?: ModelSetting[]
  popular?: boolean
  favorited?: boolean
  // The site's own "Unpublished" badge on the model picker card — the model
  // is still visible in the catalog but may not actually be usable for a
  // real generation. Read by "Sync Popular & Favorites" (same badge-reading
  // pass as popular/favorited), not by discovery itself.
  unpublished?: boolean
  thumbnail?: string
  hint?: string
}

export interface ModelData {
  last_scan: string
  models: Model[]
}

export interface SyncResult {
  popular: number
  favorited: number
  updated: number
  total: number
}

export interface DiscoveryResult {
  new_models: number
  names: Array<{ name: string; type?: string }>
  cancelled: boolean
  // Models no longer present on the site — hidden, never deleted (see
  // discover_models.py's reconcile). Purely informational in the modal, no
  // confirmation needed since nothing was destroyed: full profile data
  // stays in this environment's own list, just filtered out of every
  // user-facing list/card/count until it reappears.
  newly_hidden?: Array<{ name: string; type?: string }>
  // Previously-hidden models that are showing again this run — restored
  // instantly, no rescan needed since the profile was never lost.
  newly_shown?: Array<{ name: string; type?: string }>
  // True when this environment's own catalog file was empty before this
  // scan (i.e. the very first switch to it) — most/all of `names` were
  // copied from the master catalog rather than freshly discovered, so
  // the modal frames this as a one-time catalog init, not "new models".
  bootstrap?: boolean
}

// Matches the real /api/status response (server.py _get_status) exactly —
// there is no running/current_model/completed/failed field on the backend.
// Those are derived client-side from run_log.json; see RunProgress below.
export interface RunStatus {
  automation_running: boolean
  /** A run has submitted everything but is STILL going — browser open, results being
   *  confirmed. Deliberately separate from automation_running, which goes false at the
   *  submission boundary so the "Running" light isn't held hostage by slow confirmations.
   *  Anything asking "is the browser profile free?" must look at this too. */
  automation_draining: boolean
  sync_running: boolean
  /** The environment's own username and password were refused, and the run is parked until a
   *  new one is saved. A condition rather than an event, which is why it is a plain boolean
   *  reported on every poll and not a one-shot like the two results below: the dialog has to
   *  stay on screen until somebody clears it. The engine raises it stamped with its own PID,
   *  so a run that dies takes the dialog with it within one poll. */
  credentials_refused?: boolean
  sync_result: SyncResult | null
  discovery_running: boolean
  discovery_result: DiscoveryResult | null
  /** Is this window in the system tray? The interface cannot answer that for itself: the
   *  desktop shell hides it with Win32 ShowWindow(SW_HIDE), and WebView2's `document.hidden`
   *  follows the controller rather than the window, so it may never flip. The shell acts on
   *  `tray_minimize.flag` and nothing hides the window without it, so the server reports that
   *  file's presence here. See utils/appHidden for what reads it and why it matters. */
  tray_hidden?: boolean
}

// Client-computed aggregate — cross-references the active queue against
// run_log.json's per-model results, the same way the original dashboard.html
// derived its metrics/status-bar/current-model text (there's no server-side
// aggregate endpoint). See useRunProgress.
export interface RunProgress {
  running: boolean
  currentModel: string | null
  total: number
  succeeded: number
  failed: number
  failedNames: string[]
  remaining: number
  hasLog: boolean
  startTime: string | null
  endTime: string | null
  results: Record<string, ModelResult>
  // Strictly status === 'success' (confirmed via /history) — distinct from
  // `succeeded` above, which also counts 'success_pending' so progress bars
  // don't regress. Used for edit-rerun eligibility and the status legend.
  confirmedSucceeded: number
  phase: RunPhase
  editResults: Record<string, ModelResult>
  /** How many models the edit round set out to run (0 when it hasn't started). */
  editTotal: number
  /** True when an edit-verification round will follow this run — set by a SCHEDULED run
   *  whose schedule asked for it. The app's own toggle is not consulted by a scheduled
   *  run, so this is the only way the dashboard can know a second half is coming. */
  editRoundFollows: boolean
  // Credits-awareness (see otoy_automation.py's Dashboard.set_balance()):
  // creditBalance is the LATEST known reading (updated at run start and again
  // at true run end); creditBalanceStart is frozen on the first-ever reading.
  // creditsSpent = start - latest once both are known — the real credits used
  // this run (a balance-delta, not a per-model sum — see the backlog memory
  // for why per-model actual cost was deliberately NOT pursued: the site's
  // per-generation cost is in USD, a different unit than the credits estimate).
  creditBalance: number | null
  creditBalanceStart: number | null
  creditsSpent: number | null
  // Which environment ("dev" | "betaprod" | "prod") creditBalance was read
  // from — Dev/Beta-Prod/Production can be separate accounts with independent
  // credit pools, so the balance must always be shown WITH this tag, never as
  // a bare number that could be mistaken for a single universal balance.
  creditBalanceEnv: string | null
}

// run_log.json — written by Dashboard._save_log() in otoy_automation.py on
// every per-model status transition, so it's the only source of *per-model*
// status (RunStatus above only has aggregate counts).
// success_pending = "success 1 of 2" (generation started, run_model()'s own
// tentative confirmation). success = "success 2 of 2" (confirmed via a real
// /history row by the background watcher). See otoy_automation.py's
// Dashboard.update()/_check_pending_confirmations_once().
export type ModelRunStatus = 'waiting' | 'running' | 'success_pending' | 'success' | 'failed'

// Mirrors otoy_automation.py's Dashboard.run_phase — main/draining/complete
// track Phase 1 (the normal queue + its confirmation drain); the edit_*
// values track Phase 2 (the opt-in edit-verification rerun). 'complete' is
// the signal that it's safe to offer the edit-rerun prompt.
export type RunPhase = 'main' | 'draining' | 'complete' | 'edit_running' | 'edit_draining' | 'edit_complete'

export interface ModelResult {
  status: ModelRunStatus
  error: string | null
  duration: number | null
  // EXPERIMENTAL (result links): populated on a confirmed success — a link to
  // the generated output on the site (expires ~3 days) and a preview thumbnail
  // URL. Optional so the whole feature is a clean add/remove.
  result_url?: string | null
  thumbnail_url?: string | null
  /** The SITE's own id for this generation. Recorded on success so a card can open the EXACT
   *  generation rather than the newest tile for that model — which matters for a model that ran
   *  twice in one session (its main run and its edit test), where the newest is the edit test.
   *  Absent on results recorded before this was kept; the viewer falls back to the top tile. */
  generation_id?: string | null
  /** False when the site's preview file can't be displayed — a 404 link, or a format
   *  no browser will draw a frame from. Recorded by check_preview_asset. */
  thumbnail_ok?: boolean
  /** Plain-English reason the preview can't be shown, for the card's hover text. */
  thumbnail_note?: string
  /** The generation succeeded and the site produced NO thumbnail for it — decided once, at the
   *  end of the run, by oa_dashboard's _flag_missing_result_previews. Set for image, video AND
   *  3D; never for audio, which has no thumbnail by nature.
   *
   *  The card must read THIS rather than working it out from the pictures it has, because a
   *  card with no result preview is given the photo we uploaded as a last resort — so by the
   *  time it renders, "does this card have a picture?" answers yes for every one of them. */
  no_thumbnail?: boolean
  // Local cached still image ("/_thumb_cache/<key>.jpg", served by the local
  // server). Written by the end-of-run backfill: images saved as-is, videos
  // converted to their first frame. When present the card renders THIS (a plain
  // <img>) instead of re-downloading the remote url / embedding a <video> — so
  // toggling views is instant and the float animation stays smooth.
  local_thumb?: string | null
  /** Local hover clip ("/_thumb_cache/<key>.mp4") — the opening seconds of a video result,
   *  stream-copied next to the still by the same backfill.
   *
   *  Hovering a video card plays it, and that was reaching across the network for a signed
   *  remote url nothing had touched yet, so it sat blank for seconds before the first frame.
   *  Playing from disk starts immediately. Optional everywhere: with no clip the card streams
   *  the remote url exactly as before. */
  local_clip?: string | null
}

export interface RunLogEntry {
  time: string
  model: string
  status: ModelRunStatus
  error: string | null
  duration: number | null
  // 'edit' marks a Phase-2 edit-test log line; absent/'main' for the
  // original run. Lets RunLogPanel tag which phase a line belongs to.
  phase?: 'main' | 'edit'
}

export interface RunLogData {
  start_time: string
  end_time: string
  results: Record<string, ModelResult>
  // Phase-2 edit-test results, tracked separately so they never overwrite
  // or conflate with the original `results` entry for the same model.
  edit_results: Record<string, ModelResult>
  /** How many models the edit round queued, written by the backend at its start. */
  edit_total?: number
  edit_round_follows?: boolean
  phase: RunPhase
  log: RunLogEntry[]
  model_list: string[]
  model_types: Record<string, string>
  // Credits-awareness — see RunProgress's matching fields for the full
  // explanation of why this is a balance delta, not a per-model sum.
  credit_balance: number | null
  credit_balance_start: number | null
  credit_balance_env: string | null
  costs?: Record<string, { estimated?: number; measured_at?: string; duration?: number }>
  /** What became of this run's screen recordings — written once, at the end of the run.
   *  Kept when something failed (the footage is the evidence), deleted when nothing did. */
  videos?: { kept: number; deleted: number; folder?: string }
}

// ── Scheduled automation runs ────────────────────────────────────────────────

export type ScheduleRepeat = 'once' | 'daily' | 'weekly'

/** Which models a scheduled run should execute.
 *  'active'   — whatever is active in the queue at run time (mirrors pressing
 *               Start Run then; always reflects the latest setup)
 *  'popular' | 'favorited' | 'my_favorites' | 'unpublished'
 *             — the same four Quick Groups as the sidebar, keyed to the same
 *               model flags (m.popular / m.favorited / m.unpublished / the
 *               my_favorites list). Resolved live from the catalog when the run
 *               fires, so these track the group's current membership rather
 *               than a stale copy
 *  'custom'   — an explicit hand-picked list (stored in `models`)
 *  'snapshot' — the active list frozen at the moment the schedule was created
 *               (also stored in `models`; kept distinct from 'custom' so the UI
 *               can explain where the list came from) */
export type ScheduleSource =
  | 'active' | 'popular' | 'favorited' | 'my_favorites' | 'unpublished'
  | 'custom' | 'snapshot'

export interface Schedule {
  id: string
  label: string
  /** Environment key — 'dev' | 'betaprod' | 'prod'. */
  env: string
  /** 'YYYY-MM-DD', local date (see utils/scheduleTime.ts on why not UTC). */
  date: string
  /** 'HH:MM', 24-hour, local. */
  time: string
  repeat: ScheduleRepeat
  source: ScheduleSource
  /** Only meaningful for 'custom' / 'snapshot' sources. */
  models?: string[]
  /** Run Edit Verification after this schedule's main run — every confirmed success
   *  resubmitted through its Edit form. Roughly doubles the time and the credits, so
   *  it is agreed to when the schedule is SET UP rather than prompted for at 2am when
   *  nobody is there to click anything. Absent on older schedules, which means off. */
  editVerification?: boolean
  /** Paused schedules stay in the list and on the calendar but never fire. */
  enabled: boolean
  created_at?: string
  /** Every occurrence of this schedule that has actually run, oldest first, stamped by
   *  run_scheduled.py (most recent 60 kept). A HISTORY rather than just the latest run,
   *  because a daily schedule has one outcome per day and keeping only the newest would
   *  leave every earlier day it ran looking as though it never had.
   *
   *  A missing entry is NOT the same as a date having passed: the machine may have been
   *  off, or the occurrence skipped because another run was going — so the calendar needs
   *  this to colour a day as having run rather than merely being in the past. */
  runs?: ScheduleRun[]
  /** The newest entry in `runs`, duplicated for convenience (the list rows only ever
   *  show the latest outcome). Also the only record for runs that happened before the
   *  history above existed. */
  last_run?: ScheduleRun
}

export interface ScheduleRun {
  /** 'YYYY-MM-DD' — the local date the run FIRED on, which is the calendar day it
   *  belongs to. Distinct from `at` on purpose: a run starting at 23:45 finishes on the
   *  following day, and attributing it by finish time would leave the day it was
   *  scheduled for reading as though nothing ran. Absent on records written before this
   *  field existed. */
  occurrence?: string
  /** Local ISO timestamp, to the second, of when the run FINISHED. */
  at: string
  succeeded: number
  failed: number
  /** Started but never confirmed finished — the watcher asked for an hour and gave up. Its own
   *  count: not a success, not a failure. Absent on records written before this field existed. */
  unconfirmed?: number
  /** True when nothing failed, nothing is unconfirmed, and at least one model succeeded. */
  ok: boolean
}

/** What /api/schedules reports about this machine's Slack setup. The bot token
 *  is intentionally never included — write-only, see server.py's _get_schedules. */
export interface SlackStatus {
  configured: boolean
  channel_id: string
}

/** Whether the run's LOG and FAILURES files get real download links in the Slack message.
 *  The GitHub token itself is write-only, exactly like the bot token above. */
export interface ReportHostingStatus {
  configured: boolean
  repo: string
}

/** What /api/schedules reports about Claude on this machine. The KEY is intentionally never
 *  included — the same write-only rule the Slack bot token follows, and for the same reason: a
 *  secret that goes out over an API can end up in a log or a devtools panel, and the panel only
 *  ever needs to overwrite it. See server.py's _claude_status. */
export interface ClaudeStatus {
  /** 'cli' — the Claude command line is installed and signed in here, so there is nothing to
   *  enter and nothing extra to pay for. 'api' — a key is saved on this machine. null — neither,
   *  and the failure write-up is still produced from the app's own rules. */
  route: 'cli' | 'api' | null
  available: boolean
  /** Whether a key is stored, so the panel can say "saved" without ever showing it. */
  key_saved: boolean
  /** A sentence for the interface to show, written by claude_help.describe(). */
  detail: string
  /** Whether anybody switched Claude on for this machine. Both default to OFF: until
   *  these existed, a machine with Claude Code installed had every run ask it, which
   *  nobody opted into. The Claude page does not exist while this is false. */
  enabled?: boolean
  /** Whether an unattended RUN may ask. Needs `enabled` too — this one is the credits
   *  question, and a run of 1,147 models is a much bigger ask than a typed question. */
  on_runs?: boolean
  /** How the last REAL ask went: 'ok', 'failed', or null for never asked. The route alone only
   *  says the command line is installed — somebody who never signed in to it would otherwise
   *  get a green light from something that cannot answer, which is the one kind of wrong worth
   *  designing against. */
  last?: 'ok' | 'failed' | null
}
