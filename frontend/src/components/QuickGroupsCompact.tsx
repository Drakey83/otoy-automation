import { useEffect, useMemo, useRef, useState } from 'react'
import { SECTION_LABEL } from '../ui'
import { useEscapeToClose } from '../hooks/useEscapeToClose'
import { createPortal } from 'react-dom'
import type { Model } from '../types'
import { InfoTip } from './InfoTip'

type GroupKey = 'popular' | 'favorited' | 'my_favorites' | 'unpublished'

interface Props {
  models: Model[]
  myFavNames: Set<string>
  onReplaceQueue: (group: GroupKey) => void
  /** Which group is chosen. OWNED BY THE PARENT: this component is unmounted and
   *  remounted whenever the sidebar's measured density crosses its threshold, so
   *  local state here silently reverted to "Popular" every time that happened. */
  selected: GroupKey
  onSelect: (group: GroupKey) => void
}

const GROUPS: { key: GroupKey; icon: string; label: string; iconClass: string }[] = [
  { key: 'popular',      icon: '★', label: 'Popular',      iconClass: 'text-i23d' },
  { key: 'favorited',    icon: '♡', label: 'Favorites',    iconClass: 'text-i2i' },
  { key: 'my_favorites', icon: '♥', label: 'My Favorites', iconClass: 'text-err' },
  { key: 'unpublished',  icon: '◐', label: 'Unpublished',  iconClass: 'text-secondary' },
]

/** Space-saving form of QuickGroups: one dropdown + Replace instead of four
 *  stacked rows (~90px shorter). Only rendered when the sidebar genuinely can't
 *  fit the full list (see useSidebarDensity) — collapsing rather than hiding, so
 *  every group stays reachable at any window size.
 *
 *  Custom dropdown, NOT a native <select>: browsers render a select's option list
 *  with their own OS styling, which ignores this app's theme entirely (it came out
 *  as pale unreadable rows over the sidebar). A button + portaled panel can be
 *  themed properly and can escape the sidebar's overflow-hidden box. */
export function QuickGroupsCompact({ models, myFavNames, onReplaceQueue, selected, onSelect }: Props) {
  const counts = useMemo<Record<GroupKey, number>>(() => ({
    popular:      models.filter(m => m.popular).length,
    favorited:    models.filter(m => m.favorited).length,
    my_favorites: models.filter(m => myFavNames.has(m.name)).length,
    unpublished:  models.filter(m => m.unpublished).length,
  }), [models, myFavNames])

  const [open, setOpen] = useState(false)

  // Closes this menu and nothing behind it — see useEscapeToClose.
  useEscapeToClose(open, () => setOpen(false))
  const btnRef = useRef<HTMLButtonElement | null>(null)
  // The portaled panel is NOT a DOM descendant of the trigger, so the
  // close-on-outside-click check has to know about it separately or it treats
  // every click on an option as "outside". See the mousedown handler below.
  const menuRef = useRef<HTMLDivElement | null>(null)
  const [menuBox, setMenuBox] = useState<{ left: number; top: number; width: number } | null>(null)

  const current = GROUPS.find(g => g.key === selected) ?? GROUPS[0]
  const count = counts[selected]

  // Position the portaled panel under the trigger. Measured on open (and on
  // scroll/resize while open) because the panel is fixed-position in the
  // viewport, not a child of the button.
  useEffect(() => {
    if (!open) return
    const place = () => {
      const r = btnRef.current?.getBoundingClientRect()
      if (!r) return
      setMenuBox({ left: r.left, top: r.bottom + 4, width: r.width })
    }
    place()
    // THE BUG THIS FIXES: this used to test the trigger button only. Because the
    // panel is portaled to <body>, it is not inside the button, so pressing an
    // option counted as an outside click — the panel unmounted on mousedown and
    // the option's click never fired at all. The dropdown opened and highlighted
    // correctly but could not actually select anything. Both the trigger AND the
    // panel must count as "inside".
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node
      if (btnRef.current?.contains(t)) return
      if (menuRef.current?.contains(t)) return
      setOpen(false)
    }
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    // `mousedown` (not click) so the panel closes before a click lands elsewhere.
    document.addEventListener('mousedown', onDoc)
    return () => {
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
      document.removeEventListener('mousedown', onDoc)
    }
  }, [open])

  return (
    <div>
      <div className="mb-2 flex items-center gap-1">
        <span className={SECTION_LABEL}>
          Quick Groups
        </span>
        {/* Trailing so the hover bubble grows leftward INTO the sidebar. */}
        <InfoTip
          className="ml-auto"
          tip="Replace the whole queue with a group of models. Popular and Favorites come from the platform (updated by Sync); My Favorites is your own list; Unpublished are models not yet public. Shown compactly here because the window is too short for the full list — same groups, same behaviour."
        />
      </div>
      <div className="flex items-center gap-1.5">
        <button
          ref={btnRef}
          type="button"
          onClick={() => setOpen(o => !o)}
          aria-haspopup="listbox"
          aria-expanded={open}
          className={`btn-no-scale-press flex min-w-0 flex-1 cursor-pointer items-center gap-1.5 rounded-panel border bg-card px-2 py-cozy text-left transition-colors duration-150 ${
            open ? 'border-line-accent' : 'border-line hover:border-line-accent'
          }`}
        >
          <span className={`flex-shrink-0 text-ui-sm ${current.iconClass}`}>{current.icon}</span>
          <span className="min-w-0 flex-1 truncate text-ui-xs font-semibold text-primary">
            {current.label}
          </span>
          <span className="flex-shrink-0 font-mono text-ui-2xs text-secondary">{count}</span>
          <span className={`flex-shrink-0 text-[8px] text-muted transition-transform duration-150 ${open ? 'rotate-180' : ''}`}>▼</span>
        </button>
        <button
          type="button"
          onClick={() => onReplaceQueue(selected)}
          disabled={count === 0}
          data-tip={count === 0 ? `${current.label} is empty` : `Replace the queue with ${current.label} (${count})`}
          className={`hover-tip flex-shrink-0 rounded-tight border px-2 py-cozy text-ui-2xs font-bold transition-all duration-150 ${
            count === 0
              ? 'cursor-not-allowed border-line text-disabled'
              : 'cursor-pointer border-line bg-transparent text-accent hover:border-line-accent'
          }`}
        >
          Replace
        </button>
      </div>

      {/* Portaled so it isn't clipped by the sidebar's overflow-hidden box. */}
      {open && menuBox && createPortal(
        <div
          ref={menuRef}
          role="listbox"
          style={{ left: menuBox.left, top: menuBox.top, width: menuBox.width }}
          className="fixed z-[var(--z-menu)] overflow-hidden rounded-panel border border-line-accent bg-panel p-1 shadow-[var(--shadow-panel)] backdrop-blur-xl backdrop-saturate-150 [animation:dropIn_0.14s_var(--ease-smooth)]"
        >
          {GROUPS.map(g => {
            const on = g.key === selected
            return (
              <button
                key={g.key}
                type="button"
                role="option"
                aria-selected={on}
                onClick={() => { onSelect(g.key); setOpen(false) }}
                className={`btn-no-scale-press flex w-full cursor-pointer items-center gap-1.5 rounded-tight px-1.5 py-snug text-left transition-colors duration-100 ${
                  on ? 'bg-accent-dim' : 'hover:bg-card-hover'
                }`}
              >
                <span className={`flex-shrink-0 text-ui-sm ${g.iconClass}`}>{g.icon}</span>
                <span className={`min-w-0 flex-1 truncate text-ui-xs font-semibold ${on ? 'text-accent' : 'text-primary'}`}>
                  {g.label}
                </span>
                <span className="flex-shrink-0 font-mono text-ui-2xs text-secondary">{counts[g.key]}</span>
              </button>
            )
          })}
        </div>,
        document.body,
      )}
    </div>
  )
}
