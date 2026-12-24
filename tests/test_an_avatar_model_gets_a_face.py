"""One rule decides whether a model is an avatar, and both its inputs ask it.

TWO MODELS, THREE ATTEMPTS EACH, in the run of 20 August, both rejected with the site saying
plainly what was wrong:

    Kling Video v1 - AI Avatar [Pro]   We couldn't find a clear subject in your image.
    Kling Video - AI Avatar v2 [Pro]   Please try another image with a more visible main
                                       object or person.

Both were handed a picture from the general pool, which is scenery — sunsets and landscapes.
Meanwhile HeyGen Avatar 4, an avatar model by the same reading of its name, got portraits.

THE TWO HALVES OF ONE MODEL DISAGREED ABOUT WHAT THE MODEL IS. The audio routing decides "is
this an avatar" from the model's NAME and has done since 10 July. The image routing decided it
only from captured HELP TEXT. So a model called "AI Avatar" with no help text captured was an
avatar model when choosing its audio and a landscape model when choosing its picture.

THE INTENT WAS ALREADY WRITTEN DOWN one comment away, on the rule that routes speech VIDEO: it
"explicitly EXCLUDES 'avatar' because an avatar's IMAGE input needs a face, not a
speech-video". The image side was never told. Asking one rule for both halves moved the count
from 34 models to 59 — twenty-five avatar models had been getting scenery.

WHAT THIS SUITE IS FOR: the two halves agreeing is the property worth holding, not the list of
names. A future rule added to one side and not the other reproduces this exactly, so the check
below compares the two sides against each other rather than asserting a hand-written set.
"""

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_media_pools as mp                                            # noqa: E402
from oa_model_knowledge import (                                       # noqa: E402
    _AVATAR_AUDIO_NAME_RE, _model_needs_face_image, the_help_speaks_of_a_human_face,
)

# The two models the site rejected, and one that must NOT change.
REPORTED = ["Kling Video v1 - AI Avatar [Pro]", "Kling Video - AI Avatar v2 [Pro]"]
UNCHANGED = ["Framepack", "Bytedance - Seedance v1 [Pro] [I2V]", "Meshy v6"]


def pool(name):
    return os.path.basename(os.path.normpath(mp._image_pool_for_model(name)))


FACE = os.path.basename(os.path.normpath(mp._LOCAL_IMAGES_FACE))
GENERAL = os.path.basename(os.path.normpath(mp._LOCAL_IMAGES))

print("1. THE TWO MODELS THE SITE REJECTED NOW GET A FACE")
for n in REPORTED:
    chk("%-34s -> %s" % (n, pool(n)), pool(n) == FACE,
        "still handed %r. The site's words were 'a more visible main object or person' and the "
        "general pool is scenery, so this fails every attempt and burns three of them" % pool(n))

print()
print("2. AND NOTHING THAT IS NOT AN AVATAR MODEL CHANGED")
# The cost of over-reaching is every image model in the catalogue getting portraits, which
# would break far more than it fixed.
for n in UNCHANGED:
    chk("%-34s -> %s" % (n, pool(n)), pool(n) != FACE,
        "a model with nothing to do with faces is now getting portraits, which is the opposite "
        "failure and a much larger one")

print()
print("3. THE TWO HALVES OF A MODEL AGREE ABOUT WHETHER IT IS AN AVATAR")
# THE ACTUAL PROPERTY. Asked of the whole live catalogue rather than a list of names, because
# the failure was a rule living on one side only — and a hand-written list would go stale the
# first time somebody adds a word to either side.
import json                                                            # noqa: E402
import io                                                              # noqa: E402


def catalogue():
    for f in ("models_discovered_dev.json", "models_discovered.json"):
        for d in (os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs",
                               "OTOY Automation"), BASE):
            p = os.path.join(d, f)
            if os.path.exists(p):
                raw = json.load(io.open(p, encoding="utf-8"))
                if isinstance(raw, dict):
                    raw = raw.get("models") or raw.get("catalogue") or []
                return [m.get("name") or "" for m in raw if isinstance(m, dict)]
    return []


names = [n for n in catalogue() if n]
if not names:
    print("  SKIP  no catalogue on this machine to check against")
else:
    disagree = [n for n in names
                if bool(_AVATAR_AUDIO_NAME_RE.search(n)) and not _model_needs_face_image(n)]
    chk("no model is an avatar for its audio and not for its picture (%d of %d checked)"
        % (len(names) - len(disagree), len(names)), not disagree,
        "these are avatars when choosing audio and landscapes when choosing a picture, which "
        "is the reported bug returning: %s" % (disagree[:6],))

    n_face = sum(1 for n in names if _model_needs_face_image(n))
    chk("  and the rule routes a sane share of the catalogue (%d of %d)" % (n_face, len(names)),
        0 < n_face < len(names) * 0.25,
        "%d of %d is not a targeted rule any more — either it stopped matching avatars at all, "
        "or it now claims a quarter of the catalogue needs portraits" % (n_face, len(names)))

print()
print("4. AND THE HELP-TEXT HALF STILL WORKS ON ITS OWN")
# The name rule was ADDED to the help-text rule, not substituted for it. A model whose help
# text says it wants a face but whose name says nothing must still get portraits.
helptext_only = [n for n in (names or [])
                 if _model_needs_face_image(n) and not _AVATAR_AUDIO_NAME_RE.search(n)]
if names:
    chk("models known from help text alone are still routed (%d of them)" % len(helptext_only),
        bool(helptext_only),
        "the name rule replaced the help-text rule instead of joining it, so every model that "
        "was correctly routed by its captured help text has quietly stopped being")
    # A model that needs a face AND a body routes to the BODY pool by design (the chooser
    # checks body first, and an upper-body photo contains a face). So this check must pick
    # a model whose ONLY claim is the face — taking helptext_only[0] blindly broke the day
    # the catalogue's first such model happened to be a pose model wanting both
    # (DW Pose, 2026-08-24).
    from oa_media_pools import _model_needs_body_image as _needs_body
    face_only = [n for n in helptext_only if not _needs_body(n)]
    chk("  and one of them still lands on the face pool (%s)"
        % (face_only[0] if face_only else "-"),
        bool(face_only) and pool(face_only[0]) == FACE,
        "the predicate says yes and the pool chooser sends it somewhere else, so the two are "
        "out of step again in the other direction")

print()
print("5. AND THE OTHER SENSE OF \"FACE\" IS NOT A FACE")
# A mesh model's help counts polygon faces — "target face count", "face limit", "number of
# faces". Five 3D models were handed portraits at 100% odds for saying so (2026-10-02, found
# when the repaired input flags moved the routed count from 61 to 65 and the docs tripwire
# asked why). The polygon phrases are set aside before the face words are looked for; a
# genuine face word beside them still counts.
for text, want, why in [
    ("target face count. the partner recommends 2,000,000 for 2048 quality.", False,
     "polygon faces, read as a human face"),
    ("number of faces in the output mesh. the face limit applies when simplifying.", False,
     "two polygon phrasings, read as a human face"),
    ("we couldn't detect a face in your image. upload a clear photo of one person.", True,
     "a genuine face request is no longer heard"),
    ("target face count for the mesh. 'scene-portrait*' models are tuned for portraits.", True,
     "the polygon phrase took the genuine portrait word down with it"),
    ("", False, "empty help text is not a face request"),
]:
    chk("%-78s -> %s" % (text[:78] or "(empty)", want),
        the_help_speaks_of_a_human_face(text) is want, why)
if names:
    for n in [m for m in ("Tripo3d v2.5 (3D Mesh)", "Hyper3d - Rodin v2.5", "Hi3D v3.0") if m in names]:
        chk("%-34s is not a face model" % n, not _model_needs_face_image(n),
            "a mesh model whose help only counts polygons is being handed portraits again")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
