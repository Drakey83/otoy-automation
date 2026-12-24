"""A repeating group's row is filled as the FIELD it belongs to, not as an unnamed box.

THE DEFECT, and it spent a day looking like the site's. Smart Resize was refused every time with

    "The image size you provided is invalid. Please use the format 'WIDTHxHEIGHT', such as
     '1920x1080'."

so the hunt went where the message pointed: spaced "920 x 920" vs unspaced, capping to the 1K
preset, rounding to multiples of eight, matching the source's aspect ratio. None of it was the
problem. The site's own record of what we submitted was:

    "target_sizes": ["920 x 920", "What would you like to do this afternoon?"]

A SECOND row of the group held one of our own filler sentences. The site validates every row as a
size, so the good row beside it never got a chance. The message named the format because prose has
no format — it was accurate and it was about the row nobody was looking at.

WHY THE ROW GOT PROSE, which is the general fault. The in-page filler routes each box by the words
around it and has had a size rule for months:

    if (/\b(size|resolution|dimension)\b/.test(ctx)) return '__size__';

A group row's own label is "Item #2". The field's name — "Target Sizes" — is a heading OUTSIDE the
row, and the ancestor walk cannot reach it: `p.querySelector('h1,h2,h3,h4,label')` returns the
FIRST label inside each ancestor, which for a group container is the row heading again. So ctx held
"item #2 enter text here" and matched nothing, and an unnamed box correctly falls back to the
speech bank. Every rule in that router — sizes, languages, colours, bitrates, hex, labels — was
blind inside a repeating group, so this is a class, not one model.

WHAT IS CHECKED HERE. That the shared rule exists, that it is genuinely shared rather than copied,
and that the router can see it. It is deliberately NOT a check that Smart Resize passes: only a run
proves that, and it did — five accepted generations at 900 x 900 once the second row stopped
holding a sentence.
"""
import ast
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


from oa_slot_boundary import MARKER_FIELD_NAME, with_slot_stop      # noqa: E402
import oa_randomize as rnd                                          # noqa: E402
import oa_text_fields as tf                                         # noqa: E402


print("1) THE RULE EXPANDS WHERE IT IS WRITTEN")
sample = with_slot_stop("() => FIELD_NAME(document.body)")
chk("the marker is replaced, not left in the script",
    MARKER_FIELD_NAME not in sample.replace("__otoyFieldName", ""),
    "the page would throw ReferenceError: FIELD_NAME is not defined")
chk("  and what replaces it is the reading-order rule",
    "compareDocumentPosition" in sample and "DOCUMENT_POSITION_FOLLOWING" in sample,
    "a rule that does not compare positions is not reading order — it is a subtree search, "
    "which is exactly the sibling bleed this replaced")
# The placeholder used to keep VISIBLE out of its own expansion must never survive.
chk("  with no placeholder left behind", "@@VIS@@" not in sample)
chk("  and the visibility rule is the shared one", "offsetParent" in sample or "vis" in sample)


print("\n2) THE IN-PAGE FILLER ASKS FOR IT")
# The router is one long JS program held in "oa_randomize.py". Named as a path rather than
# reached only through the import, so test_anchors_still_resolve can pair the anchors below
# with the file they are anchored in — an anchor it cannot place is an anchor it cannot check.
rnd_src = io.open(os.path.join(BASE, "oa_randomize.py"), encoding="utf-8").read()
chk("the router still lives in oa_randomize.py", "_RANDOMIZE_REMAINING_JS" in rnd_src)
js = rnd._RANDOMIZE_REMAINING_JS
# THE CALL, NOT A MENTION. An earlier version of this check searched the whole script for the
# marker and passed against a copy where the call sat in a comment.
lines = [ln for ln in js.splitlines() if not ln.strip().startswith("//")]
calls = [ln for ln in lines if "FIELD_NAME(" in ln]
chk("contextFor calls it", bool(calls), "a row's field name never enters the routing text")
body = "\n".join(lines)
if calls:
    # .find, never .index — an anchor that stops matching must FAIL this suite, not raise out
    # of it. A suite that crashes exits non-zero for the wrong reason and reads as unrelated
    # breakage; the project's own test_anchors_still_resolve exists to catch exactly that.
    where, ret = body.find("FIELD_NAME("), body.find("return ctx;")
    chk("  and before the context is handed to the router",
        where >= 0 and ret >= 0 and where < ret,
        f"the name is worked out and then thrown away (call {where}, return {ret})")
    chk("  appending to ctx rather than replacing it",
        re.search(r"ctx\s*\+=\s*[^\n;]*owner", body) is not None,
        "replacing ctx would lose the placeholder and aria-label the other rules read")

print("\n3) THE SIZE RULE IS STILL THERE FOR IT TO REACH")
chk("a size-ish field routes to a size value",
    re.search(r"sizes\?\|resolutions\?\|dimensions\?.*test\(ctx\).*SIZES", body) is not None,
    "the name now arrives and no rule consumes it")
# THE PLURAL, which is the half that was actually broken. \bsize\b does not match "Target
# Sizes" — the boundary after "size" is a letter — so the rule existed and could never fire on
# the field that needed it. The same trap is written up beside 'labels?' a few lines below it.
chk("  and matches the PLURAL a field name actually uses",
    "sizes?" in body, "\\bsize\\b cannot match 'Target Sizes'")
_speech, _size_rule = body.find("banks.speech"), body.find("SIZES")
chk("  and the speech bank is the LAST resort, not an early one",
    _speech >= 0 and _size_rule >= 0 and _speech > _size_rule,
    "an early speech fallback shadows every structured rule below it")
_sizes = re.search(r"const SIZES = \[([^\]]*)\]", body)
_entries = re.findall(r"'(\d+x\d+)'", _sizes.group(1) if _sizes else "")
# COUNTED, not merely comma-shaped. The first version of this asked for a comma inside the
# brackets and passed against a list trimmed down to one entry and a trailing comma.
chk(f"  drawing from a list of real sizes so two rows of one group differ ({len(_entries)})",
    len(set(_entries)) >= 3,
    "a single fixed size makes a second row exercise nothing the first did not")


print("\n3b) EVERY RULE REACHES THE BROWSER AS A REGEX, NOT AS A BACKSLASH")
# A SILENT ONE, found by sweeping the neighbours rather than by anything failing. The dataset
# rule carried one escaping level too many, so what the page received was
#     /\\bzip\\b|\\bdataset\\b|3d assets/
# which asks for a literal backslash followed by "zip". It matched nothing, ever, and only the
# bare "3d assets" alternative beside it kept the line looking alive. Nothing in the app can
# notice this: a rule that never fires just falls through to the default bank, which is a
# legitimate outcome for an unnamed field.
delivered = with_slot_stop(rnd._RANDOMIZE_REMAINING_JS)
doubled = [ln.strip()[:80] for ln in delivered.splitlines()
           if "\\\\b" in ln and ".test(" in ln]
chk(f"no rule asks the page for a literal backslash ({len(doubled)} do)", not doubled,
    " | ".join(doubled[:3]))


print("\n4) ONE COPY OF THE RULE, NOT TWO")
# The walk back past row headings existed here first. Leaving both copies is how the format
# table in oa_slot_boundary drifted across five scripts before it was shared.
owner_js = tf._ITEM_ROW_OWNER_JS
chk("the label reader defers to the shared rule", "FIELD_NAME(" in owner_js,
    "a second copy of the walk-back will drift the first time either is fixed")
own_walk = re.search(r"for \(let i = mine\.length - 2", owner_js)
chk("  and no longer keeps its own", own_walk is None,
    "both copies present: the shared one is decoration until this is deleted")


print("\n5) THE SIZE IT TYPES IS ONE THE SITE TOOK")
# Spaced, because that is what was accepted — five times — and what the owner used by hand. The
# refusal message reads like a complaint about the spaces and is not one.
src = io.open(os.path.join(BASE, "oa_text_fields.py"), encoding="utf-8").read()
tree = ast.parse(src)
fn = next((f for f in ast.walk(tree)
           if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
           and f.name == "a_target_size_the_source_can_cover"), None)
chk("the size helper is still where it was", fn is not None)
if fn:
    fstrings = [n for n in ast.walk(fn) if isinstance(n, ast.JoinedStr)]
    rendered = [ast.get_source_segment(src, n) or "" for n in fstrings]
    chk("  and writes a WIDTH x HEIGHT pair", any("{w}" in r and "{h}" in r for r in rendered),
        str(rendered))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
