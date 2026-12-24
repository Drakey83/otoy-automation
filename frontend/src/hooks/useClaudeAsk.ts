import { useCallback, useRef, useState } from 'react'
import { apiGet, apiPost } from '../api'

/** Asking Claude, with the answer appearing as it is written.
 *
 *  WHY IT STREAMS. Reported as "it took a very long time to answer, thats why i thought that" —
 *  the wait was taken as a sign the app could not be talked to at all while a question was in
 *  flight. Measured on one question before anything was changed:
 *
 *      the plain route            every character arrives at once, at 11.9s
 *      streaming the deltas       first words 13.7s, done at 18.4s
 *      and without the MCP
 *        servers or a session     first words 4.4s, done at 8.8s
 *
 *  The wait was never the tool starting — that is 2.4 seconds. It was the answer being written,
 *  with nothing on screen while it was. This does not make it finish sooner; it makes the first
 *  words appear in about four seconds, which is the whole of what was wrong.
 *
 *  AND IT FALLS BACK. If the streaming route is not there — an app that has not been restarted
 *  since it was added, most likely — the plain one answers, and the only difference is that the
 *  words all arrive together. A streamed answer is a nicety; an answer is not.
 */

export interface Turn {
  role: 'user' | 'claude'
  text: string
}

export function useClaudeAsk(conversationId?: string | null,
                             onConversation?: (id: string) => void) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [busy, setBusy] = useState(false)
  const [refused, setRefused] = useState('')
  // What has arrived so far for the answer being written. Kept in a ref as well as in state
  // because the reader appends to it many times a second and each append must build on the last
  // one, not on whatever React had rendered when the chunk arrived.
  const partial = useRef('')
  const [streaming, setStreaming] = useState('')

  const ask = useCallback(async (text: string) => {
    const question = text.trim()
    if (!question) return
    setRefused('')
    partial.current = ''
    setStreaming('')
    // The question goes on screen before the answer exists, so the page never looks as though it
    // swallowed what was typed.
    const history = turns
    setTurns([...history, { role: 'user', text: question }])
    setBusy(true)

    const finish = (answer: string) => {
      partial.current = ''
      setStreaming('')
      if (answer.trim()) {
        setTurns([...history, { role: 'user', text: question },
                  { role: 'claude', text: answer.trim() }])
      }
    }

    try {
      // raw fetch on purpose: SSE stream — see api.ts's header
      const r = await fetch('/api/claude-chat-stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: question, history,
                               conversation_id: conversationId ?? null }),
      })
      if (!r.ok || !r.body) throw new Error('no stream')
      const reader = r.body.getReader()
      const decode = new TextDecoder()
      let buffer = ''
      let done = false
      for (;;) {
        const { value, done: ended } = await reader.read()
        if (ended) break
        buffer += decode.decode(value, { stream: true })
        // Server-sent events are separated by a blank line; anything after the last one is a
        // partial line and stays in the buffer until the rest of it arrives.
        const parts = buffer.split('\n\n')
        buffer = parts.pop() ?? ''
        for (const part of parts) {
          const line = part.trim()
          if (!line.startsWith('data:')) continue
          let msg: {
            text?: string; refused?: string; done?: boolean; answer?: string
            conversation_id?: string
          }
          try {
            msg = JSON.parse(line.slice(5).trim())
          } catch {
            continue
          }
          if (msg.refused) {
            setRefused(msg.refused)
            done = true
          } else if (msg.done) {
            // WHICH CONVERSATION IT WENT INTO. A question asked with none creates one, and this
            // is how the page learns its id without asking for the listing again.
            if (msg.conversation_id && onConversation) {
              onConversation(String(msg.conversation_id))
            }
            // THE WHOLE ANSWER IS THE AUTHORITY. The pieces are what makes it feel alive; if the
            // two ever disagree, what gets kept is the complete text.
            finish(msg.answer || partial.current)
            done = true
          } else if (msg.text) {
            partial.current += msg.text
            setStreaming(partial.current)
          }
        }
        // LEAVE WHEN THE ANSWER IS COMPLETE, rather than waiting for the connection to end.
        //
        // THE BUG THIS FIXES. The loop only ever broke on the reader reporting the end of the
        // body, and `done` was set and then ignored — so after a perfectly good answer the
        // reader sat waiting on a socket that had nothing more to say. `busy` never cleared,
        // the send button stayed on "Asking…" for the rest of the session, and a second
        // question could not be asked at all. Reported with a screenshot of exactly that:
        // "this is stuck like this, i am unable to ask a second question."
        //
        // The final message is the authority on when an answer is over — not the transport. A
        // server that closes promptly, one that keeps the connection alive, one that is slow to
        // hang up: all three now end the same way.
        if (done) {
          try {
            await reader.cancel()
          } catch {
            // Already gone. Nothing to do, and nothing worth telling anybody about.
          }
          break
        }
      }
      if (!done) finish(partial.current)
    } catch {
      // THE PLAIN ROUTE, which every version of the app has. This is the path an app that has
      // not been restarted since the streaming route was added will take.
      const d = await apiPost<{ answer?: string; refused?: string } | null>(
        '/api/claude-chat',
        { message: question, history, conversation_id: conversationId ?? null },
        null)
      if (d?.answer) finish(String(d.answer))
      else if (d) setRefused(String(d.refused || 'Claude did not answer.'))
      else setRefused('The app could not reach its own server to ask.')
    } finally {
      setBusy(false)
    }
  }, [turns, conversationId, onConversation])

  // OPENING ONE FROM THE SIDEBAR. Replaces what is on screen with what was saved, and an id of
  // null is a fresh, empty conversation rather than an error.
  const load = useCallback(async (id: string | null) => {
    setRefused('')
    partial.current = ''
    setStreaming('')
    if (!id) {
      setTurns([])
      return
    }
    const d = await apiGet<{ turns?: { role?: string; text?: string }[] }>(
      `/api/claude-conversations?id=${encodeURIComponent(id)}`, {})
    const rows = Array.isArray(d.turns) ? d.turns : []
    setTurns(rows.map((t: { role?: string; text?: string }) => ({
      role: t.role === 'claude' ? ('claude' as const) : ('user' as const),
      text: String(t.text || ''),
    })))
  }, [])

  return { turns, busy, refused, streaming, ask, load }
}
