"""The media-duration cache is reachable, persistent, and quiet.

IT HAD NEVER HIT ONCE. The shipped file is keyed on paths like `media_upload/videos/1.mp4`, and
every caller passes an ABSOLUTE path, because the pool folders are built from an absolute root.
Fifty-six entries, none of them reachable — so every media pick paid for an ffprobe subprocess
that this cache exists to avoid, roughly 56 of them per run.

AND IT WAS NEVER WRITTEN BACK. In memory only, so even once the keys matched, a duration measured
on one run was discarded at the end of it. The shipped file covers the pools as they were built;
anything added since was re-probed for ever.

AND EVERY PROBE FLASHED A CONSOLE. ffprobe is a console program and this is a windowed app, so
without CREATE_NO_WINDOW each one pops a black window over whatever the user is doing — once per
media pick.

Three separate faults in one twenty-line function, each of which made the other two invisible:
nothing hit, so nothing was written, so nobody noticed the probes.
"""
import io
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


BS = chr(92)          # a literal backslash, built rather than escaped

import oa_model_knowledge as mk                                          # noqa: E402

print("1) AN ABSOLUTE PATH FINDS A RELATIVE KEY")
abs_path = os.path.join(BASE, "media_upload", "videos", "1.mp4")
chk("an absolute path keys to the shipped, relative form",
    mk._media_key(abs_path) == "media_upload/videos/1.mp4", mk._media_key(abs_path))
chk("  a relative path keys to itself",
    mk._media_key("media_upload" + BS + "videos" + BS + "1.mp4") == "media_upload/videos/1.mp4",
    mk._media_key("media_upload" + BS + "videos" + BS + "1.mp4"))
# The separator matters because the file was written on Windows and read as data everywhere.
chk("  and both separators land on the same key",
    mk._media_key("media_upload/videos/1.mp4") == mk._media_key("media_upload" + BS + "videos" + BS + "1.mp4"))


print("\n2) AND THE SHIPPED FILE IS ACTUALLY REACHED — no subprocess")
shipped = os.path.join(BASE, "media_durations.json")
if not os.path.exists(shipped):
    print("  (skipped one section: no media_durations.json on this machine)")
else:
    entries = json.load(io.open(shipped, encoding="utf-8"))
    chk(f"the shipped cache has entries ({len(entries)})", len(entries) > 10)

    # Driven: ffprobe is replaced by something that fails loudly, so a cache MISS cannot be
    # mistaken for a hit. This is the check the old code would have failed on every entry.
    import subprocess
    real_run = subprocess.run
    probes = []

    def _no_probe(*a, **k):
        probes.append(a[0] if a else k)
        raise AssertionError("ffprobe was spawned — the cache did not hit")

    mk._MEDIA_DUR_CACHE = None
    subprocess.run = _no_probe
    try:
        got = mk._media_duration(abs_path)
        chk("an absolute lookup is answered from the cache", got is not None, str(got))
        chk("  without spawning anything", not probes, str(probes[:1]))
    except AssertionError as e:
        chk("an absolute lookup is answered from the cache", False, str(e))
    finally:
        subprocess.run = real_run


print("\n3) WHAT IT MEASURES IS KEPT")
src = io.open(os.path.join(BASE, "oa_model_knowledge.py"), encoding="utf-8").read()
code = "\n".join(ln for ln in src.splitlines() if not ln.strip().startswith("#"))
# ASKED OF THE CALL, not of the name. Searching the text for "_save_media_durations()" matched
# the function's own `def` line, so a mutation that deleted the call sailed through — the check
# was satisfied by the thing it was checking for the existence of.
import ast                                                               # noqa: E402
_tree = ast.parse(src)
_saves_from = set()
for _fn in ast.walk(_tree):
    if not isinstance(_fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        continue
    for _c in ast.walk(_fn):
        if isinstance(_c, ast.Call) and getattr(_c.func, "id", "") == "_save_media_durations":
            _saves_from.add(_fn.name)
chk(f"a newly measured duration is saved ({sorted(_saves_from)})",
    "_media_duration" in _saves_from,
    "in memory only means every run re-probes anything not in the shipped file")
chk("  and the save MERGES rather than replaces",
    "merged.update(" in code and "on_disk" in code,
    "this file ships beside the upload pools; a write that dropped what it did not know about "
    "would shrink it every run")
# THE FUNCTION BODY, not a window of characters after the first mention of its name. The first
# version split on the name — which appears at the call site too — and then took 600 characters,
# which the docstring alone exceeded. It reported a missing guard that was there.
_saver = code[code.index("def _save_media_durations"):]
_saver = _saver[:_saver.index(chr(10) + "def ", 1)] if (chr(10) + "def ") in _saver[1:] else _saver
chk("  and refuses to write over a file it could not read", "if not safe:" in _saver,
    "the whole point of read_json's safe flag — writing a partial view over an unreadable "
    "file is how the shipped pool data would be lost")

# Driven: a merge must keep an entry this process never saw.
tmp = tempfile.mkdtemp(prefix="otoy_dur_")
try:
    probe_file = os.path.join(tmp, "media_durations.json")
    io.open(probe_file, "w", encoding="utf-8").write(json.dumps({"someone/elses.mp4": 9.5}))
    real_file, real_cache = mk._MEDIA_DUR_FILE, mk._MEDIA_DUR_CACHE
    try:
        mk._MEDIA_DUR_FILE = probe_file
        mk._MEDIA_DUR_CACHE = {"mine/new.mp4": 1.25}
        mk._save_media_durations()
        after = json.load(io.open(probe_file, encoding="utf-8"))
        chk("a merge keeps what this run never saw", after.get("someone/elses.mp4") == 9.5,
            str(after))
        chk("  and adds what it measured", after.get("mine/new.mp4") == 1.25, str(after))
    finally:
        mk._MEDIA_DUR_FILE, mk._MEDIA_DUR_CACHE = real_file, real_cache
finally:
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)


print("\n4) AND IT DOES NOT FLASH A CONSOLE")
chk("ffprobe is spawned with CREATE_NO_WINDOW", "creationflags=_flags" in code,
    "a console program launched from a windowed app pops a black window, once per media pick")
chk("  and the flag is the Windows one", "0x08000000" in code)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
