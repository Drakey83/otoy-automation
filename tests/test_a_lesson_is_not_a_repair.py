"""A lesson is not a repair — only a changed page licenses pressing Create again.

THE ONE WORD THAT SPENT CREDITS. Every self-heal branch answered the same question with the same
word: True. For most of them True meant "the form is different now — a valid choice is set, a
smaller picture is in the slot, the text is shorter" and the caller did the right thing with it:
it pressed Create again. But ten of them meant something else entirely. "Remembered that this
model's audio must be at least 5 s." "Remembered that the file must be 24 fps." "Remembered the
ceiling for the scale factor, because the control itself would not take a smaller value."
"Remembered that these two fields cannot be sent together." Lessons for the NEXT attempt — the
page in front of the browser had not changed by one character — and the caller, hearing True,
pressed Create again on the very same inputs. The re-press does not re-run the media picker, so
the identical file went back to the site, and where the first press had actually gone through
and the error was about something else, that was a second charge for one queue card.

The answer is split in two. True still means "I changed the page". LEARNED means "I wrote
something down for later; the page is as it was". Both are truthy — every dispatcher that asks
"did any cure do anything?" still stops at the first one that did — and only the one caller
that presses Create tells them apart, by asking `is True` and nothing looser. A lesson without a
repair now lets the rejection stand as this attempt's failure, which is what it was, and the
next attempt is the one that gets the benefit.

Four things are proven here, because each is a way the split could quietly come undone:
  1. the second answer exists, is truthy, and is not True;
  2. no dispatcher in the heal module flattens a cure's answer to True (`if await cure(): return
     True` propagates nothing — it was fifteen sites);
  3. every LEARNED follows a lesson, and there are at least ten of them (a floor, so the
     sentinel cannot be quietly retired site by site);
  4. the caller presses Create on `is True` alone — proven on the code, and then LIVE: three
     lesson-only cures answer LEARNED, a page-changing cure answers True, the same cure answers
     LEARNED when the control refuses the value, and with the heal answering LEARNED the caller
     raises the rejection without pressing Create; answering True, it presses exactly once.
"""
import ast
import asyncio
import io
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


import oa_model_knowledge as mk                                          # noqa: E402
import oa_selfheal as S                                                  # noqa: E402
import otoy_automation as o                                              # noqa: E402
from oa_current_model import RUN                                         # noqa: E402

_NO_SUCH = object()
LEARNED = getattr(S, "LEARNED", _NO_SUCH)
LEARN_WORDS = ("_learn_", "_remember_", "remember_", "_save_learned_")


def _callee(node):
    if isinstance(node, ast.Await):
        node = node.value
    if isinstance(node, ast.Call):
        f = node.func
        return f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
    return ""


def _calls_in(node):
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            yield _callee(n)


def _blocks(fn):
    """Every statement list inside a function: bodies, else-branches, handlers, finals."""
    for node in ast.walk(fn):
        for attr in ("body", "orelse", "finalbody"):
            lst = getattr(node, attr, None)
            if isinstance(lst, list) and lst and isinstance(lst[0], ast.stmt):
                yield lst
        for h in getattr(node, "handlers", []) or []:
            yield h.body


# ── 1. the two answers ────────────────────────────────────────────────────────────────────
print("1) THE TWO ANSWERS")
chk("oa_selfheal names the second answer, LEARNED", LEARNED is not _NO_SUCH,
    "there is only True, so a lesson and a repair are indistinguishable to the caller")
chk("  it is truthy, so a dispatcher asking 'did any cure do anything' still stops at it",
    LEARNED is not _NO_SUCH and bool(LEARNED))
chk("  and it is not True, the one answer that presses Create",
    LEARNED is not _NO_SUCH and LEARNED is not True)

# ── 2. nothing flattens a cure's answer ──────────────────────────────────────────────────
print("\n2) NO DISPATCHER FLATTENS A CURE'S ANSWER TO TRUE")
heal_src = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
heal_tree = ast.parse(heal_src)
flat = []
for fn in ast.walk(heal_tree):
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        continue
    for n in ast.walk(fn):
        if (isinstance(n, ast.If) and isinstance(n.test, ast.Await)
                and len(n.body) == 1 and isinstance(n.body[0], ast.Return)
                and isinstance(n.body[0].value, ast.Constant) and n.body[0].value.value is True):
            flat.append(f"{n.lineno} in {fn.name}: if await {_callee(n.test)}(...): return True")
chk(f"no `if await cure(...): return True` anywhere in oa_selfheal ({len(flat)} found)", not flat,
    "; ".join(flat[:4]) + " — the cure's own answer must be returned, or LEARNED becomes True")

# ── 3. every LEARNED follows a lesson; at least ten of them ──────────────────────────────
print("\n3) EVERY LEARNED FOLLOWS A LESSON, AND THERE ARE AT LEAST TEN")
learned_returns, orphans = [], []
for fn in ast.walk(heal_tree):
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        continue
    for lst in _blocks(fn):
        for i, st in enumerate(lst):
            if (isinstance(st, ast.Return) and isinstance(st.value, ast.Name)
                    and st.value.id == "LEARNED"):
                learned_returns.append((st.lineno, fn.name))
                before = lst[:i]
                if not any(c.startswith(LEARN_WORDS) for prev in before for c in _calls_in(prev)):
                    orphans.append(f"{st.lineno} in {fn.name}")
chk(f"at least ten branches answer LEARNED ({len(learned_returns)})", len(learned_returns) >= 10,
    "the ten lesson-only branches of 2026-09-10 were: the scale ceiling the control refused, "
    "prefer-smallest, frame rate, a blank for a thing that must exist, a duration cap, a duration "
    "floor, a too-long request, two fields that conflict, a refused value with no alternative, "
    "and two files that must match in length")
chk(f"  and each of them wrote a lesson first ({len(orphans)} did not)", not orphans,
    "; ".join(orphans[:4]) + " — LEARNED after no lesson is a cure that did nothing at all")

# ── 4. the caller presses Create on `is True` alone ──────────────────────────────────────
print("\n4) THE CALLER PRESSES CREATE ON `is True` ALONE")
eng_src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
eng_tree = ast.parse(eng_src)
caller = next((f for f in ast.walk(eng_tree)
               if isinstance(f, ast.AsyncFunctionDef) and f.name == "_try_to_heal_the_rejection"),
              None)
chk("the caller still exists (_try_to_heal_the_rejection)", caller is not None)
truthy_tests, bound_to, is_true = [], set(), False
if caller is not None:
    for n in ast.walk(caller):
        if isinstance(n, ast.If) and _callee(n.test) == "_reactive_self_heal":
            truthy_tests.append(n.lineno)
        if (isinstance(n, ast.Assign) and _callee(n.value) == "_reactive_self_heal"
                and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)):
            bound_to.add(n.targets[0].id)
    for n in ast.walk(caller):
        if (isinstance(n, ast.Compare) and isinstance(n.left, ast.Name) and n.left.id in bound_to
                and len(n.ops) == 1 and isinstance(n.ops[0], ast.Is)
                and isinstance(n.comparators[0], ast.Constant) and n.comparators[0].value is True):
            is_true = True
chk("the heal's answer is never tested for mere truth (`if await _reactive_self_heal(...)`)",
    not truthy_tests, f"lines {truthy_tests}")
chk("  it is bound to a name and compared with `is True` before Create is pressed",
    bool(bound_to) and is_true, f"bound to {sorted(bound_to)}, is-True compare: {is_true}")
# The whole engine, not only this function: one caller today, and the rule is about the press.
loose = [f"{n.lineno}" for n in ast.walk(eng_tree)
         if isinstance(n, ast.If) and _callee(n.test) == "_reactive_self_heal"]
chk(f"  and no other truthiness test of the heal exists in the engine ({len(loose)})", not loose,
    f"lines {loose}")

# ── 5. live ───────────────────────────────────────────────────────────────────────────────
print("\n5) LIVE: LESSONS ANSWER LEARNED, A CHANGED PAGE ANSWERS TRUE, AND THE PRESS OBEYS")

WAN = ("body: Value error, Cannot provide both image_url and video_url. Use image_url for "
       "first-frame-to-video, or video_url for video continuation.")
NO_ALT = ("The voice you selected is no longer available. Please choose a different voice "
          "from the list to continue.")
HEYGEN_LEN = ("The audio and video lengths are too different. Please ensure they are of "
              "similar duration.")
TOO_BIG = ("the video's resolution is too high. please try a lower resolution, as the "
           "maximum supported resolution is 5k (5120x2880 pixels).")
FORM = """<!doctype html><body><div class="panel"><div class="row">
<div class="generation-field-label">Scale Factor</div>
<div><input id="m" type="range" min="1" max="40" step="0.1" value="36.7"></div>
</div></div></body>"""

scratch = os.path.join(tempfile.gettempdir(), "otoy_lesson_probe.json")
io.open(scratch, "w", encoding="utf-8").write("{}")
_rp, _rc, _rm = (mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS, mk._MODEL_CONSTRAINTS)
mk._learned_constraints_path = lambda: scratch
mk._LEARNED_CONSTRAINTS = None
mk._MODEL_CONSTRAINTS = None
_saved = {n: getattr(o, n) for n in ("_sole_numeric_label", "_learn_constraint_from_error",
                                     "_reactive_self_heal", "click_create",
                                     "_capture_post_click_error")}
_put = S._put_a_number_on


async def live():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        pg = await b.new_page()
        await pg.set_content(FORM)

        print("  three cures that can only teach the next attempt")
        RUN.model_name, RUN.platform_name = "Wan v2.7 [I2V]", "Wan v2.7"
        r = await S._heal_two_fields_that_cannot_both_be_sent(pg, WAN)
        chk("two fields that cannot both be sent → LEARNED", r is LEARNED, repr(r))
        RUN.model_name = RUN.platform_name = "Probe TTS"
        RUN.enum_choices = {"Voice": "Vivian"}
        r = await S._heal_a_value_the_site_would_not_name(pg, NO_ALT)
        chk("a refused value with no alternative → LEARNED", r is LEARNED, repr(r))
        RUN.model_name = RUN.platform_name = "Probe Lipsync"
        r = await S._heal_two_files_that_must_match(pg, HEYGEN_LEN)
        chk("two files that must match in length → LEARNED", r is LEARNED, repr(r))
        r = await S._reactive_self_heal(pg, HEYGEN_LEN)
        chk("  and through the whole heal entry point it is still LEARNED, not True",
            r is LEARNED, repr(r))

        print("  one cure that changes the page — and the same cure when the control refuses")
        RUN.model_name = RUN.platform_name = "Probe Upscaler"
        r = await S._reduce_a_multiplier_that_blew_the_size_limit(pg, TOO_BIG)
        now = await pg.eval_on_selector("#m", "e => parseFloat(e.value)")
        chk("the scale factor was halved on the page → True", r is True and now < 36.7,
            f"answer {r!r}, value now {now}")
        await pg.set_content(FORM)

        async def _refuses(*a, **k):
            return False
        S._put_a_number_on = _refuses
        try:
            r = await S._reduce_a_multiplier_that_blew_the_size_limit(pg, TOO_BIG)
        finally:
            S._put_a_number_on = _put
        now = await pg.eval_on_selector("#m", "e => parseFloat(e.value)")
        chk("the control would not take it: ceiling remembered, page unchanged → LEARNED",
            r is LEARNED and now == 36.7, f"answer {r!r}, value now {now}")

        print("  the press itself")
        presses = []

        async def _none(*a, **k):
            return None

        def _no_limit(*a, **k):
            return False

        async def _press(page, caller="run_model"):
            presses.append(caller)
            return True

        async def _learned_only(page, error_text):
            return LEARNED

        async def _fixed_the_page(page, error_text):
            return True

        o._sole_numeric_label = _none
        o._learn_constraint_from_error = _no_limit
        o.click_create = _press
        o._capture_post_click_error = _none
        RUN.model_name = RUN.platform_name = "Probe Model"

        o._reactive_self_heal = _learned_only
        raised = None
        try:
            await o._try_to_heal_the_rejection(pg, "Invalid input: the file must be 24 fps")
        except Exception as e:                                          # noqa: BLE001
            raised = str(e)
        chk("a heal that only learned → the rejection stands as this attempt's failure",
            raised is not None and "Server rejected generation" in raised, repr(raised))
        chk("  and Create was NOT pressed again on the same inputs", presses == [], presses)

        o._reactive_self_heal = _fixed_the_page
        raised = None
        try:
            await o._try_to_heal_the_rejection(pg, "Invalid input: the file must be 24 fps")
        except Exception as e:                                          # noqa: BLE001
            raised = str(e)
        chk("a heal that changed the page → Create is pressed, exactly once",
            presses == ["after_self_heal"] and raised is None, f"presses {presses}, raised {raised!r}")
        await b.close()


try:
    asyncio.run(live())
finally:
    for n, v in _saved.items():
        setattr(o, n, v)
    S._put_a_number_on = _put
    RUN.model_name = RUN.platform_name = None
    RUN.enum_choices = {}
    mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS, mk._MODEL_CONSTRAINTS = _rp, _rc, _rm
    if os.path.exists(scratch):
        os.remove(scratch)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
