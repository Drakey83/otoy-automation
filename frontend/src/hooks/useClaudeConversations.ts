import { useCallback, useEffect, useState } from 'react'
import { apiGet, apiPost, apiPostOk } from '../api'

/** The saved conversations, and which one is open.
 *
 *  ASKED FOR: "it should persistently remember our conversations until they are cleared, meaning
 *  if you switch to a different page and back it should still remember the conversation" — and a
 *  sidebar "that looks like claude with past conversations or places where i can start new
 *  conversations".
 *
 *  KEPT BY THE SERVER, not here. A page's own memory is exactly what dies on a tab switch, which
 *  is the thing being fixed, and the browser's local storage would survive that but not a
 *  reinstall. The server writes each exchange as it produces it — the page cannot be trusted to
 *  write history back, because the page is what gets navigated away from mid-answer.
 *
 *  WHICH ONE IS OPEN survives a page switch too: it is remembered here, in the module, so
 *  leaving the page and coming back reopens what was on screen rather than an empty box.
 */

export interface Conversation {
  id: string
  title: string
  updated: number
  turns: number
}

// MODULE-LEVEL ON PURPOSE. React state dies with the component and the component dies on a tab
// switch; this is the one thing that has to outlive it without a round trip.
let lastOpened: string | null = null

export function useClaudeConversations() {
  const [list, setList] = useState<Conversation[]>([])
  const [openId, setOpenId] = useState<string | null>(lastOpened)

  const refresh = useCallback(async () => {
    // A sidebar that cannot be read is an empty sidebar, not an error message: the chat below
    // it still works, and one failed listing must not make the page look broken.
    const d = await apiGet<{ conversations?: Conversation[] } | null>(
      '/api/claude-conversations', null)
    if (d) setList(Array.isArray(d.conversations) ? d.conversations : [])
  }, [])

  useEffect(() => { void refresh() }, [refresh])

  const open = useCallback((id: string | null) => {
    lastOpened = id
    setOpenId(id)
  }, [])

  const startNew = useCallback(async () => {
    const d = await apiPost<{ id?: string } | null>(
      '/api/claude-conversation', { action: 'new' }, null)
    if (!d) {
      // Nothing saved means nothing to switch to; the box below still asks, and the first
      // answer creates a conversation on its own.
      open(null)
      return
    }
    if (d.id) open(String(d.id))
    await refresh()
  }, [open, refresh])

  const remove = useCallback(async (id: string) => {
    // A failure leaves it in the list rather than pretending it went — refresh() re-reads truth.
    await apiPostOk('/api/claude-conversation', { action: 'delete', id })
    if (openId === id) open(null)
    await refresh()
  }, [open, openId, refresh])

  /** Give one conversation the name its owner chose — "I think I should be able to rename
   *  the conversation." The list refreshes from the server's answer so what is shown is what
   *  was saved, not what was hoped. */
  const rename = useCallback(async (id: string, title: string) => {
    // On failure the old name stands; nothing was lost.
    const d = await apiPost<{ conversations?: Conversation[] }>(
      '/api/claude-conversation', { action: 'rename', id, title })
    if (Array.isArray(d?.conversations)) setList(d.conversations)
  }, [])

  const clearAll = useCallback(async () => {
    // Same as remove: a failed clear is corrected by the refresh below.
    await apiPostOk('/api/claude-conversation', { action: 'clear' })
    open(null)
    await refresh()
  }, [open, refresh])

  return { list, openId, open, startNew, remove, rename, clearAll, refresh }
}
