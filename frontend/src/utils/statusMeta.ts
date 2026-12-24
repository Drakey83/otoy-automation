import type { ModelRunStatus } from '../types'

// Single source of truth for the per-status glyph, text color, and display
// order. QueueCard and RunLogPanel previously each declared byte-identical
// copies of the icon + text-color maps, which could silently drift apart when
// only one was edited; StatusLegend had its own copy of the order. Centralized
// here so a status's glyph/color/position is defined exactly once.
//
// NOTE: the QueueCard-only badge/card FILL classes and the StatusLegend-only
// label/tip/swatch text stay in their own files on purpose — those aren't
// duplicated across components, so moving them here would add coupling without
// removing any drift risk.

export const STATUS_ORDER: ModelRunStatus[] = [
  'waiting', 'running', 'success_pending', 'success', 'failed',
]

// TWO TICKS FOR CONFIRMED, ONE FOR ACCEPTED — and this reverses an earlier call.
//
// Both success states used the same tick, on the reasoning that the colour and the caption
// ("1 of 2" vs "2 of 2") carried the difference and a second checkmark would be clutter in a
// 16px circle. The clutter argument was right; the conclusion was not. These two states are
// "the site took it" and "the site finished it" — the difference between might-still-fail and
// definitely-worked — and they were being told apart by two shades of green, sitting on top of
// whatever picture the model generated, across a grid of sixty-plus cards. Shade is the weakest
// signal available and it was carrying the most important distinction on the screen.
//
// The clutter is answered by the badge growing rather than the tick shrinking: confirmed is a
// short pill instead of a circle, which is itself a second signal. See QueueCard's badge class.
export const STATUS_ICON: Record<ModelRunStatus, string> = {
  waiting: '·', running: '▶', success_pending: '✓', success: '✓✓', failed: '✗',
}

// OPTICAL CENTRING, BECAUSE A GLYPH IS NOT ITS INK. Centring puts the character's ADVANCE WIDTH
// in the middle of the circle, which is only the same thing when the ink sits in the middle of
// that width. ▶ does not: U+25B6 carries its blank space on the right, so a perfectly centred
// triangle reads as pushed left. Reported exactly that way — "why is that play icon not centred
// in that circle?" — and the circle was fine.
//
// A table rather than a number wedged into the badge's class list: it is a fact about a specific
// character, it belongs beside the character, and the next glyph with the same problem needs a
// row here rather than an argument at the call site. Everything absent from this table is
// centred by its own geometry and gets nothing.
export const STATUS_ICON_NUDGE_PX: Partial<Record<ModelRunStatus, number>> = {
  running: 1,
}

export const STATUS_TEXT_CLASS: Record<ModelRunStatus, string> = {
  waiting:         'text-secondary',
  running:         'text-accent',
  success_pending: 'text-pending',
  success:         'text-ok',
  failed:          'text-err',
}
