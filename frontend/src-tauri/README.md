# Tauri Desktop Shell

The native desktop shell for OTOY Automation — **this is the shell the app
ships with.** It replaced the old Electron shell in the v-next cleanup pass
(Electron has been removed). The window loads
`http://127.0.0.1:8765/_ui/index.html` from the local Python server, so the
React code needs zero shell-specific changes.

## Machine requirements

Building the shell needs the Rust toolchain (already set up on the primary dev
machine — `cargo`/`rustc` present under `%USERPROFILE%\.cargo\bin`):

1. Rust: <https://rustup.rs> (`rustup-init.exe`, default options)
2. "Desktop development with C++" via Visual Studio Build Tools
   (rustup's installer offers to do this for you)
3. WebView2 runtime — preinstalled on Windows 10/11, nothing to do

## Build & run (from the project root)

| Command | What it does |
| --- | --- |
| `build.bat` | Rebuild ONLY the React UI → `_ui\`. All you need for everyday UI edits — the shell loads `_ui` live, so just reload the window. |
| `build_shell.bat` | Rebuild the native shell exe (`tauri build --no-bundle`) + redeploy `_ui`. Needed only when the Rust shell here changes. |
| `run.bat` | Launch the built shell exe (starts `server.py`, shows the window). |
| `npm run dev:tauri` | Dev shell + Vite HMR (from `frontend/`). |
| `npm run build:tauri` | Full production NSIS installer under `src-tauri/target/release/bundle/`. |

## Architecture notes

- `src/main.rs`: find project root → spawn `py server.py --no-browser` if
  :8765 is down → wait for it → show the window snapped to the right half of
  the primary monitor. On window close it kills the server's whole process
  tree (`taskkill /PID <pid> /T /F`) — it tracks the `py` launcher PID, which
  stays the parent of the real `python.exe`, so `/T` reaps both. (This is the
  bug Electron's shell got wrong: it killed only the launcher handle and
  orphaned the server.)
- **Why the window loads a URL instead of the bundled `dist/`:** the webview
  intentionally loads the Python-served `_ui` URL rather than Tauri's bundled
  assets, because bundling would serve from a `tauri://` origin and break every
  relative `/api/...` fetch in the React hooks.
- **On `tauri.conf.json`'s `frontendDist` / `beforeBuildCommand`:** these look
  unused given the point above, but they are NOT removable — `tauri build`
  requires `frontendDist` to validate, and `beforeBuildCommand` (`npm run
  build`) is what produces the `dist/` it validates against. They're a build-
  time requirement; only the *runtime* window load bypasses `dist/` in favor of
  the live `_ui` URL. Leave them in place.
- Packaged-mode bundling IS done, and this bullet said the opposite for a
  month. The installer ships an embedded Python and the browsers alongside the
  app, and `main.rs` prefers that bundled interpreter (setting
  `PLAYWRIGHT_BROWSERS_PATH` to the bundled browsers) whenever it is present,
  falling back to the machine's own Python only in a dev checkout. It is not a
  Tauri sidecar via `bundle.externalBin` — that part is still true — but the
  conclusion drawn from it, that a teammate needs Python installed, was wrong
  and is the single fact somebody reads this file to learn.
