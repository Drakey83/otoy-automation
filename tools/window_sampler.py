"""Sample every visible browser window twice a second and log when one appears/disappears.

Built to answer one question that reading the code could not: a second browser window opens
and closes repeatedly during a run, and nothing in the codebase obviously launches it. This
records the fact rather than reasoning about it — pid, title, position, size, and which
profile the owning process is running, so the culprit identifies itself.

Read-only. Writes test-results/window_events.log.
"""
import ctypes, os, subprocess, sys, time
from ctypes import wintypes

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "window_events.log")
u32 = ctypes.windll.user32
u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.IsWindowVisible.argtypes = [wintypes.HWND]
u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

_cmdline_cache = {}


def cmdline(pid):
    """The owning process's command line, cached — used to tell WHICH browser this is."""
    if pid in _cmdline_cache:
        return _cmdline_cache[pid]
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine"],
            capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        cl = (out.stdout or "").strip()
    except Exception:
        cl = "?"
    _cmdline_cache[pid] = cl
    return cl


def which(cl):
    low = cl.lower()
    if "browser_profile_discovery" in low: return "discovery-profile"
    if "browser_profile_costsync" in low:  return "costsync-profile"
    if "browser_profile_tests" in low:     return "tests-profile"
    if "browser_profile" in low:           return "AUTOMATION-profile"
    if ".dashboard_profile" in low:        return "server-dashboard-browser"
    if "--type=" in low:                   return "chrome-helper"
    if "user data" in low:                 return "user's-own-chrome"
    return "unknown"


def snapshot():
    found = {}

    def cb(hwnd, _):
        if not u32.IsWindowVisible(hwnd):
            return True
        cls = ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(hwnd, cls, 64)
        if cls.value != "Chrome_WidgetWin_1":
            return True
        r = wintypes.RECT()
        u32.GetWindowRect(hwnd, ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        if w < 120 or h < 120:
            return True
        t = ctypes.create_unicode_buffer(300)
        u32.GetWindowTextW(hwnd, t, 300)
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found[int(hwnd)] = {
            "pid": pid.value, "title": t.value[:70],
            "pos": f"{r.left},{r.top}", "size": f"{w}x{h}",
        }
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    u32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 900
    log = open(OUT, "w", encoding="utf-8", buffering=1)
    log.write(f"# sampling visible browser windows every 0.5s for {secs:.0f}s\n")
    prev = {}
    end = time.time() + secs
    while time.time() < end:
        now = snapshot()
        for h, info in now.items():
            if h not in prev:
                cl = cmdline(info["pid"])
                log.write(f"{time.strftime('%H:%M:%S')} OPENED  hwnd={h} pid={info['pid']} "
                          f"[{which(cl)}] {info['pos']} {info['size']} "
                          f"title={info['title']!r}\n")
                log.write(f"           cmdline: {cl[:300]}\n")
        for h, info in prev.items():
            if h not in now:
                log.write(f"{time.strftime('%H:%M:%S')} CLOSED  hwnd={h} pid={info['pid']} "
                          f"title={info['title']!r}\n")
        prev = now
        time.sleep(0.5)
    log.write("# done\n")
    log.close()


main()
