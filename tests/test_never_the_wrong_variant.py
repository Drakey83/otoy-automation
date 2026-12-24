"""The guard whose job is catching the wrong model must not accept a sibling variant.

WHAT WAS WRONG. Two checks decide whether the page is showing the model we are about to
submit — the pre-Create guard and the mid-fill drift check — and both compared names by
stripping everything from the first '[' onwards and then asking `core in seen or seen in
core`. The theory was that a bracket is always our own internal '[T2V]' disambiguation
suffix, which the website never renders.

Real site names contain brackets. Measured against the live dev catalog: 43 stripped
strings each cover two or more distinct models — 'flux.2' covers 26 of them, including
FLUX.2 [Dev], FLUX.2 [Max], FLUX.2 [Pro] and FLUX.2 [klein] 4B — and the loose comparison
accepts 1,522 distinct wrong-model pairs. Expected FLUX.2 [Dev], page shows FLUX.2 [Max]:
the guard passes and Create is pressed on the wrong model. That is exactly the
VEED-instead-of-Cosmos submission the guard was added to prevent, and the failure it causes
is silent in the worst way — the run charges for one model and then searches history for a
name that never generated, reporting the model we asked for as "never appeared → failed".

The same collapsed string was also used to count this model's in-flight rows and to decide
whether the watcher's filtered row had rendered yet.

AND THE FIX HAD A LANDMINE. Requiring an exact match while still asking with our CATALOG
name would abort every model whose catalog name carries a suffix — the site never shows it,
so the comparison could never succeed. Exact matching and asking with the SITE's name
(platform_name) are one change, not two, and this suite pins both halves: making either
edit alone fails it.

The pairs below are read from the real catalog, so this stays true as models are added.
"""
import ast
import glob
import io
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


def code_only(text):
    """Executable lines only — no comments, no docstrings.

    Necessary, and this suite proved it on itself TWICE: a check for the bad matching rule
    matched the docstring that QUOTES the bad matching rule while explaining that it was
    removed. A test that reads its own explanation as evidence reports the bug as present
    forever — and the better the comment, the more certain the false failure.
    """
    spans = []
    try:
        for node in ast.walk(ast.parse(text)):
            if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)):
                spans.append((node.lineno, getattr(node, "end_lineno", node.lineno)))
    except SyntaxError:
        pass
    return "\n".join(line for i, line in enumerate(text.splitlines(), 1)
                     if not line.strip().startswith("#")
                     and not any(lo <= i <= hi for lo, hi in spans))


import oa_navigation as nav  # noqa: E402


# ── The real names the site shows, from whichever catalogs this machine has ──────────────
def site_names():
    names = set()
    for f in glob.glob(os.path.join(BASE, "models_discovered*.json")):
        try:
            d = json.load(io.open(f, encoding="utf-8"))
        except Exception:
            continue
        models = d.get("models") if isinstance(d, dict) else d
        for m in (models or []):
            if isinstance(m, dict):
                n = m.get("platform_name") or m.get("name")
                if n:
                    names.add(n)
    return names


NAMES = site_names()

# Families that a first-bracket split collapses — the ones where a loose match is reachable.
FAMILIES = {}
for _n in NAMES:
    FAMILIES.setdefault(re.split(r"[\[{]", _n)[0].strip().lower(), set()).add(_n)
COLLIDING = {k: sorted(v) for k, v in FAMILIES.items() if len(v) > 1}


class FakePage:
    """A page showing exactly one model in its selector button."""
    def __init__(self, showing):
        self.showing = showing

    async def evaluate(self, js, *a):
        return self.showing


print("1) BEHAVIOUR — the guard, against every colliding family in the live catalog")
if not NAMES:
    print("  note  no catalog on this machine — the behavioural half cannot run")
else:
    import asyncio

    print(f"  ({len(NAMES)} site names, {len(COLLIDING)} families a bracket-split collapses)")

    async def matches(expected, showing):
        return await nav._selected_model_matches(FakePage(showing), expected)

    # (a) the right model is still accepted — including names that CONTAIN brackets, and
    #     names with odd whitespace, which is all _norm_name is allowed to touch.
    accepted = 0
    for fam in list(COLLIDING.values())[:60]:
        for n in fam:
            if asyncio.run(matches(n, n)):
                accepted += 1
            else:
                chk(f"exact name accepted: {n!r}", False, "the guard rejected the RIGHT model")
    chk(f"the right model is accepted ({accepted} names, brackets and all)", accepted > 0)
    chk("whitespace and case are still ignored",
        asyncio.run(matches("FLUX.2  [Pro]", "flux.2 [pro]")) is True,
        "normalizing whitespace+case is the only latitude the comparison has")

    # (b) NO sibling in any colliding family is accepted. This is the 1,522 pairs.
    wrong = []
    pairs = 0
    for fam in COLLIDING.values():
        for a in fam:
            for b in fam:
                if a == b:
                    continue
                pairs += 1
                if asyncio.run(matches(a, b)):
                    wrong.append((a, b))
    chk(f"no sibling variant is accepted as the model we asked for ({pairs} pairs checked)",
        not wrong,
        f"{wrong[:4]} — pressing Create here submits the wrong model and then reports the "
        f"one we asked for as 'never appeared'")

    # (c) and the specific pair from the report, spelled out so a failure names it.
    if "flux.2" in COLLIDING:
        fam = COLLIDING["flux.2"]
        a = next((n for n in fam if "[Dev]" in n and "Edit" not in n), fam[0])
        b = next((n for n in fam if n != a and "[Max]" in n), fam[-1])
        chk(f"{a!r} is not satisfied by {b!r}", not asyncio.run(matches(a, b)))

print("\n2) the collapsing normalizer is gone, and there is only one left")
nav_src = read("oa_navigation.py")
chk("_model_core no longer exists", "def _model_core" not in nav_src,
    "the whole bug was that this ran on names whose brackets are real")
for f in sorted(os.listdir(BASE)):
    if f.endswith(".py"):
        chk(f"{f} does not import it", "_model_core" not in read(f), "dangling reference")
chk("_norm_name is module-level, so every comparison uses the same rule",
    re.search(r"^def _norm_name", nav_src, re.M) is not None)
# The CODE, not the docstring. Asking whether the word "split" appears anywhere near the
# function matched this function's own explanation of the bug it fixed — a check that reads
# its own prose as evidence can only ever be wrong, in whichever direction the prose runs.
_norm_fn = next(n for n in ast.walk(ast.parse(nav_src))
                if isinstance(n, ast.FunctionDef) and n.name == "_norm_name")
_norm_code = [x for x in _norm_fn.body
              if not (isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant))]
_norm_calls = {c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", "")
               for st in _norm_code for c in ast.walk(st) if isinstance(c, ast.Call)}
chk("and it strips no bracket", "split" not in _norm_calls,
    f"{sorted(_norm_calls)} — stripping is what collapsed 43 families onto one string")
chk("the guard compares for equality, not containment",
    "_norm_name(seen) == _norm_name(expected)" in nav_src,
    "'core in seen or seen in core' accepted 1,522 wrong pairs")

print("\n3) THE LANDMINE — every caller asks with the SITE's name")
# An exact comparison against our CATALOG name can never succeed for a suffixed model, so
# this half is not optional: making the comparison exact without this aborts every one of
# them before Create. Checked at the call sites, because that is where the two names differ.
eng = read("otoy_automation.py")
for call, what in (
    ("_selected_model_matches(page, _expect_on_page)", "the pre-Create guard"),
    ("_selected_model_matches(page, _site_name)", "the mid-fill drift check"),
):
    chk(f"{what} asks with the site's name", call in eng,
        "asking with RUN.model_name/model_name compares against a suffix the site never shows")
chk("the pre-Create guard resolves it from platform_name first",
    "_expect_on_page = RUN.platform_name or RUN.model_name" in eng)
chk("the drift check resolves it from platform_name first",
    "_site_name = platform_name or model_name" in eng)
chk("no call site still passes the raw catalog name",
    "_selected_model_matches(page, RUN.model_name)" not in eng
    and "_selected_model_matches(page, model_name)" not in eng)

print("\n4) the in-flight row count and the watcher's row-ready poll use the full name too")
chk("the row count matches the label exactly",
    "norm(el.textContent) === core" in eng,
    "with includes(), the row for 'FLUX.2 [Dev] Edit' counts as 'FLUX.2 [Dev]'")
chk("and it is given the site's name",
    "_site_name = _norm_name(RUN.platform_name or RUN.model_name)" in eng)
watcher = read("oa_watcher.py")
chk("the watcher's row-ready poll uses the full normalized name",
    "_core_pn = _norm_name(" in watcher,
    "a sibling's row satisfied the poll, so the table was read before our row existed")

print("\n5) it is still ONE read of the selector button, not two")
# The two comparisons drifted apart in the first place because there were two byte-identical
# readers of the same button 350 lines apart under different names.
tree = ast.parse(nav_src)
# Functions that READ THE NAME OUT of that button, not every function that mentions the
# button — opening the picker and selecting a model both have to find it too.
readers = [n.name for n in ast.walk(tree)
           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
           and "selected model:" in (ast.get_source_segment(nav_src, n) or "")]
chk("only one function reads the selected-model button", len(readers) == 1, readers)

print("\n6) and there is ONE way to pick a model in the picker, not three")
# Both scanners carried their own selection code, and both were looser than the run's:
# auto_trainer accepted `first === target || first.includes(target) || target.includes(first)`
# — the exact rule oa_navigation records as having verified the WRONG variant. These two
# scanners WRITE the field data a run later fills from, so a mis-selection records one
# variant's fields under another variant's name.
for _f in ("auto_trainer.py", "scan_models.py"):
    _s = code_only(read(_f))
    # BY WHERE IT COMES FROM, not by the alias it was once given. This asked for the literal
    # name `_shared_select_model_on_page`, which was each scanner's private alias — so when the
    # two identical 30-line wrappers around it were finally merged into ONE shared function in
    # oa_navigation, the check failed on a change that made its own point MORE true. The
    # property is that selection comes from oa_navigation and is not re-implemented here.
    chk(f"{_f} takes its model selection from oa_navigation",
        "from oa_navigation import select_model" in _s,
        "its own copy searched a bracket-stripped name and accepted a contains-either-way match")
    chk("  and does not define its own", "def select_model(" not in _s,
        "two copies of this wrapper drifting apart is how one variant's fields get recorded "
        "under another variant's name")
    chk(f"{_f} keeps no loose contains-either-way match",
        "target.includes(first)" not in _s and "target.includes(t)" not in _s,
        "this is the rule that picked the wrong variant")
    chk(f"{_f} does not re-derive a search term by stripping brackets",
        "split(r'[\\[{]', model_name)" not in _s
        and "model_name.replace('['" not in _s,
        "the shared version strips only our own [TYPE] codes, and keeps real brackets")
# A scan must not pay for the run's page-bounce retries on every model that simply is not
# on the page it is looking at — that would add hours across a thousand models.
nav_sel = nav_src[nav_src.index("async def select_model_on_page"):]
chk("the attempt budget is a parameter", "attempts=3" in nav_sel.split("\n")[0])
chk("and the loop really uses it", "range(max(1, attempts))" in nav_sel)
# THE CALL, not the file. `"attempts=1" in read(_f)` matched the sentence in each scanner's
# own docstring explaining why it passes attempts=1 — so deleting the argument itself left the
# check green. Ask the syntax tree for the keyword on the actual call instead.
# ASKED OF THE SHARED WRAPPER NOW, because that is where the single attempt is chosen. Both
# scanners used to hold their own identical 30-line wrapper and pass attempts=1 from inside it;
# those two copies are one function in oa_navigation, so the keyword lives there and checking
# the scanners for it would be checking a call they no longer make.
_scan_wrap = nav_src[nav_src.index("async def select_model_for_a_scan"):]
_scan_wrap = _scan_wrap[:_scan_wrap.index("\ndef ", 1)] if "\ndef " in _scan_wrap[1:] else _scan_wrap
_wrap_calls = [c for c in ast.walk(ast.parse(_scan_wrap.strip()))
               if isinstance(c, ast.Call)
               and (getattr(c.func, "id", "") or getattr(c.func, "attr", ""))
                   .endswith("select_model_on_page")]
chk(f"the scan wrapper really calls the shared selection ({len(_wrap_calls)})",
    len(_wrap_calls) == 1, f"{len(_wrap_calls)} call(s)")
chk("and asks for a single attempt on it",
    all(any(k.arg == "attempts" and getattr(k.value, "value", None) == 1
            for k in c.keywords) for c in _wrap_calls) and _wrap_calls,
    "three page loads per miss across the whole catalogue would add hours to a scan")

for _f in ("auto_trainer.py", "scan_models.py"):
    _src = read(_f)
    # THE OUTER CALL is where the name is chosen. Each scanner keeps a thin `select_model`
    # wrapper, and the shared function inside it just receives that wrapper's parameter — so
    # checking the inner call proves nothing about which name was picked. This looked at the
    # inner one first and reported both scanners as broken when one was already correct.
    _outer = [c for c in ast.walk(ast.parse(_src))
              if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "select_model"]
    # Follow a variable one hop: one scanner passes the expression inline, the other assigns
    # it to a local first because it needs the same name twice. Both are correct, and a check
    # that only accepts the inline form fails the tidier one.
    _tree_f = ast.parse(_src)
    _from_platform = {t.id for a in ast.walk(_tree_f) if isinstance(a, ast.Assign)
                      for t in a.targets if isinstance(t, ast.Name)
                      and "platform_name" in (ast.unparse(a.value) or "")}

    def _is_site_name(argnode, _known=_from_platform):
        # _known bound as a default: the closure is redefined each loop pass, and a late
        # binding would have every iteration read the LAST file's variable set.
        txt = ast.unparse(argnode) or ""
        return "platform_name" in txt or txt in _known

    chk(f"{_f} hands the picker the SITE's name, not our internal one",
        _outer and all(any(_is_site_name(a) for a in c.args) for c in _outer),
        f"{[ast.unparse(c) for c in _outer][:2]} — our catalog name carries a suffix the "
        f"website never renders and the shared picker matches exactly, so 160 models could "
        f"never be selected")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
