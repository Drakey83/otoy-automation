import { useId } from 'react'

interface Props {
  className?: string
}

/** Two overlapping coins — replaces the "◈" diamond glyph used as a
 *  placeholder (user feedback: "this is a credit icon, not whatever you are
 *  using"). Inline SVG (not an emoji) to match the app's existing custom-icon
 *  convention (see AppHead.tsx's Brandmark).
 *
 *  The back coin is masked (not just painted over with a solid fill) so the
 *  front coin genuinely occludes it regardless of whatever's behind the icon.
 *  An earlier version used a solid fill on the front coin to hide the
 *  overlap, but that fill was `var(--color-panel)` — a translucent glass
 *  tint by design (12% opacity) — so the back coin's stroke still showed
 *  through it (user feedback: "they overlap, the one in the back shouldn't
 *  be seen when it's behind the front one"). A mask has no such
 *  background-matching problem — it actually removes the covered pixels,
 *  same technique AppHead.tsx's Brandmark already uses to punch its hole. */
export function CreditIcon({ className = '' }: Props) {
  const maskId = useId()
  return (
    <svg viewBox="0 0 24 24" width="1em" height="1em" className={className} fill="none" xmlns="http://www.w3.org/2000/svg">
      <mask id={maskId}>
        <rect width="24" height="24" fill="white" />
        {/* Slightly larger than the front coin's outer stroke edge (r=7 +
            half of strokeWidth 1.7) so the cutout fully clears it — no
            antialiased seam between the mask edge and the front coin's ring. */}
        <circle cx="15" cy="15" r="7.9" fill="black" />
      </mask>
      <g mask={`url(#${maskId})`}>
        <circle cx="9.5" cy="9.5" r="7" stroke="currentColor" strokeWidth="1.7" />
        <circle cx="9.5" cy="9.5" r="3.4" stroke="currentColor" strokeWidth="1.2" opacity="0.65" />
      </g>
      <circle cx="15" cy="15" r="7" stroke="currentColor" strokeWidth="1.7" />
      <circle cx="15" cy="15" r="3.4" stroke="currentColor" strokeWidth="1.2" opacity="0.65" />
    </svg>
  )
}
