"""The one list of files whose edit means the browser suites must run again.

TWO COPIES, HAND-SYNCHRONISED, ALREADY DIFFERENT. tests/run_all.py (the sweep's coverage stamp) and
verify_deploy.py (the deploy gate) each kept their own list of "what decides what the window is":
every root .py, the .bat entry points, the installer script, the interface sources, the Rust shell
and the front-end build files. Both carried the same reasoning in the same words, and they had
still drifted on one file. A rule with two writers is how this project loses rules, so the list is
built here, once, and both ask for it (D16, 2026-09-10).

conftest.py is deliberately NOT watched: it configures the test run itself and ships nowhere, so
an edit to it cannot change what any suite would see in the window.
"""
import os
import re

# The front-end build files: what the interface is built FROM, beside its sources. Named once
# here; verify_deploy's interface-staleness check derives its own tuple from this one.
FRONTEND_BUILD_FILES = ("package.json", "vite.config.js", "vite.config.ts",
                        "tailwind.config.js", "tailwind.config.ts", "index.html")


def payload_from_build_script(bat_text):
    """The .py files build_windows.bat ships, read from the ONE `for %%f in (...)` block that lists
    the modules - the block holding server.py.

    THE FIRST BLOCK IS NOT THE PAYLOAD (B44, 2026-09-10). The script has several for-loops; the
    first expands a python3._pth glob about a hundred lines above the payload. verify_deploy anchored
    on that first `for %%f in (` and read everything up to the payload's own `) do (`, so any
    .py-ending line between the two joined the payload silently - it gave the right 66 names only
    because every such line in that stretch happened to be a comment or end in a quote.
    tests/test_packaging_complete.py already chose the block by its contents; this is that rule,
    kept once, for both readers."""
    for block in re.findall(r"for %%f in \((.*?)\) do", bat_text, re.S):
        names = [ln.strip() for ln in block.splitlines()
                 if ln.strip().endswith(".py") and not ln.strip().startswith("::")]
        if "server.py" in names:
            return names
    return []


# Root modules that are NOT shipped and are not meant to be: the developer's own tools. A module
# that is neither here nor in the payload list is a mistake - a file that exists in the repo and
# will be missing from every teammate's install. The deploy gate refuses on it (B44).
NOT_SHIPPED = frozenset({
    "analyze_run.py", "backfill_model_costs.py", "backup_history.py", "build_object_masks.py",
    "deploy_local.py", "install_hooks.py", "overnight_training.py", "rescan_tooltips.py",
    "sign_in_all_environments.py", "source_watch.py", "verify_deploy.py",
})


def watched_source_files(root):
    """Absolute paths, sorted, of every file whose change should invalidate the browser sweep."""
    out = []
    for name in os.listdir(root):
        if name == "conftest.py":
            continue
        if name.endswith((".py", ".bat", ".nsi")) and os.path.isfile(os.path.join(root, name)):
            out.append(os.path.join(root, name))
    src = os.path.join(root, "frontend", "src")
    for here, _dirs, files in os.walk(src):
        out += [os.path.join(here, f) for f in files if f.endswith((".tsx", ".ts", ".css"))]
    shell = os.path.join(root, "frontend", "src-tauri")
    for here, dirs, files in os.walk(shell):
        dirs[:] = [d for d in dirs if d != "target"]        # build output, not source
        out += [os.path.join(here, f) for f in files
                if f.endswith((".rs", ".toml")) or f.endswith(".conf.json")]
    for extra in FRONTEND_BUILD_FILES:
        p = os.path.join(root, "frontend", extra)
        if os.path.isfile(p):
            out.append(p)
    return sorted(set(p for p in out if os.path.exists(p)))
