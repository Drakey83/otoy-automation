"""No check in this suite is one that cannot fail.

WHY THIS IS WORTH A FILE. A hollow assertion prints "PASS" exactly like a real one, so it is
invisible in the place people look, and it is quietly worse than no check at all: the thing it
names is now believed to be covered. This project has shipped three of them that are known:

  * `chk("a snapshot is frozen", x === false || x === true)` — true for every possible value.
  * A check asserting a CSS class that is defined nowhere, so the row it was meant to make a
    positioning context never was, and every tooltip clipped — with a green tick beside it.
  * `chk("it returns quietly with the page still open", True)` inside a try/except whose except
    branch had a different name. The try already proved nothing was thrown; the assertion added
    a line of output and no check.

WHAT IS AND IS NOT ALLOWED. `chk(name, True)` is fine when the CONDITION lives in the control
flow around it — the `except` arm of a try whose body asserts the failure, an `else` whose `if`
does, a branch after an early exit. Those can fail; the test simply expresses the question as a
branch. Sixteen of them in this suite are that shape and all sixteen are correct.

What is not allowed is a literal `True` with no failing counterpart anywhere: nothing can make it
red, so it measures nothing. That is the shape this file looks for, and it is the one that got
through by hand.

THE COUSIN CASE — a comparison true for every value, like `x is False or x is True` — is checked
too, because it is the same defect wearing arithmetic.
"""
import ast
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
TESTS = os.path.join(BASE, "tests")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


ARMS = ("body", "orelse", "finalbody", "handlers")
SCOPES = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _parent_map(tree):
    m = {}
    for p in ast.walk(tree):
        for c in ast.iter_child_nodes(p):
            m[c] = p
    return m


def _can_fail(stmt):
    """Does this statement contain something that could report a failure?"""
    for sub in ast.walk(stmt):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "chk":
            return True
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) \
                and sub.func.attr == "exit":
            return True
    return False


def branch_can_fail(tree, node, parents=None):
    """Is this `chk(..., True)` sitting in a branch whose OTHER path can go red?

    THE NEAREST ENCLOSING BRANCH, AND NOTHING WIDER. This used to iterate `ast.walk(tree)`
    looking for any parent holding the node — and `Module` is one of those. So for a check at
    top level, the "siblings" were every other top-level statement in the file, and since every
    suite here calls chk more than once, the answer was always yes.

    Measured rather than reasoned: planting `chk('PLANTED', True)` at top level into each of the
    139 suites that use chk and re-running section 1 caught 0 of 139. The file whose entire
    subject is assertions that cannot fail could not fail.

    Section 3's "prove it is armed" passed throughout because its planted fixture contains
    exactly one chk call — a shape no real suite has — so it had no siblings to be excused by.

    Now: walk up to the nearest Try or If and stop. If the node is not inside a branch at all,
    the control flow is not the condition, and a literal True is exactly what it looks like.
    """
    parents = _parent_map(tree) if parents is None else parents
    cur = node
    while cur in parents:
        p = parents[cur]
        if isinstance(p, (ast.Try, ast.If)):
            others = []
            for field in ARMS:
                others += [s for s in (getattr(p, field, None) or [])
                           if isinstance(s, ast.AST) and s is not cur]
            return any(_can_fail(s) for s in others)
        if isinstance(p, SCOPES):
            return False
        cur = p
    return False


print("1) NOTHING ASSERTS A CONSTANT WITH NO WAY TO GO RED")
hollow, branch_encoded = [], 0
for f in sorted(os.listdir(TESTS)):
    if not (f.startswith(("test_", "verify_")) and f.endswith(".py")):
        continue
    try:
        tree = ast.parse(io.open(os.path.join(TESTS, f), encoding="utf-8",
                                 errors="replace").read())
    except SyntaxError:
        continue
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "chk" and len(node.args) >= 2):
            continue
        cond = node.args[1]
        if isinstance(cond, ast.Constant) and cond.value is True:
            if branch_can_fail(tree, node):
                branch_encoded += 1
            else:
                hollow.append(f"{f}:{node.lineno}")

chk(f"no assertion is a bare True with nothing able to fail ({len(hollow)})", not hollow,
    ", ".join(hollow) + " — this prints PASS forever and measures nothing; put the real "
    "condition in the check, or give the branch a sibling that can go red")
print(f"     ({branch_encoded} bare-True checks sit in a branch whose other arm can fail — "
      f"that shape is fine and is not counted)")


print("\n2) NOR A COMPARISON THAT IS TRUE FOR EVERY VALUE")
# `chk("a snapshot is frozen", x === false || x === true)` shipped in the frontend units and
# tested nothing at all. The Python spelling is the same idea.
tautologies = []
for f in sorted(os.listdir(TESTS)):
    if not (f.startswith(("test_", "verify_")) and f.endswith(".py")):
        continue
    try:
        tree = ast.parse(io.open(os.path.join(TESTS, f), encoding="utf-8",
                                 errors="replace").read())
    except SyntaxError:
        continue
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "chk" and len(node.args) >= 2):
            continue
        cond = node.args[1]
        if isinstance(cond, ast.BoolOp) and isinstance(cond.op, ast.Or) \
                and len(cond.values) == 2:
            texts = [ast.unparse(v) for v in cond.values]
            subj = [t.split(" is ")[0].split(" == ")[0].strip() for t in texts]
            ends = {t.split()[-1] for t in texts}
            if subj[0] == subj[1] and ends == {"True", "False"}:
                tautologies.append(f"{f}:{node.lineno}")
chk(f"no assertion covers both halves of the same question ({len(tautologies)})",
    not tautologies, ", ".join(tautologies))


print("\n2b) AND THE SHAPE THAT ACTUALLY GOT THROUGH, reported honestly")
# BEING STRAIGHT ABOUT THE LIMIT. The hollow check found by hand looked like this:
#
#     try:
#         t = drive(an_empty_page)
#         chk("it returns quietly with the page still open", True)   <- asserts nothing
#     except Exception as e:
#         chk("the empty-page case ran", False, repr(e))
#
# SECTION 1 ALLOWS THAT, because the except arm can go red — so section 1 alone would not have
# caught the very defect that prompted this file. This section is the one that does, and it
# manages it without flagging the sixteen correct ones: the tell is the NAME.
#
# A bare True in a TRY BODY is the suspicious sub-case: the try/except already reports whether
# anything was thrown, so the assertion adds a name and no question. Counted and listed rather
# than failed, because some of them are a deliberate way of naming the happy path.
try_body = []
for f in sorted(os.listdir(TESTS)):
    if not (f.startswith(("test_", "verify_")) and f.endswith(".py")):
        continue
    try:
        tree = ast.parse(io.open(os.path.join(TESTS, f), encoding="utf-8",
                                 errors="replace").read())
    except SyntaxError:
        continue
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        # THE TELL IS THE NAME. `chk("X", True)` in the body beside `chk("X", False, …)` in the
        # handler is the ordinary pass/fail idiom — one question, two outcomes, and it goes red
        # properly. What is hollow is a body check whose name appears NOWHERE in the handler:
        # then the handler is only reporting "it threw", and the body's line asserts nothing
        # about what actually happened. That is precisely the one found by hand, and checking
        # for it by name leaves the four correct same-name pairs alone.
        # The partner check does not have to be in the handler. `test_every_endpoint_answers`
        # pairs its bare True with the same name in an if/else a few lines above, before an
        # early exit — same idiom, different arrangement, and looking only at handlers reported
        # it as hollow. So: anywhere in the file, under the same name, with a condition that is
        # not a bare True.
        handler_names = set()
        for sub in ast.walk(tree):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) \
                    and sub.func.id == "chk" and len(sub.args) >= 2 \
                    and isinstance(sub.args[0], ast.Constant) \
                    and not (isinstance(sub.args[1], ast.Constant)
                             and sub.args[1].value is True):
                handler_names.add(sub.args[0].value)
        for stmt in node.body:
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) \
                        and sub.func.id == "chk" and len(sub.args) >= 2 \
                        and isinstance(sub.args[1], ast.Constant) and sub.args[1].value is True:
                    if not isinstance(sub.args[0], ast.Constant):
                        continue        # an f-string name cannot be compared
                    name = sub.args[0].value
                    if name not in handler_names:
                        try_body.append(f"{f}:{sub.lineno}  {str(name)[:44]!r}")
print(f"     {len(try_body)} bare-True checks sit in a try body, where the except arm already "
      f"reports a throw:")
for t in try_body:
    print(f"       {t}")
# A ratchet rather than a rule: it may come down, and it must not creep up.
MAX_TRY_BODY_TRUE = 0      # the one this file was written for is fixed; keep it here
chk(f"no more of them than there were ({len(try_body)} of at most {MAX_TRY_BODY_TRUE})",
    len(try_body) <= MAX_TRY_BODY_TRUE,
    "each new one is a check whose name promises something its condition does not ask")


print("\n3) PROVE IT IS ARMED — plant the shape section 1 does catch")
import tempfile                                                          # noqa: E402

tmp = tempfile.mkdtemp(prefix="otoy_hollow_")
planted = os.path.join(tmp, "test_planted.py")
io.open(planted, "w", encoding="utf-8").write(
    "def chk(n, c, x=''):\n    pass\n\n"
    "chk('this can never fail', True)\n")
found = []
tree = ast.parse(io.open(planted, encoding="utf-8").read())
for node in ast.walk(tree):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id == "chk" and len(node.args) >= 2:
        cond = node.args[1]
        if isinstance(cond, ast.Constant) and cond.value is True \
                and not branch_can_fail(tree, node):
            found.append(node.lineno)
chk("a bare True at the top level is caught", bool(found),
    "if this misses, section 1 proves nothing")

# AND THE SAME PLANT INTO EVERY REAL SUITE, which is the proof that actually matters.
# ────────────────────────────────────────────────────────────────────────────────────────────
# The fixture above contains exactly ONE chk call, and no real suite does. That difference is
# what hid the defect: the old branch_can_fail treated the whole Module as a branch, so a
# planted True was excused by any other chk anywhere in the file — and every real suite has one.
# The fixture had no siblings to be excused by, so it passed while the rule it demonstrates was
# catching nothing. Measured at the time: 0 of 139 suites.
#
# So the demonstration is now done against the real files, at their real size and shape.
planted_caught, planted_missed = 0, []
for f in sorted(os.listdir(TESTS)):
    if not (f.startswith(("test_", "verify_")) and f.endswith(".py")):
        continue
    body = io.open(os.path.join(TESTS, f), encoding="utf-8", errors="replace").read()
    if "chk(" not in body:
        continue
    try:
        ptree = ast.parse(body + "\nchk('PLANTED - this can never fail', True)\n")
    except SyntaxError:
        continue
    hit = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "chk"
              and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant)
              and n.args[1].value is True and not branch_can_fail(ptree, n)
              for n in ast.walk(ptree))
    if hit:
        planted_caught += 1
    else:
        planted_missed.append(f)
chk(f"the same plant is caught in every real suite ({planted_caught} of "
    f"{planted_caught + len(planted_missed)})", not planted_missed,
    f"missed in {planted_missed[:6]} — a rule that only fires on a toy file is not armed")

# ...and the allowed shape is NOT caught, or the rule would flag sixteen correct checks and be
# switched off within a week.
io.open(planted, "w", encoding="utf-8").write(
    "def chk(n, c, x=''):\n    pass\n\n"
    "try:\n    chk('the thing happened', False, 'nope')\n"
    "except Exception:\n    chk('it raised as expected', True)\n")
tree = ast.parse(io.open(planted, encoding="utf-8").read())
missed = []
for node in ast.walk(tree):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id == "chk" and len(node.args) >= 2:
        cond = node.args[1]
        if isinstance(cond, ast.Constant) and cond.value is True \
                and not branch_can_fail(tree, node):
            missed.append(node.lineno)
chk("a branch-encoded True is left alone", not missed,
    "flagging the correct shape is how a rule like this gets deleted rather than obeyed")

# AND THE ONE THAT ACTUALLY GOT THROUGH — the try-body check whose name appears nowhere else.
# Section 2b is the part that catches it, so it is the part that has to be demonstrated.
io.open(planted, "w", encoding="utf-8").write(
    "def chk(n, c, x=''):\n    pass\n\n"
    "try:\n    t = something()\n"
    "    chk('it returns quietly with the page still open', True)\n"
    "except Exception as e:\n    chk('the empty-page case ran', False, repr(e))\n")
tree = ast.parse(io.open(planted, encoding="utf-8").read())
caught = []
for node in ast.walk(tree):
    if not isinstance(node, ast.Try):
        continue
    named = set()
    for sub in ast.walk(tree):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) \
                and sub.func.id == "chk" and len(sub.args) >= 2 \
                and isinstance(sub.args[0], ast.Constant) \
                and not (isinstance(sub.args[1], ast.Constant) and sub.args[1].value is True):
            named.add(sub.args[0].value)
    for stmt in node.body:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) \
                    and sub.func.id == "chk" and len(sub.args) >= 2 \
                    and isinstance(sub.args[1], ast.Constant) and sub.args[1].value is True \
                    and isinstance(sub.args[0], ast.Constant) \
                    and sub.args[0].value not in named:
                caught.append(sub.lineno)
chk("and the exact check that got through by hand is caught now", bool(caught),
    "this is the shape the file exists for — if it is missed, section 2b is decoration")

# ...while the same-name pass/fail pair, which four suites use correctly, is not.
io.open(planted, "w", encoding="utf-8").write(
    "def chk(n, c, x=''):\n    pass\n\n"
    "try:\n    thing()\n    chk('the page is still usable', True)\n"
    "except TimeoutError:\n    chk('the page is still usable', False, 'blocked')\n")
tree = ast.parse(io.open(planted, encoding="utf-8").read())
wrongly = []
for node in ast.walk(tree):
    if not isinstance(node, ast.Try):
        continue
    named = {sub.args[0].value for sub in ast.walk(tree)
             if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name)
             and sub.func.id == "chk" and len(sub.args) >= 2
             and isinstance(sub.args[0], ast.Constant)
             and not (isinstance(sub.args[1], ast.Constant) and sub.args[1].value is True)}
    for stmt in node.body:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) \
                    and sub.func.id == "chk" and len(sub.args) >= 2 \
                    and isinstance(sub.args[1], ast.Constant) and sub.args[1].value is True \
                    and isinstance(sub.args[0], ast.Constant) \
                    and sub.args[0].value not in named:
                wrongly.append(sub.lineno)
chk("  and the correct same-name pair is not", not wrongly,
    "four suites use that idiom properly; flagging them would get this rule switched off")
import shutil                                                            # noqa: E402
shutil.rmtree(tmp, ignore_errors=True)


# ── THE HAYSTACK, NOT THE NEEDLE ──────────────────────────────────────────────────────────────
#
# Everything above asks whether the CONDITION can be false. The three sections below ask a
# different question that turns out to catch more: whether the TEXT the condition is applied to
# is the text the author meant. Most of this project's suites work by reading a production file
# and slicing out the part they care about, so an anchor that lands in the wrong place produces a
# check that examines unrelated code and passes forever — with no constant, no tautology, and
# nothing for the sections above to see.
#
# Found by writing these: `dash_src.split("_flag_missing_result_previews")[1][:2000]` split at
# the first mention of that name, which is a COMMENT seven hundred lines above the function. The
# two thousand characters it then searched were a different function entirely, so the assertion
# could not have seen what it was looking for however plainly it was written.

def _files_behind_names(src, tree):
    """NAME -> the repo files it was read from, when the read names them literally.

    Several suites concatenate two files (the engine split in August, and the checks that
    straddle it read both), so this collects every filename in the assignment rather than the
    first — taking only the first reported four healthy suites as broken.
    """
    holds = {}
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Assign) and len(n.targets) == 1
                and isinstance(n.targets[0], ast.Name)):
            continue
        val = ast.unparse(n.value)
        if not _re_d9.search(r"\b(read|open|read_text)\b", val):
            continue
        names = [g for g in _FILE_RE.findall(val)
                 if os.path.isfile(os.path.join(BASE, g)) and not g.endswith((".md", ".txt"))]
        if names:
            holds[n.targets[0].id] = names
    return holds


def _anchored_slices(src, tree):
    """Every (node, anchor, text-being-sliced) where the text is a known production file."""
    holds = _files_behind_names(src, tree)
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr in ("split", "index", "find")):
            continue
        base = n.func.value
        if not (isinstance(base, ast.Name) and base.id in holds and n.args):
            continue
        a = n.args[0]
        if not (isinstance(a, ast.Constant) and isinstance(a.value, str)):
            continue
        body = "\n".join(io.open(os.path.join(BASE, x), encoding="utf-8",
                                 errors="replace").read() for x in holds[base.id])
        yield n, a.value, body, "+".join(holds[base.id])


import re as _re_d9                                                      # noqa: E402
_FILE_RE = _re_d9.compile(r'["\']([\w./\\-]+\.(?:py|ts|tsx|css|md|json|bat|nsi))["\']')
_SUITES_D9 = []
for _f in sorted(os.listdir(TESTS)):
    if _f.startswith(("test_", "verify_")) and _f.endswith(".py"):
        _s = io.open(os.path.join(TESTS, _f), encoding="utf-8", errors="replace").read()
        try:
            _SUITES_D9.append((_f, _s, ast.parse(_s)))
        except SyntaxError:
            pass


print("\n5) NO SLICE IS TAKEN AT AN ANCHOR THAT IS NOT IN THE FILE")
# When str.index cannot find its anchor it RAISES, so this shape does not pass quietly — it
# turns the suite red. That is still worth a tripwire, because it has happened and gone
# unnoticed for weeks: main_edit_test moved to oa_edit_round.py in August and a suite went on
# reading only the file it used to live in. It was red the whole time and nobody saw, because
# it starts a browser and the commit gate runs --fast. Zero today; this is what keeps it zero.
missing_anchor = []
for _f, _s, _t in _SUITES_D9:
    for _n, _anchor, _body, _where in _anchored_slices(_s, _t):
        if _anchor not in _body:
            missing_anchor.append(f"{_f}:{_n.lineno} looks for {_anchor[:40]!r} in {_where}")
chk(f"every anchor exists in the file it is applied to ({len(missing_anchor)})",
    not missing_anchor, "; ".join(missing_anchor)
    + " — the code moved, and the check is reading a file that no longer contains it")


print("\n6) NOR AT AN ANCHOR WHOSE FIRST OCCURRENCE IS A COMMENT")
# The quieter half of the same mistake, and the one that passes rather than raising. A slice
# boundary that lands on a comment is off by however far the comment sits from the code — 700
# lines, in the case that prompted this — and an ordering comparison against a comment is
# measuring a distance to a sentence somebody can reword.
#
# Prose files are excluded above rather than here: a heading in CLAUDE.md is not a comment, and
# anchoring documentation checks to their own headings is exactly right.
comment_anchor = []
for _f, _s, _t in _SUITES_D9:
    for _n, _anchor, _body, _where in _anchored_slices(_s, _t):
        _pos = _body.find(_anchor)
        if _pos < 0:
            continue
        _line = _body[_body.rfind("\n", 0, _pos) + 1:_body.find("\n", _pos)].strip()
        if _line.startswith(("#", "//", "*")):
            comment_anchor.append(f"{_f}:{_n.lineno} anchors on {_anchor[:40]!r} in {_where}")
chk(f"no anchor lands on a comment line ({len(comment_anchor)})", not comment_anchor,
    "; ".join(comment_anchor)
    + " — anchor on the code instead; a comment can be reworded without changing behaviour")


print("\n7) NOTHING IS ASSERTED ABOUT A VALUE THE TEST ITSELF BUILT FROM IT")
# `real = os.path.join(ec.CONFIG_DIR, "logs", "submissions.jsonl")` and then `"logs" in real`.
# The test put the word there two lines earlier; production is not consulted at any point. It
# reads like a check on where the ledger lives and is a check on Python's join.
self_fulfilling = []
for _f, _s, _t in _SUITES_D9:
    _assigns = {}
    for _n in ast.walk(_t):
        if isinstance(_n, ast.Assign):
            for _tg in _n.targets:
                if isinstance(_tg, ast.Name):
                    _assigns.setdefault(_tg.id, []).append(ast.unparse(_n.value))
    for _n in ast.walk(_t):
        if not (isinstance(_n, ast.Call) and isinstance(_n.func, ast.Name)
                and _n.func.id == "chk" and len(_n.args) >= 2):
            continue
        for _c in ast.walk(_n.args[1]):
            if not (isinstance(_c, ast.Compare) and len(_c.ops) == 1
                    and isinstance(_c.ops[0], ast.In)
                    and isinstance(_c.left, ast.Constant)
                    and isinstance(_c.left.value, str)
                    and isinstance(_c.comparators[0], ast.Name)):
                continue
            _needle = _c.left.value
            for _made in _assigns.get(_c.comparators[0].id, []):
                if repr(_needle) in _made or f'"{_needle}"' in _made:
                    self_fulfilling.append(f"{_f}:{_n.lineno} asserts {_needle!r} is in a value "
                                           f"this file built as {_made[:50]}")
                    break
chk(f"no assertion checks for a value the test wrote in itself ({len(self_fulfilling)})",
    not self_fulfilling, "; ".join(self_fulfilling)
    + " — read the answer from production, or the check is about the test")


print("\n7b) NOR A CONDITIONAL WHOSE TWO BRANCHES ARE THE SAME ANSWER")
# `chk("the detector found something to judge", True if offenders else True)`, marked
# "informational". Section 1 sees a literal True and this is not one — it is an expression that
# evaluates to True for every possible input, which is the same defect with a branch drawn
# around it.
#
# It mattered: the check on the next line was `not in_scope`, which is trivially true when the
# scan found nothing, so this line was the only thing standing between a renamed JavaScript
# pattern and a whole suite going quietly vacuous. Calling it informational is what made it look
# harmless.
_same_branch = []
for _f, _s, _t in _SUITES_D9:
    for _n in ast.walk(_t):
        if not (isinstance(_n, ast.Call) and isinstance(_n.func, ast.Name)
                and _n.func.id == "chk" and len(_n.args) >= 2):
            continue
        _c = _n.args[1]
        if (isinstance(_c, ast.IfExp) and isinstance(_c.body, ast.Constant)
                and isinstance(_c.orelse, ast.Constant)
                and bool(_c.body.value) == bool(_c.orelse.value)):
            _same_branch.append(f"{_f}:{_n.lineno}  {ast.unparse(_c)}")
chk(f"no condition answers the same thing either way ({len(_same_branch)})", not _same_branch,
    "; ".join(_same_branch) + " — put the real question in it, or make it a print")


print("\n8) NO BAN IS APPLIED TO A SLICE THAT COULD SILENTLY BE EMPTY")
# NOT ON THE LIST, and found while working the two that were. `str.find` answers -1 instead of
# raising, so `text[text.find("A"):text.find("B")]` with a renamed "A" produces an EMPTY string
# — and `"x" not in ""` is true. A ban applied to that examines nothing and passes forever.
#
# Two of these were live, and both guard rules in CLAUDE.md: the no-backdrop-blur-on-cards ban
# (the white-lines glitch, weeks to find) and the no-live-blur ban (100ms per frame, the app's
# choppiness on any hardware). Renaming one CSS selector would have retired either of them
# silently.
#
# ONLY THE LOWER BOUND, AND ONLY FOR BANS. A -1 upper bound merely drops the last character, and
# a positive assertion on an empty slice FAILS loudly, which is the system working. It is the
# combination — ban, plus a lower bound that can be -1 — that turns green and stays green.
# PER VARIABLE, NOT PER FILE, and the first version was not — it asked whether the suite
# contained a ">= 0" anywhere, so a mutation that put the inline find() back was excused by the
# very guard line it had just bypassed. Both mutations sailed through. What has to be true is
# that THIS slice's lower bound was checked, which means the bound has to be a name somebody
# asserted about, not a call written inside the brackets.
_empty_ban = []
for _f, _s, _t in _SUITES_D9:
    # Names that cannot be -1. Two ways to earn that, and the difference between the two
    # methods is the whole subject: `.index()` RAISES when the anchor is absent, so a name
    # assigned from it is proved by the language; `.find()` answers -1 and needs a comparison.
    _proved = set()
    for _n in ast.walk(_t):
        if isinstance(_n, ast.Compare) and any(isinstance(_o, (ast.GtE, ast.Gt)) for _o in _n.ops):
            for _side in [_n.left] + list(_n.comparators):
                if isinstance(_side, ast.Name):
                    _proved.add(_side.id)
        if (isinstance(_n, ast.Assign) and len(_n.targets) == 1
                and isinstance(_n.targets[0], ast.Name)
                and isinstance(_n.value, ast.Call)
                and isinstance(_n.value.func, ast.Attribute)
                and _n.value.func.attr == "index"):
            _proved.add(_n.targets[0].id)
    _unsafe = {}
    for _n in ast.walk(_t):
        if not (isinstance(_n, ast.Assign) and len(_n.targets) == 1
                and isinstance(_n.targets[0], ast.Name)
                and isinstance(_n.value, ast.Subscript)
                and isinstance(_n.value.slice, ast.Slice)):
            continue
        _lo = _n.value.slice.lower
        # An inline find() can never have been checked: there is no name to check.
        if isinstance(_lo, ast.Call) and isinstance(_lo.func, ast.Attribute) \
                and _lo.func.attr == "find":
            _unsafe[_n.targets[0].id] = (_n.lineno, "an inline find() nobody could have checked")
        elif isinstance(_lo, ast.Name) and _lo.id not in _proved:
            _unsafe[_n.targets[0].id] = (_n.lineno, f"{_lo.id}, which is never proved >= 0")
    for _n in ast.walk(_t):
        if not (isinstance(_n, ast.Call) and isinstance(_n.func, ast.Name)
                and _n.func.id == "chk" and len(_n.args) >= 2):
            continue
        for _c in ast.walk(_n.args[1]):
            if not (isinstance(_c, ast.Compare) and len(_c.ops) == 1
                    and isinstance(_c.ops[0], ast.NotIn)):
                continue
            # THE HAYSTACK IS NOT ALWAYS A BARE NAME. A mutation went straight past the first
            # version because the ban read `"filter:" not in glow.replace("backdrop-filter",
            # "")` — a call, not a name — and it was the one guarding the blur rule. Anything
            # DERIVED from the risky slice carries the same emptiness, so look inside.
            _used = {_d.id for _d in ast.walk(_c.comparators[0])
                     if isinstance(_d, ast.Name) and _d.id in _unsafe}
            for _name in sorted(_used):
                _line, _why = _unsafe[_name]
                _empty_ban.append(f"{_f}:{_n.lineno} bans something in {_name}, "
                                  f"sliced at line {_line} from {_why}")
chk(f"every ban's haystack is proved non-empty first ({len(_empty_ban)})", not _empty_ban,
    "; ".join(_empty_ban)
    + " — assert the anchor was found, or a rename retires the ban without a word")


# 9) "A SUITE CLAIMING BEHAVIOUR THAT IMPORTS NO PRODUCTION MODULE" — TRIED AND REFUSED.
#
# It was on the list with the three above, it was written, and it is not here because it does
# not discriminate. Run against the suite it flagged five, and all five were honest:
#
#   * test_backup_bundle_is_all_or_nothing, test_build_payload_check and
#     test_uninstaller_preserves_data all DO exercise real behaviour — they build a real git
#     bundle, run the payload verifier, and generate the uninstaller's lists — as subprocesses,
#     because what they test is a batch script and an installer rather than a Python function.
#     "Imports a production module" is a proxy for "does something", and for a third of this
#     project's artefacts it is the wrong proxy.
#   * test_keyboard_access says, in the very line that contains the word, that the behaviour
#     is asked of a BROWSER and not of that file. It is being explicit about the split, which
#     is the opposite of the defect.
#   * this file, because section 6 above has the word in its own text.
#
# A rule with a 100% false-positive rate does not get fixed, it gets switched off, and then the
# three above go with it. The defect it was aiming at — a suite that reads source and calls that
# conduct — is real, but it is not detectable from the import list, and guessing at it would
# make this file the thing it exists to prevent.

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
