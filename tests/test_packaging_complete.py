"""Every module the app imports must actually be in the package.

This has now happened twice. The packager copies an explicit list of .py files, and a new
module that isn't added to it is simply absent from the installed app.

The first time it took out the whole scheduling feature - schedule_tasks, run_scheduled,
slack_notify and tray_watch were all missing, so an installed copy could register
nothing, run nothing on a schedule and report nothing.

The second was quieter and worse: browser_session.py, the shared cookie jar. Its import
is wrapped in a try/except so that a missing module degrades instead of crashing - which
meant the packaged app would have gone on asking for a second login, with nothing on
screen to say why.

Reads the packaging list and the imports; runs in under a second and needs no build.
"""
import ast, os, re, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


BAT = os.path.join(BASE, "build_windows.bat")
with open(BAT, encoding="utf-8", errors="replace") as f:
    bat = f.read()

# The for(...) list of files the packager copies. Comment lines start with :: and batch
# would treat them as filenames inside the list, so they are excluded there and here.
# There are several for(...) loops in this script — one expands a python3._pth glob,
# others copy other things. Pick the one that actually lists the modules rather than
# whichever comes first, which is what made this look like an empty list.
# THE ONE PARSER (B44, 2026-09-10): the rule this suite applied - the block that holds server.py -
# lives in source_watch now and the deploy gate reads the same one.
import source_watch                                                      # noqa: E402
packaged = set(source_watch.payload_from_build_script(bat))
chk("the packaging list was found", bool(packaged), "could not parse build_windows.bat")
print(f"  packaging list holds {len(packaged)} module(s)")

# Every .py sitting beside this project that a shipped module imports.
local_modules = {f[:-3] for f in os.listdir(BASE)
                 if f.endswith(".py") and os.path.isfile(os.path.join(BASE, f))}

missing = {}
for entry in sorted(packaged):
    path = os.path.join(BASE, entry)
    if not os.path.exists(path):
        continue
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            tree = ast.parse(f.read(), filename=entry)
    except SyntaxError as e:
        chk(f"{entry} parses", False, e)
        continue
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
    # Only LOCAL modules matter — stdlib and site-packages ship by other means.
    for mod in sorted(imported & local_modules):
        if mod + ".py" not in packaged and mod != entry[:-3]:
            missing.setdefault(mod + ".py", []).append(entry)

chk("every locally-imported module is packaged", not missing,
    {k: v for k, v in list(missing.items())[:5]})
if missing:
    print("\n  These are imported by shipped code but would be ABSENT from an install:")
    for mod, by in missing.items():
        print(f"    {mod}  <- imported by {', '.join(by)}")
    print("  Add them to the for(...) list in build_windows.bat.")

# The specific ones that were missed, pinned by name so a regression is unambiguous.
for must in ("browser_session.py", "schedule_tasks.py", "run_scheduled.py",
             "slack_notify.py", "tray_watch.py", "no_console.py"):
    chk(f"{must} is in the packaging list", must in packaged)

# DATA FILES the code needs, which the check above cannot see — it only follows imports.
#
# browser_icon.ico is exactly why this section exists. The automation applies it to the
# automation browser's window so that window carries OTOY branding instead of Chrome's
# default. It sat in the repo and was never in the packaging list, so every installed copy
# silently showed the stock Chrome-for-Testing icon. Nothing failed and nothing logged;
# the branding was simply absent, and it took someone noticing the taskbar to catch it.
print("\n  data files the code reads by name:")
for asset in ("browser_icon.ico",):
    in_list = asset in bat
    on_disk = os.path.exists(os.path.join(BASE, asset))
    chk(f"{asset} is in the packaging list", in_list,
        "referenced by the code but never copied into the build")
    chk(f"{asset} exists to be copied", on_disk)


print("A SIGNED-IN BROWSER SESSION IS NEVER TRACKED")

# THIS HAPPENED. `browser_profile_viewer/` — the profile the result viewer uses — was the only
# one of five that .gitignore did not name, because it does not exist until somebody clicks a
# card for the first time, so nobody had ever seen it sitting in `git status`. Four hundred and
# fifty of its files, cookies included, went into a commit under `git add -A`.
#
# NAMED BY SHAPE, NOT BY LIST. Ignoring the five that exist today would leave the sixth to be
# found the same way. Every one of them is a Chromium user-data directory holding the same
# signed-in session, and every one is called browser_profile-something — so the rule is that
# pattern, and a new one is covered before it is written.
import subprocess as _sub                                              # noqa: E402
_tracked = _sub.run(["git", "ls-files"], cwd=BASE, capture_output=True, text=True).stdout
_bad = sorted({ln.split("/")[0] for ln in _tracked.splitlines()
               if ln.startswith("browser_profile") and "/" in ln})
chk("no browser profile directory is in the repository", not _bad,
    "%s — these hold a live signed-in session to the site, and a repository is the one place "
    "they must never be" % ", ".join(_bad))

# AND THE IGNORE RULE COVERS THE ONES ON DISK, so the next `git add -A` cannot re-add them.
_on_disk = sorted(d for d in os.listdir(BASE)
                  if d.startswith("browser_profile") and os.path.isdir(os.path.join(BASE, d)))
for _d in _on_disk:
    _r = _sub.run(["git", "check-ignore", "-q", _d + "/"], cwd=BASE)
    chk("  %s is ignored" % _d, _r.returncode == 0,
        "it exists on this machine and nothing stops the next commit sweeping it in")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)