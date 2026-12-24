interface Props {
  error: string | null
}

/** Surfaces useRunStatus's error field — was already computed but never
 *  rendered anywhere before this. Sits above the centered nav/theme-toggle
 *  box (App.tsx renders that as absolute + z-20), so this needs a higher
 *  z-index or the nav visibly overlaps it.
 *
 *  IT USED TO SAY "restart server.py", AND IT TOLD THE READER TWO WRONG THINGS. It named a file
 *  the person reading it does not run and would not know how to find, and the action it asked
 *  for is not the one that fixes this — closing and reopening the app is. The only person who
 *  could act on that sentence is the person who wrote it.
 *
 *  It also took the real error as a prop and threw it away, rendering one fixed sentence
 *  whatever had actually happened. The computed detail is shown now, quietly, beneath the plain
 *  sentence: the first line says what to do and the second says what went wrong, so it is
 *  useful to whoever is reading without either half getting in the other's way. */
export function OfflineBanner({ error }: Props) {
  if (!error) return null
  return (
    <div
      role="alert"
      className="relative z-30 flex-shrink-0 border-b border-err/50 bg-err/25 py-3 text-center text-ui-md font-bold tracking-label text-err"
    >
      ⚠ The app has lost contact with its engine — close the app and open it again if this
      doesn&apos;t clear on its own
      <div className="mt-0.5 font-mono text-ui-2xs font-normal tracking-normal text-muted">
        {error}
      </div>
    </div>
  )
}
