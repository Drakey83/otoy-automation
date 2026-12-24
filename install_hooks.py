"""Install the pre-commit hook. Run once per checkout:  python -X utf8 install_hooks.py

WHAT A PRE-COMMIT HOOK IS. Git can run a script of your choosing every time you save a commit.
If the script fails, the commit does not happen. That is all it is — a gate that cannot be
forgotten, because it is not a thing anyone has to remember.

WHY THIS PROJECT HAS ONE. Everything that has gone badly wrong here shipped past a check that
existed and simply had not been run at the right moment. The suite is only protection if it
runs, and until now the only thing making it run was somebody deciding to.

WHAT IT RUNS, fast things first so a mistake is caught in seconds rather than minutes:

  1. ruff              — under a second. Catches the class of defect that broke a whole run
                         on 2026-08-07: references to helpers a refactor left behind.
  2. the FAST suites   — about two and a half minutes. Everything that does not start a browser,
                         plus every browser suite that makes its OWN throwaway one and has been
                         measured cheap.

DELIBERATELY NOT THE FULL SUITE, but the line moved. Only FOUR suites reach for the app's own
signed-in profile, and those are the ones that would fight a real run for its session and could
derail a job that is spending credits. Everything else driving a browser gets a fresh one that
has never heard of the app, so the only argument against running it here is the clock — and the
money-path suites (the double-charge guard, the ledger, the file-type failsafe) each cost about
a second. Those used to be excluded, which is how three broken money behaviours passed the
commit gate untouched. The rest are deferred by MEASURED cost, not by name.

The full sweep is the DEPLOY gate, not the commit gate:

    python -X utf8 tests/run_all.py        (then: python -X utf8 verify_deploy.py)

Run it before building an installer or copying files into the installed app.

TO SKIP IT DELIBERATELY:  git commit --no-verify
That exists for a genuine emergency. If it is being used routinely, the hook is wrong and
should be fixed rather than routed around.

Hooks live in .git/hooks/, which git does NOT track — so this cannot be committed and picked
up automatically. That is why it is a script you run once, and why the suite checks it is
installed.
"""
import os
import stat
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.join(BASE, ".git", "hooks")

# A shell script, not a batch file: git ships its own POSIX shell on Windows and always runs
# hooks through it. `python` rather than an absolute path so it follows whatever interpreter
# the checkout is set up with.
HOOK = r'''#!/bin/sh
# OTOY Automation pre-commit gate. Installed by install_hooks.py — edit that, not this.
# Skip in a genuine emergency with:  git commit --no-verify

set -e
cd "$(git rev-parse --show-toplevel)"

echo "[1/2] error checker (ruff)..."
if ! python -X utf8 -m ruff check . ; then
    echo
    echo "COMMIT REFUSED: the error checker found defects."
    echo "These are certain from the code alone - undefined names, duplicate definitions."
    echo "Fix them, or record why one is correct in ruff.toml."
    exit 1
fi
echo "      clean."

echo "[2/2] fast test suites (no browser)..."
if ! python -X utf8 tests/run_all.py --fast ; then
    echo
    echo "COMMIT REFUSED: a test suite failed. See the output above."
    exit 1
fi

echo
echo "All gates passed."
# The sweep above says for itself what it did and did not cover, in files rather than in
# adjectives, and verify_deploy refuses to call a deploy verified while that count is non-zero.
# A second reminder here just competed with it — and the old one printed on every commit
# whether or not anything was actually outstanding, which is how it became invisible.
'''


def main():
    if not os.path.isdir(os.path.join(BASE, ".git")):
        print("Not a git checkout — nothing to install.")
        return 1
    os.makedirs(HOOKS, exist_ok=True)
    path = os.path.join(HOOKS, "pre-commit")

    if os.path.exists(path):
        existing = open(path, encoding="utf-8", errors="replace").read()
        if "OTOY Automation pre-commit gate" not in existing:
            # Never silently replace somebody else's hook.
            print(f"A different pre-commit hook already exists at:{os.linesep}  {path}")
            print("Not overwriting it. Merge by hand, or move it aside and re-run.")
            return 1

    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(HOOK)
    # Git runs the hook only if it is executable. Harmless on Windows, required elsewhere.
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    print("Installed the pre-commit gate:")
    print(f"  {path}")
    print()
    print("Every commit from now on runs the error checker, then the fast half of the suite "
          "(run_all.py --fast; the browser suites run in the full sweep before a deploy).")
    print("A failure stops the commit. Bypass a single one with:  git commit --no-verify")
    return 0


if __name__ == "__main__":
    sys.exit(main())
