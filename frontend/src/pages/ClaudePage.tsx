import { useEffect, useRef, useState } from 'react'
import { AppHead } from '../components/AppHead'
import { AnswerText } from '../components/AnswerText'
import { InfoTip } from '../components/InfoTip'
import { ConversationList } from '../components/ConversationList'
import { useClaudeAsk } from '../hooks/useClaudeAsk'
import { useClaudeConversations } from '../hooks/useClaudeConversations'
import { DISABLED, GLASS_PANEL, SECTION_LABEL } from '../ui'
import type { ClaudeStatus } from '../types'

/** Asking Claude about this app, on a page that only exists when Claude is switched on.
 *
 *  ASKED FOR: "a chat bar that shows up that you can have claude directly interact with the app,
 *  maybe use as a full llm and also use this to do what you are doing right now to learn from and
 *  fix app side errors, maybe make it a 3rd page that we can go to (thats hidden if claude isnt
 *  connected)" — and then, of the first version: "why does it look so plain and have no theme or
 *  styling, it doesnt even have this [the app's own header block] or a sidebar that looks like
 *  claude with past conversations or places where i can start new conversations."
 *
 *  SO IT IS A PAGE NOW, not a box on a blank field. The app's own header block at the top, the
 *  same one the Catalog wears, with the environment on it — which matters here, because the
 *  answers are about whichever site is selected. A conversation list down the left. The chat
 *  itself in a glass panel, which is what every other panel in this app is.
 *
 *  WHAT MAKES IT USEFUL IS NOT THE BOX. Every question carries a factual account of what the app
 *  is looking at: the site selected, whether a run is going, what failed in the site's own words,
 *  the whole catalogue by category with how much of it this run covered, and what the app has
 *  learned from past failures. An answer that had to say "I can't tell you from what's in front of
 *  me — the run summary doesn't list your categories" is the reason that context grew.
 *
 *  IT ANSWERS; IT DOES NOT ACT. Queueing a model, changing a setting or pressing Create are not
 *  things this can do, deliberately — an action needs its own confirmation and its own record,
 *  and a chat that quietly changes what a run does is one nobody can audit.
 *
 *  PANELS BLUR, CARDS NEVER. The conversation rows in the sidebar are cards by any reasonable
 *  reading, so they are flat: a backdrop blur on a hovered card is the cause of the long-hunted
 *  white-lines glitch, and the project rule about it is absolute.
 */

interface Props {
  claude: ClaudeStatus
  /** THE one Claude switch — the same value the sidebar row shows. "these should both
   *  toggle on and off together!" — they are one switch worn in two places, so they cannot
   *  do anything else. */
  onRuns: boolean
  setOnRuns: (on: boolean) => void
  /** Which site is selected — shown on the header, because every answer is about that site. */
  env?: string
}

const STARTERS = [
  'What failed in the last run, and whose fault is each one?',
  'Which category should I run next, and why?',
  'Which failures could the app fix by itself next time?',
  'Write a bug report for the worst website failure.',
]

export function ClaudePage({ claude, onRuns, setOnRuns, env }: Props) {
  const convos = useClaudeConversations()
  // THE ASKING LIVES IN A HOOK, because it has jobs that are nothing to do with drawing: stream
  // the answer as it is written, keep what has arrived, tell the server which conversation this
  // belongs to, and fall back to the plain route on an app that predates the streaming one.
  const { turns, busy, refused, streaming, ask, load } =
    useClaudeAsk(convos.openId, id => { convos.open(id); void convos.refresh() })
  const [draft, setDraft] = useState('')
  const endRef = useRef<HTMLDivElement | null>(null)
  const scrollBoxRef = useRef<HTMLDivElement | null>(null)
  // WHETHER THE READER IS AT THE BOTTOM, kept on a ref because it changes on every scroll and
  // must never itself cause a render.
  const pinnedRef = useRef(true)

  // WHATEVER WAS OPEN, REOPENED. The whole point of saving these is that leaving the page and
  // coming back does not lose the thread.
  useEffect(() => { void load(convos.openId) }, [convos.openId, load])

  // FOLLOW THE ANSWER ONLY WHILE THE READER IS AT THE BOTTOM. A streaming answer updates many
  // times a second, and scrolling on every update means scrolling up to re-read something gets
  // yanked straight back down until the answer finishes — the panel fighting its reader. So
  // the reader's own scroll position is the switch: at the bottom, the page follows the words;
  // scrolled up, it stays put and the new words wait below. 'auto' rather than 'smooth' during
  // a stream, because a smooth scroll re-triggered every few hundred milliseconds never
  // finishes and reads as judder.
  useEffect(() => {
    if (!pinnedRef.current) return
    endRef.current?.scrollIntoView({ behavior: streaming ? 'auto' : 'smooth', block: 'end' })
  }, [turns, streaming, busy])

  const send = (text: string) => {
    if (busy) return
    setDraft('')
    // Sending re-pins: the person asking has chosen the bottom, wherever they had scrolled.
    pinnedRef.current = true
    void ask(text)
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* THE APP'S OWN HEADER, the same component the Catalog uses. Its absence is what
          "it doesnt even have this" was pointing at. */}
      <AppHead eyebrow="Assistant" title="Ask Claude" env={env}>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-ui-2xs text-muted">{claude.detail}</span>
          {/* THE ONE CLAUDE SWITCH — the same one on the sidebar row and in the schedule
              dialog. It used to be a separate "runs only" switch here, which is how somebody
              turned Claude On in the sidebar and still got a report claiming it was off:
              "these should both toggle on and off together!" Now they are one switch. */}
          <span className="text-ui-xs text-secondary">Claude</span>
          <div className="flex gap-1">
            {(['Off', 'On'] as const).map(w => {
              const active = (w === 'On') === onRuns
              return (
                <button
                  key={w}
                  type="button"
                  onClick={() => setOnRuns(w === 'On')}
                  className={`btn-no-scale-press cursor-pointer rounded-tight border px-2 py-hair text-ui-2xs font-semibold transition-colors duration-150 ${
                    active
                      ? 'border-line-accent bg-accent-dim text-accent'
                      : 'border-line-strong bg-card text-secondary hover:border-line-accent hover:text-primary'
                  }`}
                >{w}</button>
              )
            })}
          </div>
          {/* SAID PLAINLY, because the first wording prompted the obvious question — "what will
              turning this on do and what does it mean?" */}
          <InfoTip
            tip={'The one Claude switch — the same switch as the sidebar row and the schedule '
                 + 'dialog. On, this page answers questions and a finished run asks Claude once '
                 + 'about its failures — one question per run, on your own Claude account, not '
                 + 'one per model. Off, nothing anywhere asks Claude anything, and the report '
                 + 'is written entirely by the app’s own rules.'}
          />
        </div>
      </AppHead>

      <div className="flex min-h-0 flex-1 gap-3 p-3">
        <ConversationList convos={convos} />

        {/* ── THE CONVERSATION ───────────────────────────────────────────────────────────── */}
        <section className="flex min-h-0 min-w-0 flex-1 flex-col gap-2">
          <div
            ref={scrollBoxRef}
            onScroll={() => {
              const el = scrollBoxRef.current
              if (!el) return
              // Forty pixels of slack: "at the bottom" must survive the sub-pixel rounding a
              // zoomed webview gives scrollTop, or the follow turns itself off at random.
              pinnedRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
            }}
            className={`min-h-0 flex-1 overflow-y-auto p-3.5 ${GLASS_PANEL}`}
          >
            {turns.length === 0 && !busy ? (
              <div className="mx-auto flex max-w-xl flex-col gap-3 py-6">
                <p className="text-ui-sm leading-relaxed text-secondary">
                  Every question carries what the app is looking at — the site selected, whether a
                  run is going, what failed and in the site&rsquo;s own words, and the whole
                  catalogue by category with how much of it the last run covered.
                </p>
                <span className={SECTION_LABEL}>Try one of these</span>
                {STARTERS.map(s => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => send(s)}
                    className="btn-no-scale-press cursor-pointer rounded-control border border-line bg-card px-3 py-2.5 text-left text-ui-xs text-accent transition-colors duration-150 hover:border-line-accent"
                  >{s}</button>
                ))}
              </div>
            ) : (
              <div className="mx-auto flex max-w-3xl flex-col gap-4">
                {turns.map((t, i) => (
                  <div key={i} className="flex flex-col gap-1">
                    <span className={SECTION_LABEL}>{t.role === 'user' ? 'You' : 'Claude'}</span>
                    {/* THE ANSWER'S OWN EMPHASIS, SHOWN. Claude writes in markdown and this
                        panel used to print the marks. A question stays plain text: nobody types
                        markdown into the box. */}
                    {t.role === 'user' ? (
                      <p className="whitespace-pre-wrap rounded-control border border-line bg-card px-2.5 py-2 text-ui-sm leading-relaxed text-primary">
                        {t.text}
                      </p>
                    ) : (
                      <AnswerText text={t.text} />
                    )}
                  </div>
                ))}
                {busy && (
                  <div className="flex flex-col gap-1">
                    <span className={SECTION_LABEL}>Claude</span>
                    {streaming ? (
                      <AnswerText text={streaming} cursor />
                    ) : (
                      <p className="text-ui-sm text-muted">
                        Thinking — the first words usually appear in a few seconds. The rest of
                        the app keeps working while it does.
                      </p>
                    )}
                  </div>
                )}
                <div ref={endRef} />
              </div>
            )}
          </div>

          {refused && (
            <p className="rounded-control border border-line-strong bg-card px-2.5 py-2 text-ui-xs text-warn">
              {refused}
            </p>
          )}

          <form
            className="flex gap-2"
            onSubmit={e => { e.preventDefault(); void send(draft) }}
          >
            <input
              value={draft}
              onChange={e => setDraft(e.target.value)}
              placeholder="Ask about a failure, a model, a category, or anything else"
              className="min-w-0 flex-1 rounded-control border border-line-strong bg-input px-3 py-2.5 text-ui-sm text-primary"
              autoComplete="off"
            />
            <button
              type="submit"
              disabled={busy || !draft.trim()}
              className={`btn-no-scale-press shrink-0 cursor-pointer rounded-control border border-line-accent bg-accent-dim px-3.5 py-2.5 text-ui-sm font-semibold text-accent transition-colors duration-150 disabled:border-line disabled:bg-card ${DISABLED}`}
            >{busy ? 'Asking…' : 'Ask'}</button>
          </form>
        </section>
      </div>
    </div>
  )
}
