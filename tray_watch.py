"""Shared "Minimize to Tray" support for the browser-opening SCAN scripts.

The desktop shell writes tray_minimize.flag when the user clicks Minimize to Tray and removes
it on Restore. Discovery, sync and the trainer each open their own Chrome window, and each
needs to follow that button the way the model-run engine's window does.

WHY THIS FILE STOPPED HAVING ITS OWN COPY OF THE WINDOW CODE.

Reported live, mid environment switch with a lot of new models: "the installed app is not
hiding the secondary browser on minimize to tray." It had its own window finder that matched
on the page TITLE and, when more than one window matched, returned nothing rather than guess:

    return matches[0] if len(matches) == 1 else None

That is word for word the bug the engine's finder had already been fixed for — its docstring
says so — and the fix never reached this copy. An environment switch is exactly when it bites,
because a scan browser and a run browser are both on the OTOY site with the same title, so the
count is two, so the answer is None, so nothing is hidden and nothing is logged. The button
simply appears not to work.

It also carried a hand-copied _set_hidden described in its own comment as a "faithful copy of
otoy_automation.py's _win_set_tray_hidden" — two implementations of one thing, which is how
they drifted.

So it now uses oa_windows, which locates the window by PROCESS DESCENT: Playwright launches
the browser as our child, so its windows always belong to a descendant PID no matter which
monitor it lands on or how many other Chrome windows are open. That module only became safe to
import here when it was split out of the engine — importing otoy_automation from a scan script
would have dragged the whole engine in.

The CDP minimize stays as a last resort: it acts on the page's OWN window, so it works even if
every OS-level lookup fails, though it leaves a taskbar button behind.
"""
import os
import no_console  # noqa: F401  (import applies it; stops helper subprocesses
                   #  flashing console windows - see the module docstring)
import sys

import oa_windows as _win

# One definition, in the module that owns the tray behaviour. This used to be computed here as
# well, which meant two paths that had to agree about where the flag lives.
TRAY_MINIMIZE_FLAG = _win.TRAY_MINIMIZE_FLAG

# The scan scripts share one browser profile directory, separate from the run's so the two
# browsers can be on screen at once. Passed to the window finder because its last-resort
# strategy matches on the profile in Chrome's command line — given the run's profile it would
# find the run's window.
SCAN_PROFILE = "browser_profile_discovery"


async def watch(page, log_prefix="scan", poll_ms=500, profile_name=SCAN_PROFILE):
    """Background task: mirror the shell's tray flag onto THIS script's scan browser window —
    minimize on Minimize to Tray, restore on Restore — even mid-scan.

    Prefers the full-tray win32 hide, so there is no taskbar button and the scan window
    behaves exactly like the run's; falls back to a CDP minimize if the OS lookup finds
    nothing, so the window still leaves the desktop. Never fatal; ends when the page or its
    context goes away, which is how a finished scan stops it.
    """
    if sys.platform != 'win32':
        return
    # A CDP session on THIS page's own window — a position-proof and title-proof fallback for
    # when the win32 lookup comes up empty.
    _cdp = _wid = None
    try:
        _cdp = await page.context.new_cdp_session(page)
        _wid = (await _cdp.send("Browser.getWindowForTarget"))["windowId"]
    except Exception:
        pass

    hidden_hwnd = None      # remembered win32 target, so restore works while minimized
    cdp_minimized = False   # True when we used the CDP fallback
    warned = False          # say ONCE that we could not find the window, not every 500ms
    while True:
        try:
            want_hidden = os.path.exists(TRAY_MINIMIZE_FLAG)
            if want_hidden and hidden_hwnd is None and not cdp_minimized:
                hwnd = _win._win_find_automation_hwnd(profile_name)
                if hwnd:
                    _win._win_set_tray_hidden(hwnd, True)
                    hidden_hwnd = hwnd
                    warned = False
                    print(f"  [tray] {log_prefix} window minimized to tray", flush=True)
                elif _cdp and _wid is not None:
                    try:
                        await _cdp.send("Browser.setWindowBounds",
                                        {"windowId": _wid, "bounds": {"windowState": "minimized"}})
                        cdp_minimized = True
                        print(f"  [tray] {log_prefix} window minimized "
                              f"(taskbar button remains — the window lookup found nothing)",
                              flush=True)
                    except Exception:
                        pass
                elif not warned:
                    # SAY SO. The old version failed silently here, which is why "minimize to
                    # tray does nothing" had to be reported by eye instead of read in a log.
                    warned = True
                    print(f"  [tray] {log_prefix}: asked to hide but could not find the "
                          f"window and CDP is unavailable — it will stay on screen",
                          flush=True)
            elif not want_hidden and (hidden_hwnd is not None or cdp_minimized):
                if hidden_hwnd is not None:
                    _win._win_set_tray_hidden(hidden_hwnd, False)
                    hidden_hwnd = None
                if cdp_minimized and _cdp and _wid is not None:
                    try:
                        await _cdp.send("Browser.setWindowBounds",
                                        {"windowId": _wid, "bounds": {"windowState": "normal"}})
                    except Exception:
                        pass
                    cdp_minimized = False
                    try:                       # now un-minimized — lift it on top too
                        _r = _win._win_find_automation_hwnd(profile_name)
                        if _r:
                            _win._win_raise_to_front(_r)
                    except Exception:
                        pass
                print(f"  [tray] {log_prefix} window restored", flush=True)
        except Exception:
            pass
        try:
            await page.wait_for_timeout(poll_ms)
        except Exception:
            return   # page/context gone — scan ended
