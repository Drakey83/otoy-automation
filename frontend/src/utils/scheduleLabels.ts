import type { ScheduleRepeat, ScheduleSource } from '../types'

/** Human wording for schedule fields, in one place so the agenda, the calendar,
 *  and the form can never drift into describing the same thing differently. */

export const ENV_LABELS: Record<string, string> = {
  dev: 'Development',
  betaprod: 'Beta-Prod',
  prod: 'Production',
}

/** Short label for the "what runs" choice. Worded from the user's side of the
 *  screen (what they'd recognise), not the stored key. */
export const SOURCE_LABELS: Record<ScheduleSource, string> = {
  active: "Whatever's active then",
  popular: 'Popular',
  favorited: 'Favorites',
  my_favorites: 'My Favorites',
  unpublished: 'Unpublished',
  custom: 'Custom list',
  snapshot: "Today's active list (locked in)",
}

/** The longer explanation shown under the picker, so the difference between
 *  "resolved at run time" and "frozen now" is explicit rather than implied. */
export const SOURCE_HELP: Record<ScheduleSource, string> = {
  active:
    'Runs whatever models are active in your queue at that moment — exactly like pressing Start Run then. Always reflects your latest setup.',
  popular:
    'Runs the Popular group as it stands when the run starts, so it tracks changes to that group automatically.',
  favorited:
    'Runs the Favorites group as it stands when the run starts.',
  my_favorites:
    'Runs your My Favorites group as it stands when the run starts.',
  unpublished:
    'Runs the Unpublished group as it stands when the run starts.',
  custom:
    'Runs exactly the models you pick below, every time — regardless of what changes in your queue.',
  snapshot:
    "Copies the models that are active right now and runs exactly those from then on, even if you change your queue later.",
}

export const REPEAT_LABELS: Record<ScheduleRepeat, string> = {
  once: 'One time only',
  daily: 'Every day',
  weekly: 'Every week',
}

/** Sources whose model list is fixed at creation time (stored in `models`)
 *  rather than resolved from the catalog when the run fires. */
export function isFrozenSource(source: ScheduleSource): boolean {
  return source === 'custom' || source === 'snapshot'
}
