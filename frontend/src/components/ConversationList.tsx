import { useState } from 'react'
import type { useClaudeConversations } from '../hooks/useClaudeConversations'
import { GLASS_PANEL, SECTION_LABEL } from '../ui'

/** The saved conversations down the left of the Claude page: open, start, rename, delete.
 *
 *  ITS OWN COMPONENT because the page crossed the large-file ratchet the day renaming was
 *  added — the same pressure that moved the report-hosting field out of the Slack dialog, and
 *  the same result: the list is a job of its own, and the page reads as a page again.
 *
 *  The conversation ROWS are cards by any reasonable reading, so they are flat: a backdrop
 *  blur on a hovered card is the cause of the long-hunted white-lines glitch, and the project
 *  rule about it is absolute. The panel around them blurs, as panels do.
 */

/** "3 minutes ago", "yesterday" — a sidebar needs the age, not the date. */
function when(seconds: number) {
  const secs = Math.max(0, Math.floor(Date.now() / 1000 - (seconds || 0)))
  if (secs < 90) return 'just now'
  const mins = Math.floor(secs / 60)
  if (mins < 60) return `${mins} min ago`
  const hours = Math.floor(mins / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.floor(hours / 24)
  return days === 1 ? 'yesterday' : `${days} days ago`
}

interface Props {
  convos: ReturnType<typeof useClaudeConversations>
}

export function ConversationList({ convos }: Props) {
  // WHICH ROW IS BEING RENAMED, and what has been typed so far. One at a time, because two
  // open rename boxes is a question ("which one saves?") nobody should have to ask.
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null)

  return (
    <aside className="hidden w-56 shrink-0 flex-col gap-2 md:flex">
      <button
        type="button"
        onClick={() => void convos.startNew()}
        className="btn-no-scale-press flex cursor-pointer items-center justify-center gap-1.5 rounded-control border border-line-accent bg-accent-dim px-2.5 py-2 text-ui-xs font-semibold text-accent transition-colors duration-150 hover:border-accent"
      >
        <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="none" stroke="currentColor"
             strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <path d="M12 5v14M5 12h14" />
        </svg>
        New conversation
      </button>

      <div className={`flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto p-1.5 ${GLASS_PANEL}`}>
        <span className={`${SECTION_LABEL} px-1 pt-0.5`}>Conversations</span>
        {convos.list.length === 0 ? (
          <p className="px-1 py-1 text-ui-2xs leading-relaxed text-muted">
            Nothing saved yet. Anything you ask is kept here until you clear it.
          </p>
        ) : convos.list.map(c => {
          const active = c.id === convos.openId
          return (
            <div
              key={c.id}
              className={`group flex items-start gap-1 rounded-control border px-1.5 py-1.5 transition-colors duration-150 ${
                active
                  ? 'border-line-accent bg-accent-dim'
                  : 'border-transparent hover:border-line-strong hover:bg-card'
              }`}
            >
              {renaming?.id === c.id ? (
                // THE NAME, EDITED IN PLACE — "I think I should be able to rename the
                // conversation." Enter keeps it, Escape (or clicking away) lets it go.
                <input
                  autoFocus
                  value={renaming.title}
                  onChange={e => setRenaming({ id: c.id, title: e.target.value })}
                  onKeyDown={e => {
                    if (e.key === 'Enter') {
                      const t = renaming.title.trim()
                      if (t && t !== c.title) void convos.rename(c.id, t)
                      setRenaming(null)
                    } else if (e.key === 'Escape') setRenaming(null)
                  }}
                  onBlur={() => setRenaming(null)}
                  className="min-w-0 flex-1 rounded-tight border border-line-accent bg-input px-1 py-0.5 text-ui-xs text-primary"
                />
              ) : (
                <button
                  type="button"
                  onClick={() => convos.open(c.id)}
                  className="min-w-0 flex-1 cursor-pointer text-left"
                >
                  <span className={`block truncate text-ui-xs ${active ? 'text-accent' : 'text-primary'}`}>
                    {c.title}
                  </span>
                  <span className="block text-ui-2xs text-muted">
                    {when(c.updated)}{c.turns ? ` · ${Math.ceil(c.turns / 2)} asked` : ''}
                  </span>
                </button>
              )}
              {renaming?.id !== c.id && (
                <button
                  type="button"
                  onClick={() => setRenaming({ id: c.id, title: c.title })}
                  data-tip="Rename this conversation"
                  aria-label={`Rename ${c.title}`}
                  className="hover-tip mt-px cursor-pointer text-muted opacity-0 transition-opacity duration-150 hover:text-accent focus-visible:opacity-100 group-hover:opacity-100"
                >
                  <svg viewBox="0 0 24 24" className="h-3 w-3" fill="none" stroke="currentColor"
                       strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" />
                  </svg>
                </button>
              )}
              {/* ONLY ON HOVER, so a list of names stays a list of names. */}
              <button
                type="button"
                onClick={() => void convos.remove(c.id)}
                // THE APP'S OWN BUBBLE, not the browser's. A native title= takes about a
                // second to appear and is easy to miss, which is why every other tip in
                // this app is a CSS one — and a suite holds that line.
                data-tip="Delete this conversation"
                aria-label={`Delete ${c.title}`}
                // The destructive hover is ERR everywhere in this app (the calendar's delete, the
                // Slack disconnect) — warn is the "look at this" tint, not the "this removes
                // something" one.
                className="hover-tip mt-px cursor-pointer text-muted opacity-0 transition-opacity duration-150 hover:text-[color:var(--color-err)] focus-visible:opacity-100 group-hover:opacity-100"
              >
                <svg viewBox="0 0 24 24" className="h-3 w-3" fill="none" stroke="currentColor"
                     strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                  <path d="M18 6 6 18M6 6l12 12" />
                </svg>
              </button>
            </div>
          )
        })}
      </div>

      {convos.list.length > 0 && (
        <button
          type="button"
          onClick={() => void convos.clearAll()}
          className="btn-no-scale-press cursor-pointer rounded-control border border-line-strong bg-card px-2.5 py-1.5 text-ui-2xs text-secondary transition-colors duration-150 hover:border-line-accent hover:text-primary"
        >Clear all conversations</button>
      )}
    </aside>
  )
}
