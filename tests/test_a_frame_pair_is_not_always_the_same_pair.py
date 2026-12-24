"""Fifty-three models take a frame pair, and they must not all get the same one.

Spotted by the owner from the queue board, looking at four Veo cards in a row:

    "why do you keep using these same damn apple pictures soo much?! there is an obvious
     lack of randomness"

They were right, and it was not the random picker. `media_upload/frame_pairs/` holds exactly
ONE pair — an apple on a wooden table — and every model with a "first frame / last frame" pair
was handed it, every run, for months. Measured: 53 models reach that path.

WHY IT WAS FIXED IN THE FIRST PLACE, because that reason has not gone away. The site refuses a
pair whose halves differ in size — "The start and end images must have the same width and
height" — so two pool images cannot simply be handed over. They have to be MADE to match, and
that is what a_frame_pair does, with the same ffmpeg this project already uses to trim clips to
a model's stated length.

The three things that make it safe to prefer over the curated pair, all checked below:
  * the two halves ALWAYS agree on size, or the whole point is lost;
  * a model's retries get the SAME pair, because a retry that changes the input is not a retry;
  * anything that goes wrong falls back to the curated pair, so this can only add variety.

AND TWO DIFFERENT PICTURES ON PURPOSE. A start and an end that are nearly identical barely
exercise a transition; two unrelated frames make the model do the work it exists to do.
"""
import io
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


from oa_masks import the_shape_of                                        # noqa: E402
from oa_media_pools import (_CURATED_FIRST, _CURATED_LAST, _PAIRS_DIR,   # noqa: E402
                            a_frame_pair)

print("A PAIR IS BUILT, AND IT IS NOT THE SAME PAIR EVERY TIME")
pairs = [a_frame_pair("model-%d" % i) for i in range(20)]
chk("twenty models get more than a handful of distinct pairs (%d)" % len(set(pairs)),
    len(set(pairs)) >= 10,
    "one pair serving every model is the whole defect this is fixing")
chk("  and no pair is the same picture twice",
    all(f != l for f, l in pairs),
    "a start and an end that are the same image barely exercise a transition")

print("\nBOTH HALVES AGREE ON SIZE — THE REASON THE PAIR WAS FIXED AT ALL")
# "The start and end images must have the same width and height." A pair that fails this is
# worse than the apple, because it fails the model outright rather than boring us.
mismatched = []
for f, l in pairs:
    sf, sl = the_shape_of(f), the_shape_of(l)
    if not sf or not sl or sf[:2] != sl[:2]:
        mismatched.append((os.path.basename(f), sf and sf[:2], os.path.basename(l),
                           sl and sl[:2]))
chk("every one of the twenty pairs matches exactly", not mismatched, str(mismatched[:3]))

print("\nA RETRY IS A RETRY OF THE SAME THING")
# The seed is the model's name. Its three attempts have to send the same pair, or a failure and
# a success cannot be compared — the same argument the trim-length floor was built on.
chk("asking twice for one model gives the same pair",
    a_frame_pair("Veo 3.1 (First-Last-Frame)") == a_frame_pair("Veo 3.1 (First-Last-Frame)"))
chk("  and two different models do not share one",
    a_frame_pair("Veo 3.1 (First-Last-Frame)") != a_frame_pair("Vidu (Start-end to video)"))

print("\nAND IT CANNOT MAKE THINGS WORSE THAN THE CURATED PAIR")
_src = io.open(os.path.join(BASE, "oa_media_pools.py"), encoding="utf-8").read()
_fn = _src[_src.index("def a_frame_pair"):]
_fn = _fn[:_fn.index("\ndef ", 10)] if "\ndef " in _fn[10:] else _fn
chk("it starts from the curated pair and only replaces it on success",
    "first, last = _CURATED_FIRST, _CURATED_LAST" in _fn)
chk("  a pool with fewer than two images falls back", "len(pool) < 2" in _fn)
chk("  no ffmpeg falls back", 'find_tool("ffmpeg")' in _fn)      # the shared locator (E12)
chk("  a failed conversion falls back", "return first, last" in _fn)
chk("  and nothing it does can raise", "except Exception:" in _fn)
chk("the curated pair is still there to fall back TO",
    os.path.exists(_CURATED_FIRST) and os.path.exists(_CURATED_LAST),
    "%s / %s" % (_CURATED_FIRST, _CURATED_LAST))

print("\nAND NOTHING GENERATED IS WRITTEN INTO THE OWNER'S POOL")
# media_upload/** is curated data and load-bearing. Built pairs live outside it, the same rule
# generated masks follow.
chk("built pairs live outside media_upload",
    "media_upload" not in os.path.relpath(_PAIRS_DIR, BASE),
    _PAIRS_DIR)
chk("  and the filler asks for one instead of naming the apple",
    "a_frame_pair(RUN.platform_name or RUN.model_name)" in
    io.open(os.path.join(BASE, "oa_form_fillers.py"), encoding="utf-8").read())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
