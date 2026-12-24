/** An answer, with its emphasis and its structure shown rather than spelled out.
 *
 *  WHAT WAS WRONG. Claude writes in markdown, and the page showed the marks: an answer arrived
 *  reading `**Mirelo Ai - SFX v1.6** — this one is the **APP's fault**`, asterisks and all, in
 *  a panel that is meant to be the most readable thing in the app.
 *
 *  AND THEN THE FIX ITSELF SHIPPED BROKEN, in the precise way this project's own notes warn
 *  about: it was written through a shell heredoc, which doubles backslashes, so every regex in
 *  the file matched literal backslashes instead of what it named — the newline split matched a
 *  two-character "\n" that never occurs, so the whole answer stayed one block and bullets were
 *  never once detected. Nobody saw it because `whitespace-pre-wrap` kept the line breaks
 *  looking right. The escapes below are correct because this file is written by a real editor
 *  now; if you regenerate it through a shell, diff the backslashes before believing it.
 *
 *  DELIBERATELY SMALL. This handles what an answer actually uses — bold, italic, inline code,
 *  bullet lists, numbered lists, ### headings — and nothing else. No parser, no library: the
 *  artifact of a markdown dependency here would be a page that can render anything at all, and
 *  the emphasis is the whole of what was missing.
 *
 *  AND NOTHING IS EVER DROPPED. Text the rules do not recognise is shown exactly as it arrived,
 *  because an answer half-shown is worse than one shown plainly — every branch below either
 *  formats a piece or passes it through untouched.
 */

interface Props {
  text: string
  /** A cursor for an answer still being written. */
  cursor?: boolean
}

/** Split one line into bold / italic / code runs, keeping everything else verbatim. */
function inline(line: string, keyPrefix: string) {
  // ONE PASS, LONGEST MARK FIRST: `**` has to be tried before `*`, or every bold pair reads as
  // two italics with an empty middle.
  const out: React.ReactNode[] = []
  const pattern = /(\*\*[^*]+\*\*|\*[^*\n]+\*|`[^`\n]+`)/g
  let last = 0
  let m: RegExpExecArray | null
  let n = 0
  while ((m = pattern.exec(line)) !== null) {
    if (m.index > last) out.push(line.slice(last, m.index))
    const piece = m[0]
    const key = `${keyPrefix}-${n++}`
    if (piece.startsWith('**')) {
      out.push(<strong key={key} className="font-semibold text-primary">{piece.slice(2, -2)}</strong>)
    } else if (piece.startsWith('`')) {
      out.push(
        <code key={key} className="rounded-tight bg-card px-1 py-px font-mono text-ui-xs">
          {piece.slice(1, -1)}
        </code>,
      )
    } else {
      out.push(<em key={key}>{piece.slice(1, -1)}</em>)
    }
    last = m.index + piece.length
  }
  if (last < line.length) out.push(line.slice(last))
  return out.length ? out : [line]
}

export function AnswerText({ text, cursor = false }: Props) {
  // BLOCKS, NOT ONE STRING. A bullet needs its own element to get a hanging indent, and a blank
  // line between paragraphs needs to stay a gap rather than becoming two line breaks.
  const lines = (text || '').split('\n')
  const blocks: React.ReactNode[] = []
  let para: string[] = []
  let bullets: string[] = []
  let numbered: string[] = []
  let numberedFrom = 1

  const flushPara = () => {
    if (!para.length) return
    const body = para.join('\n')
    blocks.push(
      <p key={`p${blocks.length}`} className="whitespace-pre-wrap">{inline(body, `p${blocks.length}`)}</p>,
    )
    para = []
  }
  const flushBullets = () => {
    if (!bullets.length) return
    blocks.push(
      <ul key={`u${blocks.length}`} className="flex flex-col gap-1 pl-4">
        {bullets.map((b, i) => (
          <li key={i} className="list-disc whitespace-pre-wrap">{inline(b, `u${blocks.length}-${i}`)}</li>
        ))}
      </ul>,
    )
    bullets = []
  }
  const flushNumbered = () => {
    if (!numbered.length) return
    blocks.push(
      // `start` keeps the answer's own numbering: a list that resumes "3. 4. 5." after an
      // interruption must not silently renumber itself from 1.
      <ol key={`o${blocks.length}`} start={numberedFrom} className="flex flex-col gap-1 pl-5">
        {numbered.map((b, i) => (
          <li key={i} className="list-decimal whitespace-pre-wrap">{inline(b, `o${blocks.length}-${i}`)}</li>
        ))}
      </ol>,
    )
    numbered = []
  }
  const flushAll = () => { flushPara(); flushBullets(); flushNumbered() }

  for (const raw of lines) {
    const line = raw.replace(/\s+$/, '')
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line)
    if (bullet) {
      flushPara(); flushNumbered()
      bullets.push(bullet[1])
      continue
    }
    const num = /^\s*(\d+)[.)]\s+(.*)$/.exec(line)
    if (num) {
      flushPara(); flushBullets()
      if (!numbered.length) numberedFrom = parseInt(num[1], 10) || 1
      numbered.push(num[2])
      continue
    }
    // A ### HEADING IS SHOWN AS ONE. Answers use these to name their sections, and the marks
    // were being printed — the exact complaint this component exists to close, one shape over.
    const head = /^\s*#{1,4}\s+(.*)$/.exec(line)
    if (head) {
      flushAll()
      blocks.push(
        <p key={`h${blocks.length}`} className="mt-1 font-bold text-primary">
          {inline(head[1], `h${blocks.length}`)}
        </p>,
      )
      continue
    }
    if (!line.trim()) {
      flushAll()
      continue
    }
    flushBullets()
    flushNumbered()
    para.push(line)
  }
  flushAll()

  return (
    // THE READING SIZE, one step up from the rest of the app. An answer is the one thing on this
    // page somebody reads in paragraphs rather than scans, and the type-scale check names exactly
    // this as the lever: "if a later pass wants the number itself to move, the move is taking
    // some headings to text-ui-md". A wall of 12px prose is what "it looks so plain" partly was.
    <div className="flex flex-col gap-2 text-ui-md leading-relaxed text-primary">
      {blocks}
      {cursor && <span className="text-muted">▍</span>}
    </div>
  )
}
