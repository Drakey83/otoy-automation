"""The interface has a map, and the map is generated from the tree rather than remembered.

The engine's shape is documented in three places. The interface's was documented nowhere: no
component map, no statement of where state lives, nothing pointing at the two biggest files in the
tree. A 1,205-line card and a 940-line modal existed with no document naming either.

A hand-written map would have been wrong within a month — that is not a guess, it is what happened
to every hand-written count in this repo, and it is why the API reference is generated. So this
suite IS the generator: it reads the tree, builds the map, and fails when `frontend/README.md`
no longer matches. Adding a component makes it fail until the map is rebuilt, which is one command:

    python -X utf8 tests/test_the_interface_is_mapped.py --write

The parent column is derived by looking for the component's own tag in every other file. That is
deliberately literal — a component reached only through a string or a lookup table shows up here
with no parent, which is exactly the thing worth noticing rather than something to paper over.
"""

import collections
import glob
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

README = os.path.join(BASE, "frontend", "README.md")
START = "<!-- MAP:START -->"
END = "<!-- MAP:END -->"

failures = []


def _files():
    out = {}
    for f in glob.glob("frontend/src/**/*.tsx", recursive=True):
        out[os.path.basename(f)[:-4]] = f
    return out


def _lines(path):
    return len(io.open(path, encoding="utf-8").read().splitlines())


def _props(path):
    src = io.open(path, encoding="utf-8").read()
    m = re.search(r"(?:type|interface)\s+\w*Props\w*\s*=?\s*\{(.*?)\n\}", src, re.S)
    if not m:
        return 0
    return len(re.findall(r"^\s*\w+[?]?\s*:", m.group(1), re.M))


def build():
    files = _files()
    usedby = collections.defaultdict(set)
    for name, path in files.items():
        src = io.open(path, encoding="utf-8").read()
        for other in files:
            if other != name and re.search(r"<" + other + r"[\s/>]", src):
                usedby[other].add(name)

    hooks = sorted(os.path.basename(f)[:-3] for f in glob.glob("frontend/src/hooks/*.ts"))
    app = io.open(files["App"], encoding="utf-8").read()
    in_app = [h for h in hooks if re.search(r"\b" + h + r"\s*\(", app)]

    out = [
        "## The map: what renders what, and where the state is",
        "",
        "Generated from the tree rather than written from memory — `tests/test_the_interface_is_mapped.py`",
        "rebuilds this section and fails if a component is added, renamed or removed without it appearing",
        "here. There was no map at all before, which is why a 1,205-line card and a 940-line modal could sit",
        "in the tree with nothing pointing at them.",
        "",
        "**State starts in one place and travels down.** There is no context and no store: `App.tsx` calls",
        f"{len(in_app)} of the {len(hooks)} hooks and passes what they return down as props. That is a real",
        "design position, not an oversight — every value has exactly one owner and the path from a change to",
        "a repaint is readable — but it is why the prop counts below are what they are. Anything wanting to",
        "share state between the two pages has to go through App.",
        "",
        "| Renders | Lines | Props | Rendered by |",
        "|---|---|---|---|",
    ]
    first = ["App", "Dashboard", "Catalog"]
    order = first + sorted(n for n in files if n not in first + ["main"])
    for n in order:
        parents = sorted(usedby[n] - {n})
        cell = ", ".join(f"`{p}`" for p in parents) or "**the entry point**"
        out.append(f"| `{n}` | {_lines(files[n])} | {_props(files[n]) or '—'} | {cell} |")
    out += [
        "",
        "A component whose only parent is itself, or none, is either the entry point or something reached by",
        "a string rather than a tag — check before assuming it is dead.",
        "",
    ]
    return "\n".join(out)


def _current():
    s = io.open(README, encoding="utf-8").read()
    m = re.search(re.escape(START) + r"(.*?)" + re.escape(END), s, re.S)
    return None if not m else m.group(1).strip().replace("\r\n", "\n")


if "--write" in sys.argv:
    s = io.open(README, encoding="utf-8", newline="").read()
    nl = "\r\n" if "\r\n" in s else "\n"
    body = START + nl + build().replace("\n", nl) + END
    if START in s:
        s = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: body, s, flags=re.S)
    else:
        anchor = "## The scales are enforced, not suggested"
        s = s.replace(anchor, body + nl + nl + anchor, 1)
    io.open(README, "w", encoding="utf-8", newline="").write(s)
    print("frontend/README.md map rebuilt")
    sys.exit(0)


print("1. THE MAP IS THERE AT ALL")
have = _current()
if have is None:
    failures.append(
        "frontend/README.md has no generated map section. Rebuild it with: "
        "python -X utf8 tests/test_the_interface_is_mapped.py --write"
    )
else:
    print(f"   the map section exists ({len(have.splitlines())} lines)")

print("2. IT MATCHES THE TREE")
want = build().strip()
if have is not None:
    if have != want:
        a, b = have.splitlines(), want.splitlines()
        where = next((i for i in range(max(len(a), len(b)))
                      if (a[i:i + 1] or [""]) != (b[i:i + 1] or [""])), 0)
        failures.append(
            f"the map no longer matches the tree, first difference at map line {where + 1}: "
            f"README has {(a[where:where+1] or ['<nothing>'])[0][:90]!r}, the tree gives "
            f"{(b[where:where+1] or ['<nothing>'])[0][:90]!r}. Rebuild with: "
            "python -X utf8 tests/test_the_interface_is_mapped.py --write"
        )
    else:
        print("   every component in the tree is in the map, with its size and its parents")

print("3. THE MAP IS NOT EMPTY")
# The emptiest way to pass: a map with no rows drifts from nothing and matches anything.
rows = [ln for ln in want.splitlines() if ln.startswith("| `")]
if len(rows) < 30:
    failures.append(
        f"the generator produced only {len(rows)} rows. A near-empty map has no drift and no "
        "wrong entries because it has nothing — check the glob and the working directory"
    )
else:
    print(f"   {len(rows)} components mapped")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("ALL PASS: the interface map matches the tree")
