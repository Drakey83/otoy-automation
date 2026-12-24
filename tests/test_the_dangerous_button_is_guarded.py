"""The destructive action stays behind a widget a person can actually operate and dismiss.

"Update All Models" re-scans the entire catalogue from scratch. It is the most expensive and most
destructive thing the app can be asked to do, and it lived behind the least accessible control in
the interface — a caret whose entire accessible name was a punctuation mark, with no announced
menu, no Escape, no focus return, and a `disabled` prop on the SAFE half only. During a discovery
run the safe button correctly went dead and the nuclear one beside it stayed live.

Each of the five is checked here rather than trusted to survive the next edit, because four of
them are one deleted attribute away from being gone again and none of them changes how the thing
looks — which is exactly the kind of protection that gets removed by accident.

The disabled check is the one worth reading twice: it does not ask whether the word `disabled`
appears, it asks whether it appears on BOTH buttons. Asking the weaker question is how this
shipped, since the file has always contained the word.
"""

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "frontend", "src", "components", "SplitButton.tsx")

failures = []
body = io.open(SRC, encoding="utf-8").read()
# COMMENTS STRIPPED FIRST. This file's docstring names every attribute checked below, so a check
# reading the raw text passes on the explanation of the bug rather than the fix for it. That has
# happened four separate times in this project.
code = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
code = re.sub(r"^\s*//.*$", "", code, flags=re.M)

def _open_tags(text, tag):
    """Every opening tag's attribute text, ending at the `>` that actually closes it.

    A non-greedy `.*?>` stops at the FIRST `>`, and in JSX the first `>` is usually inside
    an arrow function - `onClick={() => setOpen(...)}`. That truncated every button before
    its aria attributes and made this check report that the component had changed shape.
    Counting brace depth ends the tag where the browser would.
    """
    out = []
    for m in re.finditer("<" + tag, text):
        nxt = text[m.end():m.end() + 1]
        if nxt and (nxt.isalnum() or nxt == "-"):
            continue          # <buttonish>, not <button>

        depth, i = 0, m.end()
        while i < len(text):
            c = text[i]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            elif c == ">" and depth == 0:
                out.append(text[m.end():i])
                break
            i += 1
    return out


print("1. THE MENU ANNOUNCES ITSELF")
for attr, why in (
    ('aria-haspopup="menu"', "nothing tells a screen reader a menu is there"),
    ("aria-expanded", "nothing says whether it is open"),
    ('role="menu"', "the panel is an anonymous div"),
    ('role="menuitem"', "the destructive action is not a menu item"),
):
    if attr in code:
        print(f"   {attr}")
    else:
        failures.append(f"{attr} is gone — {why}")

print("2. THE CARET HAS A NAME THAT IS NOT PUNCTUATION")
# SEARCHED INSIDE THE CARET TAG, not the file. The menu panel carries an aria-label too, so
# a whole-file search found that one and passed with the caret entirely unlabelled -
# proved by deleting the caret's label and watching this stay green.
_caret_tag = next((b for b in _open_tags(re.sub(r"/[*].*?[*]/", "", body, flags=re.S), "button")
                   if "aria-haspopup" in b), "")
name = re.search("aria-label=" + chr(123) + "?[`" + chr(34) + "']([^`" + chr(34) + "']+)", _caret_tag)
if not name:
    failures.append("the caret has no aria-label; its whole accessible name is the glyph inside it")
elif len(re.sub(r"\W", "", name.group(1))) < 3:
    failures.append(f"the caret's name is {name.group(1)!r}, which is not a name")
else:
    print(f"   {name.group(1)!r}")

print("3. ESCAPE CLOSES IT, THROUGH THE SHARED STACK")
if "useEscapeToClose" not in code:
    failures.append(
        "Escape no longer closes the menu. It must go through useEscapeToClose rather than its "
        "own document listener — a private listener is how a picker used to close the whole "
        "dialog around it"
    )
else:
    print("   registered on the one Escape stack")

print("4. FOCUS COMES BACK")
if code.count("caret.current?.focus()") < 2:
    failures.append(
        "focus is not returned to the caret on both exits (Escape and choosing the item). "
        "Closing without returning focus drops a keyboard user at the top of the document"
    )
else:
    print("   returned on both exits")

print("5. BOTH HALVES GO DEAD DURING A RUN")
# The real question: does the CARET carry `disabled`, not merely the file.
buttons = _open_tags(code, "button")
carets = [b for b in buttons if "aria-haspopup" in b]
if not carets:
    failures.append("no caret button found at all — the shape of this component changed")
elif not any(re.search("(^|[^-a-zA-Z])disabled=", b) for b in carets):
    # THE PROP, not the word. The caret's own className contains `text-disabled`, so
    # `"disabled" in b` was true with the prop deleted - this check passed on the styling
    # for the disabled state while the button stayed live. Deleting the prop now goes red.
    failures.append(
        "the caret is not disabled while running. This is the original defect: the safe button "
        "was disabled and the destructive one beside it stayed clickable during the very "
        "discovery run it conflicts with"
    )
else:
    main = [b for b in buttons if "aria-haspopup" not in b and "onMainClick" in b]
    if main and not any(re.search("(^|[^-a-zA-Z])disabled=", b) for b in main):
        failures.append("the main button lost its disabled prop")
    else:
        print("   both the main button and the caret")

print("6. THE MENU CLOSES ON POINTERDOWN, NOT CLICK")
if "pointerdown" not in code:
    failures.append(
        "the outside-close listens for click again. A press starting inside the menu and "
        "finishing outside it counts as outside, which dismisses the menu mid-interaction"
    )
else:
    print("   pointerdown")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("ALL PASS: the destructive action is still operable, announced and dismissable")
