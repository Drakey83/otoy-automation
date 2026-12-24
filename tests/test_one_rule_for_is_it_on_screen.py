"""Whether an element is on screen is decided in one place.

`offsetParent !== null` is written out by hand about a hundred and fifty times across seventeen
files. Same problem as the slot boundary that already lives in this module: a rule with a hundred
and fifty copies has a hundred and fifty places to fix it and one to forget — and no suite can
test the version the engine actually runs, only a copy of it.

BEING CONVERTED A FILE AT A TIME, deliberately. Every one of those sites sits inside a JavaScript
string handed to a real browser, the shapes differ wildly, and a mistake breaks form filling on a
site no test here can reach. So each file is converted, checked, and run against the real site
before the next one.

    converted so far: oa_create, oa_widgets, oa_randomize, oa_text_fields,
                      oa_profiles, oa_selfheal, oa_navigation, otoy_automation,
                      record_model, auto_trainer, oa_form_prefill, oa_upload,
                      discover_models, sync_popular_favorites, scan_models,
                      oa_watcher, playwright_mcp_server

IDENTICAL BEHAVIOUR, ON PURPOSE. The shared predicate is byte-for-byte what the hand-written form
did, so converting a file changes nothing about how it behaves. That matters twice: it makes each
stage safe to judge, and it means a half-converted engine cannot disagree with itself.

THE RULE IS NOT PERFECT, and that is what makes gathering it worth doing. `offsetParent` is null
for a `position: fixed` element as well as a hidden one, so a control inside a fixed panel reads
as invisible. Whether that costs us anything is a question for a measurement — and now that the
rule is in one place, the answer is one line rather than a hundred and fifty.

ONE FILE DELIBERATELY DOES NOT USE IT. tests/audit_weight.py asks a DIFFERENT question — it
counts a `position: fixed` element as on screen, which is right for weighing what a page is
actually showing and wrong for deciding whether a form control can be filled. It is left alone
on purpose, and named here so the next sweep does not gather it in.

THE CHECK THAT MATTERS IS THE RENDERED ONE. These are strings until a browser parses them, so a
converted program is asked the same questions as the hand-written predicate, in a real page, on
elements that are hidden in each of the ways this site actually hides things.
"""

import asyncio
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_slot_boundary as sb                                            # noqa: E402

print("1. THE MARKER EXPANDS TO SOMETHING A BROWSER CAN RUN")
chk("VISIBLE( is expanded", "VISIBLE(" not in sb.with_slot_stop("VISIBLE(x)"),
    "the marker survives into the script, so the browser sees a call to a function that does not "
    "exist and the whole program throws — silently, because every caller swallows it")
chk("  and VIS_DECL is too", "VIS_DECL" not in sb.with_slot_stop("VIS_DECL"),
    "same, for the programs that keep their own vis() name")
chk("  and the predicate is cached on the window like its neighbour",
    "__otoyVisible" in sb.VISIBLE_JS,
    "a program testing fifty elements redefines the function fifty times")

print("2. AND IT ANSWERS EXACTLY WHAT THE HAND-WRITTEN FORM ANSWERED")

# EVERY WAY THIS SITE ACTUALLY HIDES THINGS, plus the two that look hidden and are not.
PAGE = """<!doctype html><body>
  <button id="plain">plain</button>
  <button id="none" style="display:none">display none</button>
  <div style="display:none"><button id="parent-none">parent hidden</button></div>
  <button id="hidden-attr" hidden>hidden attribute</button>
  <button id="invisible" style="visibility:hidden">visibility hidden</button>
  <button id="transparent" style="opacity:0">opacity zero</button>
  <button id="offscreen" style="position:absolute;left:-9999px">off to the left</button>
  <button id="fixed" style="position:fixed;top:10px">fixed</button>
  <button id="zero" style="width:0;height:0;overflow:hidden">zero sized</button>
</body>"""

IDS = ["plain", "none", "parent-none", "hidden-attr", "invisible", "transparent",
       "offscreen", "fixed", "zero"]


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            pg = await b.new_page()
            await pg.set_content(PAGE)
            await pg.wait_for_timeout(120)

            # THE HAND-WRITTEN FORM, exactly as it is typed throughout the engine.
            old = await pg.evaluate(
                "(ids) => { const vis = el => el && el.offsetParent !== null;"
                " return ids.map(i => vis(document.getElementById(i))); }", IDS)
            # AND THE SHARED ONE, through the real expander.
            new = await pg.evaluate(
                sb.with_slot_stop("(ids) => ids.map(i => VISIBLE(document.getElementById(i)))"),
                IDS)
            disagree = [IDS[i] for i in range(len(IDS)) if old[i] != new[i]]
            chk("the shared predicate agrees on all %d cases" % len(IDS), not disagree,
                "%s differ — converting a file would change its behaviour, which is exactly what "
                "this staged conversion is meant to avoid" % disagree)

            # AND IT IS ANSWERING, not just agreeing. Two predicates that both return nothing
            # useful agree perfectly.
            chk("  and it really distinguishes them (%d of %d on screen)"
                % (sum(new), len(IDS)), 0 < sum(new) < len(IDS),
                "it said the same thing about every element, so agreement means nothing")

            # THE DECLARATION FORM TOO, since programs use both.
            decl = await pg.evaluate(
                sb.with_slot_stop("(ids) => { VIS_DECL"
                                  " return ids.map(i => vis(document.getElementById(i))); }"),
                IDS)
            chk("  and the vis() declaration form matches as well", decl == new,
                "the two ways of writing it disagree, so which one a program used would matter")

            # AND THE MISSING-ELEMENT CASE, which is why the hand-written form starts with `el &&`.
            chk("  and a null element is not on screen",
                await pg.evaluate(sb.with_slot_stop("() => VISIBLE(null)")) is False,
                "querySelector returning null would throw inside the predicate and take the "
                "whole program with it")
        finally:
            await b.close()


asyncio.run(main())

print("3. AND EVERY CONVERTED FILE HAS NO COPIES LEFT")

# THE LIST IS READ OUT OF THIS SUITE'S OWN DESCRIPTION, not typed again here. It was written
# once, checked for one file, and the other nine were named in prose that nothing read — so a
# copy could come back into any of them and the suite would still be green. Whichever way the
# list is edited, the checking follows it.
_names = __doc__[__doc__.index("converted so far:"):]
_names = _names[:_names.index(chr(10) + chr(10))].split(":", 1)[1]
CONVERTED = [n.strip() + ".py" for n in _names.replace(chr(10), " ").split(",") if n.strip()]
chk("the list of converted files was found (%d)" % len(CONVERTED), len(CONVERTED) >= 10,
    "the description was reworded and the list is no longer read, so this whole section "
    "checks nothing")

for _f in CONVERTED:
    _src = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    # `.offsetParent` — WITH the dot, because a real use always reads it off an element. Prose
    # discussing the rule ("the earlier naive check (offsetParent !== null) false-flagged that
    # menu as open") has no object in front of it, and a check that counted those would demand
    # the file stop explaining itself. That explanation is worth more than the tidiness.
    chk("%s reads it off an element nowhere" % _f, ".offsetParent" not in _src,
        "a copy survives in a file this conversion claims to have finished")
    chk("  and %s goes through the expander" % _f, "with_slot_stop(" in _src,
        "a program containing VISIBLE( that is not expanded throws in the browser, and the "
        "caller swallows it — the failure is invisible, which is the worst kind here")

print("4. AND NO PROGRAM CARRIES ANY MARKER THAT NOBODY EXPANDS")

# THE FAILURE THIS CONVERSION CAN CAUSE, and it is silent. A marker is not JavaScript. If a
# program containing VISIBLE( or VIS_DECL reaches the browser without going through
# with_slot_stop, it throws ReferenceError on its first line — and every caller in this engine
# swallows page.evaluate exceptions, because a corrective pass must not be able to fail a model
# it was trying to save. So the form simply does not get filled, and nothing says why.
#
# It happened three times while converting: two suites that read the real program out of the
# module and ran it raw, and they only spoke up because they drive a browser. A file whose
# programs are exercised only on the live site would have gone quiet instead.
#
# Checked across the whole engine, by the parser, every time.
import ast                                                              # noqa: E402
import glob                                                             # noqa: E402

# THE MARKERS ARE READ OFF THE EXPANDER ITSELF, so a new one is covered the day it is
# added rather than the day somebody remembers this suite. SLOT_STOP( and the two media
# keyword markers are older than the visibility one and had no check at all — the same
# silent failure, just longer-standing.
MARKERS = tuple(getattr(sb, n) for n in dir(sb)
                if n.startswith("MARKER") and isinstance(getattr(sb, n), str))

DOORS = ("evaluate", "wait_for_function", "evaluate_all", "evaluate_handle")
unexpanded = []
for path in sorted(glob.glob(os.path.join(BASE, "*.py"))):
    try:
        src = io.open(path, encoding="utf-8").read()
        tree = ast.parse(src)
    except (OSError, SyntaxError):
        continue
    if not any(m in src for m in MARKERS):
        continue
    lines = src.split(chr(10))

    def off(line, col, _lines=lines):
        return sum(len(_lines[i]) + 1 for i in range(line - 1)) + col

    # Which module-level programs hold a marker, and whether they expand it themselves.
    holds = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            v = node.value
            try:
                body = src[off(v.lineno, v.col_offset):off(v.end_lineno, v.end_col_offset)]
            except IndexError:
                continue
            if any(m in body for m in MARKERS):
                holds[node.targets[0].id] = body.lstrip().startswith("with_slot_stop")

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in DOORS and node.args):
            continue
        a = node.args[0]
        try:
            body = src[off(a.lineno, a.col_offset):off(a.end_lineno, a.end_col_offset)]
        except IndexError:
            continue
        if "with_slot_stop" in body:
            continue
        where = "%s:%d" % (os.path.basename(path), a.lineno)
        # THE ARGUMENT IS TREATED AS AN EXPRESSION, whatever shape it is. The first version of
        # this asked "is it a Name?" and "is it a literal?" and quietly skipped everything else
        # — and the engine's healer passes
        #     _FIND_PREREQ_SWITCH_JS.replace("__LABEL_OF__", _LABEL_OF_JS)
        # which is neither. That program reached a real browser carrying VIS_DECL, threw on its
        # first line, and the switch-healing pass silently stopped working. Two suites caught it;
        # this one, the one written for exactly that failure, did not.
        #
        # So: any name mentioned anywhere in the argument counts, not just the whole argument.
        names = {n.id for n in ast.walk(a) if isinstance(n, ast.Name)}
        raw = sorted(n for n in names if n in holds and not holds[n])
        if raw:
            unexpanded.append("%s builds from %s" % (where, ", ".join(raw)))
        elif any(m in body for m in MARKERS):
            unexpanded.append("%s a literal program" % where)

chk("every program using any of the %d markers is expanded before it is run"
    % len(MARKERS), not unexpanded,
    "%s — a marker reaching the browser throws on its first line, and every caller here "
    "swallows that exception, so the form silently goes unfilled" % unexpanded)

print("5. AND NOWHERE ELSE IN THE PROJECT WRITES IT BY HAND")

# THE RATCHET. Everything above checks files that were named; this checks the ones nobody
# thought to name. Two of the seventeen were found exactly this way — oa_watcher and the MCP
# server each held one copy and neither was on the list, because the list came from a count
# taken across the engine modules and those two are not engine modules.
#
# The allowed sites are stated as a set, so gaining one is a decision somebody makes on purpose
# rather than a number that quietly goes up.
ALLOWED = {
    "oa_slot_boundary.py":                  "the one definition",
    os.path.join("tests", "audit_weight.py"): "a DIFFERENT question — it counts a fixed element "
                                              "as on screen, which is right for weighing a page "
                                              "and wrong for filling a form",
    os.path.join("tests", os.path.basename(__file__)): "this suite, which runs both forms side "
                                                       "by side to prove they agree",
    os.path.join("tests", "test_the_ui_fits_every_window.py"):
        "a DIFFERENT question again — it measures whether a HARNESS page's controls are "
        "visible while judging window fit, in a browser the engine's rule never runs in; "
        "audit_weight.py's precedent, same reasoning",
}
found = {}
for _dir in (BASE, os.path.join(BASE, "tests")):
    for _n in sorted(os.listdir(_dir)):
        if not _n.endswith(".py"):
            continue
        _rel = os.path.relpath(os.path.join(_dir, _n), BASE)
        _body = io.open(os.path.join(_dir, _n), encoding="utf-8", errors="replace").read()
        _c = _body.count(".offsetParent")
        if _c:
            found[_rel] = _c
extra = {k: v for k, v in found.items() if k not in ALLOWED}
chk("the rule is written by hand in %d place(s), all of them declared" % len(found), not extra,
    "%s — a copy came back, and a copy is a place to forget when the rule changes" % extra)
for _k, _why in ALLOWED.items():
    chk("  %s still has its copy (%s)" % (_k, _why[:44]), _k in found,
        "the declared exception no longer exists, so this entry is protecting nothing and "
        "should come out of the list")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)