"""The build must refuse to ship an incomplete payload, and must not lie about succeeding.

THREE REAL DEFECTS this pins, all found in the build that actually shipped:

1. models_discovered.json — the MASTER catalog — was not in the payload. discover_models.py
   checks a model against it to decide whether an expensive per-model scan is needed, and
   run_scan_pipeline.py reads it to rebuild the requirements cheat sheet. Without it a fresh
   install re-scans every model on every environment (hours, silently) AND the cheat-sheet
   rebuild raises, prints one line, and returns as though it worked. That last part is why
   the cheat sheet stayed frozen for months on any machine that had not run a full scan.

2. The media-pool check listed SIX pools; the run engine reads ELEVEN. frame_pairs,
   images_body, images_garment, images_product and images_sketch were never checked at all.
   It also accepted a folder containing any file, so a pool holding only its README passed —
   as did reference_images with all ten angle sets empty, the default state of a fresh clone.

3. The build printed "BUILD COMPLETE" even when the installer failed to compile, and left
   the PREVIOUS build's installer sitting in the output folder, ready to be handed to someone.

The pool list now comes out of otoy_automation.py's own source, so it cannot fall behind a
rename — and the behaviour section below runs the verifier for real rather than reading it.
"""
import json
import os
import shutil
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


VERIFIER = os.path.join(BASE, "tools", "verify_build_payload.py")
NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0


def run_verifier(payload):
    r = subprocess.run([sys.executable, "-X", "utf8", VERIFIER, payload, "--source", BASE],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WINDOW)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


print("1) the build refuses to start without the master catalog")
bat = read("build_windows.bat")
chk("it checks for the master catalog", 'if not exist "%SRC%models_discovered.json"' in bat)
chk("and does so BEFORE deleting the previous build",
    bat.index('if not exist "%SRC%models_discovered.json"') < bat.index("[Clean] Removing previous build"),
    "checking later means a missing file costs a full download first")
chk("the message names the file and the folder", "Copy it from a machine that has one" in bat)

print("\n2) the master catalog is actually shipped")
chk("it is in the payload list",
    "\n    models_discovered.json\n" in bat,
    "this is the file whose absence froze the cheat sheet")

print("\n3) the working-copy scratch cache is not shipped")
chk("the media copy uses an exclude list", "/EXCLUDE:" in bat)
chk("and the exclude list names the cache",
    "_trimmed" in read("build_exclude.txt"))
# xcopy is alone among these tools in refusing a QUOTED exclude path: quote it and it
# reports 'Can't read file: "…build_exclude.txt"' with the file sitting right there — and
# then copies everything anyway, so the exclusion silently did nothing and every clip the
# automation had ever trimmed went into the installer.
chk("the exclude path is NOT quoted", '/EXCLUDE:"' not in bat,
    "xcopy cannot read a quoted exclude file, and fails OPEN")
chk("and a failed media copy stops the build",
    "the run pools would be missing" in bat)

print("\n3b) the build script's own syntax traps")
# %SRC% is %~dp0 and ENDS IN A BACKSLASH, so "%SRC%" closes as \" — an escaped quote — and
# the argument arrives with a quote glued to the end of it. That is what stopped the 1.11.0
# build: the payload verifier could not open the file it reads the pool list out of.
# Commands only — the comment that EXPLAINS this trap naturally contains the bad string,
# and matching that instead of real code is its own way of testing nothing.
_cmds = "\n".join(l for l in bat.splitlines()
                  if not l.lstrip().lower().startswith(("rem", "::")))
chk('"%SRC%" is never passed bare — the trailing backslash escapes the closing quote',
    '"%SRC%"' not in _cmds,
    'write "%SRC%." instead; this is what stopped the 1.11.0 build')
# Inside a parenthesised block cmd reads :: as a label and prints "The system cannot find
# the drive specified." for it. Four of those landed mid-build-log looking exactly like a
# failed copy; the copy was fine, the noise came from the comments describing it.
_indented_colon = [i + 1 for i, l in enumerate(bat.splitlines())
                   if l.startswith((" ", "\t")) and l.lstrip().startswith("::")]
chk("no :: comments inside a parenthesised block — use REM", not _indented_colon,
    f"lines {_indented_colon}: each prints a bogus drive error during the build")
# And a bare ) inside a block CLOSES it, comment or not. A REM with brackets in the prose
# ended an if-block early, so the else branch printed "NSIS not found" on a build where NSIS
# had been found and had just produced the installer. The file warns about this in one place
# and then did it in another, which is what a test is for.
_paren_rem = [i + 1 for i, l in enumerate(bat.splitlines())
              if l.startswith((" ", "\t")) and l.lstrip().lower().startswith("rem ")
              and (")" in l.replace("^)", "") or "(" in l.replace("^(", ""))]
chk("no unescaped parentheses in an indented REM", not _paren_rem,
    f"lines {_paren_rem}: a bare ) ends the enclosing block — escape it as ^) or drop it")

print("\n4) payload verification is delegated, not hand-listed")
chk("the build calls the verifier", "verify_build_payload.py" in bat)
chk("and aborts when it fails",
    "the assembled payload failed verification" in bat)
chk("the old six-pool loop is gone",
    'dir /a-d /b "%DIST%\\%%~d"' not in bat,
    "it passed a README-only folder and ignored five pools entirely")

print("\n5) a failed installer step is not reported as success")
chk("NSIS failure aborts the build", "NO installer was produced" in bat)
chk("a missing output file also aborts", "reported success but produced no installer" in bat)
chk("the stale installer is deleted before NSIS runs",
    'del /q "%SRC%dist\\%APP_NAME%-Setup.exe"' in bat,
    "otherwise the previous build's installer looks like the current one")

print("\n6) the cheat-sheet rebuild no longer fails silently")
rsp = read("run_scan_pipeline.py")
chk("it falls back to the per-environment catalogs", "_load_catalog_for_requirements" in rsp)
chk("and says so when it does", "was unusable — built from" in rsp)
chk("total failure is LOUD", "no model catalog could be read" in rsp,
    "the old code printed one line and returned as though it had succeeded")

print("\n7) BEHAVIOUR — the verifier, actually run")
tmp = tempfile.mkdtemp(prefix="otoy_payload_")
try:
    # (a) a payload with a README-only pool and empty reference sets must be REJECTED.
    #     This is the exact shape the old check passed.
    bad = os.path.join(tmp, "bad")
    for pool in ("audio", "audio_speech", "Songs", "frame_pairs", "images", "images_body",
                 "images_face", "images_garment", "images_product", "images_sketch",
                 "videos", "videos_speech"):
        os.makedirs(os.path.join(bad, "media_upload", pool))
        # Every pool gets real material EXCEPT images_sketch, which gets only a README.
        if pool == "images_sketch":
            open(os.path.join(bad, "media_upload", pool, "README.md"), "w").write("notes")
        else:
            open(os.path.join(bad, "media_upload", pool, "a.png"), "wb").write(b"x")
    # reference_images with a loose image at the top but an EMPTY angle set. This is the
    # case that matters: a fresh clone has the set folders present and empty, and the old
    # check passed it because it only ever looked at the top level.
    os.makedirs(os.path.join(bad, "reference_images", "angle1"))
    open(os.path.join(bad, "reference_images", "README.md"), "w").write("notes")
    open(os.path.join(bad, "reference_images", "loose.jpg"), "wb").write(b"x")
    for f in ("models_discovered.json", "models_discovered_dev.json",
              "models_discovered_betaprod.json", "models_discovered_prod.json",
              "environments.json", "model_requirements.json"):
        open(os.path.join(bad, f), "w").write(json.dumps({"models": []}))
    code, out = run_verifier(bad)
    chk("a README-only pool is rejected", code == 1 and "images_sketch contains no usable" in out,
        f"exit {code}; output tail: {out[-300:]!r}")
    chk("an empty reference-image SET is rejected, not just an empty folder",
        "sets are empty" in out and "angle1" in out,
        f"the old check judged reference_images on its loose files alone. output: {out[-400:]!r}")

    # And with nothing at all in there, it must still be rejected — by the other branch.
    _ref_only = os.path.join(tmp, "refonly")
    shutil.copytree(bad, _ref_only)
    os.remove(os.path.join(_ref_only, "reference_images", "loose.jpg"))
    _c, _o = run_verifier(_ref_only)
    chk("reference images that are only a README are rejected too",
        _c == 1 and "no images at all" in _o, f"exit {_c}")

    # (b) fix those two and it must PASS — a check that always fails is no check at all.
    good = os.path.join(tmp, "good")
    shutil.copytree(bad, good)
    open(os.path.join(good, "media_upload", "images_sketch", "b.png"), "wb").write(b"x")
    open(os.path.join(good, "reference_images", "angle1", "c.jpg"), "wb").write(b"x")
    code2, out2 = run_verifier(good)
    chk("a complete payload passes", code2 == 0 and "PAYLOAD OK" in out2,
        f"exit {code2}; output tail: {out2[-400:]!r}")

    # (c) the scratch cache must be caught.
    os.makedirs(os.path.join(good, "media_upload", "_trimmed"))
    open(os.path.join(good, "media_upload", "_trimmed", "t.mp4"), "wb").write(b"x")
    code3, out3 = run_verifier(good)
    chk("a shipped scratch cache is caught", code3 == 1 and "_trimmed" in out3,
        f"exit {code3}")
    shutil.rmtree(os.path.join(good, "media_upload", "_trimmed"))

    # (d) a missing master catalog must be caught even when everything else is fine.
    os.remove(os.path.join(good, "models_discovered.json"))
    code4, out4 = run_verifier(good)
    chk("a missing master catalog is caught",
        code4 == 1 and "models_discovered.json is missing" in out4,
        f"exit {code4}")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("\n8) BEHAVIOUR — the pool list matches the app, today")
# A rename in otoy_automation.py shows up here the day it lands, rather than as a build
# check that silently verifies nothing.
sys.path.insert(0, os.path.join(BASE, "tools"))
import importlib.util
_spec = importlib.util.spec_from_file_location("_vbp", VERIFIER)
_vbp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_vbp)
pools = _vbp.pools_from_source(BASE)
chk("twelve pools found in the source", len(pools) == 12, f"found {sorted(pools)}")
chk("and they are exactly the expected set", pools == _vbp.EXPECTED_POOLS,
    f"difference: {sorted(pools ^ _vbp.EXPECTED_POOLS)}")
chk("the scratch cache is not treated as a pool", "_trimmed" not in pools)

print("\n5) THE BUILT INTERPRETER IS ASKED TO IMPORT THE APP")
# D15, 2026-09-10: the ._pth decides sys.path and the payload loop silently skips a missing file;
# a build that passed both has shipped unable to import its own server. One import from the
# install root, on the machine that made the build, fails the build on error.
_smoke = bat.find('"%DIST%\\python\\python.exe" -c "import sys; sys.argv.append(\'--no-browser\'); '
                  'import environment_config, server"')
_copy_loop = bat.rfind('copy /Y "%SRC%%%f" "%DIST%\\%%f" >nul')
_ui_mirror = bat.find('if exist "%SRC%_ui" (')
chk("the build imports environment_config and server with the interpreter it built", _smoke > 0)
chk("  after the payload is copied and before the interface bundle is mirrored",
    0 < _copy_loop < _smoke < _ui_mirror, (_copy_loop, _smoke, _ui_mirror))
chk("  and a failed import stops the build",
    "if errorlevel 1 (" in bat[_smoke:_ui_mirror] and "exit /b 1" in bat[_smoke:_ui_mirror])
chk("  with the scheduler untouched at import time", "set OTOY_NO_TASK_SYNC=1" in bat[:_smoke])

print("\n8) THE BUILD SCRIPT, STATICALLY (B44, 2026-09-10) - no build is run here")
_pip = [ln for ln in bat.splitlines() if "-m pip install" in ln]
chk("the bundled interpreter installs playwright and nothing else",
    len(_pip) == 1 and "playwright" in _pip[0] and "pandas" not in _pip[0], _pip)
chk("PyInstaller is not installed by the build", "pip install pyinstaller" not in bat,
    "installed into the system Python on every build and never invoked")
chk("the Python archive is extracted with tar, not Expand-Archive",
    "tar -xf" in bat and "Expand-Archive -Path" not in bat)
_clean = bat.index("[Clean] Removing previous build")
for _need in ('if not exist "%SRC%_ui"', "otoy-automation-shell.exe", "build_exclude.txt",
              "verify_build_payload.py", "write_install_lists.py"):
    chk(f"  {_need} is checked before anything is deleted or downloaded", bat.index(_need) < _clean,
        "a missing prerequisite must cost a second, not a full download-and-pip cycle")
_nsis_else = bat.index(") else (", bat.index('"%NSIS%" "%SRC%installer.nsi"'))
_complete = bat.index("echo   BUILD COMPLETE")          # the banner line itself, not a mention of it
chk("a build without NSIS fails instead of printing BUILD COMPLETE",
    "exit /b 1" in bat[_nsis_else:_complete] and "echo [Skip]" not in bat[_nsis_else:_complete])
# THE ONE PAYLOAD PARSER refuses a decoy between the ._pth loop and the payload block - the
# spot verify_deploy used to read as payload.
import source_watch                                                      # noqa: E402
_names = source_watch.payload_from_build_script(bat)
chk(f"the shared parser finds the payload ({len(_names)} modules)", "server.py" in _names and len(_names) > 50)
# planted right after the ._pth glob loop's own line - the stretch the old parser read as payload
_pth_end = bat.index("\n", bat.index("python3*._pth"))
_decoy = bat[:_pth_end] + "\n    decoy_module.py" + bat[_pth_end:]
chk("  and a .py line planted between the ._pth loop and the payload does not join the payload",
    "decoy_module.py" not in source_watch.payload_from_build_script(_decoy),
    "the parser anchored on the ._pth loop again")
_root_py = {f for f in os.listdir(BASE) if f.endswith(".py")}
_orphans = sorted(_root_py - set(_names) - set(source_watch.NOT_SHIPPED))
chk(f"every root module is shipped or named on NOT_SHIPPED ({len(_orphans)} orphan)", not _orphans, _orphans)
_stale = sorted(n for n in source_watch.NOT_SHIPPED if n not in _root_py or n in _names)
chk("  and NOT_SHIPPED names only real, unshipped modules", not _stale, _stale)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
