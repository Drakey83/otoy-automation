"""A cached thumbnail is named after what its bytes actually are.

REPORTED BY THE OWNER on 2026-09-09, having been reported before: cards showing the browser's
broken-picture icon for models whose generation had plainly succeeded — the real image opens on
the site. Three of the twenty-seven successes in that run:

    GPT Image v2.5 [Flare]             _thumb_cache/....svg   file begins 89 50 4E 47  (PNG)
    GPT Image v2.5 [Flare] (Edit)      _thumb_cache/....svg   PNG
    GPT Image v2.5 [Sunburst] (Edit)   _thumb_cache/....svg   PNG

THE CAUSE. The cache decided a file was vector art with:

    if "svg" in ctype or b"<svg" in data[:2048].lower():

These models sign their output with C2PA Content Credentials, and a C2PA manifest sits in a
JUMBF block immediately after the PNG header — carrying a provenance ICON declared as
image/svg+xml. So "<svg" appears about 400 bytes into a PNG, the file was written as .svg, and
the browser was handed PNG bytes to parse as XML.

WHY IT LOOKED FINE. The download worked, so `thumbnail_ok: True` was recorded and the run
reported a clean success. Nothing distinguishes "cached a picture" from "cached a picture the
browser cannot read" unless something checks. Only the newest models are C2PA-signed, so every
older model kept caching correctly and the failure arrived with models that had no baseline.

TWO PLACES, DELIBERATELY. The decision is fixed (a container's own signature settles what it is,
and nothing later inside the file can change that), AND the chokepoint every caching route
passes through now refuses to record a name that contradicts its bytes. The same defect has now
occurred twice for opposite reasons — an SVG written as .jpg broke every Recraft Vector model,
a PNG written as .svg broke these — so the fix at the point of decision is the one that keeps
being incomplete, and the one at set_local_thumb is the one that cannot be.
"""

import io
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}" + ("" if cond else "   " + extra))
    ok = ok and bool(cond)
    return bool(cond)


import oa_dashboard as dash                                              # noqa: E402
from oa_dashboard import _this_really_is_vector_art as is_vector         # noqa: E402

# A C2PA-signed PNG, built the way the real ones are: the PNG signature, then a JUMBF box
# carrying a provenance icon declared as image/svg+xml with real SVG markup inside it. Taken
# from the bytes of job_1788988413536_3gcolhgq3.svg, the file that broke GPT Image v2.5 [Flare].
C2PA_PNG = (b"\x89PNG\r\n\x1a\n"
            + b"\x00\x00\x00\rIHDR" + b"\x00" * 20
            + b"\x00\x00\x00\\jumb\x00\x00\x00Gjumdc2ma"
            + b"urn:c2pa:d5291f84-55f4-4acc-b3c9-8775a42d31c8"
            + b"c2pa.assertions\x00\x00\x00;jumd" + b"c2pa.icon\x00"
            + b"bfdb image/svg+xml\x00bidb"
            + b'<svg width="716" height="716" viewBox="0 0 716 716" xmlns='
            + b'"http://www.w3.org/2000/svg"><path d="M508 317C516 287"/></svg>'
            + b"\x00" * 64)

print("what a file IS, decided by how it starts")
CASES = [
    ("a C2PA-signed PNG — the one that broke the cards", C2PA_PNG, "image/png", False),
    ("  the same file, if the server also mislabels it", C2PA_PNG, "image/svg+xml", False),
    ("a plain PNG", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png", False),
    ("a JPEG", b"\xff\xd8\xff\xe0" + b"\x00" * 64, "image/jpeg", False),
    ("a GIF", b"GIF89a" + b"\x00" * 64, "image/gif", False),
    ("a WebP", b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 64, "image/webp", False),
    ("a TIFF", b"II*\x00" + b"\x00" * 64, "image/tiff", False),
    # AND VECTOR ART STILL WORKS. Every Recraft Vector model showed a broken icon until the
    # .svg branch existed; narrowing it must not take that away.
    ("a real SVG", b'<svg width="10" height="10"></svg>', "image/svg+xml", True),
    ("  with an XML declaration", b'<?xml version="1.0"?>\n<svg/>', "image/svg+xml", True),
    ("  with a BOM and a doctype",
     b'\xef\xbb\xbf<?xml version="1.0"?><!DOCTYPE svg><svg/>', "", True),
    ("  served as octet-stream", b"  \n<svg/>", "application/octet-stream", True),
    ("  with the type only in the header", b"   <svg/>", "image/svg+xml", True),
]
for label, data, ctype, want in CASES:
    got = is_vector(data, ctype)
    chk(f"{label} -> {'vector' if want else 'raster'}", got == want,
        f"got vector={got}")

print()
print("and the file's NAME is corrected at the one place every route passes through")
_tmp = tempfile.mkdtemp(prefix="otoy_thumbname_")
_real_dir = dash._THUMB_CACHE_DIR
dash._THUMB_CACHE_DIR = _tmp
try:
    # A raster misnamed .svg — exactly the three cards the owner photographed.
    p = os.path.join(_tmp, "job_abc.svg")
    io.open(p, "wb").write(C2PA_PNG)
    got = dash._the_name_must_match_the_bytes("/_thumb_cache/job_abc.svg", "GPT Image v2.5")
    chk("a PNG named .svg is renamed to .jpg", got == "/_thumb_cache/job_abc.jpg", got)
    chk("  and the file really moved", os.path.exists(os.path.join(_tmp, "job_abc.jpg"))
        and not os.path.exists(p))

    # The opposite mistake, which broke every Recraft Vector model once already.
    p = os.path.join(_tmp, "job_vec.jpg")
    io.open(p, "wb").write(b'<svg width="10"></svg>')
    got = dash._the_name_must_match_the_bytes("/_thumb_cache/job_vec.jpg", "Recraft v4 (Vector)")
    chk("an SVG named .jpg is renamed to .svg", got == "/_thumb_cache/job_vec.svg", got)

    # AND A CORRECT NAME IS LEFT ALONE — including the raster names this cache uses
    # interchangeably, where renaming would churn files for no reason.
    for base, body in (("ok.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 40),
                       ("ok.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 40),
                       ("ok.svg", b"<svg/>")):
        p = os.path.join(_tmp, base)
        io.open(p, "wb").write(body)
        got = dash._the_name_must_match_the_bytes("/_thumb_cache/" + base, "x")
        chk(f"  {base} is left alone", got == "/_thumb_cache/" + base and os.path.exists(p), got)

    # NEVER A FAILED RUN. This is diagnostics on a cosmetic file; it must survive anything.
    chk("a missing file is not an error",
        dash._the_name_must_match_the_bytes("/_thumb_cache/nope.jpg", "x")
        == "/_thumb_cache/nope.jpg")
    chk("an empty file is not an error",
        (io.open(os.path.join(_tmp, "e.jpg"), "wb").write(b"") is not None)
        and dash._the_name_must_match_the_bytes("/_thumb_cache/e.jpg", "x")
        == "/_thumb_cache/e.jpg")
    chk("no url at all is not an error", dash._the_name_must_match_the_bytes("", "x") == "")
finally:
    dash._THUMB_CACHE_DIR = _real_dir
    shutil.rmtree(_tmp, ignore_errors=True)

print()
print("AND THERE IS EXACTLY ONE WRITER, so the guard cannot be bypassed")
# The guard is only worth anything if every caching route goes through set_local_thumb. Three
# routes fill this cache — the download, the 3D render capture, and the end-of-run fallback
# that uses our own input picture — and the size bound already relies on the same property.
# Stated as a check rather than a comment, because "every path calls it" is exactly the kind
# of claim that stops being true without anyone noticing.
import re                                                                # noqa: E402

_src = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
_code = re.sub(r'"""[\s\S]*?"""', "", "\n".join(ln.split("#", 1)[0] for ln in _src.splitlines()))
_writes = re.findall(r"\[\s*['\"]local_thumb['\"]\s*\]\s*=", _code)
chk(f"local_thumb is assigned in exactly one place ({len(_writes)})", len(_writes) == 1,
    "a second writer means a caching route that skips both the name check and the size bound")

_others = []
for _f in sorted(os.listdir(BASE)):
    if not _f.endswith(".py") or _f == "oa_dashboard.py":
        continue
    _s = io.open(os.path.join(BASE, _f), encoding="utf-8", errors="replace").read()
    _c = re.sub(r'"""[\s\S]*?"""', "", "\n".join(l.split("#", 1)[0] for l in _s.splitlines()))
    if re.search(r"\[\s*['\"]local_thumb['\"]\s*\]\s*=", _c):
        _others.append(_f)
chk(f"and no other module writes it ({len(_others)})", not _others,
    f"written directly by: {', '.join(_others)}")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
