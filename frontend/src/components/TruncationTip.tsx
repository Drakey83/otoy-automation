import { useState, useRef } from 'react'
import { createPortal } from 'react-dom'

interface Props {
  /** The FULL text to reveal in the bubble. */
  full: string
  /** Classes for the visible (clipping) element — must be what actually
   *  truncates the text (line-clamp / truncate), so the overflow check below
   *  reflects real clipping. */
  className?: string
  /** Bubble width in px (kept in sync with .card-name-portal's max-width). */
  width?: number
  /** Inline styles for the visible element. The card title sizes itself to its own length so a
   *  long name still fits the title plate, and a computed font size cannot be expressed as a
   *  Tailwind class the scanner can see. */
  style?: React.CSSProperties
  children: React.ReactNode
}

/** Wraps a truncated block of text (a line-clamped card name) and reveals a
 *  floating bubble with the FULL text on hover — but ONLY when the text is
 *  actually cut off (per the user: "only do these text bubbles when the text
 *  string gets cut off"). Neutral, theme-aware bubble matching the other
 *  dashboard tooltips. Rendered via a <body> portal so it escapes the card's
 *  overflow-hidden and the grid's scroll clip (a plain ::after would be
 *  triple-clipped — same reason CardErrorTip portals). */
export function TruncationTip({ full, className = '', width = 240, style, children }: Props) {
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)
  const ref = useRef<HTMLDivElement>(null)

  const show = () => {
    const el = ref.current
    if (!el) return
    // Genuinely clipped? Line-clamp overflows vertically; single-line truncate
    // overflows horizontally — check both so this works for either style.
    const clipped = el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1
    if (!clipped) return
    const r = el.getBoundingClientRect()
    // Anchor above the name, clamped into the viewport. The bubble shifts up by
    // its own height via translateY(-100%) in CSS, so `top` is its bottom edge.
    setPos({
      left: Math.max(12, Math.min(r.left, window.innerWidth - width - 12)),
      top: Math.max(8, r.top - 6),
    })
  }

  return (
    <div
      ref={ref}
      className={className}
      style={style}
      onMouseEnter={show}
      onMouseLeave={() => setPos(null)}
    >
      {children}
      {pos && createPortal(
        <div className="card-name-portal" style={{ left: pos.left, top: pos.top, width }}>
          {full}
        </div>,
        document.body,
      )}
    </div>
  )
}
