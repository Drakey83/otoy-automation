"""Stop helper processes flashing black console windows on the desktop.

Import this FIRST in any script that spawns subprocesses. Importing it is the whole
effect — there is nothing to call.

WHY IT EXISTS AS ITS OWN MODULE. This suppression used to live inside server.py, applied
as a side effect of importing it. That covered the server and anything it started, and
nothing else — and the processes that actually spawn the most helpers do NOT import
server: otoy_automation.py, discover_models.py, sync_popular_favorites.py and
tray_watch.py all run standalone. Playwright starts a Node driver and its own utilities
for every browser it opens, so a run or a scan meant a burst of black windows blinking on
screen, each too brief to read. Reported repeatedly as "terminal windows popping up all
the time"; a first fix widened server.py's version to non-packaged builds, which was
correct and still missed all four of these.

One module, imported by everything that needs it, is the version that cannot be
half-applied.

WHAT IT DOES NOT TOUCH. Anything that explicitly asks for a window keeps it: the check
below only fills in `creationflags` when the caller did not specify any. Discovery views
that deliberately request CREATE_NEW_CONSOLE, and the run launcher that pairs
CREATE_NEW_CONSOLE with SW_HIDE (Playwright's Node driver needs a real console to exist,
just not a visible one), are unaffected.

It also cannot hide the console a developer started the script from. That window belongs
to the parent process; this only governs children.
"""

import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000

if sys.platform == "win32" and not getattr(subprocess, "_otoy_no_console", False):
    _orig_popen_init = subprocess.Popen.__init__

    def _popen_no_console(self, *args, **kwargs):
        # Only when the caller expressed no opinion. A subprocess that asks for a console
        # wants one, and overriding that would break the discovery views.
        if not kwargs.get("creationflags"):
            kwargs["creationflags"] = CREATE_NO_WINDOW
        _orig_popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _popen_no_console
    # Guard against double-patching: several of these modules import each other, and
    # wrapping the wrapper would still work but makes tracebacks needlessly deep.
    subprocess._otoy_no_console = True
