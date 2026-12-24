"""The interface does not state a fact it has not been told yet, and it decides once.

TWO DEFECTS WITH ONE SHAPE: answering before the answer arrives, and answering twice.

  * `useEnvironments` defaulted `active` to "dev", so between mount and the first response the
    badge, the selector and every line of copy that names the environment said DEV with total
    confidence. The environment decides where credits are spent; dev is unlimited and the other
    two are nearly empty, so the guess was confident in the most expensive possible direction.
    A guess that is usually right is worse than no answer, because it looks settled.

  * The two card grids resolved loading-versus-empty in OPPOSITE orders - the queue tested
    emptiness first, the catalogue tested loading first - inside components whose shared
    docstring said they had been unified. They behaved the same in the common cases, which is
    why it survived, and the claim of unification is why nobody looked.

Both are checked here rather than in the interface budget, because neither is about size or
style: they are about whether the screen is telling the truth.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "frontend", "src")
failures = []


def read(*parts):
    return io.open(os.path.join(SRC, *parts), encoding="utf-8").read()


def code(t):
    t = re.sub("/[*].*?[*]/", "", t, flags=re.S)
    return re.sub("^[ \\t]*//.*$", "", t, flags=re.M)


print("1. THE ENVIRONMENT IS NOT GUESSED")
envs = code(read("hooks", "useEnvironments.ts"))
# THE RETURNED VALUE, not the response type. A bare 'active:' search found the declaration of
# what the SERVER sends - always a real environment, correctly typed string - and reported it
# as the hook guessing. Two things named the same, one line apart.
m = re.search("active: state\\?\\.active[^,\\n]*", envs)
if not m:
    failures.append("useEnvironments no longer returns an active environment at all")
elif "null" not in m.group(0):
    failures.append(
        "useEnvironments returns " + m.group(0).strip() + ". Until the fetch lands there is "
        "no answer, and defaulting to dev names the one place credits are NOT scarce")
else:
    print("   " + m.group(0).strip())

# AND NOBODY PUTS THE GUESS BACK ONE LAYER UP. Defaulting at the consumer is the same bug with
# a different owner, and it is the obvious way to make the change above compile.
for page in ("Dashboard.tsx", "Catalog.tsx"):
    body = code(read("pages", page))
    for bad in ("activeEnv ?? 'dev' as", "active: activeEnv = 'dev'"):
        if bad in body:
            failures.append(page + " re-introduces the dev default (" + bad + ")")
print("   and neither page restores it")

print("2. BOTH GRIDS ASK ONE FUNCTION")
gm = read("components", "GridMessage.tsx")
if "export function gridState" not in gm:
    failures.append(
        "gridState is gone. Without it each page decides its own order again, which is how the "
        "two ended up opposite while a docstring said they were unified")
else:
    print("   gridState is defined once")

for page in ("Dashboard.tsx", "Catalog.tsx"):
    body = code(read("pages", page))
    if "gridState(" not in body:
        failures.append(page + " no longer asks gridState - it is deciding for itself again")
    # AND IT ASKS ONLY gridState. Checking that the call EXISTS passed when one of two
    # branches was hand-rolled back - the page half-decided for itself and looked compliant.
    # A raw loading-and-length test in a page is the shape of the original defect.
    elif re.search("loading[^)]{0,20}&&[^)]{0,40}length === 0", body):
        failures.append(
            page + " tests loading and emptiness inline again. That is exactly how the two "
            "pages ended up asking the same question in opposite orders")
    else:
        print("   " + page + " asks it, and nothing else")

# THE ORDER ITSELF. Loading must be answered BEFORE emptiness, or a cold start announces that
# there is nothing there - which is the sentence both grids used to show and which sends the
# reader off to fix something that was never wrong.
body = code(gm)
i_loading = body.find("return " + chr(39) + "loading" + chr(39))
i_empty = body.find("return " + chr(39) + "empty" + chr(39))
if i_loading < 0 or i_empty < 0:
    failures.append("gridState no longer answers both loading and empty")
elif i_loading > i_empty:
    failures.append(
        "gridState answers empty before loading. On a cold start that announces there is "
        "nothing there, a moment before a full grid replaces it")
else:
    print("   and loading is answered before empty")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + str(f))
    sys.exit(1)
print("ALL PASS: nothing is claimed before it is known, and the grids agree")
