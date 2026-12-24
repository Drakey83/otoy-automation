/** The one place the interface talks HTTP to its own server (E9 in the defect ledger).
 *
 * Before this file there were 57 hand-written fetch() calls across 22 files, each with its
 * own headers, its own error swallowing and its own JSON parsing — and every new feature
 * added more (the audit counted 41; two days later there were 57). A call site says WHAT it
 * wants; this file owns HOW that is asked.
 *
 * Deliberately tiny: two verbs and a raw escape hatch. Streaming (the Claude chat's SSE
 * reader) and conditional polling (If-None-Match feeds) have genuinely different shapes and
 * keep their own fetch with a comment naming this file — those are the two exceptions the
 * layer knows about, not violations of it.
 */

/** GET a JSON endpoint. Returns the parsed body, or `fallback` on any failure —
 *  network refusal, non-2xx status, or unparseable body. Never throws. */
export async function apiGet<T>(path: string, fallback: T): Promise<T> {
  try {
    const res = await fetch(path)
    if (!res.ok) return fallback
    return (await res.json()) as T
  } catch {
    return fallback
  }
}

/** POST JSON to an endpoint and parse the JSON answer. Returns `fallback` on any
 *  failure. `body` is optional — some routes take an empty POST. Never throws. */
export async function apiPost<T>(path: string, body?: unknown, fallback?: T): Promise<T | undefined> {
  try {
    const res = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    if (!res.ok) return fallback
    // Some write routes answer with no body at all; an empty answer is a success.
    const text = await res.text()
    return text ? (JSON.parse(text) as T) : ((fallback ?? ({} as T)))
  } catch {
    return fallback
  }
}

/** POST where the caller only cares whether it landed. Never throws. */
export async function apiPostOk(path: string, body?: unknown): Promise<boolean> {
  try {
    const res = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    return res.ok
  } catch {
    return false
  }
}
