import { useState, useEffect } from 'react'
import { isAppHidden, onAppVisibilityChange } from '../utils/appHidden'

// Per-DEVICE animations preference (localStorage, like the theme — NOT synced,
// since a weak machine should be able to turn effects off without affecting a
// powerful one). When off, sets data-no-anim on <html>; index.css then stops
// every animation/transition and drops the blurred "aurora" background blobs,
// which are the heaviest thing for a low-end GPU. Default: on.
const STORAGE_KEY = 'otoy-animations'

export function useAnimations() {
  const [animationsEnabled, setEnabled] = useState<boolean>(
    () => localStorage.getItem(STORAGE_KEY) !== 'off',
  )

  useEffect(() => {
    if (animationsEnabled) document.documentElement.removeAttribute('data-no-anim')
    else document.documentElement.setAttribute('data-no-anim', 'true')
    localStorage.setItem(STORAGE_KEY, animationsEnabled ? 'on' : 'off')
  }, [animationsEnabled])

  const toggleAnimations = () => setEnabled(e => !e)

  // Hold every ambient animation while the window ISN'T BEING LOOKED AT.
  //
  // Invisible by definition — there is nothing on screen to look at — and this app spends long
  // stretches minimised to the tray during a run, where it was otherwise animating eighteen cards
  // and two drifting glows to nobody, for the entire length of an overnight run. Driven by a
  // separate attribute from the user's own preference, so it can never fight the toggle or leave
  // it stuck: when the window comes back, this attribute simply goes away.
  // ASKED OF appHidden, NOT `document.hidden`, and this is the one of the three where it costs
  // the most. The window is hidden by the shell calling Win32 ShowWindow(SW_HIDE); WebView2's
  // visibilityState follows the controller rather than the window, so the signal this effect
  // waited for may never arrive — leaving eighteen animating cards and two drifting glows
  // compositing all night to a window that is not on screen, which is exactly the cost the
  // comment above describes and believed it had already avoided.
  useEffect(() => {
    const apply = () => {
      if (isAppHidden()) document.documentElement.setAttribute('data-window-hidden', 'true')
      else document.documentElement.removeAttribute('data-window-hidden')
    }
    apply()
    const unsubscribe = onAppVisibilityChange(apply)
    return () => {
      unsubscribe()
      document.documentElement.removeAttribute('data-window-hidden')
    }
  }, [])

  return { animationsEnabled, toggleAnimations }
}
