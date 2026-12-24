import { apiPostOk } from '../api'
import { isTauri } from '../utils/tauri'
import { noteTrayMinimiseRequested } from '../utils/appHidden'
import { InfoTip } from './InfoTip'

/** Hides BOTH the dashboard and the automation's Chrome window into the system-
 *  tray icon. Works by asking the SERVER to drop the tray-minimize signal file
 *  (POST /api/minimize-tray) — the desktop shell watches that file to hide its
 *  own window and the automation watches it to tuck its Chrome window away. This
 *  goes through the server on purpose: Tauri 2 blocks direct command calls from
 *  the http:// origin the UI loads over, which is why an invoke() did nothing.
 *  Only rendered inside the desktop shell. Full-width by default (the Dashboard
 *  sidebar, under Environments); pass `compact` for an inline placement like the
 *  Catalog header. */
const TIP =
  'Tucks BOTH windows out of the way — this dashboard and the automation’s own browser '
  + 'window — into the system tray. A run in progress keeps going; nothing is cancelled. '
  + 'Hover the tray icon to see progress, click it to bring everything back.'

export function MinimizeToTrayButton({ compact = false }: { compact?: boolean }) {
  if (!isTauri()) return null

  const button = (
    <button
      type="button"
      onClick={() => {
        // LATCHED HERE, not on the next poll. /api/status reports the tray flag, but it is two
        // seconds away and every timer would run at full rate until it arrives. Saying so now
        // costs nothing and is the difference between "we catch it next tick" and not.
        noteTrayMinimiseRequested()
        void apiPostOk('/api/minimize-tray')
      }}
      // No `title=` anywhere: native tooltips are slow to appear and easy to miss,
      // which is why this app uses InfoTip everywhere else — and why this button read
      // as having no explanation at all.
      className={`flex items-center justify-center gap-1.5 rounded-control border border-line-strong bg-card text-center text-ui-xs font-semibold text-secondary transition-colors duration-150 hover:border-line-accent hover:text-primary ${compact ? 'px-2.5 py-1' : 'w-full py-1.5'}`}
    >
      <svg viewBox="0 0 24 24" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <rect x="3" y="4" width="18" height="14" rx="2" /><path d="M8 21h8" /><path d="M7 11h10" />
      </svg>
      {/* leading-none: a bare text node carries a 1.5 line box, so items-center centres
          the BOX and leaves the glyphs sitting off-centre inside it. */}
      <span className="leading-none">Minimize to Tray</span>
    </button>
  )

  // Compact = inline in the Catalog header, at the very TOP of the window, so the
  // bubble must open DOWNWARD (info-tip--below) or it would be drawn above the
  // window's own edge with nothing to clip against and simply not appear. That header
  // is full-width, so there is room to grow leftward from the icon itself.
  if (compact) {
    return (
      <span className="inline-flex items-center gap-1.5">
        {button}
        <InfoTip className="info-tip--below" tip={TIP} />
      </span>
    )
  }

  // tip-row so the bubble is positioned from the ROW's right edge and grows
  // leftward inside the 228px sidebar; anchored to the icon it would be clipped.
  return (
    // The icon stays BESIDE the button, in flow. Absolutely positioning it inside the
    // row instead dropped it below the pill on the left: .info-tip--anchor-row already
    // sets its own positioning for the bubble, and a second position on the same
    // element fought it.
    <div className="tip-row flex w-full items-center gap-1.5">
      <div className="min-w-0 flex-1">{button}</div>
      <InfoTip className="info-tip--anchor-row" tip={TIP} />
    </div>
  )
}
