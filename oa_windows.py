"""Windows window management: finding our own browser, the tray, and where it sits.

Nine hundred lines of win32 that have nothing to do with driving a web form. Finding which
Chrome window belongs to this run and not to the user's own browser, sending it to the tray
without a taskbar button, dragging a window back on screen when it was parked off it, keeping
the login prompt up until the login is actually cached, and putting the automation on the left
half of whichever monitor is primary.

It reads as a separate concern because it IS one: everything here talks to the operating
system, and the only thing it knows about the automation is which process tree is ours.

WHAT LIVES HERE AND WHY IT ALL HAS TO. Three pieces of state belong to this file and are read
only from inside it — the handle of whichever window was last hidden, whether a login is being
waited for, and the off-screen X coordinate. That is not incidental. Python's `global` binds
inside the module that DEFINES the name, so a writer here and a reader in the engine would be
two different variables, both working, both tested, one of them stale. See
tests/test_binding_cohesion.py, which enforces exactly that and is why this cut was safe.

The dependency arrow points AWAY from the engine: this file imports oa_ledger and nothing
else of ours. It must never import otoy_automation — that cycle is the thing the gate above
refuses.
"""
import asyncio
import json
import os as _os
import sys as _sys
import time

import environment_config as _env_cfg
from oa_ledger import _ledger

# Signal file written by the desktop shell's "Minimize to tray" button. Its PRESENCE means
# "send the automation's own Chrome window to the tray" — minimize, and drop its taskbar
# button; its ABSENCE means "restore it". The shell owns writing and removing it; the
# automation only watches it, see _watch_tray_minimize. A plain flag file keeps the two
# processes decoupled.
#
# Defined HERE rather than in the engine because every reader of it is in this file. The
# engine re-exports it, so anything already reading otoy_automation.TRAY_MINIMIZE_FLAG — the
# scanners do — is unaffected.
TRAY_MINIMIZE_FLAG = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                   "tray_minimize.flag")


# Handle of whichever automation window was last hidden to the tray. Set by BOTH
# tray-hide paths — the watcher AND the run-started-in-tray hide in
# _apply_window_position — and read by the watcher's Restore. Restore needs this
# because a minimized window sits off-screen at (-32000) and can't be re-found at
# (0,0), so a fresh search returns nothing.
_TRAY_HIDDEN_HWND = None


def _remember_tray_hidden(hwnd):
    """Record (or clear, with None) the window last hidden to the tray."""
    global _TRAY_HIDDEN_HWND
    _TRAY_HIDDEN_HWND = hwnd


# WHICH CHROME PROCESSES HOLD A PROFILE, remembered for a few seconds.
#
# The lookup below spawns PowerShell and asks Windows about every process on the machine. That is
# fine once; it was being done up to 2.5 times a second for the length of a run, because the tray
# watcher asked on every tick and the answer while hidden is always empty — and an empty answer is
# exactly the one the old code treated as "ask again immediately".
#
# So the EMPTY answer is cached too. Chrome processes holding a profile change a handful of times
# in a run (launch, relaunch after a crash, the edit round's second browser), which a few seconds
# of staleness cannot miss in any way that matters: the caller re-searches on the next tick.
_PROFILE_PIDS_CACHE = {}          # profile_name -> (asked_at, pids)
_PROFILE_PIDS_TTL_S = 20.0
# HOW OFTEN THE TRAY LOOP LOOKS FOR A WINDOW IT MAY OWE A RESTORE while nothing suggests one
# (B39, 2026-09-10). The look is a full process-table snapshot plus every top-level window, and
# it ran on every 0.4 s tick for the length of a run and its 40-minute drain. It still asks the
# OS rather than trusting bookkeeping - just not 150 times a minute: at once when the tray flag
# disappears or a window is known hidden, and otherwise every twelfth tick, about five seconds.
_RESTORE_EVERY_N_TICKS = 12


def _win_pids_holding_profile(profile_name="browser_profile", max_age_s=_PROFILE_PIDS_TTL_S):
    """PIDs of Chrome processes running against a given browser profile (Windows only).

    An exact identification of our own browser, used when recognising it by process
    descent or screen position fails. Matching on the profile directory cannot pick up
    the user's own Chrome, which runs a different profile.

    profile_name is a PARAMETER because the scan scripts do not use the run's profile —
    discovery and sync each open their own browser on browser_profile_discovery, which is a
    separate directory precisely so it can sit on screen at the same time as a run's. With
    this hard-coded to the run's profile, a scan asking "which window is mine?" was handed
    the RUN's window instead, and hid the wrong browser or nothing at all.
    """
    if _sys.platform != 'win32':
        return set()
    _hit = _PROFILE_PIDS_CACHE.get(profile_name)
    if _hit and (time.time() - _hit[0]) < max_age_s:
        return _hit[1]
    try:
        import subprocess as _sp
        target = _os.path.normcase(_os.path.join(
            _os.path.dirname(_os.path.abspath(__file__)), profile_name))
        out = _sp.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
             "ForEach-Object { $_.ProcessId.ToString() + '|' + $_.CommandLine }"],
            capture_output=True, text=True, timeout=25,
            creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
        pids = set()
        for line in (out.stdout or "").splitlines():
            pid, _, cmd = line.partition("|")
            if cmd and target in _os.path.normcase(cmd):
                try:
                    pids.add(int(pid.strip()))
                except ValueError:
                    pass
        _PROFILE_PIDS_CACHE[profile_name] = (time.time(), pids)
        return pids
    except Exception:
        # A failure is cached briefly too. Without this, anything that makes the query fail —
        # PowerShell missing, a timeout, a locked-down machine — turns into a spawn every tick.
        _PROFILE_PIDS_CACHE[profile_name] = (time.time(), set())
        return set()


def _win_our_descendant_pids():
    """Every process descended from THIS one (Windows only).

    Used to recognise our own browser windows by process rather than by where they
    happen to sit on screen. Playwright launches the browser as a child of this
    process, so its windows always belong to a descendant PID — true no matter which
    monitor it lands on, whether the user has moved it, or how many other Chrome
    windows are open. Returns an empty set on any failure, so callers fall back.
    """
    if _sys.platform != 'win32':
        return set()
    try:
        import ctypes as _ct
        from ctypes import wintypes as _wt

        TH32CS_SNAPPROCESS = 0x00000002

        class PROCESSENTRY32(_ct.Structure):
            _fields_ = [
                ("dwSize", _wt.DWORD), ("cntUsage", _wt.DWORD),
                ("th32ProcessID", _wt.DWORD), ("th32DefaultHeapID", _ct.c_void_p),
                ("th32ModuleID", _wt.DWORD), ("cntThreads", _wt.DWORD),
                ("th32ParentProcessID", _wt.DWORD), ("pcPriClassBase", _ct.c_long),
                ("dwFlags", _wt.DWORD), ("szExeFile", _ct.c_char * 260),
            ]

        k32 = _ct.windll.kernel32
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == -1:
            return set()
        parent = {}
        try:
            entry = PROCESSENTRY32()
            entry.dwSize = _ct.sizeof(PROCESSENTRY32)
            ok = k32.Process32First(snap, _ct.byref(entry))
            while ok:
                parent[entry.th32ProcessID] = entry.th32ParentProcessID
                ok = k32.Process32Next(snap, _ct.byref(entry))
        finally:
            k32.CloseHandle(snap)

        me = _os.getpid()
        kids = set()
        for pid in parent:
            # Walk up to us. The depth cap guards against a PID-reuse cycle.
            p, depth = pid, 0
            while p and depth < 24:
                p = parent.get(p)
                if p == me:
                    kids.add(pid)
                    break
                depth += 1
        return kids
    except Exception:
        return set()


def _win_find_automation_hwnd(profile_name="browser_profile"):
    """Find OUR Chrome window's HWND (Windows only).

    Identified by PROCESS first: any visible Chrome_WidgetWin_1 window belonging to a
    process descended from this one is ours, since Playwright launches the browser as
    our child.

    THE BUG this fixes: it used to match solely on the window being snapped to (0,0),
    and to return None whenever more than one window matched rather than guess. So
    "Minimize to Tray" silently did nothing whenever the automation window wasn't at
    the origin (a second monitor, an ultrawide desktop, the user having moved it) or
    whenever another Chrome window — the user's own browser, a dashboard window — also
    sat near the origin. Nothing was logged; the button just appeared not to work.

    Falls back to the old position heuristic if the process walk yields nothing.

    profile_name names which browser profile counts as ours for the last-resort strategy —
    the SCAN scripts run on browser_profile_discovery, not the run's browser_profile, and
    passing the wrong one finds the wrong window. See _win_pids_holding_profile.
    """
    if _sys.platform != 'win32':
        return None
    try:
        import ctypes as _ct, ctypes.wintypes as _wt
        _u32 = _ct.windll.user32
        ours = _win_our_descendant_pids()
        by_pid, at_origin = [], []

        def _find(hwnd, _):
            if not _u32.IsWindowVisible(hwnd):
                return True
            _cls = _ct.create_unicode_buffer(64)
            _u32.GetClassNameW(hwnd, _cls, 64)
            if _cls.value != "Chrome_WidgetWin_1":
                return True
            # Only top-level windows with a real size — Chrome creates hidden and
            # zero-sized helper windows of the same class.
            _rc = _wt.RECT()
            _u32.GetWindowRect(hwnd, _ct.byref(_rc))
            if (_rc.right - _rc.left) < 200 or (_rc.bottom - _rc.top) < 200:
                return True
            if ours:
                _pid = _wt.DWORD()
                _u32.GetWindowThreadProcessId(hwnd, _ct.byref(_pid))
                if _pid.value in ours:
                    by_pid.append(hwnd)
            if abs(_rc.left) <= 3 and abs(_rc.top) <= 3:
                at_origin.append(hwnd)
            return True

        _WEP = _ct.WINFUNCTYPE(_ct.c_bool, _ct.c_int, _ct.c_int)
        _u32.EnumWindows(_WEP(_find), 0)

        # THIRD STRATEGY, and the only exact one: a Chrome process whose command line
        # names OUR profile directory. Process-descent can miss (Chrome relaunches and
        # reparents itself in some configurations, and a scheduled run's browser is a
        # grandchild), and the origin heuristic misses whenever the window isn't at
        # (0,0) or something else also is — which is how "minimize to tray hid the app
        # but left the browser on screen" happened. Only consulted when the cheaper
        # strategies come up empty, since it shells out.
        if not by_pid:
            try:
                _prof_pids = _win_pids_holding_profile(profile_name)
                if _prof_pids:
                    def _find2(hwnd, _):
                        if not _u32.IsWindowVisible(hwnd):
                            return True
                        _c = _ct.create_unicode_buffer(64)
                        _u32.GetClassNameW(hwnd, _c, 64)
                        if _c.value != "Chrome_WidgetWin_1":
                            return True
                        _r = _wt.RECT()
                        _u32.GetWindowRect(hwnd, _ct.byref(_r))
                        if (_r.right - _r.left) < 200 or (_r.bottom - _r.top) < 200:
                            return True
                        _pd = _wt.DWORD()
                        _u32.GetWindowThreadProcessId(hwnd, _ct.byref(_pd))
                        if _pd.value in _prof_pids:
                            by_pid.append(hwnd)
                        return True
                    _u32.EnumWindows(_WEP(_find2), 0)
            except Exception:
                pass

        if by_pid:
            # More than one means Chrome has several top-level windows; the biggest is
            # the page window rather than a picker or devtools popup.
            if len(by_pid) == 1:
                return by_pid[0]
            def _area(h):
                r = _wt.RECT()
                _u32.GetWindowRect(h, _ct.byref(r))
                return (r.right - r.left) * (r.bottom - r.top)
            return max(by_pid, key=_area)
        return at_origin[0] if len(at_origin) == 1 else None
    except Exception:
        return None


def _win_our_chrome_windows(include_hidden=True):
    """Every top-level Chrome window belonging to this process's browser (Windows).

    Unlike _win_find_automation_hwnd this does NOT filter by visibility or size, so it
    still finds a window we minimised into the tray — which is exactly the window a
    restore has to reach.
    """
    if _sys.platform != 'win32':
        return []
    try:
        import ctypes as _ct, ctypes.wintypes as _wt
        _u32 = _ct.windll.user32
        ours = _win_our_descendant_pids()
        if not ours:
            return []
        found = []

        def _find(hwnd, _):
            if not include_hidden and not _u32.IsWindowVisible(hwnd):
                return True
            _cls = _ct.create_unicode_buffer(64)
            _u32.GetClassNameW(hwnd, _cls, 64)
            if _cls.value != "Chrome_WidgetWin_1":
                return True
            _pid = _wt.DWORD()
            _u32.GetWindowThreadProcessId(hwnd, _ct.byref(_pid))
            if _pid.value in ours:
                found.append(hwnd)
            return True

        _WEP = _ct.WINFUNCTYPE(_ct.c_bool, _ct.c_int, _ct.c_int)
        _u32.EnumWindows(_WEP(_find), 0)
        return found
    except Exception:
        return []


# A WINDOW HIDDEN BECAUSE NOBODY SHOULD EVER SEE IT, as distinct from one tucked into the tray.
#
# Both use the same tool-window style, because that is what removes a taskbar button, and for a
# while that made them indistinguishable — with a result nobody could live with. The pre-warmed
# result viewer hides itself and is not meant to come back until a card is clicked; the tray
# restore below brings back everything carrying that style and raises it to the front, on every
# tick that the tray flag is absent. So the pre-warmed window was dragged onto the screen again
# and again, several times a second. Reported as "a secondary browser pops up non stop making
# using the computer impossible", and that is exactly what it was.
#
# A window property, not a style bit: it rides on the window itself, so it survives the watcher
# task restarting and needs no bookkeeping on this side that could go stale — the same reason
# the restore asks the OS about the style rather than trusting its own notes.
_PREWARM_PROP = "OtoyPrewarmHidden"


def _win_mark_prewarm_hidden(hwnd, on=True):
    """Say that this window is hidden because it was pre-warmed, not because of the tray."""
    if _sys.platform != 'win32':
        return False
    try:
        import ctypes as _ct
        _u32 = _ct.windll.user32
        _u32.SetPropW.argtypes = [_ct.c_void_p, _ct.c_wchar_p, _ct.c_void_p]
        _u32.RemovePropW.argtypes = [_ct.c_void_p, _ct.c_wchar_p]
        if on:
            _u32.SetPropW(hwnd, _PREWARM_PROP, _ct.c_void_p(1))
        else:
            _u32.RemovePropW(hwnd, _PREWARM_PROP)
        return True
    except Exception:
        return False


def _win_is_prewarm_hidden(hwnd):
    """Was this window hidden by the pre-warm rather than by the tray?"""
    if _sys.platform != 'win32':
        return False
    try:
        import ctypes as _ct
        _u32 = _ct.windll.user32
        _u32.GetPropW.argtypes = [_ct.c_void_p, _ct.c_wchar_p]
        _u32.GetPropW.restype = _ct.c_void_p
        return bool(_u32.GetPropW(hwnd, _PREWARM_PROP))
    except Exception:
        return False


def _win_restore_tray_windows():
    """Bring back every browser window WE tucked into the tray, and raise it to the
    front. Returns how many were restored.

    THE BUG this fixes, reported live: after a tray restore the automation's browser
    never came back at all. The restore used to depend on two pieces of bookkeeping —
    a module-level "the handle I hid" variable and a LOCAL "it is currently hidden"
    flag inside the watcher loop. Lose either (the watcher task restarts, the handle
    gets cleared on a tick where the flag file was briefly absent) and the restore
    branch simply never fires. The window stays hidden forever, with nothing logged.

    So this asks the OS instead of trusting our own notes. Our hide leaves a signature
    on the window — the tool-window extended style, which is what removes its taskbar
    button — so any of our browser windows still carrying it is one we hid and owe a
    restore. A window the USER minimised themselves does not have it and is left
    alone.
    """
    if _sys.platform != 'win32':
        return 0
    try:
        import ctypes as _ct
        _u32 = _ct.windll.user32
        _u32.GetWindowLongW.argtypes = [_ct.c_void_p, _ct.c_int]
        _u32.GetWindowLongW.restype = _ct.c_long
        GWL_EXSTYLE, WS_EX_TOOLWINDOW = -20, 0x00000080
        restored = 0
        for hwnd in _win_our_chrome_windows(include_hidden=True):
            ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            # ONLY the signature counts. This used to also restore any window that was
            # merely minimized, which meant the user could not minimize the automation's
            # browser AT ALL: the watcher re-checks every 0.4s while not in the tray, so a
            # window they minimized themselves was un-minimized and raised back to the
            # front within half a second, stealing focus with it.
            #
            # The signature is reliable, so nothing is lost by requiring it: the hide path
            # always sets this style BEFORE minimizing, and if the minimize doesn't land it
            # clears the style again and leaves the window on screen. A minimized window of
            # ours therefore always carries it, and a window the user minimized never does.
            if not (ex & WS_EX_TOOLWINDOW):
                continue                      # not ours to restore — leave it alone
            # HIDDEN FOR A DIFFERENT REASON, so restoring it is not a restore at all. The
            # pre-warmed result viewer wears the same style, and this branch runs on every
            # tick the tray flag is absent — so it hauled that window onto the screen several
            # times a second. It comes back when a card is clicked, which is the only moment
            # anybody wants to see it.
            if _win_is_prewarm_hidden(hwnd):
                continue
            _win_set_tray_hidden(hwnd, False)   # clears the style, restores, raises
            restored += 1
        return restored
    except Exception:
        return 0


def _win_move_onscreen_if_offscreen(hwnd):
    """Put a window back on a real monitor if it is parked off every one of them.

    A hidden run launches its browser far outside the desktop so it never flashes. That
    position then has to be undone in two places — before minimizing (Windows will not
    reliably minimize a window that is on no monitor) and after restoring (or it comes back
    invisible with only a taskbar button). Both got it wrong in different ways, so the
    logic lives here once instead of twice.

    Left half, full height: the same shape a visible run's window gets, so a browser that
    has to be shown looks deliberate rather than dumped somewhere. No-op for a window that
    is already on screen, so it can be called freely.
    """
    if not hwnd:
        return False
    try:
        import ctypes as _ct
        from ctypes import wintypes as _wt
        _u32 = _ct.windll.user32
        # wintypes.RECT, NOT a private struct — and no rebinding of GetWindowRect's
        # argtypes here. ctypes.windll.user32 is a CACHED SINGLETON, so declaring a
        # private pointer type on it rebinds that function for every other caller in the
        # process: _win_find_automation_hwnd passes a wintypes.RECT and started failing
        # with "expected LP__R instance", which silently broke finding the window at all.
        # Anything touching this shared object has to speak the same types as the rest.
        r = _wt.RECT()
        if not _u32.GetWindowRect(hwnd, _ct.byref(r)):
            return False
        if r.left > -10000 and r.top > -10000:
            return False                      # already somewhere real
        _u32.SetWindowPos.argtypes = [_ct.c_void_p, _ct.c_void_p, _ct.c_int,
                                      _ct.c_int, _ct.c_int, _ct.c_int, _ct.c_uint]
        SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
        _sm = _u32.GetSystemMetrics
        _sw, _sh = _sm(0), _sm(1)
        _u32.SetWindowPos(hwnd, None, 0, 0, max(900, _sw // 2), _sh,
                          SWP_NOZORDER | SWP_NOACTIVATE)
        return True
    except Exception:
        return False


# WINDOWS THAT HAVE ALREADY PROVED THEY WILL NOT MINIMIZE.
#
# THE WORST BUG THIS FILE HAS PRODUCED, reported as "when my app is minimized to tray a
# secondary browser pops up non stop making using the computer impossible" — and it was doing
# exactly that, about twice a second, for as long as the app stayed in the tray.
#
# The hide sequence hides the window, restyles it, then minimizes it. If that minimize does not
# land it deliberately puts the window back ON SCREEN rather than leave it invisible with no
# taskbar button, because a visible window is a far better failure than a lost one. That part is
# right and stays.
#
# What was missing is that the re-assert loop then sees a VISIBLE window 0.4 seconds later and
# does the whole thing again. Hide, fail, show, hide, fail, show — forever. Each attempt is a
# window appearing and disappearing on the user's screen.
#
# So a refusal is remembered. The loop stops asking a window it already has an answer from, and
# the set is cleared the moment the app leaves the tray, so nothing is remembered longer than
# the situation that produced it.
_HIDE_REFUSED = set()


def _win_set_tray_hidden(hwnd, hidden):
    """Minimize/restore the automation Chrome window AND drop/restore its
    taskbar button so it appears to live in the system tray (Windows only).

    Uses the tool-window extended style to remove the taskbar button (a
    tool-window never gets one), applied around a hide→restyle→minimize so the
    change actually takes. Every step is guarded — if the taskbar-button part
    can't be applied for any reason, the window is still just minimized/restored
    normally (never left stuck), and the shell's tray Restore always calls this
    with hidden=False as a guaranteed escape hatch."""
    if not hwnd:
        return
    try:
        import ctypes as _ct
        _u32 = _ct.windll.user32
        # Correct 64-bit signatures — an HWND is a pointer; without this ctypes
        # would pass it as a 32-bit int and could corrupt the handle.
        _u32.GetWindowLongW.argtypes = [_ct.c_void_p, _ct.c_int]
        _u32.GetWindowLongW.restype = _ct.c_long
        _u32.SetWindowLongW.argtypes = [_ct.c_void_p, _ct.c_int, _ct.c_long]
        _u32.SetWindowLongW.restype = _ct.c_long
        _u32.ShowWindow.argtypes = [_ct.c_void_p, _ct.c_int]
        SW_HIDE, SW_MINIMIZE, SW_RESTORE, SW_SHOW = 0, 6, 9, 5
        GWL_EXSTYLE = -20
        WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x00000080, 0x00040000
        if hidden:
            try:
                _u32.ShowWindow(hwnd, SW_HIDE)
                # BRING IT ON-SCREEN FIRST — while it is hidden, so nothing is seen.
                #
                # A hidden run launches its window off every monitor (see _offscreen_args),
                # and Windows will not reliably minimize a window that isn't on a monitor:
                # the minimize below silently failed, the verification then UNDID the
                # tool-window style to avoid losing the window, and its taskbar button came
                # back. Reported as "once I minimize the app again the secondary browser
                # does not hide itself on the taskbar".
                #
                # Parking it at a real position while invisible costs nothing and makes the
                # minimize behave exactly as it does for an ordinary window. It also leaves
                # a sane restored position for the tray Restore below.
                _win_move_onscreen_if_offscreen(hwnd)
                ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, (ex & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW)
            except Exception:
                pass
            # PARKED OFF-SCREEN, NOT MINIMIZED — the throttling fix (2026-08-24). A truly
            # minimized (iconic) window stops Chromium's animation-frame clock no matter
            # which anti-throttle flags were passed, and this site paces its own work on
            # that clock — reported as "whenever i minimise to tray the generations stop
            # populating as fast as when its full screen". Parked at -32000 the window is
            # SHOWN as far as Chromium is concerned (occlusion detection is already
            # disabled via CalculateNativeWinOcclusion), so the run keeps full speed; the
            # user sees nothing and the tool-window style keeps the taskbar clean. The old
            # minimize remains below as the fallback when parking does not take.
            _parked = False
            try:
                _u32.SetWindowPos.argtypes = [_ct.c_void_p, _ct.c_void_p, _ct.c_int,
                                              _ct.c_int, _ct.c_int, _ct.c_int, _ct.c_uint]
                SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0004, 0x0010
                SW_SHOWNOACTIVATE = 4
                _u32.SetWindowPos(hwnd, None, -32000, -32000, 0, 0,
                                  SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
                _u32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                import ctypes.wintypes as _wt
                _r = _wt.RECT()
                _u32.GetWindowRect(hwnd, _ct.byref(_r))
                _parked = _r.left <= -20000 and bool(_u32.IsWindowVisible(hwnd))
            except Exception:
                _parked = False
            if _parked:
                _ledger("window_hide_requested", hwnd=int(hwnd), how="parked off-screen")
                _HIDE_REFUSED.discard(int(hwnd))
                return True
            _u32.ShowWindow(hwnd, SW_MINIMIZE)   # minimized + running, no taskbar button
            _ledger("window_hide_requested", hwnd=int(hwnd))
            # VERIFY it actually minimized. The sequence above hides the window first
            # (so the restyle takes), and if the minimize then doesn't land, the window
            # is left HIDDEN — invisible AND with no taskbar button, i.e. no way for
            # the user to get it back at all. Found exactly that state on this machine:
            # two browser windows still carrying the tray style with IsIconic false,
            # which is why "the secondary browser never reappeared". Retry once, and if
            # it still won't minimize, leave it VISIBLE rather than invisible — an
            # un-hidden window is a far better failure than a lost one.
            try:
                if not _u32.IsIconic(hwnd):
                    SW_SHOWMINNOACTIVE = 7
                    _u32.ShowWindow(hwnd, SW_SHOWMINNOACTIVE)
                if not _u32.IsIconic(hwnd):
                    _u32.ShowWindow(hwnd, SW_SHOW)
                    ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                    _u32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                                        (ex & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW)
                    # SAID ONCE, NOT TWICE A SECOND. Remembering the refusal is what stops the
                    # caller trying again on the next tick, which is what put this window on
                    # and off the screen continuously.
                    if int(hwnd) not in _HIDE_REFUSED:
                        print("  [tray] could not minimize the automation window — left it "
                              "on screen rather than hidden with no way back, and will not "
                              "keep trying")
                    _HIDE_REFUSED.add(int(hwnd))
                    return False
                _HIDE_REFUSED.discard(int(hwnd))
            except Exception:
                pass
            return True
        else:
            try:
                _u32.ShowWindow(hwnd, SW_HIDE)
                ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                _u32.SetWindowLongW(hwnd, GWL_EXSTYLE, (ex & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW)
            except Exception:
                pass
            _ledger("window_show_requested", hwnd=int(hwnd))
            # UN-MINIMIZE FIRST, THEN POSITION. This order is the whole fix.
            #
            # A minimized window's rectangle is already off-screen (Windows parks iconic
            # windows around -32000), and SetWindowPos on a minimized window sets where it
            # will sit *while minimized*, not where it restores to. So moving before
            # restoring did nothing, the window came back at the off-monitor coordinates it
            # was launched at, and it appeared on the taskbar while being nowhere on the
            # desktop. Reported exactly that way after opening the app from the tray.
            _u32.ShowWindow(hwnd, SW_RESTORE)
            _u32.ShowWindow(hwnd, SW_SHOW)
            _win_move_onscreen_if_offscreen(hwnd)
            _win_raise_to_front(hwnd)   # come back ON TOP, not behind other windows
    except Exception:
        pass


def _win_raise_to_front(hwnd):
    """Bring a window to the very top of the desktop z-order and give it focus
    (Windows only). Restoring a minimized window with SW_RESTORE alone re-shows
    it at its OLD stacking position — behind whatever the user has open now — so
    a tray Restore appears to do nothing / open behind everything. A brief
    TOPMOST→NOTOPMOST toggle reliably lifts it to the front across processes
    (Chrome's window is a different process, where a plain SetForegroundWindow is
    often refused), without leaving it stuck always-on-top. AttachThreadInput
    around the foreground call lets the focus actually land too. All best-effort."""
    if not hwnd:
        return
    try:
        import ctypes as _ct
        _u32 = _ct.windll.user32
        _u32.SetWindowPos.argtypes = [_ct.c_void_p, _ct.c_void_p, _ct.c_int, _ct.c_int, _ct.c_int, _ct.c_int, _ct.c_uint]
        HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
        SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW = 0x0002, 0x0001, 0x0040
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
        _u32.SetWindowPos(hwnd, _ct.c_void_p(HWND_TOPMOST), 0, 0, 0, 0, flags)
        _u32.SetWindowPos(hwnd, _ct.c_void_p(HWND_NOTOPMOST), 0, 0, 0, 0, flags)
        try:
            _k32 = _ct.windll.kernel32
            fg = _u32.GetForegroundWindow()
            cur = _k32.GetCurrentThreadId()
            fg_t = _u32.GetWindowThreadProcessId(fg, None)
            tgt_t = _u32.GetWindowThreadProcessId(hwnd, None)
            _u32.AttachThreadInput(cur, fg_t, True)
            _u32.AttachThreadInput(cur, tgt_t, True)
            _u32.BringWindowToTop(hwnd)
            _u32.SetForegroundWindow(hwnd)
            _u32.AttachThreadInput(cur, fg_t, False)
            _u32.AttachThreadInput(cur, tgt_t, False)
        except Exception:
            pass
    except Exception:
        pass


# True from the moment a login is asked for until the session is actually established.
# While set, NOTHING may put the automation window back in the tray — see
# _watch_tray_minimize. Surfacing once is not enough on its own: a scheduled run writes
# the tray flag before launching, and anything that rewrites it (a later scheduled
# occurrence, the sidebar button, Phase 2 starting) would hide the login prompt again
# mid-typing. The window has to STAY up until the login is cached.
_AWAITING_LOGIN = False


def _login_wait_finished():
    """Session established — the tray may behave normally again."""
    global _AWAITING_LOGIN
    _AWAITING_LOGIN = False


def _surface_for_login(why="a login is needed"):
    """Undo any tray-minimize, because a login prompt nobody can see is unanswerable.

    A scheduled run deliberately puts everything in the tray so an unattended machine
    doesn't light up. That is right until the automation has to ask for something. On a
    freshly installed copy there is no saved session — the signed-in browser profile is
    deliberately never shipped — so the very first scheduled run opens the browser at the
    login page and waits. Minimized. Reported as "it never opened the second browser":
    the window existed the whole time, minimized to the taskbar, asking for a login that
    could not be given.

    Removing the flag is the right lever rather than just restoring the browser: the
    dashboard watches the same file, so the app comes out of the tray too and there is
    something on screen explaining why. The watcher above then restores the browser on
    its next tick, and _win_restore_tray_windows finds it however the bookkeeping stands.
    """
    global _AWAITING_LOGIN
    _AWAITING_LOGIN = True
    try:
        if _os.path.exists(TRAY_MINIMIZE_FLAG):
            _os.remove(TRAY_MINIMIZE_FLAG)
            print(f"  [tray] came out of the tray: {why} — "
                  "a prompt that cannot be seen cannot be answered")
    except OSError as e:
        print(f"  [tray] could not clear the tray flag ({e}) — restoring the window directly")
    # Belt and braces: restore directly too, so this works even if the flag was never
    # set, if the watcher is not running, or if removing the file failed above.
    try:
        _win_restore_tray_windows()
    except Exception:
        pass


def _wait_for_profile_free(profile_dir, timeout=180):
    """Wait until no Chrome still holds `profile_dir`, then force it if it won't let go.

    THE reason a scheduled edit round did nothing. The main run's process exits, the runner
    starts the edit round a second later, and Chrome is still alive holding the profile —
    so every launch fails with "Opening in existing browser session". The old loop retried
    six times, five seconds apart, then gave up cleanly: thirty seconds against a browser
    that needed longer. A run reported five successes and verified none of them.

    Retrying on a timer is guessing. This waits for the actual condition — no process has
    the profile open — and only then returns, so a slow close is simply waited out instead
    of running out of attempts.

    If something is still holding it after `timeout`, that process is OUR OWN leftover
    browser from a run that has already exited, so it is terminated. Strictly scoped by the
    profile path: the user's own Chrome uses a different profile and is never matched, and
    a still-running automation's browser can't be here because its run owns the flag we
    only reach after it exits.
    """
    import subprocess as _sp
    _NO_WIN = getattr(_sp, "CREATE_NO_WINDOW", 0)
    target = _os.path.normcase(_os.path.abspath(profile_dir))

    # Do NOT filter by process name. The first version of this looked only for chrome.exe
    # and reported a profile FREE while a browser was demonstrably holding it, because
    # Playwright's headless browser runs as headless_shell.exe. Which name a given
    # Playwright build uses is not ours to predict, so match on the thing that actually
    # matters — a process whose command line names this profile — and exclude only the
    # shells that could be carrying the path as an argument rather than holding it.
    _NOT_HOLDERS = {"powershell.exe", "pwsh.exe", "python.exe", "cmd.exe",
                    "conhost.exe", "wmic.exe", "git.exe", "bash.exe"}

    # OUR OWN PROGRAMS, by script name. A browser on one of our profiles is only ever launched
    # by one of these, so if none of them is running the browser cannot be about to be closed by
    # anyone — it is a leftover, and waiting for it is waiting for nothing.
    _OUR_PROGRAMS = ("otoy_automation.py", "open_generation.py", "discover_models.py",
                     "sync_popular_favorites.py", "auto_trainer.py", "run_scheduled.py")

    def _scan():
        """(processes holding this profile, other programs of ours that could own one).

        ONE ENUMERATION, TWO QUESTIONS. Listing every process costs about a second, and the
        second question — is anybody left who might close this browser — is the one that decides
        whether waiting is sensible at all.
        """
        try:
            out = _sp.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process | ForEach-Object "
                 "{ $_.ProcessId.ToString() + '|' + $_.Name + '|' + $_.CommandLine }"],
                capture_output=True, text=True, timeout=30, creationflags=_NO_WIN)
            lines = [l for l in (out.stdout or "").splitlines() if l.strip()]
        except Exception:
            return [], ["cannot tell"]   # can't enumerate → assume an owner, i.e. behave as before
        held, owners = [], []
        me = _os.getpid()
        for line in lines:
            pid, _, rest = line.partition("|")
            name, _, cmd = rest.partition("|")
            low = name.strip().lower()
            if low in _NOT_HOLDERS:
                # NOT A HOLDER, BUT POSSIBLY AN OWNER. This is where our own python programs
                # are — they never hold a profile, they launch the browser that does.
                #
                # EXCLUDING OURSELVES IS THE WHOLE TRICK. The caller of this function IS one of
                # those programs (the edit round runs as otoy_automation.py --edit-test), so
                # counting every match would always find an owner and this would never fire.
                try:
                    if int(pid) == me:
                        continue
                except ValueError:
                    continue
                if any(prog in cmd for prog in _OUR_PROGRAMS):
                    owners.append(line)
                continue
            if target in _os.path.normcase(cmd):
                held.append(line)
        return held, owners

    def _holders():
        return _scan()[0]

    def _pid_of(line):
        try:
            return int(line.partition("|")[0])
        except ValueError:
            return 0

    # A SHORT GRACE FOR THE HAND-OVER, then the question that decides whether to keep waiting.
    #
    # The reason to wait at all is that the main run's browser takes a few seconds to let go
    # after its process exits. That is a hand-over, and it is over in seconds. Waiting the full
    # three minutes only makes sense if somebody is still there to do the letting go.
    #
    # NOBODY THERE MEANS NOBODY IS COMING. A browser on this profile is only ever launched by one
    # of our own programs; if none of them is running, this browser is a leftover from one that
    # died without closing it — a killed run, a crash, a machine that restarted. It will hold the
    # profile forever. Three minutes of waiting followed by killing it anyway is three minutes
    # spent proving something that was already true.
    #
    # Found the honest way: a browser orphaned by a killed test run made a suite wait out its
    # whole timeout and report a defect in the app, three times in one night.
    _HANDOVER_GRACE_S = 12.0
    # ONE ENUMERATION, THEN CHEAP LOOKS (B40, 2026-09-10). The scan spawns PowerShell and lists
    # every process on the machine - about a second - and it ran every two seconds for up to
    # three minutes. Between scans the only question is whether the holders found are still
    # alive, and pid_is_alive answers that without a spawn. A full re-scan runs when every
    # holder has gone (to confirm nothing new took the profile) and every twenty seconds
    # regardless (a new holder could appear); the kill path below is unchanged.
    _RESCAN_EVERY_S = 20.0
    waited = 0.0
    held, owners = _scan()
    _since_scan = 0.0
    while waited < timeout:
        if not held:
            if waited:
                print(f"  edit-test: the main run's browser let go of the profile after {waited:.0f}s")
            return True
        if waited >= _HANDOVER_GRACE_S and not owners:
            print(f"  edit-test: a browser holds the profile and nothing of ours is running — "
                  f"it is a leftover, not a hand-over, so it is closed now rather than in "
                  f"{timeout - waited:.0f}s")
            break
        time.sleep(2.0)
        waited += 2.0
        _since_scan += 2.0
        if waited % 20 == 0:
            print(f"  edit-test: still waiting for the main run's browser to release the profile ({waited:.0f}s)")
        _alive = [ln for ln in held if _pid_of(ln) and _env_cfg.pid_is_alive(_pid_of(ln))]
        if _since_scan >= _RESCAN_EVERY_S or not _alive:
            held, owners = _scan()
            _since_scan = 0.0
        else:
            held = _alive
    else:
        print(f"  edit-test: a browser still holds the profile after {timeout}s — closing our own leftover")
    try:
        # Same name-agnostic match as _holders, and the same shell exclusions — killing a
        # powershell that merely has the path in its arguments would be killing ourselves.
        _skip = ",".join(f"'{n}'" for n in sorted(_NOT_HOLDERS))
        _sp.run(["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process | Where-Object { "
                 f"$_.Name -notin @({_skip}) -and "
                 f"$_.CommandLine -like '*{profile_dir}*' }} | "
                 "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                capture_output=True, text=True, timeout=30, creationflags=_NO_WIN)
        time.sleep(2.0)
    except Exception as e:
        print(f"  edit-test: could not close it ({str(e)[:60]})")
    return not _holders()


# Where a hidden run's browser lives: far outside every monitor, so it is never drawn.
# One value shared by the launch argument and the CDP parking below, so the two can't drift.
_HIDDEN_WINDOW_X = -32000


def _offscreen_args():
    """Launch Chrome OFF-SCREEN when this run is meant to be unseen.

    Hiding the window with ShowWindow can only happen once the window exists, so there was
    always a second or two of real browser on screen first — at the start of the main run
    and again at the start of the edit round. Reported as exactly that: "it's only for a
    second or two but i dont want it to pop up at all".

    A window positioned far outside every monitor never draws anywhere visible, so there is
    nothing to flash: the fix has to be an argument at launch, not an action afterwards.
    _watch_tray_minimize still does its job from there (minimised, no taskbar button), and
    _set_browser_window_hidden(False) pulls the window back on-screen before showing it, so
    a login prompt can never be stranded out there.

    Only when the shell is actually in the tray — a run you are watching keeps its window
    exactly where it has always been.
    """
    try:
        if _os.path.exists(TRAY_MINIMIZE_FLAG):
            return [f"--window-position={_HIDDEN_WINDOW_X},0"]
    except Exception:
        pass
    return []


# Chrome slows down windows it believes nobody is looking at. That is a sensible default for a
# browser full of background tabs and completely wrong for this one, where the window being
# unwatched is the NORMAL case: _offscreen_args above parks it outside every monitor when the
# app is in the tray, and _watch_tray_minimize minimises it when you send the app to the tray
# mid-run. Both are exactly the states Chrome treats as "safe to throttle".
#
# REPORTED, tentatively, and correct: "could the speed of the generations have anything to do
# with me having the app minimized to tray... i noticed it possibly taking a longer time."
# Yes. Three separate mechanisms, all on by default:
#
#   background timer throttling   — setTimeout/setInterval in a hidden page are held back,
#                                   heavily. The site's own upload progress, polling and
#                                   readiness checks all run on those.
#   occluded-window backgrounding — Windows tells Chrome the window is covered or off-screen,
#                                   and Chrome stops painting and deprioritises it.
#   renderer backgrounding        — the whole renderer process drops to a lower OS priority.
#
# Our own waits are Python-side and unaffected, which is precisely why this never showed up in
# any timing we took: the automation was not slower, the PAGE was, and everything we measured
# was the automation waiting for the page.
#
# CalculateNativeWinOcclusion is the Windows-specific detector; disabling the feature stops
# Chrome concluding the window is hidden in the first place, rather than treating the symptom.
_NO_THROTTLE_ARGS = [
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-features=CalculateNativeWinOcclusion",
]


def _no_throttle_args():
    """Flags that stop Chrome slowing a window down for being unwatched.

    Applied to EVERY browser we launch, not only the off-screen ones — the watcher runs
    headless (which Chrome also treats as background), and a visible window can be occluded by
    any other window the moment you switch apps."""
    return list(_NO_THROTTLE_ARGS)


async def _watch_tray_minimize(page, ctx, profile_name="browser_profile",
                               leave_alone=None, on_new_tray_request=None):
    """Background task: mirror the desktop shell's tray state onto the
    automation's own Chrome window.

    profile_name names which profile counts as "ours" for the last-resort window search —
    the same reason _win_find_automation_hwnd takes it. The RESULT VIEWER (open_generation.py)
    runs this too, on browser_profile_viewer: it is a browser the app opened, so sending the
    app to the tray has to take it along, or "Minimize to tray" leaves a stray window behind.
    The process walk finds the right window on its own in each case, since every one of these
    browsers is a child of the process running this watcher; the name only matters when that
    walk comes up empty.

    leave_alone is asked, every tick, whether this window has to stay on screen DESPITE the
    flag — and it exists because of a real failure. The result viewer goes to the tray with the
    app, and this loop re-asserts hidden every 0.4s while the flag is there. So clicking a result
    during a backgrounded run raised the viewer, played the generation, and had the window taken
    away again half a second later: "when i click on these cards they do not bring up a secondary
    browser window … i am hearing audio though". A click is somebody asking to see something,
    which outranks a standing request to keep out of the way — and opening a fresh window or tab
    would not have escaped it, since every browser the app opens is caught by this same loop.

    on_new_tray_request is called when the flag APPEARS, not on every tick it is present, so a
    fresh press of Minimize to Tray puts the window away again. Without it, one click would
    exempt the viewer for the rest of the session.

    When the shell's "Minimize to tray" flag
    file appears, minimize the Chrome window and hide its taskbar button; when
    it's removed (tray Restore / window reopened), restore the window. Polls
    lightly and only ACTS on a change, so it's nearly free. Never fatal — any
    error just skips that tick. Windows-only in effect (helpers no-op elsewhere)."""
    if _sys.platform != 'win32':
        return
    import ctypes as _ct
    _u32 = _ct.windll.user32
    currently_hidden = False
    flag_was_there = _os.path.exists(TRAY_MINIMIZE_FLAG)
    said_left_alone = False
    _tick = 0
    while True:
        try:
            _tick += 1
            # A login being waited on outranks any request to hide. A scheduled run on a
            # freshly installed copy has no cached session, so it opens at the login page
            # — and the tray flag written moments earlier would minimize the very window
            # the user is being asked to type into. Reported as "it never opened the
            # second browser": it had, minimized, unanswerable.
            want_hidden = _os.path.exists(TRAY_MINIMIZE_FLAG) and not _AWAITING_LOGIN

            # A FRESH PRESS OF THE BUTTON, as opposed to the flag simply still being there.
            # Whatever was asked for on screen is over, so the exemption below starts again.
            _flag_now = _os.path.exists(TRAY_MINIMIZE_FLAG)
            if _flag_now and not flag_was_there and on_new_tray_request:
                try:
                    on_new_tray_request()
                    said_left_alone = False
                except Exception:
                    pass
            _flag_just_gone = flag_was_there and not _flag_now      # the falling edge (B39)
            flag_was_there = _flag_now

            # SOMEBODY ASKED FOR THIS WINDOW. Hiding it again — which this loop does every
            # 0.4s while the flag is there — is what made a clicked result play with nothing
            # to look at. Said once, not on every tick.
            if want_hidden and leave_alone is not None:
                try:
                    _wanted = bool(leave_alone())
                except Exception:
                    _wanted = False
                if _wanted:
                    if not said_left_alone:
                        print("  [tray] left on screen: it was asked for by hand, which "
                              "outranks Minimize to Tray until the button is pressed again")
                        said_left_alone = True
                    currently_hidden = False
                    await asyncio.sleep(0.4)
                    continue

            if want_hidden:
                # RE-ASSERT hidden every tick while the flag is set — not just on
                # the change. During a run, several things can pop the window back
                # onto the screen (a fresh new_page, _apply_window_position, a focus
                # steal — most visibly Phase 2's browser launching mid-tray-session).
                # Only act when it's actually visible at (0,0); a truly-hidden window
                # isn't found there (it's minimized off-screen) and is left alone.
                # ALREADY HIDDEN, AND STILL HIDDEN: there is nothing to find. The search
                # below only ever returns VISIBLE windows, so once the hide has taken effect it
                # cannot succeed — and its last-resort strategy spawns a PowerShell process to
                # prove it. That is what stalled the run: an expensive answer to a question whose
                # answer we already had. One API call replaces it, and the moment the window is
                # visible again — which is the only thing this re-assert is watching for — the
                # full search runs as before.
                if currently_hidden and _TRAY_HIDDEN_HWND and not _u32.IsWindowVisible(
                        _TRAY_HIDDEN_HWND):
                    await asyncio.sleep(0.4)
                    continue
                # PARKED OFF-SCREEN counts as hidden too (the throttling fix): the window
                # is deliberately visible-but-at-(-32000), so the visibility test above
                # cannot vouch for it — its position can.
                if currently_hidden and _TRAY_HIDDEN_HWND:
                    try:
                        import ctypes.wintypes as _wt
                        _r = _wt.RECT()
                        _u32.GetWindowRect(_TRAY_HIDDEN_HWND, _ct.byref(_r))
                        if _r.left <= -20000:
                            await asyncio.sleep(0.4)
                            continue
                    except Exception:
                        pass
                # IN A THREAD, because even when the search is warranted it must not stop the
                # automation. It walks the process table and enumerates every top-level window,
                # and on its slow path it shells out; none of that belongs on the event loop
                # that is also running the model work and the completion watcher.
                hwnd = await asyncio.to_thread(_win_find_automation_hwnd, profile_name)
                # RECORD THE DECISION, not just the action. "The app hid but the browser
                # didn't" was impossible to explain from the logs, because a tick that
                # found no window looked identical to a tick that never ran. Only logged
                # on a CHANGE, so this cannot flood the file at 400ms.
                if not currently_hidden:
                    _ledger("tray_hide_tick", which="run_browser",
                            found_window=bool(hwnd),
                            was_visible=bool(hwnd and _u32.IsWindowVisible(hwnd)),
                            awaiting_login=bool(_AWAITING_LOGIN))
                if hwnd and int(hwnd) in _HIDE_REFUSED:
                    # ALREADY ANSWERED. This window will not minimize, it has been left on
                    # screen on purpose, and asking again every 0.4s is what made it flash.
                    currently_hidden = True
                    await asyncio.sleep(0.4)
                    continue
                if hwnd and _u32.IsWindowVisible(hwnd):
                    _win_set_tray_hidden(hwnd, True)
                    _remember_tray_hidden(hwnd)   # so Restore can bring it back
                    if not currently_hidden:
                        print("  [tray] automation window minimized to tray")
                elif not hwnd and not currently_hidden:
                    print("  [tray] the tray flag is set but our browser window could not "
                          "be found — it may still be on screen (logged for diagnosis)")
                currently_hidden = True
            else:
                # Restore by ASKING THE OS which of our windows we hid, not by
                # trusting our own bookkeeping. The remembered handle plus the local
                # `currently_hidden` flag used to gate this, and losing either — the
                # watcher task restarting, the handle cleared on a tick where the flag
                # file was briefly missing — meant the browser was never brought back
                # at all, silently. _win_restore_tray_windows finds every window still
                # carrying our hide signature and raises it to the front.
                #
                # ASKED WITHOUT BOOKKEEPING, AT A PACE THAT CANNOT HURT (B39, 2026-09-10). This
                # used to run on every tick the flag was absent - a full process-table
                # snapshot and every top-level window, 2.5 times a second, synchronously on
                # the event loop, for the whole run and the drain. It still does not trust
                # `currently_hidden` alone: it looks at once when the flag has just gone or a
                # window is known hidden, and otherwise every twelfth tick, so a window still
                # hidden for a reason this loop cannot see is found within about five seconds
                # instead of half a second - and the look runs in a thread, like the hide search.
                # OUT OF THE TRAY, SO NOTHING IS OWED. A window that refused to minimize
                # did so under conditions that may not hold next time — it may have been
                # parked off every monitor, or mid-navigation — so the refusal is forgotten
                # here rather than remembered for the life of the process.
                _HIDE_REFUSED.clear()
                _look = _flag_just_gone or currently_hidden or _tick % _RESTORE_EVERY_N_TICKS == 0
                if _look and await asyncio.to_thread(_win_restore_tray_windows):
                    print("  [tray] automation window restored and brought to front")
                elif currently_hidden and _TRAY_HIDDEN_HWND:
                    # Belt and braces: honour the remembered handle too.
                    _win_set_tray_hidden(_TRAY_HIDDEN_HWND, False)
                    print("  [tray] automation window restored (via stored handle)")
                _remember_tray_hidden(None)
                currently_hidden = False
        except Exception:
            pass
        # SLEEP WITHOUT THE PAGE.
        #
        # This used to await page.wait_for_timeout(400) and `return` on any exception,
        # so a single transient page error — a navigation between models, a page being
        # torn down and replaced — ended the watcher permanently and silently. Every
        # later Minimize to Tray then did nothing: caught live with the flag file present
        # and the browser sitting fully visible at (0,0), because nothing was watching
        # any more. The heartbeat has no reason to depend on the page at all.
        #
        # Exit only when the browser is genuinely gone, which is the one condition that
        # means there is nothing left to hide.
        await asyncio.sleep(0.4)
        # ALIVE AS LONG AS THE RUN IS, not as long as one browser context. This used to
        # return the moment ctx died — but the engine recycles contexts mid-run (crash
        # relaunch, the edit round), and the watcher's whole toolkit is OS-level (find by
        # profile, restore by tool-window signature): it needs no context at all. With the
        # early return, a recycle killed the ONLY thing that could ever un-hide a window,
        # which is how two browsers sat invisible with no taskbar button while their run
        # kept working ("i cant see the secondary browser", 2026-08-24). The run flag is
        # the honest lifetime; the dead-context check remains only as the fallback for a
        # crash that never wrote a flag.
        try:
            if _os.path.exists(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                             "automation_running.flag")):
                continue
        except Exception:
            pass
        try:
            if not ctx.pages:
                return
        except Exception:
            return          # context dead AND no run flag — the run is over


def _embed_icon_in_module(module_path, ico_path, group):
    """Bake our OTOY icon into a Windows module's resources, the same way
    Brave/Edge/Opera ship their own branded Chromium — so windows are BORN wearing
    our icon, no runtime swap. `group` is the RT_GROUP_ICON to replace: chrome's
    file icon lives in chrome.EXE as the named group "IDR_MAINFRAME", but the
    icon Chromium loads for its WINDOW at runtime lives in chrome.DLL as numeric
    group 101. Both must be branded. Raises on failure so the caller can log."""
    import struct, ctypes as _ct
    from ctypes import wintypes as _wt
    data = open(ico_path, "rb").read()
    _res, _typ, count = struct.unpack("<HHH", data[:6])
    off = 6; entries = []; images = []
    for _ in range(count):
        w, h, cc, r, planes, bc, size, imgoff = struct.unpack("<BBBBHHII", data[off:off + 16]); off += 16
        entries.append((w, h, cc, r, planes, bc, size)); images.append(data[imgoff:imgoff + size])
    NEW = 1000  # fresh RT_ICON ids so we never clobber the module's other icon groups
    grp = struct.pack("<HHH", 0, 1, count)
    for i, (w, h, cc, r, planes, bc, size) in enumerate(entries):
        grp += struct.pack("<BBBBHHIH", w, h, cc, r, planes, bc, size, NEW + i)
    _k32 = _ct.windll.kernel32
    _k32.BeginUpdateResourceW.restype = _wt.HANDLE
    _k32.BeginUpdateResourceW.argtypes = [_wt.LPCWSTR, _wt.BOOL]
    _k32.UpdateResourceW.argtypes = [_wt.HANDLE, _wt.LPCWSTR, _wt.LPCWSTR, _wt.WORD, _wt.LPVOID, _wt.DWORD]
    _k32.EndUpdateResourceW.argtypes = [_wt.HANDLE, _wt.BOOL]
    RT_ICON, RT_GROUP_ICON, LANG = 3, 14, 1033
    def _INT(i): return _ct.cast(_ct.c_void_p(i), _wt.LPCWSTR)   # MAKEINTRESOURCE
    _grp_name = _INT(group) if isinstance(group, int) else _wt.LPCWSTR(group)
    hupd = _k32.BeginUpdateResourceW(module_path, False)
    if not hupd:
        raise _ct.WinError(_ct.get_last_error())
    for i, img in enumerate(images):
        b = _ct.create_string_buffer(img, len(img))
        if not _k32.UpdateResourceW(hupd, _INT(RT_ICON), _INT(NEW + i), LANG, b, len(img)):
            raise _ct.WinError(_ct.get_last_error())
    gb = _ct.create_string_buffer(grp, len(grp))
    if not _k32.UpdateResourceW(hupd, _INT(RT_GROUP_ICON), _grp_name, LANG, gb, len(grp)):
        raise _ct.WinError(_ct.get_last_error())
    if not _k32.EndUpdateResourceW(hupd, False):
        raise _ct.WinError(_ct.get_last_error())


def _ensure_browser_icon_branded(exe_path):
    """Make sure the automation's Chromium carries our OTOY icon — BOTH the
    chrome.exe file icon (group "IDR_MAINFRAME") AND, crucially, chrome.dll group
    101, which is the icon Chromium actually loads for its WINDOW at runtime (the
    exe alone leaves the window showing Chrome's icon until something overrides
    it). Idempotent and self-healing via a marker file recording both modules'
    mtimes: a Playwright Chromium update changes them, so we re-brand. Best-effort
    — on any failure the browser just keeps Chrome's icon and the run continues.
    Call BEFORE launching (a module can't be rewritten while it's in use)."""
    if _sys.platform != 'win32':
        return
    try:
        if not exe_path or not _os.path.exists(exe_path):
            return
        _base = _os.path.dirname(_os.path.abspath(__file__))
        _ico = _os.path.join(_base, "browser_icon.ico")
        if not _os.path.exists(_ico):
            return
        _dir = _os.path.dirname(exe_path)
        # (module, RT_GROUP_ICON to replace). chrome.dll/101 is the window icon.
        _targets = [(exe_path, "IDR_MAINFRAME"), (_os.path.join(_dir, "chrome.dll"), 101)]
        _targets = [(p, g) for (p, g) in _targets if _os.path.exists(p)]
        _marker = _os.path.join(_dir, ".otoy_icon_branded")

        def _sig():
            parts = [f"{_os.path.basename(p)}:{int(_os.path.getmtime(p))}" for p, g in _targets]
            try:
                # Include the icon file's own mtime so editing browser_icon.ico
                # (e.g. fixing the spokes) forces a re-brand — otherwise the marker
                # only ever changed when Chromium itself updated, and a new icon
                # silently never got applied.
                parts.append(f"ico:{int(_os.path.getmtime(_ico))}")
            except Exception:
                pass
            return "|".join(parts)
        try:
            if _os.path.exists(_marker) and open(_marker, encoding="utf-8").read().strip() == _sig():
                return   # both modules already branded (mtimes match)
        except Exception:
            pass

        _did = False
        for _p, _g in _targets:
            try:
                _embed_icon_in_module(_p, _ico, _g)
                _did = True
            except Exception as _e:
                print(f"  Note: could not brand {_os.path.basename(_p)} (harmless): {_e}")
        try:
            open(_marker, "w", encoding="utf-8").write(_sig())   # post-brand mtimes
        except Exception:
            pass
        if _did:
            print("  Branded the automation browser (exe + framework) with the OTOY icon.")
    except Exception as _e:
        print(f"  Note: could not brand browser (harmless, keeps Chrome icon): {_e}")


async def _apply_window_position(page, ctx):
    """Snap an automation browser to the left half of the current screen.

    Uses CDP setWindowBounds in Chrome's native DIP coordinate space, called AFTER
    page.goto() so Chrome's own session-restore has already been applied.
    screen.availWidth/Height from JS gives correct DIP values on any resolution
    or DPI scaling.

    EVERY automation browser takes the left half — the run, the scan and the sync alike.
    The scan and the sync used to restore a remembered size instead, which is what kept
    opening the secondary browser at 515x572 in the corner; see the bounds line below.

    THIS IS THE ONLY COPY NOW. There were four, and they had drifted into two
    disjoint halves: this one knew not to drag a tray-hidden browser onto the
    screen, and the scan's and the sync's knew about saved prefs — so each was
    missing the other's fix. The visible cost was the reported one: a scan or sync
    started while the app sits in the tray launched its browser off-screen and then
    immediately dragged it to left:0 on the visible monitor and stole focus, which
    is exactly the flash launching off-screen exists to prevent.
    """
    # A HIDDEN RUN MUST NOT BE SNAPPED ONTO THE SCREEN.
    #
    # This is what still put the browser on screen "as a smaller screen on the left side"
    # after it was launched off-screen: this function drags it to the left half of the
    # monitor and then deliberately steals focus, which is precisely the flash the
    # off-screen launch existed to prevent. Launching off-screen is pointless if the next
    # step moves it back, so when the shell is in the tray, leave the window where it is
    # and let the tray watcher keep it hidden.
    if _os.path.exists(TRAY_MINIMIZE_FLAG):
        # Still SIZED like a visible run — left half, full height — just parked off-screen
        # and never focused. Skipping the sizing entirely left Chrome at its own small
        # default, which is why a hidden run flashed a little window instead of nothing.
        # Sizing it here also means that if the window ever does have to be shown (a
        # sign-in prompt), it is already the right shape before it appears.
        try:
            cdp = await ctx.new_cdp_session(page)
            wid = (await cdp.send("Browser.getWindowForTarget"))["windowId"]
            try:
                sc = await page.evaluate("() => ({aw: screen.availWidth, ah: screen.availHeight})")
                aw, ah = int(sc["aw"]), int(sc["ah"])
            except Exception:
                aw, ah = 2560, 1400
            await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {
                "left": _HIDDEN_WINDOW_X, "top": 0,
                "width": aw // 2, "height": ah, "windowState": "normal"}})
            print(f"  Window → {aw // 2}x{ah} parked off-screen "
                  f"(hidden run — correct size, never shown, never focused)")
            return cdp, wid
        except Exception:
            return None, None

    try:
        cdp  = await ctx.new_cdp_session(page)
        info = await cdp.send("Browser.getWindowForTarget")
        wid  = info["windowId"]

        sc = await page.evaluate("() => ({aw: screen.availWidth, ah: screen.availHeight})")
        aw, ah = int(sc["aw"]), int(sc["ah"])

        # THE LEFT HALF, FULL HEIGHT, EVERY TIME. Computed fresh, so it is correct at any
        # resolution — and no longer overridable by a remembered size.
        #
        # WHAT THE OVERRIDE COST. The scan and the sync used to restore whatever bounds were
        # last saved for them, and the installed app's window_prefs.json held 515x572 on a
        # 2752-wide screen. So every scan opened a 515x572 browser in the corner, saved that
        # same size again on the way out, and did it again next time. Days went into this,
        # repeatedly, because the code was working exactly as written and the data was the
        # problem — and window_prefs.json is app-owned data, so no deploy ever replaced it.
        #
        # A SIZE GUARD WAS THE OBVIOUS FIX AND IT IS THE WRONG ONE: it would keep a mechanism
        # whose whole job is to override the owner's stated layout, and leave the next bad
        # value to find a threshold that lets it through. The secondary browser is specified
        # to open snapped to the left half. There is now no path by which it does not.
        bounds = {"left": 0, "top": 0, "width": aw // 2, "height": ah,
                  "windowState": "normal"}

        await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": bounds})
        print(f"  Window → {bounds['width']}x{bounds['height']} at ({bounds['left']},{bounds['top']})")

        # Bring window to front — Chrome opens behind other windows when launched
        # from a background (no-console) process. AttachThreadInput gives us
        # permission to steal focus from whatever process currently owns it.
        #
        # FIX: was matching ANY visible Chrome_WidgetWin_1 window within 150px
        # of the target position — every Chrome window on the desktop shares
        # that class name, so a user's own unrelated browser sitting anywhere
        # near the top-left corner got matched and yanked to the foreground
        # instead of the automation's own window (confirmed via a user
        # screenshot — their personal Facebook tab got stolen). We just set
        # this exact window's bounds via CDP a moment ago, so require an
        # exact-pixel match (not a 150px guess) AND bail out entirely — steal
        # nothing — if more than one window happens to match, rather than
        # guess which one is ours.
        try:
            import sys as _sys
            if _sys.platform == 'win32':
                import ctypes as _ct, ctypes.wintypes as _wt
                _u32 = _ct.windll.user32
                _k32 = _ct.windll.kernel32
                _WEP = _ct.WINFUNCTYPE(_ct.c_bool, _ct.c_int, _ct.c_int)
                def _enum_matches():
                    _m = []
                    def _find_chrome(hwnd, _):
                        if not _u32.IsWindowVisible(hwnd): return True
                        _cls = _ct.create_unicode_buffer(64)
                        _u32.GetClassNameW(hwnd, _cls, 64)
                        if _cls.value != "Chrome_WidgetWin_1": return True
                        _rc = _wt.RECT()
                        _u32.GetWindowRect(hwnd, _ct.byref(_rc))
                        if abs(_rc.left - bounds["left"]) <= 3 and abs(_rc.top - bounds["top"]) <= 3:
                            _m.append(hwnd)
                        return True
                    _u32.EnumWindows(_WEP(_find_chrome), 0)
                    return _m
                # Poll fast (every 25ms) instead of a fixed 250ms wait, so the icon
                # lands the INSTANT the window settles at its target spot — not up to
                # a quarter-second later. Break the moment we get exactly one match.
                _matches = []
                for _try in range(16):
                    _matches = _enum_matches()
                    if len(_matches) == 1:
                        break
                    await page.wait_for_timeout(25)
                _found = [_matches[0] if len(_matches) == 1 else None]
                if len(_matches) > 1:
                    print(f"  Window focus: {len(_matches)} windows matched the target position — skipping foreground steal to avoid grabbing the wrong one")
                if _found[0]:
                    # Give the automation browser window the OTOY icon (title bar
                    # + taskbar) instead of the generic Chromium icon. Best-effort
                    # via WM_SETICON with the app's own .ico.
                    try:
                        _base = _os.path.dirname(_os.path.abspath(__file__))
                        # Prefer the custom automation-browser icon — the OTOY
                        # pinwheel-on-white-diamond (Chrome-style, OTOY reds), so
                        # this window is unmistakably ours and not a stray Chrome.
                        # Fall back to the app icon, then a root icon.ico.
                        _ico = _os.path.join(_base, "browser_icon.ico")
                        if not _os.path.exists(_ico):
                            _ico = _os.path.join(_base, "frontend", "src-tauri", "icons", "icon.ico")
                        if not _os.path.exists(_ico):
                            _ico = _os.path.join(_base, "icon.ico")
                        if _os.path.exists(_ico):
                            _u32.LoadImageW.restype = _ct.c_void_p
                            _u32.LoadImageW.argtypes = [_ct.c_void_p, _ct.c_wchar_p, _ct.c_uint, _ct.c_int, _ct.c_int, _ct.c_uint]
                            _u32.SendMessageW.argtypes = [_ct.c_void_p, _ct.c_uint, _ct.c_void_p, _ct.c_void_p]
                            _IMAGE_ICON = 1
                            _LR_LOADFROMFILE = 0x00000010
                            _WM_SETICON = 0x0080
                            _hbig = _u32.LoadImageW(None, _ico, _IMAGE_ICON, 0, 0, _LR_LOADFROMFILE | 0x00000040)  # LR_DEFAULTSIZE
                            _hsm  = _u32.LoadImageW(None, _ico, _IMAGE_ICON, 16, 16, _LR_LOADFROMFILE)
                            if _hbig:
                                _u32.SendMessageW(_found[0], _WM_SETICON, 1, _hbig)   # ICON_BIG
                            if _hsm:
                                _u32.SendMessageW(_found[0], _WM_SETICON, 0, _hsm)    # ICON_SMALL
                    except Exception:
                        pass
                    if _os.path.exists(TRAY_MINIMIZE_FLAG):
                        # This run started while the app is minimized to the tray
                        # (most commonly Phase 2 auto-starting after Phase 1 while
                        # the user is minimized). Send this fresh window STRAIGHT
                        # to the tray now — the instant it's positioned — instead
                        # of restoring/foregrounding it, so it never sits on screen
                        # through automation startup. The tray watcher would catch
                        # it eventually, but this closes the visible-flash gap.
                        _win_set_tray_hidden(_found[0], True)
                        _remember_tray_hidden(_found[0])   # so tray Restore brings it back
                    else:
                        _fg    = _u32.GetForegroundWindow()
                        _fgtid = _u32.GetWindowThreadProcessId(_fg, None)
                        _mytid = _k32.GetCurrentThreadId()
                        _u32.AttachThreadInput(_fgtid, _mytid, True)
                        _u32.ShowWindow(_found[0], 9)   # SW_RESTORE
                        _u32.BringWindowToTop(_found[0])
                        _u32.SetForegroundWindow(_found[0])
                        _u32.AttachThreadInput(_fgtid, _mytid, False)
        except Exception:
            pass

        return cdp, wid
    except Exception as e:
        print(f"  (Window positioning unavailable: {e})")
        return None, None

# ── BROWSER PROCESS LIFECYCLE ───────────────────────────────────────────────────────
# MOVED HERE FROM oa_upload.py, where they had no business being: neither is called by
# anything in that module, and both are about ending a browser process and tidying up
# after it, which is this module's subject. The move also DELETED an import — the only
# thing they needed from here was _win_our_descendant_pids, so oa_upload no longer
# depends on oa_windows at all.
def _force_close_browser():
    """Kill our own browser processes when asking politely has timed out.

    Reported live: the run finished, the completion popup appeared, and the browser window sat
    there for the rest of the session. `context.close()` had hit its time limit; the timeout
    stopped the run hanging (which was the point) but left the window behind, which just swaps
    one problem for another. A run that is over should leave nothing on screen.

    SAFETY, since this is a kill:
      * only processes descended from THIS one — a personal Chrome can never be caught
      * only BROWSER executables. Descendants also include ffmpeg, which may be mid-write on the
        session recording, and the Playwright driver; killing those would corrupt a video or
        break the shutdown for no benefit
      * it cannot interrupt a generation. It only runs once the queue, the confirmation drain and
        the retry rounds are all finished — and in any case generations run on the SITE, so a
        submitted job continues and its result lands in the account whether our window lives or
        not. The only thing lost is our own ability to watch something still unconfirmed.

    Best-effort and silent about failure — this is already the fallback path.
    """
    import sys as _sys
    if _sys.platform != 'win32':
        return
    try:
        pids = _win_our_descendant_pids()
        if not pids:
            return
        # pid -> executable name, so only browsers are touched.
        import ctypes as _ct
        from ctypes import wintypes as _wt

        class _PE32(_ct.Structure):
            _fields_ = [("dwSize", _wt.DWORD), ("cntUsage", _wt.DWORD),
                        ("th32ProcessID", _wt.DWORD), ("th32DefaultHeapID", _ct.c_void_p),
                        ("th32ModuleID", _wt.DWORD), ("cntThreads", _wt.DWORD),
                        ("th32ParentProcessID", _wt.DWORD), ("pcPriClassBase", _ct.c_long),
                        ("dwFlags", _wt.DWORD), ("szExeFile", _ct.c_char * 260)]

        k32 = _ct.windll.kernel32
        names = {}
        snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
        if snap != -1:
            try:
                e = _PE32()
                e.dwSize = _ct.sizeof(_PE32)
                ok = k32.Process32First(snap, _ct.byref(e))
                while ok:
                    names[e.th32ProcessID] = e.szExeFile.decode(errors="ignore").lower()
                    ok = k32.Process32Next(snap, _ct.byref(e))
            finally:
                k32.CloseHandle(snap)

        BROWSERS = ("chrome.exe", "chromium.exe", "msedge.exe", "headless_shell.exe")
        targets = [pid for pid in pids if names.get(pid, "") in BROWSERS]
        skipped = sorted({names.get(p, "?") for p in pids if names.get(p, "") not in BROWSERS})
        if not targets:
            return
        import subprocess as _sp
        killed = 0
        for pid in targets:
            try:
                _sp.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                        capture_output=True, timeout=15)
                killed += 1
            except Exception:
                pass
        if killed:
            print(f"  browser would not close on request — ended {killed} browser process(es) so "
                  f"nothing is left on screen"
                  + (f" (left alone: {', '.join(skipped[:4])})" if skipped else ""))
    except Exception as _e:
        print(f"  could not force the browser closed: {str(_e)[:90]}")

def _mark_browser_profile_clean(profile_dir):
    """Tell Chrome its last exit was clean, so it doesn't restore the previous session.

    THE reason two automation browser windows appeared at once, reported live and traced to
    `exit_type: "Crashed"` sitting in the profile's Preferences. Any run that ends without the
    browser closing itself — force-killed, machine restarted, power lost — leaves that mark, and
    the NEXT launch faithfully restores the windows the crashed session had open. So a single
    hard kill quietly makes every later run open an extra window, all wearing our own icon,
    which looks like the automation has lost track of itself.

    Rewriting these two keys is exactly what Chrome itself writes on a clean shutdown, so this
    is not a trick — it is telling the truth about a profile we are deliberately reusing. It is
    also the only way to prevent the restore rather than clean up after it.

    Best-effort and never fatal: a profile that cannot be read is a profile Chrome will recreate.
    """
    import glob as _glob
    fixed = 0
    try:
        for pref in _glob.glob(_os.path.join(profile_dir, "**", "Preferences"), recursive=True):
            try:
                with open(pref, encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            prof = data.setdefault("profile", {})
            if prof.get("exit_type") == "Normal" and prof.get("exited_cleanly") is True:
                continue
            prof["exit_type"] = "Normal"
            prof["exited_cleanly"] = True
            _env_cfg.atomic_write_json(pref, data, indent=None)
            fixed += 1
        if fixed:
            print(f"  browser profile marked as cleanly closed ({fixed} file) — stops Chrome "
                  f"restoring the last session's windows")
    except Exception as _e:
        print(f"  could not tidy the browser profile: {str(_e)[:100]}")
