"""What the system works out WHILE RUNNING must not be erased by reading the file again.

WHAT WAS WRONG. Three sets route media picks: needs_body (use an upper-body person photo),
needs_speech (use a clip that actually contains speech), force_local (never use the site's
picker). load_hints() rebuilds all three — each is CLEARED and refilled from model_hints.json —
and it runs ONCE PER MODEL, from _finalize_form_before_create, immediately before Create.

So anything added to one of those sets at runtime and not written to disk is discarded. And
there was exactly such a caller. oa_widgets.fill_prompt reads the SITE's own schema for a
segmentation model and, when the site says its image field wants humans ("URL of the image
containing humans"), uses the prompt "person" and registers the model as needing an upper-body
photo, so every later image pick draws from the person pool. That registration was memory-only.

Its sibling path — record_failure, learning the same fact from a site error — writes needs_body
to disk and therefore survives. Two code paths, one fact, opposite lifetimes, and nothing
anywhere said so.

WHAT IT ACTUALLY COST. Within a single model the picture is chosen before the wipe, so the
common case worked, which is why this was invisible. What was lost was every pick AFTER Create
— a retry, a self-heal re-fill, the edit round — and the fact had to be rediscovered from
scratch on every run.

NOTHING NEW IS WRITTEN TO DISK. Persisting it would mean recording a model REQUIREMENT, and the
standing rule here is to ask before assuming one. This only stops a reload from destroying what
the session already knew and was already acting on.

Driven against a throwaway hints file. The real model_hints.json is never opened.
"""
import io
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


import oa_learning as L  # noqa: E402

TMP = tempfile.mkdtemp(prefix="otoy_runtime_learn_")
_real_hints = L.HINTS_FILE
L.HINTS_FILE = os.path.join(TMP, "model_hints.json")


def reload_from_disk():
    """What happens before every single Create."""
    L._HINTS_CACHE["stamp"] = None      # force a real rebuild, not the mtime shortcut
    L._HINTS_CACHE["hints"] = None
    return L.load_hints()


try:
    with io.open(L.HINTS_FILE, "w", encoding="utf-8") as f:
        json.dump({"Learned Last Run": {"needs_body": True}}, f)

    print("1) BEHAVIOUR — a runtime discovery survives the per-model reload")
    reload_from_disk()
    chk("what was learned on a previous run loads from disk",
        "Learned Last Run" in L._NEEDS_BODY_MODELS, sorted(L._NEEDS_BODY_MODELS))

    # Exactly what oa_widgets does when the site's schema says the image field wants humans.
    L.remember_for_this_session("needs_body", "Sam 3 (3d Body) [I23D]")
    chk("a runtime discovery takes effect immediately",
        "Sam 3 (3d Body) [I23D]" in L._NEEDS_BODY_MODELS)

    reload_from_disk()          # the next model's Create
    chk("AND SURVIVES the next reload",
        "Sam 3 (3d Body) [I23D]" in L._NEEDS_BODY_MODELS,
        "this is the wipe: the set is cleared and refilled from a file the discovery is not in")
    chk("without losing what came from disk",
        "Learned Last Run" in L._NEEDS_BODY_MODELS, sorted(L._NEEDS_BODY_MODELS))

    reload_from_disk()
    reload_from_disk()
    chk("and survives repeated reloads, not just one",
        "Sam 3 (3d Body) [I23D]" in L._NEEDS_BODY_MODELS)

    print("\n2) A BARE .add IS STILL WIPED — so the helper is load-bearing, not decoration")
    # If a bare add survived, this whole mechanism would be unnecessary; if it silently kept
    # working, a future caller would use it and lose information again.
    L._NEEDS_BODY_MODELS.add("Added The Old Way")
    reload_from_disk()
    chk("a bare set.add() is still discarded by the reload",
        "Added The Old Way" not in L._NEEDS_BODY_MODELS,
        "if this passes by accident the helper looks optional, and the next caller will not use it")

    print("\n3) IT COVERS ALL THREE REBUILT SETS, not just the one that was broken")
    for which, the_set in (("needs_body", L._NEEDS_BODY_MODELS),
                           ("force_local", L._FORCE_LOCAL_MODELS),
                           ("needs_speech", L._NEEDS_SPEECH_MODELS)):
        L.remember_for_this_session(which, f"Runtime {which} Model")
        reload_from_disk()
        chk(f"{which} survives a reload", f"Runtime {which} Model" in the_set,
            f"{sorted(the_set)} — all three are cleared and rebuilt the same way, so all three "
            f"had the same hole")

    print("\n4) it is difficult to misuse")
    n_before = len(L._NEEDS_BODY_MODELS)
    L.remember_for_this_session("needs_body", "")
    L.remember_for_this_session("needs_body", None)
    chk("an empty model name records nothing", len(L._NEEDS_BODY_MODELS) == n_before)
    L.remember_for_this_session("not_a_real_set", "Some Model")
    chk("an unknown set name is ignored rather than raising",
        "Some Model" not in L._NEEDS_BODY_MODELS)

    print("\n5) the runtime caller uses it")
    w = io.open(os.path.join(BASE, "oa_widgets.py"), encoding="utf-8").read()
    chk("oa_widgets registers through the session-safe path",
        "remember_for_this_session('needs_body'" in w)
    chk("and no longer adds to the set directly",
        "_NEEDS_BODY_MODELS.add(" not in w,
        "a bare add is silently undone by the next per-model reload")
    lsrc = io.open(os.path.join(BASE, "oa_learning.py"), encoding="utf-8").read()
    chk("the rebuild puts session discoveries back",
        "_reapply_session_discoveries()" in lsrc)
    chk("and nothing new is written to disk by this mechanism",
        "save_hints" not in lsrc[lsrc.index("def remember_for_this_session"):
                                 lsrc.index("def forget_session_discoveries")],
        "persisting it would be recording a model requirement, which needs the user's say-so")
finally:
    L.HINTS_FILE = _real_hints
    L.forget_session_discoveries()
    L._HINTS_CACHE["stamp"] = None
    L._HINTS_CACHE["hints"] = None
    shutil.rmtree(TMP, ignore_errors=True)
    chk("the real hints file was never touched", L.HINTS_FILE == _real_hints)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
