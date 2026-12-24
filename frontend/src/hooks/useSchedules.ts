import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPost } from '../api'
import { visibleInterval } from './useVisibleInterval'
import type { ClaudeStatus, Schedule, SlackStatus, ReportHostingStatus } from '../types'

/** Scheduled runs + this machine's Slack status. Same fetch-on-mount +
 *  action-then-reload shape as useEnvironments, so there's one pattern to
 *  follow for server-backed lists rather than two.
 *
 *  No polling: schedules only change when THIS user edits them (they're
 *  per-machine, see server.py's _SCHEDULES note), so a 1s poll would be pure
 *  waste. reload() after each mutation is enough. */
export function useSchedules() {
  const [schedules, setSchedules] = useState<Schedule[]>([])
  const [slack, setSlack] = useState<SlackStatus>({ configured: false, channel_id: '' })
  // WHICH ROUTE TO CLAUDE THIS MACHINE HAS, and never the key itself — the server does not
  // return it, by the same rule the Slack bot token follows. 'cli' means the Claude command
  // line is installed and signed in and there is nothing to enter; 'api' means a key was
  // saved here; null means neither, and the write-up is still produced from the app's own
  // rules with Claude's section explaining itself.
  const [claude, setClaude] = useState<ClaudeStatus>(
    { route: null, available: false, key_saved: false, detail: '' })
  // Whether the report files get real download links in Slack — configured/repo only; the
  // GitHub token is write-only, exactly like the bot token.
  const [reportHosting, setReportHosting] = useState<ReportHostingStatus>(
    { configured: false, repo: '' })
  const [loaded, setLoaded] = useState(false)

  const reload = useCallback(() => {
    apiGet<{ schedules?: Schedule[]; slack?: SlackStatus; claude?: ClaudeStatus
             report_hosting?: ReportHostingStatus } | null>('/api/schedules', null)
      .then(data => {
        if (data) {
          setSchedules(Array.isArray(data.schedules) ? data.schedules : [])
          if (data.slack) setSlack(data.slack)
          if (data.claude) setClaude(data.claude)
          if (data.report_hosting) setReportHosting(data.report_hosting)
        }
        setLoaded(true)
      })
  }, [])

  useEffect(() => { reload() }, [reload])

  // AND POLL, because the run history is written by ANOTHER PROCESS.
  //
  // Reading once on mount was enough while the only thing that changed schedules was this
  // app. It is not: a scheduled run is fired by Windows and records its outcome into
  // schedules.json itself. With the app open, that write was never picked up — so a run
  // that had genuinely succeeded left its calendar dot amber ("no record of a run")
  // indefinitely, and the list kept saying "No upcoming run" with nothing to show for it.
  // Reported exactly that way, with the record sitting correctly on disk the whole time.
  //
  // Same fix and the same reasoning as the environment display: an event cannot reach a
  // listener in a different process, so ask the server instead. A few hundred bytes every
  // ten seconds, and it stops while the window is hidden.
  // Skip-while-hidden, via the one helper that does it — this was written out by hand here and
  // identically in the other one, which is two copies of a rule that should have one.
  useEffect(() => visibleInterval(reload, 10000), [reload])

  /** Create or update one schedule (upsert by id, server-side). */
  const saveSchedule = useCallback(async (entry: Schedule) => {
    const data = await apiPost<{
      saved?: boolean; error?: string; schedules?: Schedule[]
      task_registered?: boolean; task_message?: string
    }>('/api/save-schedule', entry) ?? { error: 'request failed' }
    if (Array.isArray(data.schedules)) setSchedules(data.schedules)
    // task_registered/task_message report whether WINDOWS accepted the task.
    // The schedule saves either way, so this has to be surfaced separately —
    // silently keeping a schedule that can never fire would be the worst outcome.
    return data
  }, [])

  const deleteSchedule = useCallback(async (id: string) => {
    const data = await apiPost<{
      deleted?: boolean; error?: string; schedules?: Schedule[]
      task_removed?: boolean; task_message?: string
    }>('/api/delete-schedule', { id }) ?? { error: 'request failed' }
    if (Array.isArray(data.schedules)) setSchedules(data.schedules)
    return data
  }, [])

  /** Remove every schedule AND every Windows task behind them. Destructive and not
   *  undoable, so the caller is expected to confirm first. */
  const clearAllSchedules = useCallback(async () => {
    const data = await apiPost<{
      cleared?: number; tasks_removed?: number; schedules?: Schedule[]
      task_failures?: string[]; error?: string
    }>('/api/clear-schedules') ?? { error: 'request failed' }
    if (Array.isArray(data.schedules)) setSchedules(data.schedules)
    return data
  }, [])

  const saveSlackConfig = useCallback(async (botToken: string, channelId: string) => {
    const data = await apiPost<{
      saved?: boolean; configured?: boolean; channel_id?: string; error?: string
    }>('/api/save-slack-config', { bot_token: botToken, channel_id: channelId })
      ?? { error: 'request failed' }
    if (typeof data.configured === 'boolean') {
      setSlack({ configured: data.configured, channel_id: data.channel_id ?? '' })
    }
    return data
  }, [])

  /** Send a real test message. Passing the typed-but-unsaved pair lets the user
   *  verify credentials BEFORE committing them (see server.py's _test_slack). */
  const testSlack = useCallback(async (botToken?: string, channelId?: string) => {
    return await apiPost<{ sent?: boolean; detail?: string; error?: string }>(
      '/api/test-slack',
      botToken && channelId ? { bot_token: botToken, channel_id: channelId } : {},
    ) ?? { error: 'request failed' }
  }, [])

  /** Save THIS machine's own Anthropic key. Reloads afterwards so the indicator changes the
   *  moment it takes, rather than at the next poll — a setup panel that appears to do nothing
   *  gets pressed again. An empty key is never a disconnect: the field cannot be pre-filled
   *  with a secret the server will not return, so saving with it blank must keep what is
   *  stored (the Slack panel lost a working token exactly that way). */
  const saveClaudeKey = useCallback(async (api_key: string) => {
    const data = await apiPost<{ saved?: boolean; claude?: ClaudeStatus } | null>(
      '/api/save-claude-config', { api_key }, null)
    if (data?.claude) setClaude(data.claude)
    return !!data?.saved
  }, [])

  /** Save THIS machine's GitHub token for report download links. Same write-only shape as
   *  the Slack and Claude secrets: blank keeps what is stored, nothing is ever read back. */
  const saveReportHosting = useCallback(async (githubToken: string, repo: string) => {
    const data = await apiPost<{
      saved?: boolean; configured?: boolean; repo?: string; error?: string
    } | null>('/api/save-report-hosting', { github_token: githubToken, repo }, null)
    if (typeof data?.configured === 'boolean') {
      setReportHosting({ configured: data.configured, repo: data.repo ?? '' })
    }
    return data ?? { error: 'request failed' }
  }, [])

  return { schedules, slack, claude, reportHosting, loaded, reload, saveSchedule,
           deleteSchedule, clearAllSchedules, saveSlackConfig, testSlack, saveClaudeKey,
           saveReportHosting }
}
