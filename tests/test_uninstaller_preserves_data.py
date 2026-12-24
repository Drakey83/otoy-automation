"""Uninstalling must not destroy the user's own data.

WHAT WAS WRONG. installer.nsi's entire uninstall of the app folder was one line —
`RMDir /r "$INSTDIR"` — and that folder is also where the app keeps everything it has been told
or has learned: the Slack token, every saved schedule, favourites, per-model on/off and
show/hide choices, learned field limits, learned per-model costs, the sign-in. The owner's own
upgrade instruction to his team is "uninstall the old one, install the new one", so uninstalling
destroyed exactly the setup that takes longest to recreate — and the symptom afterwards is a
scheduled run that fires and posts nothing to Slack, which looks like a completely different bug.

The second half: nine-plus files are BOTH shipped in the payload AND added to as the app runs.
Even with a perfect uninstaller, a reinstall handed the build's copies back over the user's own.

WHY NOT "INSTALL IT ONLY IF ABSENT". That was the first design and it is wrong: "Update All
Models" deliberately DELETES all four catalogs and leaves Beta-Prod and Production empty for
hours or days by design, so absent does not mean new machine. Installing in that window would
have written the BUILD MACHINE's model selections onto a teammate — on an app that spends
credits per model and runs unattended. The installer therefore decides from whether a previous
uninstaller is present, i.e. whether this is an existing install.

Nothing in the suite can run a real installer, so this pins the properties that must hold, and
the owner's manual checklist covers the rest. Every check here corresponds to a failure mode
that was found by attacking the design, not invented.
"""
import os
import re
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


nsi = read("installer.nsi")
uninstall = nsi[nsi.index('Section "Uninstall"'):]
install = nsi[nsi.index('Section "Install"'):nsi.index('Section "Uninstall"')]


def code_only(text):
    """The same text with NSIS comment lines removed.

    Needed because this file documents the traps it avoids by NAME — the comment explaining
    why /REBOOTOK must never appear contains the string /REBOOTOK, and a naive search then
    fails on the very comment that prevents the bug.
    """
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(";"))


uninstall_code = code_only(uninstall)

print("1) the uninstaller never wipes the install folder")
chk("no recursive delete of the install folder itself",
    not re.search(r'RMDir\s+/r\s+"\$INSTDIR"\s*$', uninstall, re.M),
    "this single line is the original bug — it destroys the Slack token and every schedule")
chk("the folder is only removed non-recursively",
    re.search(r'^\s*RMDir\s+"\$INSTDIR"\s*$', uninstall, re.M) is not None,
    "so it disappears when empty and survives when the user's data is still there")

print("\n2) no reboot-delayed deletion anywhere near that folder")
# Delete /REBOOTOK on $INSTDIR would schedule the PRESERVED files for deletion AFTER the
# uninstaller had already reported success — data loss with no visible cause.
chk("no /REBOOTOK", "/REBOOTOK" not in uninstall_code)
chk("no SetRebootFlag", "SetRebootFlag" not in uninstall_code)

print("\n3) it deletes from a manifest the BUILD generated")
chk("the manifest is read", "uninstall_manifest.txt" in uninstall)
chk("entries are typed (directory vs file)", '$2 == "D "' in uninstall and '$2 == "F "' in uninstall)
chk("a missing manifest does NOT fall back to a wipe",
    "No install manifest found" in uninstall
    and not re.search(r'No install manifest found.{0,400}RMDir\s+/r\s+"\$INSTDIR"', uninstall, re.S),
    "guessing is what this whole change exists to stop")

print("\n4) scheduled tasks are removed BEFORE anything is deleted")
# A schedule firing mid-uninstall launches the BUNDLED python, which then holds files open and
# makes the deletions fail — silently, since every step swallows its own errors.
chk("task removal precedes the file deletions",
    uninstall.index("Removing scheduled runs") < uninstall.index("uninstall_manifest.txt"),
    "otherwise a firing schedule locks the folder mid-uninstall")

print("\n5) the app's own bulk is reclaimed, but not its data")
for junk in ("browser_profile", "browser_profile_discovery", "_thumb_cache", "test-results",
             "__pycache__"):
    chk(f"{junk} is reclaimed", f'RMDir /r "$INSTDIR\\{junk}"' in uninstall)
for keep in ("slack_config.json", "claude_config.json", "schedules.json",
             "my_favorites.json", "ui_prefs.json",
             "browser_session.json", "logs"):
    chk(f"{keep} is never named for deletion", f'\\{keep}"' not in uninstall,
        "naming it is the only way it can be lost")

print("\n6) the installer can tell a fresh machine from an existing one")
chk("it checks for the previous uninstaller",
    '${FileExists} "$INSTDIR\\uninstall.exe"' in install,
    "deciding per-file breaks while Update All Models has legitimately emptied the catalogs")
chk("the accumulating files are seeded only on a fresh install",
    'ExistingInstall == "0"' in install and "OTOY_FILE_ACCUMULATING" in install)
chk("the bulk copy excludes them", "OTOY_FILE_BULK" in install)
chk("neither list is typed by hand in the installer",
    "_build_tmp\\installer_lists.nsh" in nsi,
    "two hand-maintained copies drift, and the drift is silent and destructive")
chk("the leftover tray flag is cleared on install",
    'Delete "$INSTDIR\\tray_minimize.flag"' in install,
    "a surviving tray flag makes the next install start with no visible window")

print("\n7) the build generates the lists, and fails if it cannot")
bat = read("build_windows.bat")
chk("the build runs the generator", "write_install_lists.py" in bat)
chk("and aborts if it fails", "would not know what it is allowed to delete" in bat)
# THE INVOCATION, not the first mention: since B44 (2026-09-10) the script is also named in a
# prerequisite guard at the top of the build, so its first mention is no longer where it runs.
_gen = r'python -X utf8 "%SRC%tools\write_install_lists.py"'
chk("generated after the exe is in the payload",
    bat.index(_gen) > bat.index("Bundling the native Tauri shell"))
chk("and before the installer is compiled",
    bat.index(_gen) < bat.index('"%NSIS%" "%SRC%installer.nsi"'))

print("\n8) BEHAVIOUR — generate the lists and check what they say")
sys.path.insert(0, os.path.join(BASE, "tools"))
import importlib.util
_spec = importlib.util.spec_from_file_location(
    "_wil", os.path.join(BASE, "tools", "write_install_lists.py"))
_wil = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_wil)

tmp = tempfile.mkdtemp(prefix="otoy_lists_")
payload = os.path.join(tmp, "payload")
os.makedirs(os.path.join(payload, "python"))
os.makedirs(os.path.join(payload, "browsers"))
for f in ["server.py", "OTOY-Automation.exe", "README.md"] + _wil.ACCUMULATING:
    open(os.path.join(payload, f), "w").write("{}")
nsh = os.path.join(tmp, "lists.nsh")
rc = subprocess.run([sys.executable, "-X", "utf8",
                     os.path.join(BASE, "tools", "write_install_lists.py"), payload, nsh],
                    capture_output=True, text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
chk("the generator succeeds", rc.returncode == 0, rc.stdout + rc.stderr)
manifest = open(os.path.join(payload, "uninstall_manifest.txt"), encoding="utf-8").read()
listed = {l.split(" ", 1)[1] for l in manifest.splitlines() if l[:2] in ("D ", "F ")}

chk("program files ARE in the delete list", {"server.py", "OTOY-Automation.exe"} <= listed)
chk("shipped directories ARE in the delete list", {"python", "browsers"} <= listed)
chk("the installer's own additions are listed", {"app.ico", "uninstall.exe"} <= listed)
# THE LOAD-BEARING ONE. These are shipped, so a naive generator lists them — and then the
# uninstaller deletes the user's learned data. Caught exactly that way while building this.
leaked = sorted(set(_wil.ACCUMULATING) & listed)
chk("NO accumulating file is in the delete list", not leaked,
    f"these would be destroyed on uninstall: {leaked}")
chk("the manifest does not list itself", "uninstall_manifest.txt" not in listed)

nsh_text = open(nsh, encoding="utf-8").read()
chk("the bulk macro excludes every accumulating file",
    all(f'/x "{n}"' in nsh_text for n in _wil.ACCUMULATING))
chk("and the seeding macro installs every one of them",
    all(f'\\{n}"' in nsh_text for n in _wil.ACCUMULATING))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
