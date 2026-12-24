// Thin, SAFE bridge to the desktop shell's Tauri commands.
//
// The app runs in two places: inside the Tauri desktop shell (where these
// commands exist) and, during dev, in a plain browser (where they don't). Every
// call here degrades to a harmless no-op when the Tauri bridge isn't present, so
// UI that uses it never throws in a normal browser tab.
//
// `withGlobalTauri: true` (tauri.conf.json) injects window.__TAURI__; we also
// check __TAURI_INTERNALS__ as a fallback across Tauri 2 point releases.

type InvokeFn = (cmd: string, args?: Record<string, unknown>) => Promise<unknown>

function getInvoke(): InvokeFn | undefined {
  const w = window as unknown as {
    __TAURI__?: { core?: { invoke?: InvokeFn } }
    __TAURI_INTERNALS__?: { invoke?: InvokeFn }
  }
  return w.__TAURI__?.core?.invoke ?? w.__TAURI_INTERNALS__?.invoke
}

/** True when running inside the Tauri desktop shell (so shell-only UI like the
 *  "Minimize to tray" button can hide itself in a plain browser). */
export function isTauri(): boolean {
  return typeof getInvoke() === 'function'
}
