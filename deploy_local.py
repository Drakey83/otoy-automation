"""Copy this folder's code into the installed app — the half that was missing.

WHY THIS EXISTS. verify_deploy.py answers "is the installed app running the code in this
folder?", and it has been answering NO for days while nobody noticed, because there was nothing
to say yes with. Every fix made here stayed here. The hover-video regression reported on
2026-08-17 was not a regression at all: the commit that fixed it — "Hover video starts instantly
again — it was the decoder, not the download" — had never reached the installed app, which was
still running an engine from three days earlier. "This keeps breaking" was the same fix never
arriving, over and over.

Building a whole installer to test a one-line change is why that kept happening. This is the
cheap path: the same payload the installer ships, copied in place.

THE FILE LIST IS THE INSTALLER'S OWN, read out of build_windows.bat by verify_deploy rather than
written out again here. A second list would drift from the first, and the failure mode of a
deploy that copies ALMOST everything is a module importing a stale sibling — which is exactly the
class of bug this project spent a week on.

WHAT IT DELIBERATELY DOES NOT TOUCH. The installed app owns data that must survive: the
catalogues, run_log.json, learned_constraints.json, model_hints, credentials.json, the browser
profiles, the thumbnail cache, schedules.json and ui_prefs.json. None of those are in the
payload, so none of them are copied — but the guard below is explicit anyway, because a deploy
tool that quietly overwrote months of learning would be worse than no deploy tool.

CLOSE THE APP FIRST. Windows will not let a running process's files be replaced, and a partial
copy is the one outcome worse than not copying at all. It refuses rather than half-finishing.

    python -X utf8 deploy_local.py          copy, then verify
    python -X utf8 deploy_local.py --dry    show what would change
"""
import os
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import server_state as _state
import verify_deploy as _vd                                              # noqa: E402

INSTALL = _vd.INSTALL
DRY = "--dry" in sys.argv

# Named, not inferred. Anything matching these is the user's own data and is never written, even
# if it somehow appears in the payload list.
NEVER_TOUCH = (
    "models_discovered", "run_log.json", "learned_constraints.json", "model_hints",
    "model_costs", "credentials.json", "schedules.json", "ui_prefs.json",
    "dashboard_prefs.json", "browser_profile", "_thumb_cache", "media_upload",
    "reference_images", "slack_config.json", "media_durations.json",
)


def protected(name):
    low = name.lower()
    return any(p.lower() in low for p in NEVER_TOUCH)


def main():
    if not os.path.isdir(INSTALL):
        print(f"No installed app at {INSTALL}")
        return 1

    # A running app holds its own files open, and a half-copied install is worse than a stale
    # one — it is the shape where a module imports a sibling that no longer matches it.
    #
    # ASKED PROPERLY: is anything ACTUALLY running, not merely is a flag lying about. A run that
    # dies without tidying up — the site went down mid-run, the app was closed under it, a kill
    # — leaves its flag behind, and this refused every deploy from then on with nothing to wait
    # for. The server already answers this question correctly for its own status poll, so the
    # same rule is used here rather than a second, weaker one: a flag whose process is gone is
    # cleared and reported, exactly as the server would have on its next poll.
    #
    # The server can only do that while the app is OPEN, which is precisely when it is not the
    # deploy's problem — so this is the case it cannot cover.
    running = []
    for flag in ("automation_running.flag", "discovery_running.flag", "sync_running.flag"):
        path = os.path.join(INSTALL, flag)
        if not os.path.exists(path):
            continue
        if _state._flag_is_live(path):
            running.append(flag)
        else:
            print(f"  cleared a stale {flag} — the flag was there, the process was not")
    if running:
        print(f"REFUSING: the installed app is busy ({', '.join(running)}).")
        print("Let it finish, or cancel it, then run this again.")
        return 1

    payload = _vd.payload_from_build_script()
    if not payload:
        print("Could not read the payload list out of build_windows.bat.")
        return 1

    # A MEDIA POOL THE INSTALL HAS NEVER HEARD OF.
    #
    # media_upload/ is in NEVER_TOUCH and must stay there — it is the owner's curated data and
    # a deploy that overwrites it destroys work. But "never overwrite" quietly became "a new
    # pool never arrives": media_upload/Songs was added to the repo, wired into the router, and
    # the installed app went on handing Minimax Music spoken word, because the folder simply
    # did not exist there. The deploy said "clean" and was, by its own rule.
    #
    # ADDITIVE ONLY, and that is the whole design: a pool the install already has is left
    # completely alone, files and all. Only a folder that is MISSING is created, and only for
    # the pools the engine itself names — so this can add what the code needs and can never
    # take away what the owner put there.
    try:
        import importlib.util as _il
        _spec = _il.spec_from_file_location(
            "_vbp", os.path.join(BASE, "tools", "verify_build_payload.py"))
        _vbp = _il.module_from_spec(_spec)
        _spec.loader.exec_module(_vbp)
        for _pool in sorted(_vbp.pools_from_source(BASE)):
            _s = os.path.join(BASE, "media_upload", _pool)
            _d = os.path.join(INSTALL, "media_upload", _pool)
            if os.path.isdir(_s) and not os.path.exists(_d):
                if DRY:
                    print(f"  would add media pool {_pool}/ ({len(os.listdir(_s))} files) — "
                          f"the install has never had it")
                else:
                    shutil.copytree(_s, _d)
                    print(f"  added media pool {_pool}/ ({len(os.listdir(_d))} files) — the "
                          f"install had no such folder, and the engine reads it by name")
    except Exception as _e:
        print(f"  (could not check for new media pools: {str(_e)[:70]})")

    copied, skipped, failed = [], [], []
    for name in payload:
        src = os.path.join(BASE, name)
        if not os.path.exists(src) or protected(name):
            continue
        dst = os.path.join(INSTALL, name)
        try:
            if os.path.exists(dst) and _vd.digest(src) == _vd.digest(dst):
                skipped.append(name)
                continue
            if DRY:
                copied.append(name)
                continue
            os.makedirs(os.path.dirname(dst) or INSTALL, exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(name)
        except OSError as e:
            failed.append(f"{name} ({e})")

    # The built interface, which is a directory rather than a payload entry.
    ui_src, ui_dst = os.path.join(BASE, "_ui"), os.path.join(INSTALL, "_ui")
    ui_note = ""
    if os.path.isdir(ui_src):
        if DRY:
            ui_note = "_ui would be replaced"
        else:
            try:
                # Replaced wholesale rather than merged: a stale hashed bundle left beside a new
                # one is how an old interface goes on being served with everything looking fine.
                if os.path.isdir(ui_dst):
                    shutil.rmtree(ui_dst)
                shutil.copytree(ui_src, ui_dst)
                ui_note = "_ui replaced"
            except OSError as e:
                failed.append(f"_ui ({e})")

    print(f"source : {BASE}")
    print(f"install: {INSTALL}")
    print()
    print(f"  {len(copied)} file(s) {'would be ' if DRY else ''}copied, "
          f"{len(skipped)} already identical")
    if ui_note:
        print(f"  {ui_note}")
    for f in failed:
        print(f"  FAILED: {f}")
    if copied and len(copied) <= 40:
        for c in copied:
            print(f"      {c}")
    if failed:
        print("\nSomething is holding those files. Close the app and try again.")
        return 1
    if DRY:
        return 0

    print("\nverifying…\n")
    return subprocess.run([sys.executable, "-X", "utf8",
                           os.path.join(BASE, "verify_deploy.py")]).returncode


if __name__ == "__main__":
    sys.exit(main())
