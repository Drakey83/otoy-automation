import { useContext, type ReactNode } from 'react'
import { NavExtraContext } from '../hooks/navExtra'
import { ENV_BADGE } from '../ui'

/** The mockup's diamond brandmark — rotated rounded-tight square with a masked ring
 *  and center dot, teal, with a soft glow in dark mode (design_final.html). */
export function Brandmark({ size = 32 }: { size?: number } = {}) {
  return (
    <svg
      className="block flex-shrink-0 text-accent [filter:drop-shadow(0_0_7px_var(--color-accent-dim))]"
      width={size} height={size} viewBox="0 0 100 100" fill="none"
    >
      <defs>
        <mask id="brandmark-mask">
          <rect width="100" height="100" fill="white" />
          <circle cx="50" cy="50" r="27" fill="black" />
        </mask>
      </defs>
      <rect x="16" y="16" width="68" height="68" rx="10" transform="rotate(45 50 50)" fill="currentColor" mask="url(#brandmark-mask)" />
      <circle cx="50" cy="50" r="13" fill="currentColor" />
    </svg>
  )
}

interface BrandBlockProps {
  eyebrow: string
  title: string
  /** Active environment key ('dev' | 'betaprod' | 'prod'). Shown beneath the title, live —
   *  which environment you are pointed at changes what every button on the screen does, and
   *  before this the only indicator was the selected button low down in the sidebar (and on
   *  the Catalog, nothing at all). Production spends real money, so it is worth being
   *  unmissable. */
  env?: string
}

/** Environment display name + the colour it earns. Development is the safe default so it
 *  wears the brand teal; Beta-Prod is amber because it is a paid account; Production is red.
 *  Colour rather than text alone so a glance is enough. */
// Deliberately NOT the error red: this is information, not a fault, and red made the app
// look broken at a glance. Teal is the brand colour and the safe default; Beta-Prod takes the
// violet already used for image-to-image; Production takes the warm sand used for
// "unpublished". Both are distinct from teal, distinct from each other, and neither is in the
// red/error family — Production stands out as "mind what you are doing", not "something failed".
const ENV_STYLE: Record<string, { label: string; color: string }> = {
  dev:      { label: 'Development', color: 'var(--color-accent)' },
  betaprod: { label: 'Beta-Prod',   color: 'var(--color-i2i)' },
  prod:     { label: 'Production',  color: 'var(--color-unpublished)' },
}

/** The brandmark + eyebrow/title unit, factored out of AppHead so it can be
 *  rendered somewhere other than the header row (e.g. Dashboard puts it at
 *  the top of its sidebar instead) without duplicating the markup/styling. */
export function BrandBlock({ eyebrow, title, env }: BrandBlockProps) {
  const envStyle = env ? ENV_STYLE[env] : undefined
  // HEIGHT IS A HARD CONSTRAINT HERE, not a style preference. Every pixel this block gains
  // is taken from the sidebar below it, and the Status Key compacts itself to pay — turning
  // Edit Verification on adds two Status Key rows, and a block even a few pixels taller was
  // enough to tip it over. The mark column (mark + name) must stay at or under the ~36px it
  // was originally: 26px mark + 8px name. The text column is smaller than that on purpose.
  //
  // The mark leads. It used to be the smallest thing here while the text towered above and
  // below it, so the eye landed on the words and the brand read as an afterthought. The mark
  // and name are now the larger element, and the text is scaled to sit ENTIRELY within their
  // height — which also means the environment line costs no extra height at all, so nothing
  // below it in the sidebar gets squeezed.
  return (
    // NOWRAP ON THE OUTER ROW, and this is the bug being fixed. It was flex-wrap, so when the
    // type scale stepped up and the block stopped fitting the sidebar's 228px, the whole thing
    // folded: the logo went onto its own line with the text stacked underneath it, and the header
    // grew into a tall column. The header is not what should give way — the one line inside it
    // that can afford to is the environment-and-build line, and it now does (below).
    <div className="flex min-w-0 flex-nowrap items-center gap-2.5">
      {/* Mark and name 3px up, text 3px down (below) — the pairing the user wants, set as
          relative offsets so neither changes the block's height. */}
      <div className="relative -top-[3px] flex flex-col items-center gap-0.5">
        <Brandmark size={26} />
        <span className="text-ui-2xs font-extrabold tracking-brand text-accent leading-none">OTOY</span>
      </div>
      {/* Nudged up to sit level with the MARK, not with the mark-plus-name column.
          The column is 36px (26px mark + 2 + 8px name) and this text is ~30px, so
          plain centring puts the text's middle 5px BELOW the middle of the logo —
          the logo is what the eye pairs the text with, so it read as uneven.
          A relative offset, so the block's height is untouched (it is a hard
          constraint here: every pixel comes out of the sidebar below). */}
      <div className="relative -top-[2px] mr-1 flex min-w-0 flex-col gap-0">
        <span className="text-ui-2xs font-extrabold tracking-brand text-accent uppercase leading-head">{eyebrow}</span>
        <span className="text-ui-md font-bold tracking-[-0.01em] text-primary leading-title">{title}</span>
        {/* Build stamp. Deliberately visible: a UI change only takes effect once
            this window reloads, and without this there is no way to distinguish
            "the fix didn't work" from "this window is still running the old
            build" — they look exactly the same from the outside. */}
        {/* Environment, live. Sits directly under the title and above the build stamp — the
            same column, same scale, so it reads as part of the brand block rather than a
            badge dropped on top of it. The dot carries the colour; the label stays legible
            in both themes because the tint is applied to a border and background at low
            alpha, not to the text. */}
        {/* Environment and build stamp share ONE line. Stacking the environment on its own
            row is what made this block taller and squeezed the sidebar below it — the Status
            Key compacted itself to make space. Side by side, the column is the same three
            lines it always was. */}
        {/* THE BUILD STAMP ALWAYS SITS ON ITS OWN LINE, on both screens, and that is the point.
            It wrapped only where it had to first — one line in the full-width header, two in the
            Dashboard's 228px sidebar — and the two screens then disagreed with each other, which
            is worse than either. The same block should read the same way wherever it appears.

            Which line gives way is still the decision. Stacking the ENVIRONMENT on its own row is
            what made this block taller once before and squeezed the Status Key below it into its
            compact form; the build stamp is 7px, so its own row costs about eight pixels and the
            sidebar absorbs it. */}
        <span className="flex min-w-0 flex-col items-start gap-0 leading-none">
          {envStyle && (
            <span
              className="hover-tip flex items-center gap-hair"
              data-tip={`Every action on this screen applies to ${envStyle.label}.`}
            >
              <span className="h-snug w-snug shrink-0 rounded-full"
                    style={{ background: envStyle.color }} />
              <span className={ENV_BADGE}
                    style={{ color: envStyle.color }}>{envStyle.label}</span>
            </span>
          )}
          <span
            className="hover-tip hover-tip--below font-mono text-ui-stamp leading-none text-muted"
            data-tip="Build this window is running. If it doesn't match the latest build, reload the window (Ctrl+R)."
          >
            build {__BUILD_ID__}
          </span>
        </span>
      </div>
    </div>
  )
}

interface Props {
  eyebrow: string
  title: string
  /** Active environment key, forwarded to BrandBlock. */
  env?: string
  /** Right-aligned header content (buttons, counts) */
  children?: ReactNode
  /** Set false when the brand block is shown elsewhere instead (Dashboard
   *  puts it at the top of its sidebar) — avoids showing it twice. */
  showBrand?: boolean
}

/** Shared page header — brandmark + eyebrow/title block left, page-specific
 *  actions right. One per view, matching the mockup's .apphead. */
export function AppHead({ eyebrow, title, env, children, showBrand = true }: Props) {
  const navExtra = useContext(NavExtraContext)
  return (
    // Wrapping is fine; a header that CHANGES WIDTH ON A TIMER is not. During a run the credit
    // figures update every two seconds (611,696 -> 606,044) and at a half-width window on a 1920
    // screen the content sat right on the wrap threshold, so each poll flipped the bar between one
    // row and two and the wrapped row overlapped everything beneath it. The cure is upstream: both
    // figures now reserve a fixed width (see CreditBalance / RunCostEstimate), so their value can
    // change without the layout moving at all. Forcing nowrap instead was tried and merely traded
    // the jitter for horizontal overflow.
    <div
      data-apphead
      // THE EXTRA ROW FOR THE NAV PILL, rendered here from App's measurement (see navExtra.ts)
      // rather than written onto this element from outside. Replaces the class's bottom
      // padding while the pill is on its own row, exactly as the inline write did (C22).
      style={navExtra ? { paddingBottom: navExtra } : undefined}
      className="relative z-5 flex min-w-0 flex-shrink-0 flex-wrap items-center gap-3 bg-panel px-4 py-2.5 shadow-[var(--shadow-bar)] backdrop-blur-xl backdrop-saturate-140"
    >
      {showBrand && <BrandBlock eyebrow={eyebrow} title={title} env={env} />}
      <div className="flex-1" />
      {children}
    </div>
  )
}
