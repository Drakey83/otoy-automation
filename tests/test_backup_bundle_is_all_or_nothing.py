"""A backup file wearing a valid name must be a complete backup.

WHAT WAS WRONG. backup_history verifies carefully — `git bundle verify`, then a real test
clone that must produce every commit — and then copied the verified file to the NAS with

    shutil.copy2(staged, final)

straight onto the real dated filename. Everything verified was the LOCAL staged copy; the
hop that can actually fail is the multi-hundred-megabyte write to a network share. A dropped
connection, a full disk or a closed lid there leaves a TRUNCATED bundle under a perfectly
valid name.

Nothing downstream can tell. Rotation lists files by name and keeps the newest few, so the
broken one counts as a good backup AND deletes a genuinely good one to stay under the limit.
The repo has no git remote — around ninety commits live on one disk — so the failure surfaces
at the only moment it must not, which is a restore.

Copy to a .part name, verify THAT copy (the one a restore will actually read), then rename
within the same share, which is atomic. The dated name never exists half-written.

This suite is BEHAVIOURAL where it can be: it builds a real bundle from a real throwaway
repository and stages a failure mid-copy. Nothing touches the real NAS or the real repo.
"""
import io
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


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


print("1) SHAPE — the dated name is only ever given to a finished file")
src = io.open(os.path.join(BASE, "backup_history.py"), encoding="utf-8").read()
chk("the copy goes to a .part name first", 'partial = final + ".part"' in src,
    "copying onto the real name means an interrupted copy IS the backup")
chk("and is renamed into place", "os.replace(partial, final)" in src,
    "a rename within one share is atomic; a copy is not")
chk("the copy ON THE NAS is checked, not just the local source",
    "_digest(partial) != _digest(staged)" in src,
    "the local file was never the one at risk — the copy is")
chk("and NOT with git bundle verify, which does not detect truncation",
    'git("bundle", "verify", partial' not in src,
    "measured: verify returns success on a bundle truncated to 50%, 90% and 99%")
chk("a failed copy leaves no .part behind", "os.remove(partial)" in src,
    "litter on the share accumulates once per backup")
chk("rotation only ever counts finished bundles",
    'endswith(".bundle")' in src,
    "if rotation could see a .part it would count it as a backup and delete a real one")
chk("nothing copies straight to the final name any more",
    "shutil.copy2(staged, final)" not in src)

print("\n2) BEHAVIOUR — a real bundle, and a copy that dies halfway")
tmp = tempfile.mkdtemp(prefix="otoy_backup_")
try:
    # A real repository with real commits.
    repo = os.path.join(tmp, "repo")
    os.makedirs(repo)
    git("init", "--quiet", cwd=repo)
    git("config", "user.email", "t@t.t", cwd=repo)
    git("config", "user.name", "t", cwd=repo)
    for i in range(3):
        with io.open(os.path.join(repo, f"f{i}.txt"), "w", encoding="utf-8") as f:
            f.write("x" * 4096)
        git("add", "-A", cwd=repo)
        git("commit", "--quiet", "-m", f"c{i}", cwd=repo)
    commits = git("rev-list", "--count", "--all", cwd=repo).stdout.strip()
    chk(f"the throwaway repo has commits to back up ({commits})", commits == "3", commits)

    good = os.path.join(tmp, "good.bundle")
    r = git("bundle", "create", good, "--all", cwd=repo)
    chk("a real bundle was created", os.path.exists(good), r.stderr[:200])
    chk("and it verifies", git("bundle", "verify", good, cwd=repo).returncode == 0)

    # THE FAILURE THIS IS ABOUT: a bundle that got cut off mid-copy.
    dest = os.path.join(tmp, "nas")
    os.makedirs(dest)
    truncated = os.path.join(dest, "otoy_automation-history-2026-08-12.bundle")
    whole = io.open(good, "rb").read()
    with io.open(truncated, "wb") as f:
        f.write(whole[:len(whole) // 2])
    chk("a half-copied bundle still has a completely valid filename",
        truncated.endswith(".bundle") and os.path.getsize(truncated) > 0)
    # THE MEASUREMENT THAT CHANGED THE FIX. `git bundle verify` is the obvious way to check
    # a copy and it does not work: it reads the ref header and the prerequisites, not the
    # packfile. It returns SUCCESS on a bundle truncated to half its length. A clone is what
    # fails — and the local staged file is already clone-proven, so byte-identity of the copy
    # is the right question, and cheaper than cloning hundreds of megabytes back off a share.
    chk("git bundle verify does NOT catch a truncated bundle",
        git("bundle", "verify", truncated, cwd=repo).returncode == 0,
        "if verify DID catch it, the cheaper digest check would be unnecessary — re-measure")
    probe_bad = os.path.join(tmp, "probe_bad")
    chk("but a clone from it fails, so the file really is unusable",
        git("clone", "--quiet", truncated, probe_bad, cwd=tmp).returncode != 0)
    chk("and its digest differs from the good bundle, which is what is checked",
        io.open(truncated, "rb").read() != whole)

    # And the rotation blindness that made it worse: by name alone, it looks like a backup.
    listed = sorted(f for f in os.listdir(dest)
                    if f.startswith("otoy_automation-history-") and f.endswith(".bundle"))
    chk("rotation counts the truncated file as a backup, by name alone", listed == [
        "otoy_automation-history-2026-08-12.bundle"],
        "which is why it could delete a good one to stay under the keep limit")

    # A .part, by contrast, is invisible to rotation — so an interrupted copy can never be
    # mistaken for a backup nor push a real one out.
    with io.open(truncated + ".part", "wb") as f:
        f.write(whole[:100])
    listed2 = sorted(f for f in os.listdir(dest)
                     if f.startswith("otoy_automation-history-") and f.endswith(".bundle"))
    chk("but a .part is invisible to rotation", listed2 == listed,
        f"{listed2} — a partial copy must not count as a backup")

    # The rename is what makes it all-or-nothing: same directory, atomic, and the finished
    # file is byte-identical to the verified one.
    staged_copy = os.path.join(dest, "final.bundle.part")
    shutil.copy2(good, staged_copy)
    final = os.path.join(dest, "final.bundle")
    os.replace(staged_copy, final)
    chk("after the rename the finished bundle verifies",
        git("bundle", "verify", final, cwd=repo).returncode == 0)
    chk("and it is byte-identical to what was verified",
        io.open(final, "rb").read() == whole)
    chk("with no .part left over", not os.path.exists(staged_copy))

    # It restores, which is the only claim that matters.
    probe = os.path.join(tmp, "probe")
    git("clone", "--quiet", final, probe, cwd=tmp)
    chk("and a real clone from it produces every commit",
        git("rev-list", "--count", "--all", cwd=probe).stdout.strip() == commits)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
