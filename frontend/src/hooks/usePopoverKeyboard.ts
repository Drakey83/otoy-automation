import { useEffect, type RefObject } from 'react'

/** A popover that opens over a dialog can be reached, used and left with a keyboard.
 *
 *  WHY THIS IS A HOOK AND NOT TWO COPIES. The date picker and the time picker have the same
 *  problem, the same shape and the same fix, and both already contain careful arrow-key handling
 *  that had never been reachable. Writing it twice would leave the next popover to discover all
 *  of this a third time.
 *
 *  WHAT WAS WRONG. Both render through a portal, attached to the document rather than inside the
 *  dialog that opened them, so:
 *
 *    * Tab could not get IN. The dialog's focus trap saw an element outside its own panel and
 *      pulled focus back — correct in general, wrong for a child that only LOOKS detached.
 *      Measured: three Tabs from an open date picker went to the time field, then the repeat
 *      buttons, then onward, with the calendar still open on screen the whole time.
 *    * Once in, Tab could walk straight back OUT, leaving an open panel behind with the keyboard
 *      somewhere underneath it.
 *    * And closing dropped focus at the top of the document, so the next Tab restarted from the
 *      beginning of the page rather than from the field you had just been editing.
 *
 *  The dialog stepping aside is the other half of this and lives in the shared layer stack —
 *  see isTopLayer. This half is what the popover itself owes: take the keyboard when you open,
 *  keep it while you are open, hand it back when you close.
 *
 *  FOCUS IS RESTORED ONLY IF THE POPOVER STILL HAS IT. Otherwise closing a picker because the
 *  user clicked somewhere else entirely would yank focus back to the trigger, which is its own
 *  small horror.
 */
export function usePopoverKeyboard(
  open: boolean,
  panelRef: RefObject<HTMLElement | null>,
  triggerRef: RefObject<HTMLElement | null>,
) {
  useEffect(() => {
    if (!open) return
    const panel = panelRef.current
    if (!panel) return

    const focusable = () => Array.from(
      panel.querySelectorAll<HTMLElement>(
        'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), '
        + 'textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'),
    ).filter(el => el.offsetParent !== null || el === document.activeElement)

    // TAKE THE KEYBOARD, but only from the trigger. If the panel opened while focus was already
    // somewhere else, moving it would be a surprise rather than a service.
    const cameFromTrigger = document.activeElement === triggerRef.current
    if (cameFromTrigger) (focusable()[0] ?? panel).focus()

    // WHERE THE KEYBOARD IS, tracked as it moves rather than read on the way out. The cleanup
    // below runs after React has already removed the portal, so by then the panel is detached,
    // focus has fallen back to the document body, and asking "was focus inside?" always answers
    // no — the restore silently never happened. This also gets the three ways a popover closes
    // right without needing to know which one happened: Escape and picking a value both leave
    // focus inside, and clicking somewhere else does not, so only the first two hand it back.
    let focusWasInside = cameFromTrigger
    const onFocusIn = () => { focusWasInside = panel.contains(document.activeElement) }
    document.addEventListener('focusin', onFocusIn, true)

    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Tab') return
      if (!panel.contains(document.activeElement)) return
      const items = focusable()
      if (items.length === 0) {
        e.preventDefault()
        return
      }
      // Cycle inside the panel. A popover is small and self-contained, so wrapping is right —
      // and it is the only thing that stops Tab depositing the keyboard under an open panel.
      const edge = e.shiftKey ? items[0] : items[items.length - 1]
      if (document.activeElement === edge) {
        e.preventDefault()
        ;(e.shiftKey ? items[items.length - 1] : items[0]).focus()
      }
    }
    document.addEventListener('keydown', onKey, true)

    return () => {
      document.removeEventListener('keydown', onKey, true)
      document.removeEventListener('focusin', onFocusIn, true)
      if (focusWasInside) triggerRef.current?.focus()
    }
  }, [open, panelRef, triggerRef])
}
