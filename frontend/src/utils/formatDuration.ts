/** Formats a duration in SECONDS as "45s" or "3m 12s" — the estimate/ETA
 *  counterpart to RunControls.tsx's formatElapsedMs (which takes milliseconds
 *  and formats actual elapsed clock time; kept separate since they serve
 *  different call sites, but the output style matches). */
export function formatDuration(seconds: number): string {
  if (seconds < 0 || Number.isNaN(seconds)) return ''
  const s = Math.round(seconds)
  const m = Math.floor(s / 60)
  return m > 0 ? `${m}m ${s % 60}s` : `${s}s`
}
