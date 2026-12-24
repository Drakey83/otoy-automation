import { useCountUp } from '../hooks/useCountUp'
import { CreditIcon } from './CreditIcon'

interface Props {
  balance: number | null
  spent: number | null
  // Which environment this balance was read from — Dev/Beta-Prod/Production
  // can be separate accounts with independent credit pools, so this is ALWAYS
  // shown alongside the number, never a bare figure that could be mistaken
  // for one universal balance (fixed 2026-07-10).
  env: string | null
}

// Short, glanceable env tags — matches environment_config.py's DEFAULT_ENVIRONMENTS
// labels (Development/Beta-Prod/Production) abbreviated for this compact spot.
const ENV_TAG: Record<string, string> = { dev: 'Dev', betaprod: 'Beta', prod: 'Prod' }
const ENV_FULL: Record<string, string> = { dev: 'Development', betaprod: 'Beta-Prod', prod: 'Production' }

/** Live account credit balance, shown in the app's always-visible top nav bar
 *  (same spot on Dashboard and Catalog) so the user never has to hunt for
 *  it on the live site. Renders nothing until a run has ever recorded a
 *  balance (see Dashboard.set_balance() in otoy_automation.py) — no fake
 *  placeholder before real data exists. */
export function CreditBalance({ balance, spent, env }: Props) {
  const displayValue = useCountUp(balance ?? 0)
  if (balance == null) return null

  const tag = env ? (ENV_TAG[env] ?? env) : null
  const fullName = env ? (ENV_FULL[env] ?? env) : null

  // THE WHOLE WIDGET IS THE TRIGGER, not the little round badge beside it.
  //
  // The explanation was attached to the InfoTip alone — a 13px circle — so pointing at the
  // number, which is the thing anyone actually looks at, produced nothing. Reported as "these
  // don't have any pop up on hover". The badge stays as the visible sign that there IS an
  // explanation; it is the whole row that answers now.
  const tip =
    (fullName
      ? `${fullName}'s credit balance — Dev/Beta-Prod/Production can be separate accounts, so `
        + `this figure only applies to ${fullName}. `
      : 'Current account credit balance. ')
    + (spent != null && spent > 0
      ? `${spent.toLocaleString()} credit${spent === 1 ? '' : 's'} spent so far this run.`
      : 'Read from the site at the start of each run.')

  return (
    <div
      className="hover-tip flex items-center gap-1.5 px-1"
      data-tip={tip}
      // Reachable without a mouse, for the same reason every other bubble is: the stylesheet
      // reveals them on :focus-visible, which needs something focusable. This replaces the tab
      // stop the InfoTip used to own rather than adding one.
      tabIndex={0}
      role="img"
      aria-label={tip}
    >
      <CreditIcon className="text-[13px] text-secondary" />
      {/* A FIXED width, right-aligned. The balance changes during a run, and a header that
          changes width on a timer makes the whole bar jump between one row and two. 7 characters
          covers a seven-figure balance; tabular-nums keeps the digits aligned as it counts down. */}
      {/* TWO RENDERINGS OF THE SAME NUMBER, breakpoint-picked. Below 1250px of window the
          full seven-figure figure ("994,755") is the widest single item in the bar and the
          reason the whole pill clipped off the right edge of a half-snapped window during a
          run (seen live at ~1054px, 2026-08-22). The short form is the same one the site's
          own header uses ("994k"), and the hover text always carries the exact figure. */}
      <span className="hidden min-[1250px]:inline-block min-w-[7ch] text-right font-mono text-ui-sm font-bold tabular-nums text-primary">
        {displayValue.toLocaleString()}
      </span>
      <span className="inline-block min-[1250px]:hidden text-right font-mono text-ui-sm font-bold tabular-nums text-primary">
        {displayValue >= 10000 ? `${Math.round(displayValue / 1000)}k` : displayValue.toLocaleString()}
      </span>
      {/* The environment tag is the first thing to go when the bar is short of room: during a run
          this pill sits alongside the queued-cost pill and the whole bar was being clipped at the
          right edge on a half-width window (~960px on a 1920 screen). The number itself and the
          hover explanation — which names the environment anyway — always stay. */}
      {tag && <span className="hidden min-[1100px]:inline text-ui-2xs font-semibold text-muted">({tag})</span>}
      {/* The sign that an explanation exists. It carries no tip of its own now — the row does,
          so pointing anywhere along it works and there is only ever one bubble. */}
      {/* `info-tip` is the shape, not the behaviour: the class already carries the 13px
          round badge, so re-typing those pixels here would be two more literals nobody
          can find. It has no data-tip, so it draws the badge and nothing else — the row
          around it owns the explanation. */}
      <span aria-hidden="true" className="info-tip">i</span>
    </div>
  )
}
