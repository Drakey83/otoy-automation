// The extension is explicit so this module can be loaded THREE ways without a shim: by the
// bundler, by the type checker (allowImportingTsExtensions is already on), and directly by
// Node, which is how the unit tests reach it. Extensionless works for the first two and
// fails for the third, which is the only one nothing else would have caught.
import { toDateKey } from './scheduleTime.ts'

/** Reading a date or a time the way a person actually types it.

 *  BOTH OF THESE LIVED INSIDE THEIR COMPONENTS, exported but never imported, which is usually
 *  the sign somebody meant them to be shared and nobody got round to it. Neither had a single
 *  test — and they are the most testable code in the interface: pure functions, a dozen accepted
 *  input shapes each, and a pile of branches where an off-by-one produces a WRONG DATE rather
 *  than a crash. A schedule set for the wrong day is the kind of thing nobody notices until the
 *  run happens at the wrong time.
 *
 *  Moving them here also takes DateField back under the size budget it had just crossed, which
 *  is the honest version of that ratchet: the way past it is to move code somewhere it belongs,
 *  not to raise the number.
 */

export const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December']

/** A typed date, read generously, as 'YYYY-MM-DD' — or null if it isn't a real date.
 *
 *  Accepts the ways people actually write dates: 07/30/2026, 7/30/26, 7-30-2026,
 *  7.30.2026, 2026-07-30, "Jul 30 2026", "30 July 2026", "July 30". Month-first for
 *  all-numeric input (US convention, matching the rest of this app's formatting), except
 *  where the first number can only be a year (four digits) or can only be a day (above
 *  12 with a valid month after it).
 *
 *  A two-digit year is this century — a schedule is always set in the near future, so '26
 *  means 2026, never 1926. A missing year means the one that makes the date next occur,
 *  since a date already past is never what someone means when scheduling.
 *
 *  Validated by construction: the parsed numbers must survive a round trip through a real
 *  Date, so 2/30 and 13/1 are refused rather than silently rolling over into March.
 */
export function parseTypedDate(raw: string, today: Date = new Date()): string | null {
  const s = (raw || '').trim().toLowerCase().replace(/(\d)(st|nd|rd|th)\b/g, '$1')
  if (!s) return null

  const build = (y: number, m: number, d: number): string | null => {
    if (!(m >= 1 && m <= 12) || !(d >= 1 && d <= 31) || !(y >= 1900 && y <= 2999)) return null
    const dt = new Date(y, m - 1, d)
    // Rejects 31 April and 29 February in a common year — Date would roll them forward.
    if (dt.getFullYear() !== y || dt.getMonth() !== m - 1 || dt.getDate() !== d) return null
    return toDateKey(dt)
  }
  const fullYear = (y: number) => (y >= 100 ? y : 2000 + y)
  // No year given: pick the next time this month/day comes round.
  const yearFor = (m: number, d: number) => {
    const thisYear = today.getFullYear()
    const candidate = new Date(thisYear, m - 1, d)
    const midnight = new Date(today.getFullYear(), today.getMonth(), today.getDate())
    return candidate < midnight ? thisYear + 1 : thisYear
  }

  // A written month name, in any position: "Jul 30 2026", "30 July", "July 30, 2026".
  const nameMatch = /[a-z]{3,}/.exec(s)
  if (nameMatch) {
    const idx = MONTHS.findIndex(mn => mn.toLowerCase().startsWith(nameMatch[0].slice(0, 3)))
    if (idx >= 0) {
      const nums = (s.match(/\d+/g) || []).map(Number)
      const day = nums.find(n => n >= 1 && n <= 31)
      const year = nums.find(n => n >= 1000) ?? nums.find(n => n !== day && n <= 99)
      if (day === undefined) return null
      return build(year === undefined ? yearFor(idx + 1, day) : fullYear(year), idx + 1, day)
    }
    return null      // words we don't recognise: better to say nothing than to guess
  }

  // Kept as strings as well as numbers: "0803" is four digits meaning 08/03, but as a
  // number it's 803 and the leading zero — the thing that makes it unambiguous — is gone.
  const tokens = s.split(/[^0-9]+/).filter(Boolean)
  const parts = tokens.map(Number)
  if (parts.some(n => !Number.isFinite(n))) return null
  if (parts.length === 3) {
    const [a, bb, c] = parts
    if (tokens[0].length === 4) return build(a, bb, c)                    // 2026-07-30
    if (a > 12 && bb <= 12) return build(fullYear(c), bb, a)           // 30/07/2026
    return build(fullYear(c), a, bb)                                   // 07/30/2026
  }
  if (parts.length === 2) {
    const [a, bb] = parts
    if (a > 12 && bb <= 12) return build(yearFor(bb, a), bb, a)        // 30/7
    return build(yearFor(a, bb), a, bb)                               // 7/30
  }
  if (parts.length === 1) {
    const digits = tokens[0]
    // 8 digits is an unambiguous YYYYMMDD; 4 is MMDD; anything else is a bare day.
    if (digits.length === 8) {
      return build(+digits.slice(0, 4), +digits.slice(4, 6), +digits.slice(6))
    }
    if (digits.length === 4) {
      const m = +digits.slice(0, 2), d = +digits.slice(2)
      return build(yearFor(m, d), m, d)
    }
    // 6 digits is MMDDYY — the same order as the 4-digit form with a year on the end.
    if (digits.length === 6) {
      return build(fullYear(+digits.slice(4)), +digits.slice(0, 2), +digits.slice(2, 4))
    }
    if (parts[0] >= 1 && parts[0] <= 31) {
      const m = today.getMonth() + 1
      // A bare day means this month, or next month if it's already gone.
      const y = today.getDate() > parts[0] ? (m === 12 ? today.getFullYear() + 1 : today.getFullYear()) : today.getFullYear()
      const mm = today.getDate() > parts[0] ? (m === 12 ? 1 : m + 1) : m
      return build(y, mm, parts[0])
    }
  }
  return null
}

/** A typed time, read generously, as "HH:MM" in 24-hour form — or null if it can't be
 *  made sense of.
 *
 *  Accepts what people actually type: "11:55 pm", "1155", "23:45", "9a", "7 PM", "9:5".
 *  Bare digits are read right-to-left as minutes then hours, which is how a four-digit
 *  time reads anyway. With no am/pm given, an hour of 13 or more is already unambiguous;
 *  below that it keeps whichever half of the day is currently selected, so typing just the
 *  hour doesn't silently jump twelve hours.
 */
export function parseTypedTime(raw: string, currentlyPM: boolean): string | null {
  const s = (raw || '').trim().toLowerCase()
  if (!s) return null
  const pm = /(^|[^a-z])p\.?m?\.?$|\bpm\b/.test(s) ? true
    : /(^|[^a-z])a\.?m?\.?$|\bam\b/.test(s) ? false
    : null
  const digits = s.replace(/[^0-9]/g, '')
  if (!digits || digits.length > 4) return null

  let hour: number, min: number
  if (s.includes(':')) {
    const [hs, ms = '0'] = s.split(':')
    hour = parseInt(hs.replace(/[^0-9]/g, ''), 10)
    min = parseInt(ms.replace(/[^0-9]/g, '') || '0', 10)
  } else if (digits.length <= 2) {
    hour = parseInt(digits, 10)
    min = 0
  } else {
    hour = parseInt(digits.slice(0, digits.length - 2), 10)
    min = parseInt(digits.slice(-2), 10)
  }
  if (!Number.isFinite(hour) || !Number.isFinite(min)) return null
  if (min > 59) return null

  if (pm === null) {
    if (hour === 24) hour = 0
    if (hour > 23) return null
    // 1–12 with nothing said either way: stay in the half of the day already chosen.
    if (hour >= 1 && hour <= 12) {
      const h12 = hour === 12 ? 12 : hour
      hour = currentlyPM ? (h12 === 12 ? 12 : h12 + 12) : (h12 === 12 ? 0 : h12)
    }
  } else {
    if (hour < 1 || hour > 12) return null      // "13 pm" is not a time
    hour = pm ? (hour === 12 ? 12 : hour + 12) : (hour === 12 ? 0 : hour)
  }
  return `${String(hour).padStart(2, '0')}:${String(min).padStart(2, '0')}`
}
