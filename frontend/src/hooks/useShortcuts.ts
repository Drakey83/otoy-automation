import { useEffect, useRef } from 'react'

/** The handful of keys an operator who lives in this app should not have to reach for a mouse for.
 *
 *  WHY THERE WERE NONE. Every keydown listener in the app belonged to a dialog or a picker —
 *  Escape, the Tab trap, the time wheel's arrows. Nothing at the app level. So switching pages,
 *  or reaching a search box that filters 1,147 models, meant tabbing past everything in front of
 *  it: on the Dashboard that is roughly thirty controls before the grid, every time.
 *
 *  DELIBERATELY SMALL. Four keys, all reversible, none of them destructive. Nothing here starts,
 *  stops or cancels a run — those spend real credits and are exactly the actions that must stay
 *  a deliberate press of a visible button, not a keystroke somebody hits by accident while
 *  reading. `?` shows what exists, because a shortcut nobody can discover is not a feature.
 *
 *  WHAT IT REFUSES TO DO. It stays out of the way of anything that has a claim on the key: while
 *  focus is in a text box, a `<select>` or anything contenteditable, a bare letter belongs to
 *  that field. Same for any key carrying Ctrl/Alt/Meta, which belongs to the browser or the OS.
 *  And it does nothing at all while a dialog is open — the dialog owns the keyboard, and Escape
 *  is already handled one layer up by useEscapeToClose.
 */
export interface Shortcuts {
  onFocusSearch?: () => void
  onGoDashboard?: () => void
  onGoCatalog?: () => void
  onShowHelp?: () => void
}

function typingInto(el: EventTarget | null): boolean {
  const node = el as HTMLElement | null
  if (!node || !node.tagName) return false
  const tag = node.tagName.toLowerCase()
  return tag === 'input' || tag === 'textarea' || tag === 'select' || node.isContentEditable
}

export function useShortcuts(keys: Shortcuts) {
  // BOTH CALL SITES PASS AN OBJECT LITERAL, so `keys` has a brand-new identity on every render of
  // the caller — and App re-renders on every poll. Depending on it directly would tear down and
  // re-register the listener several times a second forever. This is the same defect the shared
  // Modal had for the life of the project, one file over; the fix is the same one useEscapeToClose
  // already uses. Reading through a ref means the effect depends on nothing and runs exactly once,
  // while still calling whatever the latest render passed in.
  const latest = useRef(keys)
  latest.current = keys

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const keys = latest.current
      // A modifier means the key belongs to the browser or the OS, not to us.
      if (e.ctrlKey || e.metaKey || e.altKey) return
      // A dialog owns the keyboard while it is open. `[role="dialog"]` covers the shared Modal
      // and both pickers, which portal to <body> and so are not inside any container we could
      // check instead.
      if (document.querySelector('[role="dialog"]')) return
      if (typingInto(e.target)) return

      if (e.key === '/' && keys.onFocusSearch) {
        e.preventDefault()               // or the slash lands in the box we just focused
        keys.onFocusSearch()
      } else if (e.key === '1' && keys.onGoDashboard) {
        keys.onGoDashboard()
      } else if (e.key === '2' && keys.onGoCatalog) {
        keys.onGoCatalog()
      } else if (e.key === '?' && keys.onShowHelp) {
        keys.onShowHelp()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
    // Empty deps on purpose — see the ref above. The handlers are read fresh on every event, so
    // there is nothing here that can go stale.
  }, [])
}
