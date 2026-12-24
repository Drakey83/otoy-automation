"""The failure write-up builds even when nobody said anything, and says where it broke if not.

WHAT THE OWNER RECEIVED, 2026-09-04:

    OTOY AUTOMATION â the failure write-up could not be built (list index out of range).
    The run itself is unaffected; the run log holds everything this would have read.

Three separate defects in two lines of output, and the file's whole job is to be read.

1. IT CRASHED ON A FAILURE NOBODY DESCRIBED. `_write_up` splits a group's messages into the
   site's words and our own, then quotes site_said[0]. A failure bucketed as the site's whose
   only recorded wording happens to match the app's own vocabulary leaves site_said EMPTY while
   `crashed` is False — so the crash-only branch is skipped, the else-branch runs, and it
   indexes an empty list. The crash branch had the same hole in ours_own[0].

2. THE FALLBACK THREW AWAY WHERE IT BROKE. "list index out of range" names no file, no line and
   no function, so the only way to find it was to read the whole builder looking for an index.
   Swallowing is right — a reporting fault must never fail a run — but swallowing the location
   with it is not.

3. AND IT WAS WRITTEN WITHOUT A BYTE-ORDER MARK, so Notepad read correct UTF-8 as ANSI and the
   em dash in the very first line arrived as "â".
"""

import io
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
failures = []

import qa_report as Q                                                    # noqa: E402

print("1. A FAILURE WITH NO SITE WORDING STILL PRODUCES A TICKET")
# THE EXACT SHAPE THAT BROKE IT, built from the app's own vocabulary list rather than from a
# literal — a hard-coded sentence would stop reproducing the moment that list is reworded.
_own_phrase = "could not click create"
if _own_phrase not in [w.lower() for w in Q._OUR_OWN_WORDS]:
    failures.append("the phrase this suite reproduces with is no longer one of the app's own "
                    "words — pick another from _OUR_OWN_WORDS or this proves nothing")
_entry = {"name": "Some Model", "error": "Could not click Create button",
          "seconds": 4, "attempts": 1, "crashed": False, "reason": "the site refused it"}
try:
    _lines = Q._write_up("k", [_entry], "dev")
    _title = next((ln for ln in _lines if ln.startswith("TITLE:")), "")
    if not _title:
        failures.append("a ticket was produced with no TITLE line")
    elif '""' in _title:
        failures.append(f"the title quotes an empty message: {_title[:70]!r} — a ticket with a "
                        f"blank quote reads as a reporting bug rather than a finding")
    else:
        print(f"   {_title[:74]}")
except Exception as e:
    failures.append(f"still raises on a failure with no site wording: {type(e).__name__}: {e}")

# AND THE OTHER HALF OF THE SAME HOLE: a crash with nothing recorded at all.
try:
    Q._write_up("k", [dict(_entry, error="", crashed=True)], "dev")
    print("   and a crash with no message recorded at all also builds")
except Exception as e:
    failures.append(f"a crash with no message still raises: {type(e).__name__}: {e}")

print("2. AND WHEN IT DOES BREAK, IT SAYS WHERE")
_real = Q._write_up
Q._write_up = lambda *a, **k: [][0]          # any failure will do; the point is the report
try:
    _txt = Q.build_qa_report({"X": {"status": "failed", "error": "Access denied",
                                    "seconds": 3, "attempts": 1}}, env_label="dev", ask=None)
finally:
    Q._write_up = _real
if "could not be built" not in _txt:
    failures.append("the builder no longer falls back at all — this section cannot check "
                    "the fallback's wording, so treat it as broken rather than as passing")
else:
    # A FILE, not THIS file: the failure is stubbed in from here, so the deepest frame is
    # legitimately the stub's own. What must hold is that the fallback names a place at all.
    for want, why in ((".py", "any source file"),
                      ("line ", "a line number"),
                      ("IndexError", "the kind of error, not only its message")):
        if want not in _txt:
            failures.append(f"the fallback does not name {why} — that omission is what made "
                            f"'list index out of range' cost an afternoon")
    if not any(f.startswith("the fallback does not name") for f in failures):
        print("   " + " ".join(_txt.split("\n")[1].strip().split()[:11]))

# AND IT STILL SWALLOWS. A reporting fault must never fail a run — the whole reason the
# try/except is there, and the easy thing to break while making it talk.
if "could not be built" in (_txt or "") and not _txt.strip().endswith("read."):
    failures.append("the fallback no longer ends with its reassurance that the run is fine")

print("3. THE FILE IS WRITTEN SO WINDOWS READS IT CORRECTLY")
_dir = tempfile.mkdtemp(prefix="otoy_qa_")
_path = Q.write_qa_report(
    {"Some Model": {"status": "failed", "error": "Access denied", "seconds": 3, "attempts": 1}},
    out_dir=_dir, env_label="dev")
with io.open(_path, "rb") as _fh:
    _raw = _fh.read()
if _raw[:3] != b"\xef\xbb\xbf":
    failures.append("the report has no byte-order mark — Notepad reads it as ANSI and the em "
                    "dash in the first line arrives as 'â', which is what the owner saw")
elif b"\xe2\x80\x94" not in _raw[:400]:
    failures.append("the header no longer contains the em dash this is about; if the wording "
                    "changed, point this check at whatever non-ASCII the file now carries")
else:
    print("   written with a BOM, so the dash in the first line survives the trip")

print("4. EVERY FAILURE SAYS WHICH SECTION OF THE SITE IT IS IN")
# Asked for by the owner on 2026-09-04: "you need to include catagories on these". A report
# that lists forty failures without saying where they are makes the reader look each one up.
_cat = Q.category_of("Hi3D")
if _cat != "Image to 3D":
    failures.append(f"Hi3D's section reads {_cat!r} — the catalogue's url_path is what this "
                    f"is read from, so either that moved or the reader stopped working")
elif Q.category_of("Not A Real Model At All"):
    failures.append("an unknown model was given a section — a guess here is worse than a blank")
else:
    print(f"   Hi3D reads as {_cat!r}, and a model nothing knows about reads as blank")

_txt2 = Q.build_qa_report(
    {"Hi3D": {"status": "failed", "error": "Access denied", "duration": 3, "attempts": 1},
     "Recraft v4 (Style)": {"status": "failed", "error": "Access denied",
                            "duration": 3, "attempts": 1}},
    env_label="dev", duration=7034.6, started_iso="2026-09-04T09:38:47")
for want, why in (("[Image to 3D]", "the section beside a model in the lists"),
                  ("Where they are:", "the per-section summary at the top"),
                  ("Affected section", "the sections named inside the ticket itself")):
    if want not in _txt2:
        failures.append(f"the report is missing {why} ({want!r})")
if not any("missing" in f for f in failures):
    print("   and the report carries it in the lists, the summary and the tickets")

# AND THE DURATION READS AS TIME. It printed "7034.604479" in a file people read.
_dur = next((ln for ln in _txt2.splitlines() if ln.startswith("Duration")), "")
if "7034" in _dur or "." in _dur.split(":", 1)[-1]:
    failures.append(f"the duration is still raw seconds: {_dur.strip()!r}")
else:
    print(f"   {_dur.strip()}")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: the write-up survives a quiet failure, and says where it broke if it cannot")
