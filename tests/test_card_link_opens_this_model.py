"""Clicking a card opens the SITE filtered to that model — including cards that already exist.

THE REPORT: "its only opening to the usage history just like it already was."

It was, and the reason is the whole point of this file. The backend writes the result link onto
the card at the moment the result arrives, so the address is FROZEN AT RUN TIME. Teaching the
backend to write a filtered link therefore fixed only future runs: all 65 cards already on the
dashboard kept the bare link they were born with. Verified by reading the real run log — 65 of
67 held a plain history link, none held a filtered one.

So the link is built AT CLICK TIME from the model, not read back from what was stored. Every
card gets it, including ones written months ago, and it cannot go stale again.

TWO THINGS IT MUST NOT DO:

  IT MUST NOT SEND OUR NAME.   Our internal key can carry a "[T2V]"-style suffix the website
                               has never displayed. Searching it matches nothing, so the link
                               would open an EMPTY gallery — worse than the unfiltered page it
                               replaced. platform_name is the site's own name and always wins;
                               the strip is only the fallback, and only for a TRAILING bracket.

  IT MUST NOT REWRITE A REAL DEEP LINK.  If the site ever grows a per-generation URL, turning it
                               into a search would throw away the exact result and show a list.
                               Anything that is not the gallery is handed back untouched.

Run against the real TypeScript with node, because the helper ships as TypeScript and a Python
re-implementation of it would prove nothing about what the app actually runs.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


SRC = os.path.join(BASE, "frontend", "src", "utils", "modelDisplayName.ts")
src = io.open(SRC, encoding="utf-8").read()

print("1) THE CARD BUILDS ITS OWN LINK — it does not trust the stored one")
card = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
               encoding="utf-8").read()
chk("the card routes the link through the helper",
    "filteredResultLink(model, result?.result_url)" in card,
    "reading result_url straight out of the run log is what left every existing card on the "
    "old unfiltered address")
chk("and nothing else reads the raw stored link",
    len(re.findall(r"result\?\.result_url", card)) == 1,
    "a second raw read would be a second card path that never got filtered")

print()
print("2) THE HELPER ITSELF, run as the app runs it")
# Strip the TypeScript types rather than pulling in a compiler: the helper is plain JS logic
# and the annotations are the only TS in it. Anything cleverer would be testing the toolchain.
js = src
js = re.sub(r"^import .*$", "", js, flags=re.M)
# TYPE ALIASES GO TOO. The file gained `export type NamedLikeAModel = {...}` when displayName
# was widened from Model to the two fields it actually reads (G9), and a bare `export type`
# line is a syntax error in node — which reads here as "the helper did not run", several
# checks away from the line that caused it.
js = re.sub(r"^export type [^\n]*$", "", js, flags=re.M)
# THE PARAMETER TYPE IS NOT PINNED BY NAME. It was `model: Model` in all three, and the
# first widening broke the strip silently: the replacement simply did not match, the
# annotation stayed, and node failed on a signature this file had not noticed changing.
# What this suite is about is the LOGIC, so the strip should survive a type being renamed.
js = re.sub(r"export function (\w+)\(model: \w+\): string",
            r"function \1(model)", js)
js = js.replace(
    "export function filteredResultLink(model: Model, storedUrl: string | null | undefined): string | null",
    "function filteredResultLink(model, storedUrl)")
chk("all three functions survived the strip",
    js.count("function displayName(model)") == 1
    and js.count("function siteSearchTerm(model)") == 1
    and js.count("function filteredResultLink(model, storedUrl)") == 1,
    "the signatures changed — this test is reading a file it no longer understands")

CASES = [
    # (label, model, stored url, what must come back)
    ("the site's own name is used when we have it",
     {"name": "Meshy v6 (Multi Image) [I23D]", "platform_name": "Meshy v6 (Multi Image)"},
     "https://dev.example.com/history",
     "https://dev.example.com/history?search=Meshy%20v6%20%28Multi%20Image%29"),
    ("our internal suffix never reaches the site",
     {"name": "Hunyuan3d v2 (Multi-view) [I23D]"},
     "https://dev.example.com/history",
     "https://dev.example.com/history?search=Hunyuan3d%20v2%20%28Multi-view%29"),
    ("a bracket the SITE really shows is kept",
     {"name": "Kling Video o3 [Pro] Reference to Video"},
     "https://dev.example.com/history",
     "https://dev.example.com/history?search=Kling%20Video%20o3%20%5BPro%5D%20Reference%20to%20Video"),
    ("the environment in the stored link is preserved",
     {"name": "LTX 2.3"},
     "https://prod.example.com/history",
     "https://prod.example.com/history?search=LTX%202.3"),
    ("the gallery page is filtered too",
     {"name": "LTX 2.3"},
     "https://dev.example.com/gallery",
     "https://dev.example.com/gallery?search=LTX%202.3"),
    ("a link that is NOT the gallery is left alone",
     {"name": "LTX 2.3"},
     "https://dev.example.com/generation/abc-123",
     "https://dev.example.com/generation/abc-123"),
    ("no stored link stays no link",
     {"name": "LTX 2.3"}, None, None),
    ("a malformed stored link is handed back, not thrown",
     {"name": "LTX 2.3"}, "not a url at all", "not a url at all"),
]

runner = js + "\nconst CASES = " + json.dumps([[c[1], c[2]] for c in CASES]) + ";\n" \
    + "console.log(JSON.stringify(CASES.map(([m, u]) => filteredResultLink(m, u))));\n"

tmp = tempfile.mkdtemp(prefix="otoy_cardlink_")
try:
    f = os.path.join(tmp, "run.mjs")
    io.open(f, "w", encoding="utf-8", newline="\n").write(runner)
    proc = subprocess.run(["node", f], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        chk("the helper ran under node", False, proc.stderr.strip()[:300])
    else:
        got = json.loads(proc.stdout.strip().splitlines()[-1])
        for (label, _m, _u, want), g in zip(CASES, got):
            chk(label, g == want, f"got {g!r}, wanted {want!r}")
except FileNotFoundError:
    chk("node is available to run the helper", False, "node not on PATH")
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("2b) WHAT THE SITE ACTUALLY RECEIVES, once the address is decoded")
# The exact-string checks above pin the encoding; this pins the MEANING. Both sides percent-
# encode brackets and parentheses (%28, %5B), which is correct and identical between the
# app's link and the backend's own navigation — but what the site's search box ends up
# holding is the decoded text, and that is the thing that has to match a real model name.
import urllib.parse as _u  # noqa: E402
DECODED = [
    ("Meshy v6 (Multi Image)", 0),
    ("Hunyuan3d v2 (Multi-view)", 1),
    ("Kling Video o3 [Pro] Reference to Video", 2),
]
try:
    for want, i in DECODED:
        q = _u.parse_qs(_u.urlparse(got[i]).query).get("search", [""])[0]
        chk(f"the search box receives {want!r}", q == want, f"got {q!r}")
except (NameError, IndexError):
    chk("the decoded cases ran", False, "the helper did not run")

print()
print("3) THE BACKEND STILL WRITES A FILTERED LINK for new runs")
# Belt and braces: the click-time build is what fixes existing cards, but a fresh card should
# not depend on it — and the backend's own history navigation (the one that reads mesh renders
# off the page) needs the filter for its own reasons, since an unfiltered grid buries the tile
# behind lazy-loaded scrolling.
dash = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
chk("the stored link is filtered when written", "/history?search=" in dash)
chk("and it strips our suffix the same way", "_site_search_term(" in dash)

print()
print("4) IT STRIPS OUR SUFFIX ONLY — NOT A REAL ONE")
# CAUGHT BY A LIVE RUN. A successful FLUX.2 [Dev] generation stored its card link as
# ?search=FLUX.2 — the [Dev] is part of the SITE's own name, not our internal code, so the
# card filtered the history to every FLUX.2 variant at once instead of the model that ran.
# The rule removed ANY trailing bracket; measured across the live catalogs it truncated 67
# real site names. Same mistake as the model matcher's, which collapsed 43 name families.
import glob as _glob      # noqa: E402
import json as _json      # noqa: E402

sys.path.insert(0, BASE)
from oa_dashboard import _site_search_term as _term   # noqa: E402

for _name, _want, _why in (
    ("Meshy v6 (Multi Image) [I23D]", "Meshy v6 (Multi Image)", "ours, stripped"),
    ("Wan v2.6 [I2V]", "Wan v2.6", "ours, stripped"),
    ("FLUX.2 [Dev]", "FLUX.2 [Dev]", "the site's own name, kept"),
    ("FLUX [Schnell]", "FLUX [Schnell]", "the site's own name, kept"),
    ("Bytedance - Seedance v2 [Mini]", "Bytedance - Seedance v2 [Mini]", "kept"),
    ("Kling Video o3 [Pro] Edit", "Kling Video o3 [Pro] Edit", "not trailing, kept"),
):
    chk(f"{_name!r} -> {_want!r} ({_why})", _term(_name) == _want, f"got {_term(_name)!r}")

# Against the REAL catalogs, both directions at once.
_mangled, _unreduced = set(), []
for _f in _glob.glob(os.path.join(BASE, "models_discovered*.json")):
    try:
        _models = _json.load(io.open(_f, encoding="utf-8")).get("models", [])
    except Exception:
        continue
    for _m in _models:
        _n, _p = _m.get("name") or "", _m.get("platform_name")
        _site = _p or _n
        if _site and _term(_site) != _site:
            _mangled.add(_site)                       # a real name must survive untouched
        if _p and _n != _p and _term(_n) != _p:
            _unreduced.append(_n)                     # ours must reduce to the site's
chk("no REAL site name is truncated", not _mangled, f"{sorted(_mangled)[:6]} — these would "
    f"filter the history to every sibling variant instead of the model that ran")
chk("and every internal name still reduces to the site's name", not _unreduced,
    f"{_unreduced[:6]} — the site has never shown our suffix, so it would match nothing")

print("\n5) the interface's copy agrees with the backend's")
# Two implementations of one rule, in two languages — they had the same bug, and a fix to one
# would silently leave the other filtering to the wrong set.
ts = io.open(os.path.join(BASE, "frontend", "src", "utils", "modelDisplayName.ts"),
             encoding="utf-8").read()
chk("the frontend strips a named set, not any bracket",
    "OUR_TYPE_SUFFIXES" in ts and "[^\\]]+" not in ts)
for _code in ("I2V", "V2V", "I2I", "T2V", "A2A", "T2A", "I23D"):
    chk(f"both know about [{_code}]", _code in ts and _code in dash)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
