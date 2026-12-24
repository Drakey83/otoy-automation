interface Props {
  tip: string
  className?: string
}

/** Small "i" badge with a CSS-hover tooltip bubble (see .info-tip in index.css) —
 *  replaces plain `title=` attributes, which are slow to appear and easy to miss.
 *
 *  FOCUSABLE, AND THAT IS THE WHOLE POINT OF THE `tabIndex`. index.css already reveals the
 *  bubble on `:focus-visible` as well as `:hover`, and its comment says that selector exists so
 *  the explanations are readable without a mouse. It could never match: `:focus-visible` only
 *  applies to something focusable, and this was a plain `<span>`. The CSS was written, shipped,
 *  and had no effect on any of the twenty-two places this is used.
 *
 *  `aria-label` as well, because the bubble itself is drawn with `content: attr(data-tip)` on a
 *  pseudo-element and CSS generated content is not reliably exposed to a screen reader. The
 *  visible bubble and the announced text now come from the same string. */
export function InfoTip({ tip, className = '' }: Props) {
  return (
    <span
      className={`info-tip ${className}`}
      data-tip={tip}
      tabIndex={0}
      role="img"
      aria-label={tip}
    >i</span>
  )
}

/* WHY role="img" AND NOT role="note".
 *
 *  This is focusable on purpose - index.css reveals the bubble on :focus-visible as well as
 *  :hover, and :focus-visible only applies to something that can take focus, so removing the tab
 *  stop would make 39 explanations mouse-only again. That part was right.
 *
 *  `note` was the wrong role for it. A note is document structure: assistive technology
 *  announces it as prose you have arrived at, and nobody expects Tab to stop on prose. What this
 *  actually is, is a glyph standing in for a sentence - an image with a text alternative, which
 *  is what `img` plus `aria-label` says exactly. Same tab stop, same bubble, honest announcement.
 */
