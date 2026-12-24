"""The browser profile trims its own rebuildable cache, and never its sign-in.

Measured on the machine that prompted this: **717MB**, up from 474MB three weeks earlier —
331MB Cache, 302MB Code Cache, 96MB IndexedDB. A profile that has been driving runs for weeks
looks nothing like the one a person browses with, and the difference had been offered as an
explanation for the site's "Application error" screen appearing on the automation's second
browser and never during manual use.

WHAT THIS FIXES AND WHAT IT DOES NOT, because the two were nearly conflated. The site's storage
QUOTA — the thing whose exhaustion produces that error — counts IndexedDB and the Cache API. It
does NOT count Chromium's HTTP cache or its compiled-code cache, which is where 633MB of the
717MB was. So trimming those reclaims almost the whole profile and may well change nothing
about the crashes, and saying otherwise would be inventing a result.

The 96MB that does count is left alone deliberately: it is where a session can live, and losing
the sign-in mid-run costs far more than the disk.

THIS DELETES FILES ON ITS OWN, which is why it is worth a suite of its own:
  * only above a threshold, so an ordinary profile is never touched;
  * only Chromium's own rebuildable caches, listed by name rather than by pattern;
  * only before a launch, because Chromium holds those files open while it runs;
  * and never raising, because a browser that will not open is worse than a big folder.
"""
import io
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import browser_session as B                                              # noqa: E402


def _profile(cache_mb=0, session=True):
    """A throwaway profile shaped like the real one."""
    d = tempfile.mkdtemp()
    default = os.path.join(d, "Default")
    os.makedirs(default, exist_ok=True)
    if cache_mb:
        for name, share in (("Cache", 0.7), ("Code Cache", 0.3)):
            p = os.path.join(default, name)
            os.makedirs(p, exist_ok=True)
            with open(os.path.join(p, "blob"), "wb") as f:
                f.write(b"0" * int(cache_mb * share * 1024 * 1024))
    if session:
        for name in ("Cookies", "Login Data", "Local Storage"):
            with open(os.path.join(default, name), "wb") as f:
                f.write(b"session" * 100)
        idb = os.path.join(default, "IndexedDB")
        os.makedirs(idb, exist_ok=True)
        with open(os.path.join(idb, "site.db"), "wb") as f:
            f.write(b"1" * 2 * 1024 * 1024)
    return d


print("WHAT IT WILL AND WILL NOT DELETE")
chk("the rebuildable list is named, not guessed at",
    "Cache" in B._REBUILDABLE and "Code Cache" in B._REBUILDABLE)
for _keep in ("Cookies", "Login Data", "Local Storage", "IndexedDB"):
    chk("  %s is never in it" % _keep, _keep not in B._REBUILDABLE,
        "losing the sign-in mid-run costs far more than the disk")

print("\nAN ORDINARY PROFILE IS LEFT ALONE")
_small = _profile(cache_mb=5)
try:
    chk("below the threshold, nothing is deleted (%dMB)" % B._TRIM_ABOVE_MB,
        B.trim_profile_caches(_small) == 0.0)
    chk("  and its cache is still there",
        os.path.exists(os.path.join(_small, "Default", "Cache", "blob")))
finally:
    shutil.rmtree(_small, ignore_errors=True)

print("\nA BLOATED ONE IS TRIMMED, AND KEEPS ITS SESSION")
_big = _profile(cache_mb=420)
try:
    _before = B._folder_mb(_big)
    _freed = B.trim_profile_caches(_big)
    _after = B._folder_mb(_big)
    chk("%.0fMB became %.0fMB" % (_before, _after), _freed > 300 and _after < 20)
    for _keep in ("Cookies", "Login Data", "Local Storage"):
        chk("  %s survived" % _keep,
            os.path.exists(os.path.join(_big, "Default", _keep)),
            "this is the sign-in — deleting it costs a manual login mid-run")
    chk("  and the site's own storage survived",
        os.path.exists(os.path.join(_big, "Default", "IndexedDB", "site.db")),
        "IndexedDB is what counts against the site's quota AND where a session can live")
finally:
    shutil.rmtree(_big, ignore_errors=True)

print("\nAND IT CANNOT BREAK A LAUNCH")
chk("a profile that does not exist is fine", B.trim_profile_caches(
    os.path.join(tempfile.gettempdir(), "no-such-profile-at-all")) == 0.0)
_src = io.open(os.path.join(BASE, "browser_session.py"), encoding="utf-8").read()
_fn = _src[_src.index("def trim_profile_caches"):]
_fn = _fn[:_fn.index("\ndef ", 5)]
chk("  and nothing it does can raise", "except Exception:" in _fn and "return 0.0" in _fn,
    "a browser that will not open is worse than a big folder")

print("\nAND IT RUNS BEFORE THE BROWSER, WHICH IS THE ONLY SAFE MOMENT")
# Chromium holds these files open while it runs, so trimming mid-session would fail or corrupt
# the profile.
_main = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chk("the run trims its profile before launching",
    "_bsess.trim_profile_caches(profile_dir)" in _main)
chk("  and does so BEFORE launch_persistent_context",
    _main.index("_bsess.trim_profile_caches(profile_dir)")
    < _main.index("_ctx = await p.chromium.launch_persistent_context("),
    "Chromium holds the cache open once it is running")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
