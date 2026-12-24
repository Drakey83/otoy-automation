import { useState, useEffect } from 'react'

export type ClockFormat = '12' | '24'

const STORAGE_KEY = 'otoy-clock-format'

// The wall clock already shows each viewer's own local time for free (Date
// objects render in the browser's system timezone) — the only thing that
// varies by location is whether 12h or 24h is the locale's own convention
// (e.g. New Zealand defaults 12h, most of continental Europe defaults 24h).
// Ask Intl what the browser's locale would pick, rather than hardcoding one.
function detectDefaultFormat(): ClockFormat {
  try {
    const resolved = new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).resolvedOptions()
    return resolved.hour12 ? '12' : '24'
  } catch {
    return '24'
  }
}

export function useClockFormat() {
  const [format, setFormat] = useState<ClockFormat>(() => {
    const saved = localStorage.getItem(STORAGE_KEY)
    return saved === '12' || saved === '24' ? saved : detectDefaultFormat()
  })

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, format)
  }, [format])

  const toggle = () => setFormat(f => (f === '12' ? '24' : '12'))

  return { format, toggle }
}
