"""Two routes pick platform media, they share one memory of what was picked, and until now
they wrote it in two different shapes.

The dialog route stores what the card's button says. The API route stores the bare file name.
Both then filtered against that SAME shared list using their own shape, so every pick either
route made was invisible to the other — and could be picked again immediately, and again.

The store on the owner's machine said so plainly:

    select 18_1024x1024.png     8 times
    select 44_1024x1024.png     7 times
    select 6_5_6s.mp3           4 times

and what the owner saw was seven copies of the same apple on one page of generation history:
"Still not seeing enough randomness when it comes to upload selection."

This was already half-fixed once. The comment beside the dialog route reads "which is how one
card got clicked 7 times" — that was the same bug in the IN-RUN list, cured on its own while
the cross-route half went on happening.

So: one key function, both routes reduced to it, and the JavaScript that does the filtering in
the page reduced to the same rule — checked here against the strings each route really
produces, not against the idea of them.
"""
import io
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_platform_picks as U                                            # noqa: E402

key = U.the_key_for_a_pick

print("THE TWO ROUTES NOW NAME THE SAME FILE THE SAME WAY")
# These are the real shapes: the left column is what a dialog card's label reads, the right
# is what the API row carries.
for label, api in (
    ("Select 18_1024x1024.png", "18_1024x1024.png"),
    ("Select 44_1024x1024.png", "44_1024x1024.png"),
    ("select 6_5_6s.mp3", "6_5_6s.mp3"),
    ("Choose otoy_studio_image_alpha.webp", "otoy_studio_image_alpha.webp"),
):
    chk(f"{label!r} == {api!r}", key(label) == key(api) != "",
        f"{key(label)!r} vs {key(api)!r}")

print("\nAND A SIGNED URL IS THE SAME FILE TOO")
chk("a download URL reduces to its file name",
    key("https://r2.example/gen/44_1024x1024.png?sig=abc&exp=1") == "44_1024x1024.png",
    key("https://r2.example/gen/44_1024x1024.png?sig=abc&exp=1"))

print("\nBUT TWO DIFFERENT FILES STAY DIFFERENT")
chk("different names do not collapse", key("18_1024x1024.png") != key("19_1024x1024.png"))
chk("a prompt-labelled row keeps its wording",
    key("Select dress the model in the clothes shown") == "dress the model in the clothes shown")
chk("  and differs from another prompt", key("Select a red bicycle") != key("Select a blue car"))
chk("nothing at all is not a key", key("") == "" and key(None) == "")

print("\nTHE STORE IS NORMALISED ON THE WAY IN, SO TODAY'S HISTORY COUNTS TODAY")
_src = io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
chk("what is written is the key, not the raw label",
    "cache.append(key)" in _src and "key = the_key_for_a_pick(name)" in _src)
chk("  and what is read back is re-keyed too",
    "the_key_for_a_pick(x) for x in _raw" in _src,
    "the three hundred already on disk are in the OLD two shapes — without this they only "
    "start matching after they age out")

print("\nAND THE FILTERING IN THE PAGE USES THE SAME RULE")
# Both halves strip the same chrome. If one gains a word the other lacks, they drift again.
for word in ("select", "choose", "use", "view"):
    chk(f"'{word}' is chrome on both sides",
        word in U._PICK_CHROME.pattern and word in U._RANDOM_LIBRARY_ROW_JS,
        "the Python key and the in-page key must strip the same words")
chk("the dialog's keyOf strips it too",
    "(?:select|choose|use|view)" in U._PICK_MEDIA_ITEM_JS)
chk("and the API filter compares on the key, not the raw name",
    "skip.has(keyOf(nm))" in U._RANDOM_LIBRARY_ROW_JS,
    "comparing a bare name against a list of labels is the whole bug")

print("\nAND THE REAL STORE ON THIS MACHINE COLLAPSES ONTO ITSELF")
# The end state, not the mechanism: entries that were the same pick recorded twice must now
# BE the same key. If this file is gone the section simply does not run.
_p = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation",
                  "recent_platform_picks.json")
if not os.path.exists(_p):
    print("   SECTION SKIPPED: no pick history on this machine")
else:
    try:
        _raw = json.load(io.open(_p, encoding="utf-8"))
    except Exception:
        _raw = []
    _before = len({str(x).lower() for x in _raw})
    _after = len({key(x) for x in _raw})
    chk(f"{len(_raw)} records: {_before} distinct keys before, {_after} after",
        _after <= _before,
        "normalising can only merge keys, never split them")
    _labels = [x for x in _raw if U._PICK_CHROME.match(str(x))]
    if _labels:
        chk(f"  and the {len(_labels)} label-shaped entries lost their chrome",
            all(not U._PICK_CHROME.match(key(x)) for x in _labels))

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
