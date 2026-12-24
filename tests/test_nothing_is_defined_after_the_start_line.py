"""No script defines a name below the line that starts it.

Python defines top to bottom. A function written BELOW a module's `if __name__ == "__main__":`
block does not exist while that block runs — the file parses, every import succeeds, every
other suite passes, and the program dies the moment it reaches the call:

    NameError: name '_read_run_digest' is not defined

That is what happened, three times, to the run report. The owner reported Slack broken after a
run, and again, and again — "Slack didnt work again!", "Slack was toggeled to 'On' and it is
STILL not working" — while the toggle was on and the token and channel were both correct. The
report was built at the very end of a run, asked the engine for its one-paragraph digest, and
the name for it was written thirty lines further down the same file. Nothing upstream can see
this: the failure needs a completed run to reach, and the report writes its own error to
slack_last_report.json rather than to the console.

`run_scheduled.py` had the identical defect twice over, found by sweeping for it rather than by
another failed run.

WHY A SUITE AND NOT A CONVENTION. The bottom of a long file is exactly where a helper gets
appended — it is the natural place to add one, and the file still looks right. This is checked
by parsing rather than by reading, so it costs nothing to be right about.
"""
import ast
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


def _main_block(tree):
    """The `if __name__ == "__main__":` node at the top level, or None.

    Matched on the CONSTANT rather than on the source text, because two comments in
    otoy_automation.py quote that line verbatim while explaining this very hazard — a text
    search finds them first and anchors on prose.
    """
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        for sub in ast.walk(node.test):
            if isinstance(sub, ast.Constant) and sub.value == "__main__":
                return node
    return None


print("NOTHING IS DEFINED BELOW THE LINE THAT RUNS THE PROGRAM")
scripts, offenders = 0, {}
for fname in sorted(os.listdir(BASE)):
    if not fname.endswith(".py"):
        continue
    try:
        tree = ast.parse(io.open(os.path.join(BASE, fname), encoding="utf-8").read())
    except SyntaxError:
        continue
    main = _main_block(tree)
    if main is None:
        continue
    scripts += 1
    late = [n.name for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and n.lineno > main.lineno]
    if late:
        offenders[fname] = late

chk("every runnable script was checked (%d)" % scripts, scripts >= 2, str(scripts))
chk("and none of them defines a name after its own start line",
    not offenders,
    "%s — the program cannot see these while it runs" % offenders)

# THE ONE THAT COST THREE REPORTS, named so a regression is recognised rather than merely
# caught. Both files are the ones that end a run and post to Slack.
#
# BOUND, not defined — the check is whether the name EXISTS by the time the run reaches it, and
# an import at the top satisfies that exactly as well as a def. It is an import now: the two
# files had a copy each, disagreeing about how to find the same file, so the reader moved to
# oa_dashboard which owns that path.
print("\nTHE TWO THAT ACTUALLY BROKE")
for fname, want in (("otoy_automation.py", "_read_run_digest"),
                    ("run_scheduled.py", "_read_run_digest")):
    tree = ast.parse(io.open(os.path.join(BASE, fname), encoding="utf-8").read())
    main = _main_block(tree)
    where = [n.lineno for n in tree.body
             if (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == want)
             or (isinstance(n, (ast.Import, ast.ImportFrom))
                 and any((a.asname or a.name) == want for a in n.names))]
    chk("%s has %s" % (fname, want), bool(where), "the name is gone entirely")
    chk("  and binds it above line %d, where the run starts" % (main.lineno if main else -1),
        bool(where) and main is not None and where[0] < main.lineno,
        "at line %s" % where)

print("\nAND THERE IS ONLY ONE OF IT")
# Two copies is what let both sit below their own start line unnoticed, and the copies had
# drifted: one derived the folder from DASHBOARD_LOG_FILE, the other from its own __file__,
# which ignores the base-directory override every other reader honours.
_defs = []
for fname in ("otoy_automation.py", "run_scheduled.py", "oa_dashboard.py"):
    tree = ast.parse(io.open(os.path.join(BASE, fname), encoding="utf-8").read())
    _defs += [fname for n in ast.walk(tree)
              if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
              and n.name in ("_read_run_digest", "read_run_digest")]
chk("the digest reader is written once, not three times: %s" % _defs,
    _defs == ["oa_dashboard.py"], "it belongs in the module that owns the path")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
