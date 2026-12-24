"""Nothing decides "is anyone looking?" from `document.hidden` alone.

THE DEFECT, AND WHY IT WAS INVISIBLE. Every repeating poll and every animation gate in the
interface asked `document.hidden`. That is the correct question for a browser tab. This is not a
browser tab: the dashboard window is hidden by the desktop shell calling Win32
`ShowWindow(SW_HIDE)` from its flag-watcher thread, and in WebView2 `document.visibilityState`
follows `CoreWebView2Controller.IsVisible` — which a window-level hide does not necessarily
toggle. Nobody had ever checked which way it goes.

If it does not flip, the cost is the whole point of the app: a run takes hours and the window is
in the tray for nearly all of it, by design. Every poll at full rate and every animation
compositing, all night, to paint a window that is not on screen.

THE FIX DOES NOT DEPEND ON THE ANSWER, and that is deliberate — finding out would mean hiding
the owner's window and watching request volume, and the fix should not wait on an experiment.
`utils/appHidden` ORs the browser's signal with the tray flag: if `document.hidden` works, this
changes nothing; if it does not, the flag covers it.

WHY THE FLAG IS THE COMPLETE ANSWER rather than a second guess. Both Tauri commands that could
hide the window — `hide_to_tray` and `minimize_all_to_tray` — have no caller anywhere in the
project. Tauri 2 blocks command calls from the http:// origin the interface loads over, which is
exactly why the Minimize-to-Tray button posts to the Python server instead. The shell's watcher
thread hides the window while `tray_minimize.flag` exists and shows it when the file goes away.
There is no path that hides this window without that file.

The logic itself is driven in tests/frontend_units.ts section 8. This file guards the wiring
around it: that the server reports the flag, that the button latches, that the poll clears it,
and — the part that decays — that no new timer goes back to asking the browser directly.
"""
import ast
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import time as _t
_started_at = _t.time()
SRC = os.path.join(BASE, "frontend", "src")


def read(rel):
    return io.open(os.path.join(BASE, rel), encoding="utf-8", errors="replace").read()


print("1) THE SERVER REPORTS WHETHER THE WINDOW IS IN THE TRAY")
# Driven against the real handler's real payload rather than read out of the source, because
# what matters is that a poll ANSWERS with it — a key computed and not returned looks identical
# in a grep.
import server_state as _state                                            # noqa: E402
import server_routes_run                                                 # noqa: E402

# IN A SANDBOX, NEVER THE REAL FOLDER. The first version wrote tray_minimize.flag straight into
# the install directory, which is not a test fixture — it is the live control the desktop shell
# watches. Writing it there while the app is open MINIMISES THE USER'S WINDOW, and leaving one
# behind after a crash would hide it on the next launch. It also made this suite and
# test_scan_browser_hides_to_tray fight over the same file, which is how a full sweep produced a
# failure neither of them showed on its own.
import tempfile                                                          # noqa: E402
_sandbox = tempfile.mkdtemp(prefix="otoy_tray_")
_real_base = _state.BASE_DIR
_state.BASE_DIR = _sandbox
flag_path = os.path.join(_sandbox, "tray_minimize.flag")
answered = {}


class _Probe(server_routes_run.RunRoutes if hasattr(server_routes_run, "RunRoutes") else object):
    """Just enough of a handler to catch what _get_status hands to _ok."""

    def _ok(self, payload):
        answered.clear()
        answered.update(payload)


probe = _Probe()
try:
    server_routes_run.RunRoutes._get_status(probe)
    chk("the status payload carries tray_hidden", "tray_hidden" in answered,
        f"keys: {sorted(answered)} — the interface has no other way to learn it is in the tray")
    chk("  and says no while the flag is absent", answered.get("tray_hidden") is False,
        str(answered.get("tray_hidden")))

    io.open(flag_path, "w", encoding="utf-8").write("1")
    server_routes_run.RunRoutes._get_status(probe)
    chk("  and yes while it is there", answered.get("tray_hidden") is True,
        str(answered.get("tray_hidden")))
except Exception as e:                                                   # noqa: BLE001
    chk("the status handler could be driven", False, repr(e))
finally:
    _state.BASE_DIR = _real_base
    import shutil                                                        # noqa: E402
    shutil.rmtree(_sandbox, ignore_errors=True)
    chk("the real folder was never touched",
        not os.path.exists(os.path.join(_real_base, "tray_minimize.flag"))
        or os.path.getmtime(os.path.join(_real_base, "tray_minimize.flag")) < _started_at,
        "this suite wrote the live tray control; with the app open that minimises the window")


print("\n2) THE INTERFACE ASKS appHidden, NOT THE BROWSER")
# THE CLASS, AND THE PART THAT DECAYS. Fixing the two current pollers is worth nothing if the
# next timer added to this interface reaches for `document.hidden` again — which is the obvious
# thing to reach for, and correct everywhere except here.
offenders = []
for here, dirs, files in os.walk(SRC):
    dirs[:] = [d for d in dirs if d != "node_modules"]
    for f in files:
        if not f.endswith((".ts", ".tsx")):
            continue
        rel = os.path.relpath(os.path.join(here, f), BASE).replace("\\", "/")
        if rel.endswith("utils/appHidden.ts"):
            continue                     # the one place allowed to ask
        body = read(rel)
        code = "\n".join(ln for ln in body.splitlines()
                         if not ln.strip().startswith(("*", "//", "/*")))
        for m in re.finditer(r"document\.hidden|visibilityState", code):
            line = code[:m.start()].count("\n") + 1
            offenders.append(f"{rel}~{line}")
chk(f"only utils/appHidden reads the browser's visibility ({len(offenders)} elsewhere)",
    not offenders, "; ".join(offenders)
    + " — in this shell that signal may never change; ask isAppHidden() instead")


print("\n3) BOTH DIRECTIONS ARE WIRED")
btn = read("frontend/src/components/MinimizeToTrayButton.tsx")
chk("the button latches before it posts", "noteTrayMinimiseRequested()" in btn,
    "the status poll is up to two seconds away, and every timer runs at full rate until then")
chk("  and still posts to the server", "/api/minimize-tray" in btn,
    "the post is what the shell watches; the latch alone hides nothing")

status = read("frontend/src/hooks/useRunStatus.ts")
chk("the status poll reports the flag onwards", "noteTrayFlagFromStatus(" in status,
    "restoring the window is done by the shell and nothing else tells this document about it, "
    "so without this the interface stays at tray speed once it comes back")

poll = read("frontend/src/hooks/pollSchedule.ts")
chk("the shared poller decides its interval from it", "isAppHidden()" in poll)
vis = read("frontend/src/hooks/useVisibleInterval.ts")
chk("and so does the layout-measuring timer", "isAppHidden()" in vis)


print("\n4) THE ASSUMPTION UNDERNEATH IT IS STILL TRUE")
# The flag is the complete answer ONLY because nothing else can hide the window. If a caller for
# either Tauri command ever appears, or the interface starts invoking Tauri directly, that stops
# being true and this whole approach needs revisiting rather than silently half-working.
rs = read("frontend/src-tauri/src/main.rs")


def called_from_typescript(name):
    """Is this Tauri command actually invoked — as opposed to merely mentioned?

    COMMENTS ARE STRIPPED FIRST, and the first version of this did not do that, so it reported
    both commands as called: `utils/appHidden`'s own note names them while explaining that
    nothing calls them. A check that matches its own documentation is precisely the fault
    tests/test_no_assertion_is_hollow exists to catch, arriving in a brand-new file written to
    catch a different one.
    """
    for here, dirs, files in os.walk(SRC):
        dirs[:] = [d for d in dirs if d != "node_modules"]
        for f in files:
            if not f.endswith((".ts", ".tsx")):
                continue
            rel = os.path.relpath(os.path.join(here, f), BASE).replace("\\", "/")
            body = read(rel)
            body = re.sub(r"/\*[\s\S]*?\*/", "", body)
            code = "\n".join(ln for ln in body.splitlines()
                             if not ln.strip().startswith("//"))
            if name in code:
                return True
    return False


for cmd in ("hide_to_tray", "minimize_all_to_tray"):
    chk(f"nothing in the interface invokes {cmd}", not called_from_typescript(cmd),
        "Tauri 2 blocks command calls from this origin, so it would not work — and if it ever "
        "does, the window can be hidden without the flag and appHidden stops being complete")

chk("the shell still hides on the flag file", "tray_minimize.flag" in rs
    and "want_hidden = flag.exists()" in rs,
    "if the shell stops keying off this file, the server reporting it means nothing")

# A LAUNCH ALWAYS SHOWS THE WINDOW.
#
# The flag is a signal - 'hide now' - and the only things that cleared it were clicking the tray
# icon and a login prompt needing to be seen. Nothing cleared it at startup, so closing the app
# while it sat in the tray left the file behind and the NEXT launch went straight back there:
# process running, server answering on 8765, and no window at all. Windows 11 hides a new tray
# icon by default, so there is nothing on screen to click either - the app reads as broken.
#
# Reproduced exactly that way while opening it for a test, which is the only reason it was found
# rather than being lived with.
_srv = io.open(os.path.join(_real_base, 'server.py'), encoding='utf-8').read()
_start = _srv[_srv.find('_revert_pending_switch('):]
chk('a launch clears a leftover tray-minimize flag',
    'tray_minimize.flag' in _start[:2000] and 'os.remove(_tray_flag)' in _start[:2000],
    'without this, an app closed while minimised never shows a window again on the next launch')
# AND IT IS CLEARED BEFORE THE SHELL CAN READ IT. The shell polls this file to decide whether to
# hide; clearing it after the server starts serving would be a race the app loses on a fast
# machine - the window would flicker into the tray and stay there. Order is the assertion.
_i_clear = _srv.find('os.remove(_tray_flag)')
_i_serve = _srv.find('serve_forever()')
chk('  and clears it before the shell can act on it',
    _i_clear > 0 and _i_serve > _i_clear,
    'the flag is cleared after the server is already serving, so the shell can read it first '
    'and hide the window anyway')

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
