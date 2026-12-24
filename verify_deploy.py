"""Is the INSTALLED app actually running the code in this folder?

WHY THIS EXISTS. On 2026-08-07 every test was green, the engine was split into 19 modules,
and the installed app could not find a single model on the website. Two separate reasons, and
this script covers the second one:

  1. Fourteen helper references were left behind by the split. That is now caught by
     tests/test_binding_cohesion.py section 8.
  2. Everything green was measured against THIS folder, while the installed app at
     %LOCALAPPDATA%\\Programs\\OTOY Automation was several files behind. Tests import from the
     source tree. The app does not. Nothing compared the two.

So: after deploying, run this. It answers one question — does the installed app hold exactly
the files this folder holds — and it answers it by hash, not by date, because a file copied
with its timestamp preserved looks current and can still be wrong.

    python -X utf8 verify_deploy.py

Read-only. It never writes, copies, or deletes anything; it reports and exits 1 on a mismatch
so a build script can stop on it.
"""
import hashlib
import io
import json
import os
import sys

import source_watch                                        # the one watch-list (D16)

BASE = os.path.dirname(os.path.abspath(__file__))

# The install location the NSIS installer uses. Overridable for a non-default install.
INSTALL = os.environ.get("OTOY_INSTALL_DIR") or os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation")


def payload_from_build_script():
    """The list of Python files build_windows.bat actually ships.

    Read from the batch file rather than duplicated here ON PURPOSE: a second hand-maintained
    copy of this list is exactly the thing that goes stale, and a stale list here would report
    a clean deploy while a missing module sat in the gap.
    """
    bat = os.path.join(BASE, "build_windows.bat")
    with open(bat, encoding="utf-8", errors="replace") as f:
        src = f.read()
    # THE ONE PARSER (B44, 2026-09-10) - see source_watch.payload_from_build_script for the block
    # this used to anchor on, and why that was the wrong one.
    return source_watch.payload_from_build_script(src)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _relative_files(root):
    """Every file under root, at every depth, named relative to it."""
    out = []
    for here, _dirs, files in os.walk(root):
        for f in files:
            out.append(os.path.relpath(os.path.join(here, f), root))
    return sorted(out)


# What the interface is compiled FROM. If any of these is newer than the compiled output, the
# window is showing something other than what this folder says.
_SOURCE_DIRS = (os.path.join("frontend", "src"),)
# Named once, in source_watch (D16): the interface-staleness check below and the sweep's
# watch-list must agree on what the interface is built from.
_SOURCE_FILES = tuple(os.path.join("frontend", f) for f in source_watch.FRONTEND_BUILD_FILES)


def _source_paths():
    """Every file a browser suite could be affected by — the engine, the server, the interface,
    and the SHELL AND PACKAGING that decide what any of it looks like when it runs.

    Kept in step with tests/run_all.py's _source_files, which carries the full reasoning: the
    last two were missing from both, so editing the Rust shell, the installer script, a .bat
    entry point or package.json created no coverage debt at all — while every one of them
    decides what the window IS.
    """
    # ONE LIST, BUILT ONCE, IN source_watch.py (D16, 2026-09-10) - the sweep's coverage stamp
    # and this deploy gate read the same list, so they cannot drift again.
    return source_watch.watched_source_files(BASE)


def _newest_source():
    """The most recently edited interface source file, and when."""
    newest, newest_file = 0.0, ""
    candidates = [os.path.join(BASE, f) for f in _SOURCE_FILES]
    for d in _SOURCE_DIRS:
        root = os.path.join(BASE, d)
        candidates += [os.path.join(root, f) for f in _relative_files(root)] \
            if os.path.isdir(root) else []
    for path in candidates:
        if not os.path.exists(path):
            continue
        when = os.path.getmtime(path)
        if when > newest:
            newest, newest_file = when, path
    return newest, newest_file


def main():
    if not os.path.isdir(INSTALL):
        print(f"No installed app at {INSTALL}")
        print("Nothing to verify. Set OTOY_INSTALL_DIR if it lives somewhere else.")
        return 0

    payload = payload_from_build_script()
    # THE REVERSE CHECK (B44, 2026-09-10). A module in the repo but never added to the payload
    # list was invisible: the checks below compare the install against the payload, and a file the
    # payload never named is missing from every teammate's install with nothing to say so. Every
    # root module must be shipped or be on source_watch.NOT_SHIPPED by name, with the reason there.
    _unshipped = sorted(f for f in os.listdir(BASE) if f.endswith(".py")
                        and f not in payload and f not in source_watch.NOT_SHIPPED)
    if _unshipped:
        print("REFUSING: root module(s) neither in build_windows.bat's payload nor on"
              " source_watch.NOT_SHIPPED: " + ", ".join(_unshipped))
        return 1
    if not payload:
        print("Could not read the payload list out of build_windows.bat — check its `for %%f in (`"
              " block.")
        return 1

    missing, stale, ok_count = [], [], 0
    for name in payload:
        src = os.path.join(BASE, name)
        dst = os.path.join(INSTALL, name)
        if not os.path.exists(src):
            continue                      # listed but not in the repo; the build script skips it too
        if not os.path.exists(dst):
            missing.append(name)
        elif digest(src) != digest(dst):
            stale.append(name)
        else:
            ok_count += 1

    # Orphans: a module that was deleted or renamed here but is still sitting in the install.
    # Python imports whatever it finds, so a leftover file can shadow the real one and run code
    # that no longer exists in this folder.
    payload_set = set(payload)
    orphans = [f for f in os.listdir(INSTALL)
               if f.endswith(".py") and f not in payload_set
               and not os.path.exists(os.path.join(BASE, f))]

    print(f"source : {BASE}")
    print(f"install: {INSTALL}")
    print()
    print(f"  {ok_count} file(s) identical")
    for label, items, why in (
            ("MISSING from the installed app", missing,
             "the app will fail to import on launch"),
            ("STALE in the installed app", stale,
             "the app is running code this folder no longer contains"),
            ("ORPHANED in the installed app", orphans,
             "deleted here but still there; it can shadow the real module")):
        if items:
            print(f"  {len(items)} {label} — {why}")
            for i in items:
                print(f"      {i}")

    ui_src, ui_dst = os.path.join(BASE, "_ui"), os.path.join(INSTALL, "_ui")
    if os.path.isdir(ui_src):
        if not os.path.isdir(ui_dst):
            print("  _ui MISSING from the installed app — the window will load nothing")
            missing.append("_ui")
        else:
            # EVERY file, at every depth. This used to list only the top level and wave through
            # anything that was a directory — which is where the entire interface lives: _ui holds
            # index.html and a single `assets` folder, so the stylesheet and the whole React bundle
            # sat inside the one entry the check skipped.
            here, there = _relative_files(ui_src), set(_relative_files(ui_dst))
            bad = [n for n in here if n not in there
                   or digest(os.path.join(ui_src, n)) != digest(os.path.join(ui_dst, n))]
            if bad:
                print(f"  _ui differs: {bad} — rebuild with build.bat, then redeploy")
                stale.append("_ui")
            else:
                print(f"  _ui identical ({len(here)} files, all depths)")

            # Leftovers are a different thing from a mismatch, and must not be reported as one.
            # Vite names every bundle by its content hash, so each build leaves the previous
            # build's files behind unless something deletes them. They are inert — index.html
            # names exactly one stylesheet and one script — so this counts them and moves on
            # rather than failing a deploy that is otherwise correct.
            left = sorted(there - set(here))
            if left:
                print(f"  {len(left)} leftover file(s) from older builds are still in the "
                      f"installed _ui — harmless, nothing points at them")

    # AND IS THAT BUILD MADE FROM TODAY'S SOURCE? Everything above compares the installed app
    # with the BUILT interface, and agrees perfectly when the build itself is out of date — which
    # is not a hypothetical: a palette change was written, tested, committed and reported as
    # deployed while the window kept showing the old colours, because the build never ran and
    # both sides of this comparison were equally stale. The check said clean, and it was right
    # about the only question it was asking.
    #
    # Dates, not hashes, and deliberately: there is no hash of "what this source would compile
    # to" without compiling it, and this script is read-only. Source files are edited in place,
    # so their timestamps are real ones.
    newest, newest_file = _newest_source()
    stamp = os.path.join(BASE, "_ui", "index.html")
    if newest and os.path.exists(stamp):
        built = os.path.getmtime(stamp)
        if newest > built + 1:
            mins = (newest - built) / 60.0
            print(f"  INTERFACE SOURCE IS NEWER THAN THE BUILD by {mins:.0f} min "
                  f"({os.path.relpath(newest_file, BASE)}) — run build.bat, then redeploy")
            stale.append("frontend/src")
        else:
            print("  _ui was built from the current interface source")

    # AND HAS ANYTHING ACTUALLY CHECKED THIS CODE? Everything above asks whether the installed
    # app matches the repo. It can be perfectly clean and still be a deploy of code some suites
    # have never seen.
    #
    # The deferred set is small now and named by the runner rather than counted here — this
    # comment said "34 of the 106" for a long time and both numbers had drifted. Four suites
    # share the app's signed-in profile and cannot run while it is open (and this app's whole
    # job is to be open for hours); the rest are deferred only for being measurably slow.
    # The runner prints exactly which, with the reason, every time.
    #
    # A deploy is the moment that stops being acceptable, so here it is a fact rather than a
    # reminder: the suites either have passed against this code or they have not, and if they
    # have not, this is not a verified deploy. Clearing it costs one full sweep with the app
    # closed. That is also the only honest way to say "deploy is clean".
    unchecked = []
    try:
        with io.open(os.path.join(BASE, "tests", ".last_full_sweep.json"),
                     encoding="utf-8") as fh:
            since = json.load(fh).get("source_mtime", 0)
        for path in _source_paths():
            if os.path.getmtime(path) > since:
                unchecked.append(os.path.relpath(path, BASE))
    except (OSError, ValueError):
        unchecked = ["(the deferred suites have never completed a full sweep here)"]

    if unchecked:
        print(f"  {len(unchecked)} file(s) the deferred suites have NOT been run against:")
        for name in sorted(unchecked)[:5]:
            print(f"      {name}")
        if len(unchecked) > 5:
            print(f"      ...and {len(unchecked) - 5} more")
        print("      close the app and run:  python -X utf8 tests/run_all.py")
    else:
        print("  every suite, browser ones included, has passed against exactly this code")

    print()
    if missing or stale or orphans:
        print("DEPLOY IS NOT CLEAN — the installed app is not running this code.")
        return 1
    if unchecked:
        print("DEPLOY IS NOT VERIFIED — the installed app matches this code, but the deferred "
              "suites have not run against it.")
        return 1
    print("Deploy is clean: the installed app is running exactly this code.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
