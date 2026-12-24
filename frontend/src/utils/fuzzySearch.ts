// Generous, typo-tolerant search scoring for the model search bars.
//
// The old search was `name.toLowerCase().includes(query)` — a single misspelled
// letter returned nothing. This is deliberately forgiving: it matches on
// substrings, out-of-order subsequences, AND per-word typos (edit distance), so
// "nanobanan", "flx kontxt", or "seadance" still find the right model. It returns
// a SCORE (higher = better) so callers can rank exact hits above fuzzy ones.
//
// Score bands (roughly): prefix ~1000, substring ~800, subsequence ~400,
// typo/edit-distance ~200, no match = 0.

/** lowercase + strip everything except letters/digits, so spacing and
 *  punctuation ("FLUX.1 [Dev]" vs "flux1dev") never block a match. */
function norm(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]/g, '')
}

/**
 * Minimum edits to match `word` as an APPROXIMATE SUBSTRING of `target` — i.e.
 * leading and trailing target characters are free to skip. One DP pass,
 * O(word.length × target.length), which is ~100× cheaper than the old
 * try-every-window approach that made a misspelled query lag for seconds over
 * 1000+ names. Early-outs once the whole row exceeds `max`.
 */
function fuzzySubstringDistance(word: string, target: string, max: number): number {
  const wl = word.length, tl = target.length
  if (wl === 0) return 0
  if (tl === 0) return wl
  // prev[j] = min edits to match the word processed so far, ending at target
  // index j. Row 0 = empty word matches anywhere for free (free leading skip).
  let prev = new Array(tl + 1).fill(0)
  let curr = new Array(tl + 1)
  for (let i = 1; i <= wl; i++) {
    curr[0] = i // i word chars vs empty target prefix = i deletions
    let rowMin = curr[0]
    const cw = word.charCodeAt(i - 1)
    for (let j = 1; j <= tl; j++) {
      const cost = cw === target.charCodeAt(j - 1) ? 0 : 1
      curr[j] = Math.min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
      if (curr[j] < rowMin) rowMin = curr[j]
    }
    if (rowMin > max) return max + 1
    ;[prev, curr] = [curr, prev]
  }
  // Best over all end positions (trailing target chars free).
  let best = prev[0]
  for (let j = 1; j <= tl; j++) if (prev[j] < best) best = prev[j]
  return best
}

/** How many typos to forgive for a word of a given length. Generous on purpose. */
function tolFor(len: number): number {
  if (len <= 2) return 0
  if (len <= 4) return 1
  if (len <= 7) return 2
  return 3
}

/**
 * Score how well `query` matches `target`. 0 means no match; higher is better.
 * Generous: substring, subsequence, and per-word edit-distance all count.
 */
export function fuzzyScore(query: string, target: string): number {
  const rawQ = query.trim().toLowerCase()
  if (!rawQ) return 1
  const q = norm(rawQ)
  const t = norm(target)
  if (!q) return 1
  if (!t) return 0

  // 1) direct substring — best; prefix beats mid-string, earlier beats later.
  const idx = t.indexOf(q)
  if (idx === 0) return 1000
  if (idx > 0) return 850 - Math.min(idx, 200)

  // 2) subsequence — all query chars appear in order (e.g. "flxdev" in "flux1dev").
  {
    let i = 0, first = -1
    for (let j = 0; j < t.length && i < q.length; j++) {
      if (t[j] === q[i]) { if (first < 0) first = j; i++ }
    }
    if (i === q.length) return 450 - Math.min(first, 200)
  }

  // 3) per-word typo tolerance — every query WORD must land near some window of
  //    the target within an edit-distance budget scaled to the word's length.
  const words = rawQ.split(/\s+/).map(norm).filter(Boolean)
  if (words.length === 0) return 0
  let totalDist = 0
  for (const w of words) {
    if (t.includes(w)) continue // exact word, no cost
    const tol = tolFor(w.length)
    if (tol === 0) return 0
    const d = fuzzySubstringDistance(w, t, tol)
    if (d > tol) return 0 // this word didn't match anywhere → whole query fails
    totalDist += d
  }
  return Math.max(50, 250 - totalDist * 15)
}

/** Convenience boolean for simple `.filter(...)` uses. */
export function fuzzyMatch(query: string, target: string): boolean {
  return fuzzyScore(query, target) > 0
}
