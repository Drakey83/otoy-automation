import { useRef, useState } from 'react'
import { createPortal } from 'react-dom'

/** Hover explanation for a badge.
 *
 *  WHY IT IS A PORTAL AND NOT THE NORMAL `.hover-tip` CSS BUBBLE. Badges live inside a queue
 *  card, and that card is `overflow-hidden` and sits inside a scroll container that is
 *  `overflow-y-scroll`. A `::after` bubble is clipped by both — it would simply not appear,
 *  which is indistinguishable from having forgotten to add it. Rendering to <body> with fixed
 *  positioning is the same escape hatch CardErrorTip and the model-name tip already use.
 *
 *  WHY EVERY BADGE NEEDS ONE. Reported directly: "they don't have a pop up on hover to even
 *  say what those badges mean and I am even confused by some of them." Type codes like V2V
 *  and I2·3D are opaque unless you already know the convention, and "~200cr" and "~6m" never
 *  said whose estimate they were or how they were arrived at. A badge nobody can decode is
 *  decoration.
 */
export function BadgeTip({ tip, children, className = '' }:
                         { tip: string; children: React.ReactNode; className?: string }) {
  const [rect, setRect] = useState<DOMRect | null>(null)
  const ref = useRef<HTMLSpanElement>(null)
  return (
    <span
      ref={ref}
      // inline-flex, NOT `display: contents`. A contents box does not exist for hit-testing
      // or measurement — getBoundingClientRect returns zeros on it — so the bubble had to
      // reach into firstElementChild to find out where it was. A real box is simpler and
      // cannot be positioned wrongly.
      // className so a control that is absolutely positioned can hand its placement to the
      // wrapper. Without it the wrapper sits in normal flow and the control positions against
      // something else entirely — a wrapper that quietly changes layout is worse than a
      // browser tooltip.
      className={`inline-flex cursor-help ${className}`.trim()}
      onMouseEnter={() => setRect(ref.current?.getBoundingClientRect() ?? null)}
      onMouseLeave={() => setRect(null)}
    >
      {children}
      {rect && createPortal(
        <div
          className="card-name-portal"
          style={{
            width: 'max-content',
            maxWidth: 260,
            // Clamped to the viewport on both sides: these badges sit at the left edge of a
            // card that may itself be at the left edge of the grid, and at the right edge of
            // the rightmost column, so an unclamped bubble runs off one side or the other.
            left: Math.max(12, Math.min(rect.left, window.innerWidth - 272)),
            // .card-name-portal shifts up by its own height, so `top` is the bubble's BOTTOM
            // edge — sit it just above the badge.
            top: Math.max(8, rect.top - 6),
          }}
        >
          {tip}
        </div>,
        document.body,
      )}
    </span>
  )
}
