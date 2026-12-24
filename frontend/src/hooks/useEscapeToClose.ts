import { useEffect, useRef } from 'react'

/** Escape closes the INNERMOST thing that is open, and nothing else.
 *
 *  THE BUG THIS FIXES, which had been shipping for as long as the schedule form has existed.
 *  Open a schedule, open its time picker, type a bad time, press Escape to undo it — and the
 *  whole schedule form closed, taking the name, the date and the queue with it. Same for the
 *  date picker. Both suites that cover those fields had been red for days because of it.
 *
 *  WHAT MADE IT INVISIBLE. Both pickers already had the right code. Their typing boxes handle
 *  Escape with `setTyped(null)` and a comment saying "abandon the edit, keep the panel open",
 *  and both call stopPropagation. It has never run. Modal listens for Escape on `document` in
 *  the CAPTURE phase, so its handler fires before the event has reached the input at all —
 *  stopPropagation from the target cannot beat a listener that already ran. The intent was
 *  written, reviewed and never executed, which is why reading the code made it look correct.
 *
 *  Raising the pickers to capture would not fix it either: capture listeners on the same
 *  element run in registration order, and Modal registers when it mounts, which is always
 *  before a picker inside it opens.
 *
 *  So ordering by ACCIDENT is replaced with ordering by NESTING. One listener, one stack, and
 *  only the last thing to open gets the key. Registering is how a component says "I am open";
 *  unregistering happens on close or unmount, so a component that disappears mid-keypress
 *  cannot leave a handler behind.
 *
 *  The handler runs in capture and stops the event, so a dialog underneath never sees the
 *  keystroke that closed the thing on top of it. That single-close is the entire point: pressing
 *  Escape three times walks out one layer at a time, which is what a person expects and what
 *  every one of these components was written assuming.
 */
type Handler = () => void
type Layer = { close: Handler, panel?: () => HTMLElement | null }

const stack: Layer[] = []
let listening = false

function onKeyDown(e: KeyboardEvent) {
  if (e.key !== 'Escape' || stack.length === 0) return
  // One layer per press. preventDefault as well as stopPropagation, so the browser's own
  // Escape behaviours (cancelling an IME composition, exiting full screen) do not fire
  // alongside a dialog closing.
  e.preventDefault()
  e.stopPropagation()
  stack[stack.length - 1].close()
}

/** Is `el` inside the layer that is currently on top?
 *
 *  TAB HAD THE SAME BUG AS ESCAPE, from the same cause, and it was still there after Escape was
 *  fixed. Modal traps Tab so focus cannot wander out of a dialog onto the page underneath, which
 *  is right. But a picker opened from inside that dialog renders through a portal, attached to
 *  the document rather than to the dialog's own panel — so as far as the trap could tell, focus
 *  moving into the picker was focus ESCAPING, and it hauled it back.
 *
 *  Measured, not deduced: open a schedule, open its date picker, press Tab three times, and
 *  focus goes to the time field, then the repeat buttons, then onward — never once into the
 *  calendar sitting open on screen. Both pickers contain careful arrow-key handling that no
 *  keyboard could ever have reached.
 *
 *  Ordering by nesting fixes it the same way it fixed Escape, and deliberately through the SAME
 *  stack rather than a second one beside it. Two stacks would be two things to keep in step, and
 *  the first time they disagreed the bug would be back wearing a different hat.
 */
export function isTopLayer(el: Element | null | undefined): boolean {
  if (stack.length === 0) return true          // nothing is layered; whoever asked owns the keys
  const top = stack[stack.length - 1].panel?.()
  if (!top) return false                       // the top layer registered no panel — it is not this one
  return !!el && (top === el || top.contains(el))
}

export function useEscapeToClose(active: boolean, close: Handler,
                                 panel?: () => HTMLElement | null) {
  // The latest close, without re-registering. Re-registering on every render would move this
  // component to the top of the stack on any parent render — so a modal would start beating the
  // picker inside it again, which is the bug, arriving by a different route.
  const latest = useRef(close)
  latest.current = close
  // Same reasoning for the panel: read it through a ref so passing an inline arrow — which every
  // caller does — cannot re-register the layer and reorder the stack on an unrelated render.
  const latestPanel = useRef(panel)
  latestPanel.current = panel

  useEffect(() => {
    if (!active) return
    const entry: Layer = { close: () => latest.current(), panel: () => latestPanel.current?.() ?? null }
    stack.push(entry)
    if (!listening) {
      document.addEventListener('keydown', onKeyDown, true)
      listening = true
    }
    return () => {
      const at = stack.lastIndexOf(entry)
      if (at >= 0) stack.splice(at, 1)
    }
  }, [active])
}
