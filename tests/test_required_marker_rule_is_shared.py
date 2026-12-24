"""One rule for reading a slot's "Required" marker — and two ceilings, on purpose.

THE RULE. From a Browse button, climb toward the ancestors looking for a small childless
element whose text is "Required", and stop the moment a container holds more than one Browse
button — past that point the marker could belong to a SIBLING slot. Mis-reading a neighbour's
Required label is the long-running "Could not click Create" failure class.

It was written out three times. Two of those are live; the third,
_media_slot_is_required, was DEAD — 40 lines, imported by the engine, called by nothing, its
gate deliberately removed for Sam 3 and the function left behind. It is deleted, not preserved,
because it did not merely sit unused: it DISAGREED with the live one. Its docstring says "if no
Browse button exists at all, return True (assume required)", while _has_unfilled_required_media_slot
deliberately returns False in that case. Anyone reviving it would have got the opposite answer
to the code beside it.

AND THE PART THAT LOOKS LIKE DRIFT AND IS NOT. The two live callers climb 12 and 14 levels, and
flattening them to one number is the obvious tidy-up and a regression in either direction:

  * 12 is a REQUIRED-search budget. The climb exists to find the marker.
  * 14 is a LABEL-search budget in the multi-view 3D profile, whose loop exits on
    `if (label) break` and finds Required only as a by-product. The all-caps section header it
    is really after ("FRONT LEFT IMAGE") sits HIGHER than the Required chip — and that label
    is not cosmetic, it decides which reference image goes into which slot.

Unify downward and the label search loses two levels; unify upward and a search scoped for one
job is widened for another. The numbers have separate origins in the history. Only the RULE was
duplicated, so only the rule is shared.

The two JS programs are composed and syntax-checked here, because a shared fragment that does
not parse in one of its callers fails at RUNTIME, inside a page.evaluate whose exception the
caller swallows — which reads as "no slot is required" and is exactly the wrong answer.
"""
import io
import os
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

from oa_slot_boundary import with_slot_stop                          # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


up = read("oa_upload.py")
pf = read("oa_profiles.py")
eng = read("otoy_automation.py")

print("1) the dead third copy is gone")
chk("_media_slot_is_required no longer exists", "async def _media_slot_is_required" not in up)
chk("and the engine no longer imports it", "_media_slot_is_required," not in eng,
    "an import of a deleted name is an immediate crash on startup")
# Whitespace-normalised, because the sentence being looked for is wrapped across two comment
# lines and a literal match fails on the "\n# " in the middle. Matching prose exactly is
# fragile in a way that has nothing to do with what is being asserted.
_prose = " ".join(up.replace("#", " ").split())
chk("the reason it was deleted rather than kept is written down",
    "LIVED HERE AND WAS DEAD" in _prose and "disagreed with the live one" in _prose)

print("\n2) the rule exists once")
chk("there is a shared fragment", "_REQUIRED_MARKER_JS" in up)
# THE RULE'S OWN SIGNATURE, which is the Required regex — not `children.length === 0`. That
# was the first thing this checked and it is a common idiom for finding leaf elements: it
# matched six unrelated uses in the form-prefill code and reported correct files as copies.
# A check that flags things which are not the thing gets switched off, and then it protects
# nothing.
_SIGNATURE = "(^|\\\\s)required\\\\b"
_copies = []
for f in sorted(os.listdir(BASE)):
    if not f.endswith(".py"):
        continue
    body = read(f)
    if f == "oa_upload.py":                       # the shared fragment itself is the one copy
        i = body.index("_REQUIRED_MARKER_JS = ")
        j = body.index('"""', body.index('"""', i) + 3) + 3
        body = body[:i] + body[j:]
    n = body.count(_SIGNATURE)
    if n:
        _copies.append(f"{f} x{n}")
chk("the rule is written exactly once, in the shared fragment", not _copies,
    f"{_copies} — it had to be corrected in three places to be correct anywhere")
chk("and the shared fragment really does contain it",
    _SIGNATURE in up[up.index("_REQUIRED_MARKER_JS = "):][:900],
    "if the signature ever stops matching, the check above passes on nothing")

print("\n3) both live callers use it")
for f, src in (("oa_upload.py", up), ("oa_profiles.py", pf)):   # ceilings checked in step 4
    chk(f"{f} interpolates the shared fragment", "% _REQUIRED_MARKER_JS" in src)
    chk(f"{f} calls the shared helpers",
        "hasRequiredIn(" in src and "browseCountIn(" in src)
    chk(f"{f} still stops at a shared container (the sibling-bleed guard)",
        "browseCountIn(el) > 1" in src or "browseCountIn(container) > 1" in src,
        "without this, a neighbour's Required label is read as this slot's")

print("\n4) THE CEILINGS STAY DIFFERENT, deliberately")
chk("the required-search caller climbs 12", "for (let i = 0; i < 12; i++)" in up)
chk("the label-search caller climbs 14", "for (let i = 0; i < 14; i++)" in pf)
chk("and the label search really is what the 14 is for",
    "if (label) break;" in pf,
    "if this loop stopped exiting on the label, the 14 would no longer have a reason and "
    "should be revisited rather than left as a mystery number")
chk("the reason they differ is recorded where someone would try to unify them",
    "LABEL-search budget" in up and "LABEL-search budget" in pf)

print("\n5) BOTH composed programs are valid JavaScript")
# A shared fragment that does not parse in one of its callers fails at runtime, inside a
# page.evaluate whose exception the caller swallows — which reads as "no slot is required".
i = up.index("_REQUIRED_MARKER_JS = ")
frag = up[up.index('"""', i) + 3:up.index('"""', up.index('"""', i) + 3)]
chk("the fragment defines both helpers",
    "browseCountIn" in frag and "hasRequiredIn" in frag)

node = shutil.which("node")
if not node:
    print("  note  node is not on PATH — the syntax check cannot run here")
else:
    # THE PROGRAMS ARE CUT OUT OF THE SOURCE, so the cut has to survive the engine gaining a
    # wrapper around them. When the visibility rule was gathered into one place these calls
    # became `page.evaluate(with_slot_stop("""...`, and an index computed from the old spelling
    # silently took the wrong span: the text still looked like a program and would not parse.
    # Anchored on the triple quote itself now, which is what actually opens the string.
    #
    # AND THE MARKERS ARE EXPANDED, exactly as the engine expands them before the browser sees
    # them. Checking the raw text would be checking something that is never run — `VISIBLE(` is
    # not JavaScript until with_slot_stop has done its work.
    a = pf.index("        %s\n        return browseBtns.map")
    a0 = pf.index('"""', pf.rindex("page.evaluate(", 0, a)) + 3
    js_profile = with_slot_stop(pf[a0:pf.index('""" % _REQUIRED_MARKER_JS)', a)] % frag)
    b = up.index("return await page.evaluate(")
    b0 = up.index('"""', b) + 3
    js_upload = with_slot_stop(up[b0:up.index('""" % _REQUIRED_MARKER_JS', b)] % frag)
    for name, js in (("the multi-view profile's program", js_profile),
                     ("the required-slot check's program", js_upload)):
        r = subprocess.run([node, "--input-type=module", "-e", f"const f = {js.strip()}; void f;"],
                           capture_output=True, text=True)
        chk(f"{name} parses", r.returncode == 0, (r.stderr or "").strip()[:200])

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
