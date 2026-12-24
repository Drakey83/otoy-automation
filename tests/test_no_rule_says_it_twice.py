"""No CSS rule restates what the rule above it already said.

A hover rule that sets a custom property to exactly the value the resting rule set is not a
subtle bug - it is a rule that does nothing, sitting under thirty lines of comment explaining
why the two cases were solved separately. Two of them shipped: `.qcard-badges` and
`.group:hover .qcard-badges` were byte-identical in both themes, so the pill ground never
changed on hover and the comment describing how it changes was describing nothing.

This is worth a check rather than a one-time delete because of how it happened. The rest and
hover values were genuinely different once; a later contrast pass raised both to fully opaque
and they converged. Nothing about that pass looked wrong, and nothing said the second rule had
become dead - which is the general case this catches: a value tuned in two places, later given
the same answer in both.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS = io.open(os.path.join(BASE, "frontend", "src", "index.css"), encoding="utf-8").read()
failures = []

# Comments first: this stylesheet explains itself at length and several notes quote the very
# declarations being compared.
code = re.sub("/[*].*?[*]/", "", CSS, flags=re.S)

print("1. NO HOVER RULE REPEATS ITS OWN RESTING VALUE")
# Each rule collected as (selector, its declarations). A hover selector is compared against the
# same selector with the hover part removed - which is the pair that can go quietly identical.
rules = {}
for m in re.finditer("([^{}]+)\\s*{([^{}]*)}", code):
    sel = " ".join(m.group(1).split())
    body = " ".join(m.group(2).split())
    if sel and body:
        rules[sel] = body

checked = 0
for sel, body in sorted(rules.items()):
    if ":hover" not in sel:
        continue
    # `.group:hover .x` at rest is `.x`; `[data-theme=light] .group:hover .x` is
    # `[data-theme=light] .x`. Both forms appear here.
    rest = " ".join(sel.replace(".group:hover", "").replace(":hover", "").split())
    # AND IT MUST BE A DIFFERENT SELECTOR. Stripping only ".group:hover" left selectors like
    # ".sheen:hover::after" unchanged, so the rule was compared with ITSELF and reported as a
    # duplicate of itself - four false failures, every one of them a rule doing real work.
    if rest != sel and rest in rules:
        checked += 1
        if rules[rest] == body:
            failures.append(
                "the hover rule for " + sel + " sets exactly what " + rest + " already set: "
                + body[:70] + " - it does nothing")
print("   " + str(checked) + " hover/rest pairs compared, none identical"
      if not failures else "   found identical pairs")

print("2. THE PILL GROUND IS DEFINED ONCE PER SITUATION")
# The specific token that went wrong. Four definitions existed where two were doing anything.
defs = re.findall("--color-pill-ground:\\s*([^;]+);", code)
print("   " + str(len(defs)) + " definitions: " + ", ".join(d.strip() for d in defs))
if len(defs) > 4:
    failures.append(
        str(len(defs)) + " definitions of --color-pill-ground. Two base values (one per theme) "
        "and two queue-card overrides (one per theme) is the whole set; a fifth is a value "
        "nobody can trace")

print("3. THE CONFLICT IS STILL WRITTEN DOWN")
# The queue card overrides a token that was deliberately translucent, and the request for that
# translucency is quoted in the stylesheet. Resolving that silently is the thing not to do, so
# the note recording it is itself checked.
if "belongs to whoever owns the look" not in CSS:
    failures.append(
        "the note recording the see-through-versus-legible conflict is gone. It is a decision "
        "about how the app looks that this file made by accident; removing the note makes it "
        "look decided")
else:
    print("   the see-through-versus-legible conflict is still flagged for its owner")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: nothing in the stylesheet restates what it just said")
