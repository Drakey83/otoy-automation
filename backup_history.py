"""Write the complete project history to the NAS as ONE file, and prove it restores.

    python -X utf8 backup_history.py

WHY THIS EXISTS, and it is not theoretical — it was measured on 2026-08-07.

The NAS backup at O:\\OTOY Automation Tool Backup copies every file faithfully. The working
files there were current to the minute. But the HISTORY in it was stuck at 121 commits, ending
30 July, while the live project was at 294.

The cause is specific. Git keeps "where the history currently is" in a few 41-byte pointer
files under .git/refs/, and it updates them by writing a new file and renaming it into place.
File-sync tools miss those constantly — they are tiny, they are inside a hidden folder, they
change by rename rather than by append, and they can be locked at the moment git swaps them.
The large objects copied fine; the pointers did not. So two weeks of commits were physically
present on the NAS and unreachable, because nothing pointed at them.

That is the worst shape a backup can take: it looks complete. A restore would have produced
today's files sitting on a history that ended a fortnight earlier, and the loss would only
have been discovered while trying to recover from something else.

WHAT THIS DOES INSTEAD. `git bundle` packs every commit, branch and tag into a single ordinary
file. One file has no pointer-file problem, no hidden folder and no locking window.

TWO THINGS THIS FILE USED TO CLAIM HERE THAT ARE NOT TRUE, both measured 2026-08-12.

"No way to be half-copied without the copy obviously failing" — there is. The copy to the
share went straight to the real dated filename, so an interrupted one left a truncated bundle
under a valid name, which rotation then counted as a good backup while deleting a real one.
The copy now lands on a .part name and is renamed only once it is proven, and rotation cannot
see a .part at all.

"Self-verifying: `git bundle verify` will say plainly whether it is intact" — it will not.
verify reads the ref header and the prerequisites, not the packfile: on a real bundle it
returned SUCCESS at 50%, 90% and 99% of the file's length. A CLONE is what fails on a
truncated bundle, which is why the check below clones the staged file and compares digests
for the copy — and why "it verified" was never the assurance it read as.

The bundle is a COMPLEMENT to the file backup, not a replacement. The files are what you run;
this is the record of why they are the way they are.

TO RESTORE FROM ONE:

    git clone otoy_automation-history-YYYY-MM-DD.bundle otoy_automation

That is the whole procedure. It produces a normal, working checkout with every branch and tag.
"""
import datetime as _dt
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.abspath(__file__))

# Where the NAS backup already lives. Overridable, and the script says so if it is not there
# rather than inventing a location.
DEST = os.environ.get("OTOY_HISTORY_BACKUP") or r"O:\OTOY Automation Tool Backup"

# How many dated bundles to keep. Enough that a corruption noticed late is still recoverable
# from an earlier one; few enough that it does not fill the share.
KEEP = 6


def _digest(path, chunk=1 << 20):
    """SHA-256 of a file, read in chunks so a several-hundred-megabyte bundle never has to
    be held in memory. Used to prove the copy on the share IS the file that was verified."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def git(*args, cwd=BASE, check=True):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=900)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed:{os.linesep}{r.stderr or r.stdout}")
    return r


def main():
    if not os.path.isdir(os.path.join(BASE, ".git")):
        print("Not a git checkout — nothing to back up.")
        return 1
    if not os.path.isdir(DEST):
        print(f"Backup location not reachable: {DEST}")
        print("Connect the NAS (or set OTOY_HISTORY_BACKUP) and run again.")
        print("NOT writing anywhere else — a backup in an unexpected place is not a backup.")
        return 1

    commits = git("rev-list", "--count", "--all").stdout.strip()
    head = git("rev-parse", "--short", "HEAD").stdout.strip()
    stamp = _dt.date.today().isoformat()
    name = f"otoy_automation-history-{stamp}.bundle"
    final = os.path.join(DEST, name)

    # Build into a temp file first: a half-written bundle at the destination is exactly the
    # "looks complete, is not" failure this script exists to end.
    tmp = tempfile.mkdtemp(prefix="otoy_bundle_")
    staged = os.path.join(tmp, name)
    try:
        print(f"Packing {commits} commits (HEAD {head}) — every branch and tag...")
        git("bundle", "create", staged, "--all")

        # A cheap first look. It catches a bundle that is not a bundle, or one whose
        # prerequisites are missing — but NOT a truncated one (see the note at the top), so
        # the clone below is the check that actually decides.
        v = git("bundle", "verify", staged, check=False)
        if v.returncode != 0:
            print("The bundle did not verify — NOT copying it to the backup.")
            print(v.stderr or v.stdout)
            return 1

        # And prove it RESTORES, which is the only claim that actually matters. A file that
        # verifies but will not clone is still a failed backup.
        probe = os.path.join(tmp, "probe")
        git("clone", "--quiet", staged, probe, cwd=tmp)
        restored = git("rev-list", "--count", "--all", cwd=probe).stdout.strip()
        if restored != commits:
            print(f"Restore check FAILED: bundle restores {restored} commits, expected {commits}.")
            return 1
        print(f"  verified, and a test restore produced all {restored} commits.")

        # THE DATED FILENAME ONLY EVER APPEARS ON A FINISHED BUNDLE.
        #
        # All the verification above protects the STAGED copy. The hop that follows is a
        # multi-hundred-megabyte write to a network share, and it used to write straight to
        # the real dated name — so a dropped connection, a full disk or a closed lid left a
        # TRUNCATED bundle wearing a perfectly valid name. Nothing downstream could tell:
        # rotation counts files by name, so the broken one counted as a good backup and
        # deleted a genuinely good one to stay under the limit. The failure would surface at
        # the only moment it must not, which is a restore.
        #
        # So: copy to a .part name, verify THAT copy — the one that will actually be
        # restored from, not the local source it came from — then rename. The rename is
        # within the same share, so it is atomic, and the dated name never exists in a
        # half-written state.
        size = os.path.getsize(staged)
        partial = final + ".part"
        try:
            shutil.copy2(staged, partial)
            # PROVE THE COPY IS THE FILE, byte for byte.
            #
            # NOT with `git bundle verify`, which is the obvious choice and does not work.
            # Measured on a real bundle: verify returns SUCCESS on a copy truncated to 50%,
            # 90% and 99% of its length. It reads the ref header and the prerequisites, not
            # the packfile — a clone is what fails on a truncated bundle (and the staged file
            # has already been clone-proven above).
            #
            # Since the local file restores, a byte-identical copy restores. Comparing digests
            # is the strongest check available here and cheaper than cloning a
            # several-hundred-megabyte bundle back over the network.
            if os.path.getsize(partial) != size or _digest(partial) != _digest(staged):
                print("The copy on the NAS does not match the source byte for byte — "
                      "treating it as failed and keeping the previous backup.")
                try:
                    os.remove(partial)   # this path returns rather than raising, so it has
                except OSError:          # to clean up after itself too
                    pass
                return 1
            os.replace(partial, final)      # same share → atomic
        except Exception:
            try:
                os.remove(partial)          # never leave a .part behind for rotation to see
            except OSError:
                pass
            raise
        print(f"  written: {final}  ({size / 1048576:.1f} MB, verified byte for byte)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Rotate — oldest first, and never touch anything that is not one of ours.
    ours = sorted(f for f in os.listdir(DEST)
                  if f.startswith("otoy_automation-history-") and f.endswith(".bundle"))
    for old in ours[:-KEEP]:
        try:
            os.remove(os.path.join(DEST, old))
            print(f"  removed old bundle: {old}")
        except OSError as e:
            print(f"  could not remove {old}: {e}")

    print()
    print(f"History backed up: {commits} commits in one file, on the NAS.")
    print(f"To restore:  git clone \"{final}\" otoy_automation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
