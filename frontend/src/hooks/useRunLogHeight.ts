import { useState, useEffect } from 'react'

const STORAGE_KEY = 'otoy-runlog-height'
// 54px was measured exactly (one log line + padding + control bar) against
// Chromium/Playwright with zero slack — real Tauri/WebView2 rendered that
// same line a few px taller (font-metric/fallback differences between
// engines), clipping it. 62px adds an 8px buffer so minor cross-engine
// differences can't reintroduce the clipping.
export const RUNLOG_MIN_HEIGHT = 62
export const RUNLOG_MAX_HEIGHT = 520
// Default = the minimum, so a fresh app opens with Run Log collapsed to one
// line (Add Models already defaults to closed via its own useState(false)).

export function useRunLogHeight() {
  const [height, setHeight] = useState<number>(() => {
    const saved = Number(localStorage.getItem(STORAGE_KEY))
    return saved >= RUNLOG_MIN_HEIGHT && saved <= RUNLOG_MAX_HEIGHT ? saved : RUNLOG_MIN_HEIGHT
  })

  // Debounced: holding an arrow key walks this value in 10px steps, and a
  // synchronous localStorage write on each one is real work on the frame that has
  // to redraw the panel.
  useEffect(() => {
    const id = window.setTimeout(() => {
      try { localStorage.setItem(STORAGE_KEY, String(height)) } catch { /* private mode */ }
    }, 250)
    return () => window.clearTimeout(id)
  }, [height])

  return { height, setHeight }
}
