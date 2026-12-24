"""A slot holding a file must never be read as empty, however its neighbours are labelled.

THE BUG, caught in a live run on 2026-08-26 and visible in the log as plainly as anything
this project has recorded:

    frame-fill: slot#0 <- first_frame.png          the matched 2048x2048 pair, placed
    frame-fill: slot#1 <- last_frame.png
    image slot: the roll says LOCAL (25%) ...
    slot#1 [image] filled through the split door   ...and immediately overwritten
    slot#0 [image] filled through the split door   ...with two unrelated pictures

The site then said "The start and end images must be the same size", correctly, and Rife had
been failing that way in every run for weeks. It was never a bad choice of picture — it was
the split door filling slots that were already filled.

WHY IT THOUGHT THEY WERE EMPTY IS NOT ESTABLISHED. Emptiness was decided by looking for the
words "click to upload" in the text AROUND the input, and the obvious theory — that the still
empty audio slot's placeholder bled into the image slots' scope — did NOT reproduce when it
was driven (section 2 shows the boundary stopping exactly where it should). The theory is
therefore not in this file as a fact.

TWO CHANGES, ONE OF WHICH DOES NOT CARE WHY.

  the guard   `input.files.length` is a fact about this slot and cannot bleed from a
              neighbour, so every probe asks it FIRST. A POSITIVE signal only — a slot
              holding a file is filled, full stop — so when it holds none each caller falls
              through to the old heuristic exactly as before. That is what made it safe to
              put in front of five existing probes at once. It may or may not be what fixed
              Rife.
  the record  the split door now subtracts the slots WE already filled, read from
              _SLOT_LOADED. Asking ourselves cannot be wrong about our own actions however
              the DOM behaves, and that is the fix that holds whatever the mechanism was.
"""
import asyncio
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

from playwright.async_api import async_playwright          # noqa: E402
from oa_slot_boundary import with_slot_stop                # noqa: E402

ok = True


def chk(name, cond):
    global ok
    print(f"  {'PASS' if cond else 'FAIL':6}  {name}")
    ok = ok and bool(cond)
    return bool(cond)


# ── 1. every probe asks the input, and every marker actually expands ──────────────────────
#
# A marker that is never expanded is not a no-op: `HAS_FILE` would be an undefined identifier
# and the whole probe would throw. So this checks BOTH halves — that the guard is present,
# and that the script carrying it goes through with_slot_stop.
print("\nevery emptiness probe asks the input first")
PROBE_FILES = ("oa_platform_picks.py", "oa_profiles.py", "oa_upload.py", "oa_create.py")
total_guards = 0
for f in PROBE_FILES:
    src = io.open(os.path.join(BASE, f), encoding="utf-8").read()
    lines = src.splitlines()
    placeholders = [i for i, ln in enumerate(lines)
                    if re.search(r"/click to upload\|drag & drop/i\.test", ln)]
    guarded = 0
    for i in placeholders:
        window = "\n".join(lines[max(0, i - 6):i + 1])
        if "HAS_FILE(" in window:
            guarded += 1
            # ...and the script it lives in must be expanded, or HAS_FILE is undefined.
            wrapped = any("with_slot_stop(" in lines[j]
                          for j in range(i, max(0, i - 260), -1))
            chk(f"{f}:{i+1} the guard's script is expanded", wrapped)
    total_guards += guarded
    chk(f"{f}: all {len(placeholders)} placeholder probe(s) ask the input first",
        placeholders and guarded == len(placeholders))
chk("every probe in the engine is covered", total_guards >= 5)


# ── 2. it behaves correctly on a real page ───────────────────────────────────────────────
#
# THE SHAPE THAT BROKE RIFE: two image slots, both filled, and a third slot still showing
# "Click to upload" in a container all three share.
PAGE = """
<div id="shared">
  <div><span>Start Image</span><input type="file" id="a" accept="image/png"></div>
  <div><span>End Image</span><input type="file" id="b" accept="image/png"></div>
  <div><span>Voiceover</span><input type="file" id="c" accept="audio/mp3">
       <p>Click to upload or drag &amp; drop</p></div>
</div>
"""

PROBE = with_slot_stop("""() => {
    const ownScopeLimit = el => (SLOT_STOP(el));
    const isEmptyOld = i => {
        let el = i.parentElement, scope = el;
        for (let d = 0; d < 8 && el; d++) { if (ownScopeLimit(el)) break; scope = el; el = el.parentElement; }
        if (!scope) return true;
        return /click to upload|drag & drop/i.test(scope.textContent || '');
    };
    const isEmptyNew = i => {
        if (HAS_FILE(i)) return false;
        return isEmptyOld(i);
    };
    const ids = ['a', 'b', 'c'];
    return {
        old: ids.map(id => isEmptyOld(document.getElementById(id))),
        neu: ids.map(id => isEmptyNew(document.getElementById(id))),
    };
}""")


async def live():
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        page = await b.new_page()
        await page.set_content(PAGE)
        # Two real files into the two image slots, exactly as the frame-fill does.
        pair = os.path.join(BASE, "media_upload", "frame_pairs")
        await page.set_input_files("#a", os.path.join(pair, "first_frame.png"))
        await page.set_input_files("#b", os.path.join(pair, "last_frame.png"))

        r = await page.evaluate(PROBE)

        print("\nthe shape that broke Rife — two filled slots beside an empty one")
        # HONEST ABOUT WHAT THIS PAGE PROVES, and it is less than the first draft claimed.
        # The bleed was NOT reproduced here: the slot boundary correctly stops at the shared
        # container (it holds more than one file input), so on this shape the old probe is
        # already right about both filled slots. The mechanism on the REAL form was never
        # established — which is exactly why the fix that matters is the one in section 3,
        # which does not depend on knowing it. This section is kept because it proves the
        # guard's promise: it never makes an answer worse.
        chk("on this shape the old probe happens to be right too", r["old"][0] is False)

        print("\nand with the guard")
        chk("the filled start slot is now seen as filled", r["neu"][0] is False)
        chk("the filled end slot is now seen as filled", r["neu"][1] is False)
        # THE POSITIVE-SIGNAL-ONLY PROMISE: a genuinely empty slot must still read as empty,
        # or the guard would stop required uploads from ever happening.
        chk("the genuinely empty slot is still seen as empty", r["neu"][2] is True)

        # A SITE THAT READS `files` AND CLEARS IT is no worse off than before — the guard
        # declines and the heuristic decides, which is what makes this safe in five places.
        await page.set_content(PAGE)
        r2 = await page.evaluate(PROBE)
        chk("with no files anywhere, the guard changes nothing",
            r2["neu"] == r2["old"])

        await b.close()


asyncio.run(live())


# ── 3. THE FIX THAT DOES NOT DEPEND ON KNOWING WHY ────────────────────────────────────────
#
# The page said two filled slots were empty and it was never established why. That question
# does not have to be answered, because the door was asking the wrong party: _SLOT_LOADED is
# the ground truth for this, described where it is defined as "every slot WE filled for this
# model". Asking ourselves cannot be wrong about our own actions, however the DOM behaves.
print("\nthe split door asks what WE filled, not only what the page says")
import oa_profiles as P                                        # noqa: E402
from oa_upload import _SLOT_LOADED, record_slot_upload         # noqa: E402

src = io.open(os.path.join(BASE, "oa_profiles.py"), encoding="utf-8").read()
i = src.find("typed = [s for s in all_typed if s.get('empty')")
chk("the door's slot list exists where expected", i > 0)
chk("...and it subtracts the slots we already filled",
    "s.get('idx') not in _ours" in src[i:i + 200])
chk("the record it consults is the shared one, not a private copy",
    "_ours = set(_SLOT_LOADED.keys())" in src)

# AND IT REALLY IS THE SHARED OBJECT. A module holding a private copy would filter against a
# dict nobody writes to — the silent version of this same bug, and the reason the project's
# rule is that shared mutable state is mutated in place and never rebound.
_SLOT_LOADED.clear()
record_slot_upload(7, "image")
chk("a slot recorded through oa_upload is visible through oa_profiles' binding",
    7 in P._SLOT_LOADED)
_SLOT_LOADED.clear()
chk("...and clearing it is visible there too", 7 not in P._SLOT_LOADED)

print("\nALL PASS" if ok else "\nFAILURES ABOVE")
sys.exit(0 if ok else 1)
