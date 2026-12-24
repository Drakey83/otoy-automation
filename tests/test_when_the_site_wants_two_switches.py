"""When the site asks for TWO switches, both get turned on.

READ OFF A LIVE RUN on 2026-08-19. Meshy v6 (Multi Image) failed three times in a row, every
attempt, with the site spelling out the answer in full:

    "To animate, both 'Animation' and 'Rigging' must be enabled. Please turn on both options
     in your settings to continue."

The healer names the controls a rejection talks about by matching the message against the form's
own switches, which worked: it found both. What it then does is look for ONE control that is off
and ANOTHER that is on — because the usual prerequisite is "you turned X on, so Y has to be on
too", and that shape tells it which way the rule runs without trusting the wording.

Here both were off. No control was on, the shape did not fit, and the whole thing was filed as
"could not tell which control the site meant" — a message that is exactly wrong about a sentence
containing the word BOTH twice.

WHAT MAKES IT SAFE IS THE UNIVERSAL WORD, and that is most of what this suite checks. Two names
joined by "and" are just as often a CONFLICT ("Remesh cannot be combined with PBR"), and turning
a control on to satisfy a conflict is the damaging outcome — it looks like a repair, and it
changes what the run is testing. So an explicit "both" / "all" / "each" is required, and a
message without one stays ambiguous exactly as before.

Driven through a real browser against a fake form, because the matching happens in the page.
"""

import asyncio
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


import oa_form_prefill as fp                                            # noqa: E402
import oa_model_knowledge as mk                                         # noqa: E402

# The browser cases below stub remember_prerequisite so they cannot write real files. Keep the
# real one here, because the last section drives it deliberately against a throwaway store.
_REAL_REMEMBER = mk.remember_prerequisite


def form(switches):
    """A form shaped like this site's: a switch with NO accessible name, labelled by a
    heading beside it. Anything looking for aria-label or label-for finds nothing here,
    which is the real trap and the reason the labels are written this way."""
    rows = "".join(
        '<div class="row"><div class="generation-field-label">%s</div>'
        '<button role="switch" id="%s" aria-checked="%s"></button></div>'
        % (label, ident, "true" if on else "false")
        for ident, label, on in switches)
    # AND THE SWITCHES REALLY TOGGLE. An inert fixture reads as "still off" no matter what
    # the healer does, so every case fails for the same uninformative reason and the one
    # that matters is indistinguishable from the three that do not. The real page is React
    # and flips aria-checked itself; this is the smallest thing that behaves the same way.
    script = ("<script>document.querySelectorAll('[role=switch]').forEach(b =>"
              " b.addEventListener('click', () => b.setAttribute('aria-checked',"
              " b.getAttribute('aria-checked') === 'true' ? 'false' : 'true')));</script>")
    return "<!doctype html><body>" + rows + script + "</body>"


CASES = [
    # (name, switches, message, which ids must end up ON, must any flip happen)
    ("the site's own words, both off",
     [("anim", "Animation", False), ("rig", "Rigging", False)],
     "To animate, both 'Animation' and 'Rigging' must be enabled. Please turn on both "
     "options in your settings to continue.",
     {"anim", "rig"}, True),
    ("the same demand worded with 'all'",
     [("a", "Texturing", False), ("b", "PBR", False), ("c", "Remesh", False)],
     "All of these settings must be enabled: Texturing, PBR and Remesh.",
     {"a", "b", "c"}, True),
    # THE ORDINARY SHAPE MUST STILL WORK — one on, one off. If the new branch swallowed this,
    # every prerequisite the healer already handles would change behaviour.
    ("the ordinary one-on-one-off prerequisite is untouched",
     [("tex", "Should Texture", True), ("pbr", "PBR", False)],
     "Texturing requires PBR to be enabled first.",
     {"tex", "pbr"}, True),
    # AND THE CASE THAT MUST NOT FIRE. Two names, no universal word — this is how a conflict
    # reads, and turning either on is the damaging outcome.
    ("two names and no 'both' stays ambiguous",
     [("x", "Remesh", False), ("y", "PBR", False)],
     "Remesh and PBR must be configured before you continue.",
     set(), False),
]


async def main():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            for name, switches, message, want_on, want_flip in CASES:
                pg = await b.new_page()
                await pg.set_content(form(switches))
                await pg.wait_for_timeout(80)
                mk.remember_prerequisite = lambda *a, **k: None      # do not write real files
                fp.remember_prerequisite = lambda *a, **k: None
                did = await fp.heal_prerequisite_from_error(pg, "Probe Model", message)
                on = set()
                for ident, _label, _was in switches:
                    if await pg.get_attribute("#" + ident, "aria-checked") == "true":
                        on.add(ident)
                print("     %-46s flipped=%s on=%s" % (name[:46], bool(did), sorted(on)))
                chk(name, on == want_on and bool(did) == want_flip,
                    "expected %s on (flip=%s), got %s (flip=%s) — %s"
                    % (sorted(want_on), want_flip, sorted(on), bool(did),
                       "the site said BOTH and only one was turned on, so the retry earns "
                       "the identical rejection" if want_flip else
                       "a control was turned on from a message that never asked for it, "
                       "which looks like a repair and changes what the run is testing"))
                await pg.close()

            # ── A FIVE-LETTER PREFIX IS NOT A WORD ────────────────────────────────────
            # Read off a live run on 2026-09-08. LTX v2.3 - [Quality] Inpaint LoRA was
            # refused with "The LoRA URL you provided must link to a valid safetensors
            # file." — a sentence about a FILE, naming no control at all. The healer
            # reported it as mentioning "useurl, useurl, enablesafetychecker", and that
            # sentence was then appended to the failure the web team is handed.
            #
            # "safetensors" and "safety" share five letters, and the probe was the first
            # five letters of every word in the message tested as a SUBSTRING of the
            # squashed label. "url" reaching into the middle of "useurl" is the same bug
            # one size down.
            #
            # ASSERTED ON WHAT IT NAMED, not on whether anything flipped. Nothing flipped
            # before this fix either — the old code filed it as ambiguous and returned
            # False — so a check that only watches the switches passes just as happily
            # with the bug in place, and proves nothing.
            print()
            print("a five-letter prefix is not a word")
            import contextlib                                            # noqa: E402
            import io as _io                                             # noqa: E402
            pg = await b.new_page()
            await pg.set_content(form([("u1", "Use Url", False),
                                       ("sc", "Enable Safety Checker", False)]))
            await pg.wait_for_timeout(80)
            buf = _io.StringIO()
            with contextlib.redirect_stdout(buf):
                await fp.heal_prerequisite_from_error(
                    pg, "Probe Model",
                    "The LoRA URL you provided must link to a valid safetensors file.")
            said = buf.getvalue().lower()
            chk("'safetensors' no longer names the Safety Checker switch",
                "safetychecker" not in said,
                "got: " + said.strip()[:150])
            # AND NOT GREEN BECAUSE NOTHING MATCHES ANY MORE. The message really does say
            # URL, so the URL switch must still be named — otherwise this whole matcher
            # could be disabled and the check above would stay green.
            chk("  and the switch the message really does name is still found",
                "useurl" in said or "use url" in said,
                "got: " + said.strip()[:150])
            await pg.close()

            # Inflection is what the prefix was FOR, so it has to keep working.
            for _label, _msg, _want in [
                ("Enable Pbr", "PBR must be enabled first.", True),
                # THE CASE THAT CAUGHT THE FIRST ATTEMPT AT THIS. "One word must be a PREFIX
                # of the other" reads well and is wrong: texturing and texture part at the
                # seventh letter. A SHARED prefix of five with a short tail on both sides is
                # what actually describes an inflection.
                ("Should Texture", "Cannot render PBR without texturing.", True),
                ("Upscale Images", "Images are required for this.", True),
                ("Remove Background", "Background removal is required first.", True),
                ("Enable Safety Checker", "A valid safetensors file is required.", False),
                ("Preserve Detail", "The detector could not be reached.", False),
            ]:
                pg = await b.new_page()
                await pg.set_content(form([("s", _label, False), ("on", "Trigger", True)]))
                await pg.wait_for_timeout(80)
                buf = _io.StringIO()
                with contextlib.redirect_stdout(buf):
                    await fp.heal_prerequisite_from_error(pg, "Probe Model", _msg)
                named = _label.lower().replace(" ", "") in buf.getvalue().lower().replace(" ", "")
                chk("  %-22s vs %-42s -> %s" % (_label, _msg[:42], "named" if _want else "not"),
                    named == _want, "got: " + buf.getvalue().strip()[:120])
                await pg.close()
        finally:
            await b.close()


asyncio.run(main())

print()
print("AND THE PROACTIVE HALF — the rule is published, so it need never be refused at all")
# Everything above repairs the form AFTER the site has said no. Meshy v7 does not need to be
# told: `enable_animation` is described "Apply an animation preset to the rigged model. Requires
# enable_rigging to be true." The sweep flips the two switches independently, so about half the
# time it turned animation on, left rigging off, and got "To animate your model, please ensure
# rigging is also enabled."
#
# That intermittency is what makes it worth reading in advance. It passed the run of 28 August
# and failed the sweep of 29 August on the same code — so it read as a regression, was blamed on
# the change under test, and would have come back whatever was done about it.
import json                                                              # noqa: E402
import io                                                                # noqa: E402
import oa_field_pairs as pairs                                           # noqa: E402

MESHY = {"properties": {
    "enable_rigging": {"title": "Enable Rigging", "type": "boolean",
                       "description": "Automatically rig the generated model."},
    "enable_animation": {"title": "Enable Animation", "type": "boolean",
                         "description": "Apply an animation preset to the rigged model. "
                                        "Requires enable_rigging to be true."},
    "seed": {"title": "Seed", "type": "integer", "description": "Random seed."},
    "elsewhere": {"title": "Elsewhere", "type": "boolean",
                  "description": "Requires some_other_model_field to be true."},
}}
_saved = os.path.join(BASE, "model_schemas.json")
_keep = io.open(_saved, encoding="utf-8").read() if os.path.exists(_saved) else None
try:
    mk._apply_loaded_schemas({"Probe Meshy": MESHY})
    rules = pairs.the_switch_a_field_requires("Probe Meshy")
    chk("the published prerequisite is read",
        ("enable_animation", "enable_rigging", True) in rules, f"got {rules}")
    chk("  and a sentence naming a field this model does not have is ignored",
        not any(r[0] == "elsewhere" for r in rules),
        "a partner that is not on this form would be hunted for on the page and never found")
    chk("  and a field with no such sentence contributes nothing",
        not any(r[0] == "seed" for r in rules), f"got {rules}")
finally:
    if _keep is not None:
        io.open(_saved, "w", encoding="utf-8", newline="").write(_keep)

_src = io.open(os.path.join(BASE, "oa_create.py"), encoding="utf-8").read()
chk("the engine runs this before pressing Create",
    "_turn_on_what_another_switch_requires(page)" in _src,
    "a reader nothing calls is not a fix — that lesson cost four attempts on Fibo Edit")
chk("  and only where the trigger is actually ON",
    "is not True:\n                continue" in _src,
    "turning the partner on regardless would stop the run ever exercising the off path, "
    "which is the branch the site might be broken in")

print()
print("AND A CONTROL IS NEVER ITS OWN PREREQUISITE")
# Seven models had learned "useurl must_be_on_with useurl". As a rule it says nothing; acted on
# it is worse than nothing, because the cure for an unmet prerequisite is to switch the thing on
# — so a slot we had just uploaded a file into is flipped to URL mode and the file stops being
# what gets submitted. Sam 3 (3d Objects) and Lightx Relight both carried it and both failed.
import os as _os                                                         # noqa: E402
import tempfile as _tempfile                                             # noqa: E402

_pp = _os.path.join(_tempfile.gettempdir(), "otoy_prereq_selfref.json")
try:
    _os.remove(_pp)
except OSError:
    pass
_realpath, _realcache = mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS
mk._learned_constraints_path = lambda: _pp
mk._LEARNED_CONSTRAINTS = None
try:
    chk("a control requiring itself is refused",
        _REAL_REMEMBER("Probe", "useurl", "useurl") is False,
        "turning it on would undo whatever set it")
    chk("  and the same name spelled differently is still refused",
        _REAL_REMEMBER("Probe", "Use URL", "useurl") is False,
        "the pair comes from matching a sentence against the form; case and spacing vary")
    chk("  while a real pair is still remembered",
        _REAL_REMEMBER("Probe", "Animation", "Rigging") is True)
finally:
    mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS = _realpath, _realcache
    try:
        _os.remove(_pp)
    except OSError:
        pass

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
