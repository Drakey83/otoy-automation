// OTOY Automation — Tauri desktop shell.
//
// Direct port of frontend/electron/main.cjs: the shell's only jobs are
//   1. find the project root (where server.py lives)
//   2. start the Python backend on :8765 if it isn't already running
//   3. wait until the server answers, then show the window
// The window itself just loads http://localhost:8765/_ui/index.html —
// identical to the Electron build, so the React code needs zero changes.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::Command;
use std::sync::Mutex;
use std::time::Duration;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::Manager;

const SERVER_PORT: u16 = 8765;
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// PID of the server process to kill on exit — tracked by PID rather than by
/// holding the spawned Child, because we launch via the `py` wrapper: Child
/// only represents py.exe itself, but py.exe immediately re-execs/spawns a
/// *separate* python.exe as its own child. Killing just py.exe's Child handle
/// left that python.exe (the actual server) running forever, orphaned and
/// still bound to :8765 — closing the window never actually closed the
/// server. `kill_process_tree` below kills py.exe AND every descendant.
/// Also populated when we find the server already running at startup (e.g.
/// left over from a previous crash/force-close), so THIS window's close
/// finally reaps it instead of leaking it indefinitely.
struct ServerProcess(Mutex<Option<u32>>);

/// Holds the tray icon so the frontend can update its hover tooltip with live
/// run progress (see `set_tray_tooltip`) while the window is hidden.
struct TrayHandle(Mutex<Option<tauri::tray::TrayIcon>>);

/// Path to the "minimize to tray" signal file the automation watches. Its
/// PRESENCE tells the running automation to send its OWN Chrome window to the
/// tray (minimize + drop its taskbar button); removing it restores that
/// window. Lives in the project root alongside server.py — the same folder the
/// automation reads it from (see TRAY_MINIMIZE_FLAG in otoy_automation.py).
fn tray_flag_path() -> PathBuf {
    find_project_root().join("tray_minimize.flag")
}

/// Build the tray hover tooltip for a background SCAN — discovery ("Update All
/// / New Models"), an environment switch, or a Popular & Favorites sync — from
/// scan_progress.json, e.g. "OTOY — Update All Models · 7/8 · Text to Audio:
/// deep-scanning Maya (40/76)…". Gated on the run flags so a stale progress file
/// left over from a finished scan never shows. Returns None when no scan is live.
fn scan_tooltip_text(root: &std::path::Path) -> Option<String> {
    // Only surface scan progress while a scan is actually running. Discovery AND
    // environment switches both raise discovery_running.flag; sync raises its own.
    let scanning =
        root.join("discovery_running.flag").exists() || root.join("sync_running.flag").exists();
    if !scanning {
        return None;
    }
    let txt = std::fs::read_to_string(root.join("scan_progress.json")).ok()?;
    let v: serde_json::Value = serde_json::from_str(&txt).ok()?;
    if v.get("done").and_then(|d| d.as_bool()).unwrap_or(false) {
        return None;
    }
    let label = v.get("label").and_then(|s| s.as_str()).unwrap_or("Scanning");
    let ci = v.get("category_index").and_then(|n| n.as_i64()).unwrap_or(0);
    let ct = v.get("category_total").and_then(|n| n.as_i64()).unwrap_or(0);
    let detail = v.get("detail").and_then(|s| s.as_str()).unwrap_or("");
    // Overall percent = whole categories finished + fraction through the current
    // one. The per-model position ("(40/76)") lives in the detail string, so pull
    // it out for a smooth number; if it isn't there yet, fall back to the coarse
    // category ratio. Kept short on purpose — just "OTOY — <label> · NN%".
    if ct > 0 {
        let within = parse_frac(detail).map(|(n, m)| (n / m).min(1.0)).unwrap_or(0.0);
        let done_cats = (ci as f64 - 1.0).max(0.0);
        let pct = (((done_cats + within) / ct as f64) * 100.0).clamp(0.0, 100.0);
        Some(format!("OTOY — {label} · {}%", pct.round() as i64))
    } else {
        Some(format!("OTOY — {label}…"))
    }
}

/// Extract the last "(n/m)" fraction from a progress detail line (e.g.
/// "Text to Image: deep-scanning Qwen (40/76)…" → (40, 76)). None if absent.
fn parse_frac(s: &str) -> Option<(f64, f64)> {
    let close = s.rfind(')')?;
    let open = s[..close].rfind('(')?;
    let (a, b) = s[open + 1..close].split_once('/')?;
    let n: f64 = a.trim().parse().ok()?;
    let m: f64 = b.trim().parse().ok()?;
    if m > 0.0 { Some((n, m)) } else { None }
}

/// What the run log looked like the last time the tooltip was built: its modified time, its
/// length, and the sentence that came out. Both halves of the key matter — a write that keeps
/// the length identical still moves the timestamp, and a filesystem with coarse timestamps can
/// give two different writes the same one.
static TOOLTIP_CACHE: std::sync::Mutex<Option<(std::time::SystemTime, u64, String)>> =
    std::sync::Mutex::new(None);

/// Build the tray hover tooltip from the live run log, e.g. "OTOY — 42% · 12/28
/// done" (or an edit-verification variant). If a background scan (discovery /
/// environment switch / sync) is running, its progress takes priority. Falls back
/// to the plain app name when nothing is in progress or the log can't be parsed.
///
/// THIS WAS THE APP'S WORST IDLE COST. The tray loop calls it every 400ms for the life of the
/// process, and it used to read and fully parse run_log.json every single time — two and a half
/// times a second, forever, whether or not a run was happening and whether or not anyone was
/// anywhere near the tray. That log holds one entry per model: about 3.4KB each, so a full
/// catalogue run is close to four megabytes. Parsing four megabytes of JSON 2.5 times a second
/// is roughly ten megabytes a second of pure waste, on a work laptop, to render a sentence that
/// changes at most once every few minutes and is only visible on hover.
///
/// Now it stats the file — which is what the loop can afford to do at that rate — and only
/// re-reads when the file has actually changed since last time. An idle app does no parsing at
/// all. The scan branch above is left uncached on purpose: it is guarded by two flag files that
/// exist only while a scan is running, so it costs two `exists()` calls in the common case and
/// its progress is genuinely expected to move on every tick.
fn tray_tooltip_text(root: &std::path::Path) -> String {
    if let Some(scan) = scan_tooltip_text(root) {
        return scan;
    }
    let log_path = root.join("run_log.json");

    // Stat first. If nothing has changed, the answer cannot have changed either.
    let stamp = std::fs::metadata(&log_path)
        .and_then(|m| Ok((m.modified()?, m.len())))
        .ok();
    if let Some((mtime, len)) = stamp {
        if let Ok(cache) = TOOLTIP_CACHE.lock() {
            if let Some((c_mtime, c_len, ref text)) = *cache {
                if c_mtime == mtime && c_len == len {
                    return text.clone();
                }
            }
        }
    }

    let text = tray_tooltip_from_log(&log_path);
    if let Some((mtime, len)) = stamp {
        if let Ok(mut cache) = TOOLTIP_CACHE.lock() {
            *cache = Some((mtime, len, text.clone()));
        }
    }
    text
}

/// The actual read-and-parse, split out so the caching above stays readable and so the
/// tooltip logic itself is unchanged from what it always was.
fn tray_tooltip_from_log(log_path: &std::path::Path) -> String {
    let default = "OTOY Automation".to_string();
    let txt = match std::fs::read_to_string(log_path) {
        Ok(t) => t,
        Err(_) => return default,
    };
    let v: serde_json::Value = match serde_json::from_str(&txt) {
        Ok(v) => v,
        Err(_) => return default,
    };
    let results = match v.get("results").and_then(|r| r.as_object()) {
        Some(r) => r,
        None => return default,
    };
    let total = results.len();
    if total == 0 {
        return default;
    }
    let done = results
        .values()
        .filter(|r| {
            matches!(
                r.get("status").and_then(|s| s.as_str()),
                Some("failed") | Some("success") | Some("success_pending")
            )
        })
        .count();
    let phase = v.get("phase").and_then(|p| p.as_str()).unwrap_or("");
    if phase == "edit_running" || phase == "edit_draining" {
        // Report the EDIT pass's OWN progress (edit_results), not the already-
        // finished main run — otherwise it'd read "10/10" the whole edit phase.
        let (edone, etotal) = match v.get("edit_results").and_then(|r| r.as_object()) {
            Some(m) => (
                m.values()
                    .filter(|r| {
                        matches!(
                            r.get("status").and_then(|s| s.as_str()),
                            Some("failed") | Some("success") | Some("success_pending")
                        )
                    })
                    .count(),
                m.len(),
            ),
            None => (0usize, 0usize),
        };
        let etotal = if etotal == 0 { total } else { etotal };
        let epct = if etotal > 0 { edone * 100 / etotal } else { 0 };
        return format!("OTOY — Edit verification · {epct}% · {edone}/{etotal} done");
    }
    let pct = done * 100 / total;
    // Name the phase explicitly so it's obvious which pass is running.
    let label = if phase == "draining" { "Confirming" } else { "Main run" };
    format!("OTOY — {label} · {pct}% · {done}/{total} done")
}

fn server_running() -> bool {
    let addr: SocketAddr = ([127, 0, 0, 1], SERVER_PORT).into();
    TcpStream::connect_timeout(&addr, Duration::from_millis(500)).is_ok()
}

/// Is an automation actually RUNNING behind the server that already holds the port?
///
/// This is the difference between a server worth replacing and one that must be left alone. A
/// server leaked by a force-closed session is serving stale engine code and should be replaced.
/// A server that a SCHEDULED run started is driving a live browser, and killing it would abort
/// that run mid-generation.
///
/// Asked over the server's own /api/status rather than inferred from the flag file, so it uses the
/// same answer the dashboard uses. Deliberately fails CLOSED: any doubt — no reply, a timeout, a
/// body we cannot parse — is treated as "a run may be live", because wrongly adopting a stale
/// server only costs a restart, while wrongly killing a live one destroys hours of work.
fn server_has_run_in_progress() -> bool {
    use std::io::{Read, Write};
    let addr: SocketAddr = ([127, 0, 0, 1], SERVER_PORT).into();
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(800)) else {
        return true;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(1500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(1500)));
    if stream
        .write_all(b"GET /api/status HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
        .is_err()
    {
        return true;
    }
    let mut body = String::new();
    if stream.read_to_string(&mut body).is_err() || body.is_empty() {
        return true;
    }
    // The long-running jobs all hold the same browser profile, so any of them counts.
    //
    // automation_draining matters as much as automation_running and was the omission that
    // made this dangerous: a run clears its "running" flag as soon as the last model is
    // submitted, then spends up to forty more minutes with a browser open confirming the
    // results. Asking only about "running" answered "nothing is happening" for that whole
    // window — so launching the app during it took the branch below and ended the process
    // tree of a run that was very much alive. The app was never closed; the run just died.
    for key in ["automation_running", "automation_draining", "discovery_running", "sync_running"] {
        let needle = format!("\"{key}\":");
        if let Some(at) = body.find(&needle) {
            let rest = body[at + needle.len()..].trim_start();
            if rest.starts_with("true") {
                return true;
            }
        } else {
            return true; // a reply we do not recognise — assume something is live
        }
    }
    false
}

/// Best-effort: find the PID listening on `port` via `netstat` (Windows only
/// — this app is Windows-only in practice, but the build stays portable).
fn find_pid_on_port(port: u16) -> Option<u32> {
    #[cfg(windows)]
    {
        let mut cmd = Command::new("netstat");
        cmd.args(["-ano", "-p", "TCP"]).creation_flags(CREATE_NO_WINDOW);
        let output = cmd.output().ok()?;
        let text = String::from_utf8_lossy(&output.stdout);
        let needle = format!(":{port} ");
        for line in text.lines() {
            if line.contains(&needle) && line.contains("LISTENING") {
                if let Some(pid) = line.split_whitespace().last().and_then(|s| s.parse().ok()) {
                    return Some(pid);
                }
            }
        }
        None
    }
    #[cfg(not(windows))]
    {
        let _ = port;
        None
    }
}

/// Kill `pid` and every process descended from it — not just `pid` itself —
/// so the py.exe launcher, the python.exe it spawns, and (if a run was mid-
/// flight) the automation subprocess and any browser it opened all go away
/// together.
fn kill_process_tree(pid: u32) {
    #[cfg(windows)]
    {
        let mut cmd = Command::new("taskkill");
        cmd.args(["/PID", &pid.to_string(), "/T", "/F"]).creation_flags(CREATE_NO_WINDOW);
        let _ = cmd.output();
    }
    #[cfg(not(windows))]
    {
        let _ = Command::new("kill").args(["-9", &pid.to_string()]).output();
    }
}

/// Dev builds: project root is two levels above src-tauri/ (frontend/src-tauri → root).
/// Packaged builds: walk up from the exe until server.py is found — same
/// strategy as Electron's findProjectRoot(), handles exe-in-subdirectory layouts.
fn find_project_root() -> PathBuf {
    #[cfg(debug_assertions)]
    {
        let dev_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
        if dev_root.join("server.py").exists() {
            return dev_root;
        }
    }
    let mut dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."));
    // FIX: was `0..4`, which only ever checks 4 directories (release, target,
    // src-tauri, frontend) and hops to a 5th (the actual project root)
    // without ever checking it — an off-by-one that always missed
    // server.py when running the raw exe straight out of target/release,
    // which is exactly how this app is normally launched during testing.
    // It silently fell back to "." and never started the server; this only
    // went unnoticed because a server left over from an earlier session was
    // usually still listening on :8765 already. 6 checks covers that depth
    // plus one extra level of margin (e.g. an installed-build subfolder).
    for _ in 0..6 {
        if dir.join("server.py").exists() {
            return dir;
        }
        match dir.parent() {
            Some(parent) => dir = parent.to_path_buf(),
            None => break,
        }
    }
    PathBuf::from(".")
}

fn start_python_server() -> Option<u32> {
    let root = find_project_root();
    let server_py = root.join("server.py");
    if !server_py.exists() {
        eprintln!("[shell] server.py not found under {:?} — window will show the error state", root);
        return None;
    }
    // Prefer a BUNDLED Python that ships next to server.py (self-contained
    // installer: root/python/python.exe + root/browsers/ for Playwright), so a
    // packaged build needs NOTHING pre-installed on the teammate's machine.
    // Fall back to the system launcher (`py`/`python3`) for dev runs from the
    // repo, so run.bat/dev is completely unaffected.
    let bundled = root
        .join("python")
        .join(if cfg!(windows) { "python.exe" } else { "bin/python3" });
    let mut cmd = if bundled.exists() {
        let mut c = Command::new(&bundled);
        c.env("PLAYWRIGHT_BROWSERS_PATH", root.join("browsers"));
        c.env("PYTHONHOME", root.join("python"));
        c.env(
            "PYTHONPATH",
            root.join("python").join("Lib").join("site-packages"),
        );
        // The packaged app is a windowed (GUI) build, but python.exe is a
        // console-subsystem binary — spawning it pops a stray terminal window.
        // CREATE_NO_WINDOW suppresses it. The server re-applies the same flag to
        // its OWN children (see server.py's subprocess.Popen patch), so no
        // console flashes from discovery/automation subprocesses either. The dev
        // path below (system `py`) is left untouched so its logs stay visible.
        #[cfg(windows)]
        c.creation_flags(CREATE_NO_WINDOW);
        c
    } else {
        let py = if cfg!(windows) { "py" } else { "python3" };
        let mut c = Command::new(py);
        // Hide the server's console window when launched from the packaged/exe
        // shell (this path runs when there's no bundled python next to the exe,
        // e.g. running target/release directly). The server logs to files, so it
        // needs no visible console; without this a bare cmd window sat open the
        // whole session. Dev runs that invoke server.py directly (run.bat) don't
        // go through here, so their logs stay visible.
        #[cfg(windows)]
        c.creation_flags(CREATE_NO_WINDOW);
        c
    };
    match cmd
        .arg(server_py)
        .arg("--no-browser")
        .current_dir(&root)
        .spawn()
    {
        Ok(child) => Some(child.id()),
        Err(e) => {
            eprintln!("[shell] failed to spawn python server: {e}");
            None
        }
    }
}

fn wait_for_server(max_wait: Duration) {
    let start = std::time::Instant::now();
    while start.elapsed() < max_wait {
        if server_running() {
            return;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    eprintln!("[shell] server did not answer within {max_wait:?} — showing window anyway");
}

/// Called from the frontend's "Run in Background" button — sends the window
/// to the tray instead of closing it (the Python server/automation keep
/// running either way; only the visible Tauri window disappears).
#[tauri::command]
fn hide_to_tray(window: tauri::WebviewWindow) {
    let _ = window.hide();
}

/// Where the interface asks for the taskbar button to be flashed. Written by the Python server,
/// consumed and deleted by the watcher thread below — the same route the tray flag takes, and
/// for the same reason: Tauri 2 blocks command calls from the http:// origin this UI loads over,
/// so a `#[tauri::command]` here would have no way to be called. Writing one and wiring the
/// frontend to invoke() it would have looked complete and done nothing at all.
fn attention_flag_path() -> PathBuf {
    find_project_root().join("flash_taskbar.flag")
}

/// "Minimize to tray" button: hide the dashboard window AND signal the running
/// automation to send its own Chrome window to the tray too (minimize + hide
/// its taskbar button), so both windows disappear together into the one tray
/// icon. Writing the flag is all we do for the Chrome side — the automation
/// process owns that window and does the actual minimize (see
/// _watch_tray_minimize in otoy_automation.py).
#[tauri::command]
fn minimize_all_to_tray(window: tauri::WebviewWindow) {
    let _ = std::fs::write(tray_flag_path(), b"1");
    let _ = window.hide();
}

/// Make sure our tray icon is actually ON the taskbar, not tucked away behind
/// the "^" chevron.
///
/// Reported as "it disappeared in the tray when I minimized it", and the tray
/// icon code was never at fault: Windows 11 files every tray icon it has ever
/// seen under HKCU\Control Panel\NotifyIconSettings, keyed by an id of its own
/// making, with an IsPromoted value deciding whether the icon sits on the
/// taskbar or in the hidden overflow flyout. **New icons default to 0 — hidden.**
/// So minimizing to the tray looked exactly like the app vanishing outright,
/// and every teammate installing this would have hit the same thing.
///
/// Two details this has to respect:
///   * The key name is generated by Windows, so the entry is found by matching
///     our own executable path — never by guessing a key.
///   * The entry does not exist until Windows has seen the icon at least once,
///     which is why this runs after the tray is built, and retries.
///
/// Writing the value alone only takes effect the next time the icon registers,
/// so the caller re-registers it (hide then show) once this reports a change —
/// otherwise the first launch after installing still looks broken.
///
/// This is a per-user display preference, so if someone deliberately hides the
/// icon later, this would put it back. That is the right trade: the icon is the
/// ONLY way back to a window that has been minimized to it, and an unreachable
/// window is a far worse outcome than an icon someone has to hide twice.
enum TrayVisibility {
    /// Windows hasn't filed our icon yet — worth asking again shortly.
    Unknown,
    /// Already on the taskbar; nothing to do.
    AlreadyShown,
    /// It was hidden in the overflow and has just been promoted.
    Promoted,
}

#[cfg(windows)]
fn promote_tray_icon() -> TrayVisibility {
    let exe = match std::env::current_exe() {
        Ok(p) => p.to_string_lossy().replace('\'', "''"),
        Err(_) => return TrayVisibility::Unknown,
    };
    // Three distinct answers, so the caller can stop as soon as it has one that
    // settles the matter instead of re-running this on a timer for no reason.
    let script = format!(
        "$r='HKCU:\\Control Panel\\NotifyIconSettings'; $found=$false; $fixed=$false; \
         if (Test-Path $r) {{ foreach ($k in Get-ChildItem $r) {{ \
           $p = Get-ItemProperty $k.PSPath; \
           if ($p.ExecutablePath -eq '{exe}') {{ $found=$true; \
             if ($p.IsPromoted -ne 1) {{ \
               Set-ItemProperty $k.PSPath -Name IsPromoted -Value 1 -Type DWord; \
               $fixed=$true }} }} }} }}; \
         Write-Output $(if ($fixed) {{'promoted'}} elseif ($found) {{'shown'}} else {{'unknown'}})"
    );
    let mut cmd = Command::new("powershell");
    cmd.args([
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-Command",
        &script,
    ]);
    cmd.creation_flags(CREATE_NO_WINDOW);
    match cmd.output() {
        Ok(out) => match String::from_utf8_lossy(&out.stdout).trim() {
            "promoted" => {
                eprintln!("[shell] tray icon was hidden in the Windows overflow — promoted it");
                TrayVisibility::Promoted
            }
            "shown" => TrayVisibility::AlreadyShown,
            _ => TrayVisibility::Unknown,
        },
        Err(e) => {
            eprintln!("[shell] could not check the tray icon's visibility: {e}");
            // Don't keep retrying something that failed to launch at all.
            TrayVisibility::AlreadyShown
        }
    }
}

#[cfg(not(windows))]
fn promote_tray_icon() -> TrayVisibility {
    TrayVisibility::AlreadyShown
}

/// Update the tray icon's hover tooltip (called by the frontend with live run
/// progress, e.g. "Running — 42% · 12/28"), so the user can see how far along a
/// run is just by hovering the tray icon while everything's minimized.
#[tauri::command]
fn set_tray_tooltip(state: tauri::State<TrayHandle>, text: String) {
    if let Some(tray) = state.0.lock().unwrap().as_ref() {
        let _ = tray.set_tooltip(Some(&text));
    }
}

fn show_main_window(app: &tauri::AppHandle) {
    // Removing the flag tells the automation to RESTORE its Chrome window (and
    // put its taskbar button back). This is the guaranteed escape hatch — the
    // tray Restore/left-click always brings both windows back, even if the
    // Chrome-side minimize misbehaved.
    let _ = std::fs::remove_file(tray_flag_path());
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

fn main() {
    // Force the dashboard's WebView2 onto the GPU. Without this, WebView2 can
    // silently fall back to SOFTWARE rendering (a blocklisted GPU / driver, or
    // no explicit opt-in), which composites every frame on the CPU — that's the
    // low-fps "jitter" in the floating cards no CSS could fix. These flags make
    // it use the GPU (ignoring the driver blocklist) and rasterize there.
    // WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS is read by WebView2 at startup, so it
    // MUST be set before the webview is created (here, top of main()).
    // GPU flags keep compositing off the CPU (proper hardware acceleration).
    // NOTE: --disable-frame-rate-limit was removed on purpose. It uncapped the
    // compositor to render as fast as the GPU could, which — with the always-on
    // ambient animations (the blurred aurora blobs + card float) — kept the GPU
    // working flat-out even at idle and spun the fans up. Normal vsync-capped
    // (~60fps) rendering is already smooth (the real smoothness win was memoizing
    // the cards, not uncapping), so we leave the cap in place and stay cool.
    std::env::set_var(
        "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
        "--ignore-gpu-blocklist --enable-gpu-rasterization --enable-zero-copy",
    );
    tauri::Builder::default()
        .manage(ServerProcess(Mutex::new(None)))
        .manage(TrayHandle(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![hide_to_tray, minimize_all_to_tray, set_tray_tooltip])
        .setup(|app| {
            // Tray icon: left-click restores the window (standard Windows
            // convention — right-click already surfaces the menu natively,
            // no separate handling needed for that). Reuses the app's own
            // bundled icon rather than shipping a second image — the
            // progress-ring frames (planned follow-up) will swap this out
            // via TrayIcon::set_icon() while a run is active.
            let restore_item = MenuItem::with_id(app, "restore", "Restore", true, None::<&str>)?;
            let quit_item = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let tray_menu = Menu::with_items(app, &[&restore_item, &quit_item])?;

            let tray = TrayIconBuilder::new()
                .icon(app.default_window_icon().unwrap().clone())
                .tooltip("OTOY Automation")
                .menu(&tray_menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "restore" => show_main_window(app),
                    "quit" => {
                        // Kill the Python server (+ its whole descendant tree)
                        // BEFORE exiting. app.exit(0) does not reliably fire
                        // WindowEvent::Destroyed, so without this the server (and
                        // any running automation/Chromium) was orphaned on a
                        // tray-Quit — the leak that left processes running.
                        if let Some(state) = app.try_state::<ServerProcess>() {
                            if let Some(pid) = state.0.lock().unwrap().take() {
                                kill_process_tree(pid);
                            }
                        }
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                        show_main_window(tray.app_handle());
                    }
                })
                .build(app)?;
            // Keep the tray handle so the watcher thread below can update the
            // hover tooltip with live run progress while the window is hidden.
            if let Some(state) = app.try_state::<TrayHandle>() {
                *state.0.lock().unwrap() = Some(tray);
            }

            // Drag the tray icon out of the Windows overflow flyout if that's where
            // it landed — see promote_tray_icon. Off the main thread and on a short
            // retry, because on a first-ever launch Windows has not filed the icon
            // yet at the moment it is created, and there is nothing to promote until
            // it has. Re-registering the icon (hide, then show) is what makes the
            // change land in THIS session rather than only the next one.
            {
                let handle = app.handle().clone();
                std::thread::spawn(move || {
                    for _ in 0..6 {
                        match promote_tray_icon() {
                            TrayVisibility::Promoted => {
                                if let Some(state) = handle.try_state::<TrayHandle>() {
                                    if let Some(tray) = state.0.lock().unwrap().as_ref() {
                                        let _ = tray.set_visible(false);
                                        std::thread::sleep(Duration::from_millis(150));
                                        let _ = tray.set_visible(true);
                                    }
                                }
                                return;
                            }
                            TrayVisibility::AlreadyShown => return,
                            TrayVisibility::Unknown => {
                                std::thread::sleep(Duration::from_millis(700))
                            }
                        }
                    }
                });
            }

            // Watch the tray-minimize signal file (dropped by the server when the
            // sidebar's "Minimize to Tray" button is pressed — we route through
            // the server because Tauri 2 blocks command calls from the http://
            // origin the UI loads over). While the file exists, keep the
            // dashboard window hidden; when it's removed (tray click / Restore),
            // bring it back. Also refreshes the tray tooltip with run progress
            // every tick so hovering the tray icon shows how far along a run is.
            {
                let handle = app.handle().clone();
                std::thread::spawn(move || {
                    let root = find_project_root();
                    let flag = root.join("tray_minimize.flag");
                    // A fresh launch must never start hidden — UNLESS a run is in progress,
                    // which now happens because a SCHEDULED run starts this app itself.
                    //
                    // The old rule cleared this flag unconditionally, and that made the
                    // scheduled case impossible: the runner writes the flag, starts us, and we
                    // deleted the very thing that keeps the window in the tray. The automation
                    // reads the same flag as its browser appears, so by then it was gone too —
                    // one deleted file put BOTH windows on screen of a machine nobody is at.
                    //
                    // Distinguishing the two cases is exactly what server_has_run_in_progress
                    // answers, and it fails closed (any doubt counts as "a run is live"), so the
                    // worst case is starting in the tray when we could have shown the window —
                    // recoverable with one click, unlike an unattended machine lighting up.
                    if server_has_run_in_progress() {
                        if let Some(win) = handle.get_webview_window("main") {
                            let _ = win.hide();
                        }
                    } else {
                        let _ = std::fs::remove_file(&flag);
                    }
                    let attention = attention_flag_path();
                    let _ = std::fs::remove_file(&attention);   // never flash for a stale request
                    let mut we_hid = false;
                    let mut last_tip: Option<String> = None;
                    loop {
                        std::thread::sleep(Duration::from_millis(400));

                        // A RUN HAS FINISHED AND NOBODY IS LOOKING AT THIS WINDOW.
                        //
                        // Reported as "why isn't the run giving me the success pop up?" — and it
                        // had. The app's own record showed it announced the run at the exact
                        // minute that run ended, and the dialog was still sitting open waiting to
                        // be dismissed, drawn inside a window behind a maximised browser on
                        // another monitor. A run takes an hour; going and doing something else is
                        // the entire point, so a completion notice that only exists inside an
                        // unfocused window is useless exactly when it matters. Nothing in the app
                        // asked Windows for attention in any form — no toast, no balloon, no
                        // flash.
                        //
                        // DELIBERATELY NOT set_focus(). Stealing focus takes the keyboard away
                        // mid-sentence from whatever you are doing, and Windows refuses the
                        // request from an unfocused process much of the time anyway — rude and
                        // unreliable together. Informational is the standard "something happened
                        // here": the taskbar button lights up and stays lit until the window is
                        // next activated, which is precisely the semantics a finished run wants.
                        if attention.exists() {
                            let _ = std::fs::remove_file(&attention);
                            if let Some(win) = handle.get_webview_window("main") {
                                let _ = win.request_user_attention(
                                    Some(tauri::UserAttentionType::Informational));
                            }
                        }

                        let want_hidden = flag.exists();
                        if let Some(win) = handle.get_webview_window("main") {
                            // Hide on what the window IS, not on what this loop remembers
                            // doing. Trusting its own bookkeeping is what let a single stray
                            // show() elsewhere disable the tray for the rest of the session:
                            // the loop believed the window was already hidden, so it never
                            // acted again and "Minimize to Tray" became a no-op. Asking the
                            // window cannot drift from reality.
                            //
                            // The SHOW direction still checks we_hid on purpose: "Run in
                            // Background" hides the window WITHOUT writing the flag, and
                            // showing on visibility alone would immediately undo it.
                            let visible = win.is_visible().unwrap_or(true);
                            if want_hidden && visible {
                                let _ = win.hide();
                                we_hid = true;
                            } else if !want_hidden && we_hid {
                                let _ = win.unminimize();
                                let _ = win.show();
                                let _ = win.set_focus();
                                we_hid = false;
                            }
                        }
                        // ONLY WHEN THE WORDS CHANGED. The cache above stops the run log being
                        // re-parsed, but this told Windows to update the tray icon 2.5 times a
                        // second regardless — a shell notification per tick, for the life of the
                        // process, to set the same string it already had. The tooltip changes
                        // when a model finishes, which is minutes apart.
                        let tip = tray_tooltip_text(&root);
                        if last_tip.as_deref() != Some(tip.as_str()) {
                            if let Some(state) = handle.try_state::<TrayHandle>() {
                                if let Some(tray) = state.0.lock().unwrap().as_ref() {
                                    let _ = tray.set_tooltip(Some(&tip));
                                }
                            }
                            last_tip = Some(tip);
                        }
                    }
                });
            }

            let handle = app.handle().clone();
            // Server startup off the main thread so window creation isn't blocked.
            std::thread::spawn(move || {
                // DID WE HAVE TO START ONE? Only then can the window's first load have raced the
                // server, and only then is the reload below worth its cost — a second full fetch,
                // parse, mount and paint of the whole dashboard, behind a window that is still
                // hidden, so the user is looking at nothing for the duration.
                let mut started_the_server = false;
                if !server_running() {
                    started_the_server = true;
                    let pid = start_python_server();
                    if let Some(state) = handle.try_state::<ServerProcess>() {
                        *state.0.lock().unwrap() = pid;
                    }
                    wait_for_server(Duration::from_secs(15));
                } else if let Some(pid) = find_pid_on_port(SERVER_PORT) {
                    // A server is already up. Adopting it unconditionally used to mean launching
                    // the app could hand you a window backed by a PREVIOUS session's engine code —
                    // the interface looked current (it is served from freshly built files) while
                    // the automation behind it was whatever was on disk when that old process
                    // started. Nothing on screen said so, which is the worst kind of stale.
                    //
                    // So: replace it when it is merely leaked, adopt it when work is genuinely
                    // in flight. Either way this window owns the process afterwards, so closing
                    // the window still cleans it up.
                    if server_has_run_in_progress() {
                        if let Some(state) = handle.try_state::<ServerProcess>() {
                            *state.0.lock().unwrap() = Some(pid);
                        }
                    } else {
                        kill_process_tree(pid);
                        // Give the port a moment to actually free before rebinding it.
                        for _ in 0..20 {
                            if !server_running() {
                                break;
                            }
                            std::thread::sleep(Duration::from_millis(100));
                        }
                        let fresh = start_python_server();
                        started_the_server = true;      // replaced a leaked one — same race
                        if let Some(state) = handle.try_state::<ServerProcess>() {
                            *state.0.lock().unwrap() = fresh;
                        }
                        wait_for_server(Duration::from_secs(15));
                    }
                }
                if let Some(win) = handle.get_webview_window("main") {
                    // Snap to the RIGHT HALF of the primary monitor's work area
                    // (full height, half width), matching Electron's createWindow
                    // exactly — computed from the live monitor size, so it works
                    // at any resolution. The automation browser takes the left half.
                    if let Ok(Some(monitor)) = handle.primary_monitor() {
                        let wa = monitor.work_area();
                        let half_w = wa.size.width / 2;
                        let x = wa.position.x + half_w as i32;
                        let y = wa.position.y;
                        let _ = win.set_position(tauri::PhysicalPosition::new(x, y));
                        let _ = win.set_size(tauri::PhysicalSize::new(half_w, wa.size.height));
                        // set_size sets the INNER (content) size, but the work-area
                        // budget must cover the OUTER frame (title bar + borders) —
                        // without this the window runs ~40px too tall and hides
                        // behind the taskbar. Measure the decoration delta from the
                        // first sizing, then shrink to make outer == work area.
                        if let (Ok(outer), Ok(inner)) = (win.outer_size(), win.inner_size()) {
                            let dw = outer.width.saturating_sub(inner.width);
                            let dh = outer.height.saturating_sub(inner.height);
                            if dw > 0 || dh > 0 {
                                let _ = win.set_size(tauri::PhysicalSize::new(
                                    half_w.saturating_sub(dw),
                                    wa.size.height.saturating_sub(dh),
                                ));
                            }
                        }
                    }
                    // Reload after the server is confirmed up (the first load may
                    // have raced it), then reveal — UNLESS we are meant to be in the tray.
                    //
                    // Revealing unconditionally here is what put a scheduled run's window on
                    // screen of a machine nobody is at. This thread waits up to 15s for the
                    // server, so it lands LONG after the tray watcher has hidden the window,
                    // and simply undid it. Worse, the watcher had already recorded that it
                    // had hidden the window, so it never hid it again — which is also why
                    // pressing "Minimize to Tray" afterwards did nothing at all. One stray
                    // show() disabled the tray for the rest of the session.
                    // ONLY WHEN THE FIRST LOAD COULD HAVE FAILED. Unconditionally, this made
                    // every launch load the interface twice — the second one arriving while the
                    // window was still hidden, so the whole cost was paid before anything
                    // appeared. When we adopted a server that was already answering, the first
                    // load cannot have raced it and there is nothing to redo.
                    if started_the_server {
                        let _ = win.eval("window.location.reload()");
                    }
                    if tray_flag_path().exists() {
                        let _ = win.hide();
                    } else {
                        let _ = win.show();
                        let _ = win.set_focus();
                    }
                }
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            // Mirror Electron's window-all-closed: kill the server we spawned
            // (or adopted), PID and its whole descendant tree — see
            // kill_process_tree's doc comment for why a plain Child::kill()
            // isn't enough here.
            if let tauri::WindowEvent::Destroyed = event {
                let handle = window.app_handle();
                if let Some(state) = handle.try_state::<ServerProcess>() {
                    if let Some(pid) = state.0.lock().unwrap().take() {
                        kill_process_tree(pid);
                    }
                }
                // Fully quit when the window is CLOSED. With a tray icon present,
                // the app would otherwise keep running (invisible, in the tray)
                // after the window closed — leaving the process, its GPU/fan load,
                // and the exe file-lock all alive (exactly the "closed it but it
                // was still running" symptom). The dedicated "Minimize to Tray"
                // button (hide_to_tray) is the intended keep-running-hidden path;
                // closing the window should actually exit.
                handle.exit(0);
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

#[cfg(test)]
mod tray_tooltip_tests {
    use super::*;
    use std::io::Write;
    use std::time::Instant;

    /// A run log the size of a real full-catalogue run: one entry per model in the catalogue.
    fn write_realistic_log(path: &std::path::Path, models: usize) {
        let mut results = serde_json::Map::new();
        for i in 0..models {
            results.insert(
                format!("Some Model Number {i} [T2V]"),
                serde_json::json!({
                    "status": if i % 9 == 0 { "failed" } else { "success" },
                    "error": "",
                    "queue_id": format!("00000000-0000-0000-0000-{i:012}"),
                    "result_url": format!("https://example.invalid/generations/{i}/output.mp4"),
                    "started": "2026-08-14T09:00:00", "ended": "2026-08-14T09:03:00",
                    "prompt": "a long descriptive prompt of the sort these models are given, \
                               repeated at roughly the length the real ones run to so the file \
                               size per entry is representative rather than optimistic",
                    "thumbnail": "data:image/jpeg;base64,".to_string() + &"A".repeat(1800),
                }),
            );
        }
        let doc = serde_json::json!({ "phase": "running", "results": results });
        let mut f = std::fs::File::create(path).unwrap();
        f.write_all(serde_json::to_string(&doc).unwrap().as_bytes()).unwrap();
    }

    /// THE TRAY LOOP CALLS THIS 2.5 TIMES A SECOND FOR THE LIFE OF THE PROCESS. What it costs
    /// when nothing has changed is therefore the app's idle floor, and it used to be a full read
    /// and parse of a multi-megabyte file. This asserts the cached path is not merely faster but
    /// in a different class — if somebody removes the cache, the ratio collapses and this fails.
    #[test]
    fn an_unchanged_log_is_not_reparsed() {
        let dir = std::env::temp_dir().join("otoy_tooltip_bench");
        std::fs::create_dir_all(&dir).unwrap();
        let log = dir.join("run_log.json");
        write_realistic_log(&log, 1147);
        let size_mb = std::fs::metadata(&log).unwrap().len() as f64 / 1_048_576.0;

        // Warm the cache, then time the steady state — which is what an idle app actually does.
        let _ = tray_tooltip_text(&dir);
        let reps = 250;   // 100 seconds of real tray ticks

        let t = Instant::now();
        for _ in 0..reps { std::hint::black_box(tray_tooltip_text(&dir)); }
        let cached = t.elapsed();

        let t = Instant::now();
        for _ in 0..reps { std::hint::black_box(tray_tooltip_from_log(&log)); }
        let uncached = t.elapsed();

        println!(
            "  log {size_mb:.1}MB · {reps} ticks (100s of idling)\n  \
             before {uncached:?}  after {cached:?}  ({:.0}x)",
            uncached.as_secs_f64() / cached.as_secs_f64().max(1e-9),
        );
        assert!(
            cached.as_secs_f64() * 20.0 < uncached.as_secs_f64(),
            "the cache should make an unchanged log at least 20x cheaper; \
             got {cached:?} vs {uncached:?}"
        );

        // AND IT MUST STILL BE CORRECT: a changed log has to produce a changed answer, or the
        // cache has traded a real cost for a wrong tooltip.
        let before = tray_tooltip_text(&dir);
        std::thread::sleep(std::time::Duration::from_millis(20));
        write_realistic_log(&log, 40);
        let after = tray_tooltip_text(&dir);
        assert_ne!(before, after, "the tooltip must follow the log when the log changes");
        let _ = std::fs::remove_dir_all(&dir);
    }
}
