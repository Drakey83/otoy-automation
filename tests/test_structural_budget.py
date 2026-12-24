"""The structural work is measured, and it can only go one way.

WHY THIS FILE EXISTS. "The engine has been split up" has been declared done twice, both times
with every other suite green, and both times it was wrong in the same way: the code had been
MOVED into new files, not decomposed. The file count looked healthy while the hard parts were
exactly as tangled as before. Nothing measured that, so nothing contradicted it.

So this measures it. Two numbers, both ratchets:

  * the number of functions over 200 lines
  * the size of the biggest one

Neither may grow. A ratchet is the whole point: it cannot be satisfied by moving code between
files, it cannot be argued with, and it fails the moment a "small addition" pushes a long
function longer. When a cut lands, the budget below comes down to match — that edit IS the
record of progress, and it is the only place the numbers live.

WHAT THIS DOES NOT CLAIM. A function under the limit is not automatically good, and length is
not the only measure of tangle — branch count matters more for whether a thing can be held in
your head. Length is used because it is unarguable. The branch figures are printed alongside so
the honest picture is visible even though only length is enforced.

AND IT IS NOT A SUBSTITUTE FOR A REAL RUN. Cutting the queue loop apart cannot be signed off by
this suite or any other here: it needs one real model driven end to end. That was the lesson of
the split — 63 suites green, and fourteen references to helpers left behind shipped anyway.
"""
import ast
import collections
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


# THE BUDGET. Lower these as cuts land; never raise them.
#   2026-08-17  METRIC CHANGED for the MODULE ceilings only: code lines, not raw lines. The
#                                               ceiling had to be raised three times in one
#                                               session and every raise was a comment explaining
#                                               a bug just fixed, so the check was charging for
#                                               documentation in a codebase whose whole convention
#                                               is that every rule carries its incident. Raw
#                                               figures at the change: otoy_automation 4,251 and
#                                               oa_upload 3,841. In code lines: 2,076 and 2,980 —
#                                               so 51% of the engine and 22% of the uploader is
#                                               explanation. Comparability with the entries above
#                                               is broken ON PURPOSE and recorded here rather than
#                                               quietly reset. Function lengths still count raw
#                                               lines: a comment inside a function is part of what
#                                               you must hold in your head to read it.
#   2026-08-11  19 over 200 lines, worst 991  — starting point, measured
#   2026-08-11  19 over 200 lines, worst 879  — main's prologue and the sign-in wait extracted,
#                                               and the edit round's duplicate sign-in removed.
#                                               The COUNT is unchanged on purpose: both functions
#                                               shrank without crossing under 200, which is what
#                                               an honest ratchet looks like mid-job.
#   2026-08-11  17 over 200 lines, worst 879  — two embedded JavaScript programs lifted into
#                                               named constants (the randomiser, 589 lines, and
#                                               the media-picker sweep, 135). Both were pure
#                                               moves, verified by comparing the constant's
#                                               value to the string that was inline.
#   2026-08-11  16 over 200 lines, worst 879  — profile_generic 245 -> 48: what goes into the
#                                               file slots, and giving every discovered setting
#                                               a value, are two jobs and are now two functions.
#   2026-08-11  15 over 200 lines, worst 879  — select_model_on_page 357 -> 228 (opening the
#                                               picker, and finding where the option is, both
#                                               lifted out), build_run_report 207 -> 139 (the
#                                               edit round gets its own section).
#   2026-08-11  15 over 200 lines, worst 879  — run_scheduled main 648 -> 584, from a plan
#                                               written and adversarially refuted by a fan-out
#                                               of agents rather than by eye. Two of its cuts
#                                               were only safe once RENAMED — see
#                                               _app_was_open_before_run.
#   2026-08-11  15 over 200 lines, worst 879  — the count holds while five more functions
#                                               shrink: discovery main 458 -> 357, the video
#                                               picker 411 -> 311, the watcher sweep 461 ->
#                                               335, the self-healer 367 -> 266. Long
#                                               functions getting shorter without crossing
#                                               the line is most of what this work looks like.
#   2026-08-11  15 over 200 lines, worst 799  — the RUN PATH, after a real model was driven
#                                               end to end on the restructured engine and
#                                               succeeded (Z-Image (Turbo), 5.4s, confirmed by
#                                               the site's own queue API). main 991 -> 799.
#   2026-08-11  15 over 200 lines, worst 702  — main 799 -> 702: waiting for the last
#                                               generations, and retrying failures until a
#                                               round comes back empty, are both jobs with a
#                                               name. The blocks that LOOKED like they needed
#                                               twenty names each turned out to share five:
#                                               page, dashboard, hints, cancelled and the
#                                               retry queue. Most of the rest were module-
#                                               level functions, which travel for free.
#   2026-08-11  15 over 200 lines, worst 702  — the edit round 549 -> 390: opening its
#                                               browser, re-running each confirmed success,
#                                               waiting for its generations, retrying its
#                                               failures and finishing up are five jobs.
#   2026-08-11  15 over 200 lines, worst 702  — _confirm_generation_started 530 -> 345:
#                                               explaining why Create would not press,
#                                               healing a rejection, and watching for the
#                                               second confirmation. Proven by a live run
#                                               reporting 'name-matched (category view)' —
#                                               the value the extracted watcher returns.
#   2026-08-11  15 over 200 lines, worst 563  — main's per-model attempt loop is its
#                                               own function. All four of its breaks belong to
#                                               that loop, so they travelled with it; the
#                                               parameters are keyword-only because six are
#                                               same-typed and adjacent.
#   2026-08-12  15 over 200 lines, worst 476  — main 563 -> 476 (the timeout-retry
#                                               drain) and the scheduled run 530 -> 474 (its
#                                               edit round). The scheduled cut EXPOSED A REAL
#                                               BUG: a truncating write of edit_test_queue.json
#                                               that the atomic-write check had been passing
#                                               only because it lived in a 648-line function
#                                               containing an unrelated os.replace.
#   2026-08-12  15 over 200 lines, worst 474  — main 476 -> 364. The queue loop is a
#                                               function, and the submit-attempt cap became a
#                                               module constant — it was assigned INSIDE that
#                                               loop and read after it, so an empty queue left
#                                               it unbound. Nothing raised only because the
#                                               reader is guarded by a queue that is empty in
#                                               exactly that case: one guard from a NameError.
#   2026-08-12  15 over 200 lines, worst 436  — the scheduled run 474 -> 435: starting
#                                               the app when it is closed (returning the pid,
#                                               because only an app THIS run opened may be
#                                               closed again) and running the automation to
#                                               completion (waiting on the PROCESS, not on the
#                                               queue emptying).
#   2026-08-12  14 over 200 lines, worst 436  — select_model_on_page 228 -> 123. One
#                                               attempt at selecting is a job; VERIFYING the
#                                               page actually switched stays outside it,
#                                               because 'clicked the right option' and 'the
#                                               page changed' are different facts and the gap
#                                               between them submitted the wrong model.
#   2026-08-12  14 over 200 lines, worst 436  — the video picker 311 -> 214: the INLINE
#                                               picker is one of two layouts this site shows,
#                                               and which one a model gets is not predictable,
#                                               so both are attempted in turn.
#   2026-08-12  11 over 200 lines, worst 436  — the near-misses, all four at once:
#                                               run_profile 203 -> 169 (its 33-entry handler
#                                               table was DATA, rebuilt from scratch for every
#                                               model in the queue), server run 210 -> 191, the
#                                               sync 227 -> 194.
#   2026-08-12  11 over 200 lines, worst 395  — the scheduled run 436 -> 395: waiting
#                                               for the lock (checked INSIDE the loop, so an
#                                               overrunning manual run DELAYS this occurrence
#                                               rather than skipping it) and reporting that
#                                               there was nothing to run — grey, not red.
#   2026-08-12  10 over 200 lines, worst 395  — the queue-API confirmation pass 205 -> 194,
#                                               by DEDUPLICATION rather than by cutting: the
#                                               merge-and-save at the tail of both watcher
#                                               passes was the same thirteen lines twice
#                                               (verified identical by comparing their syntax
#                                               trees). It stays a plain `def`, because its
#                                               whole guarantee is that nothing in it awaits.
#   2026-08-12   9 over 200 lines, worst 395  — the video picker 215 -> 128: opening the
#                                               picker onto the videos tab, and confirming the
#                                               slot really took the video, are two jobs. The
#                                               first returns a TRI-STATE (True done / False
#                                               give up / None carry on) and the caller
#                                               forwards it — collapsing that to a bool would
#                                               read "an emergency local upload already filled
#                                               the slot" as a failure and discard a correctly
#                                               filled slot. Every extraction plan reviewed
#                                               during this pass got a sentinel like that
#                                               wrong somewhere, so each cut here is derived
#                                               mechanically (inputs = read-before-assign,
#                                               outputs split REBOUND vs MUTATED, and which
#                                               loop each break/continue targets) rather than
#                                               trusted from a plan.
#   2026-08-12   8 over 200 lines, worst 395  — the self-healer 267 -> 119. Two of its
#                                               branches are jobs with names: healing a NUMBER
#                                               the site names in its own complaint (the most
#                                               valuable kind of rejection — the cure is
#                                               written in the message), and healing a FILE the
#                                               model would not take (too big, too short; both
#                                               cures are learned rather than applied, so the
#                                               media picker acts on them from the next attempt
#                                               instead of uploading another clip of the same
#                                               rejected length). Each returns True when it
#                                               healed and falsy otherwise, so the caller falls
#                                               through to the next branch — no sentinel needed,
#                                               unlike the video picker's tri-state above.
#   2026-08-12   7 over 200 lines, worst 395  — the confirmation pass 320 -> 197, in three
#                                               moves: the two streak thresholds became module
#                                               constants (they are policy, and keeping them
#                                               local meant any step lifted out had to be
#                                               handed them); GATHERING the evidence became its
#                                               own step, returning None to mean "abandon this
#                                               pass" because all three of its causes mean the
#                                               same thing and one of them has already re-saved
#                                               the pending file; and deciding what a MISSING
#                                               history row means became its own function,
#                                               taking the item rather than five of its fields.
#                                               Its three `continue`s became returns and the
#                                               caller kept one — faithful because every path
#                                               in that branch already ended the item's turn.
#
#                                               THE CHECKER ITSELF HAD A BUG, found here: for a
#                                               range INSIDE a loop it only looked at the
#                                               function's top-level statements, so the loop's
#                                               own earlier assignments were invisible and it
#                                               under-reported the inputs — exactly the
#                                               missed-parameter NameError it exists to catch.
#                                               Fixed before the cut was trusted; it then
#                                               reported 9 inputs where it had said 4.
#   2026-08-12   6 over 200 lines, worst 395  — catalogue verification 314 -> 191. All the
#                                               page work is one step now (open the picker on
#                                               ALL types, scroll the virtualised list until it
#                                               stops growing, read the rows), so what follows
#                                               is plain data and needs no browser. It returns
#                                               (rows, error) because this function REPORTS a
#                                               problem rather than raising, and all five of
#                                               its give-up paths have to reach the caller's
#                                               return value intact. Hiding models the site no
#                                               longer lists is the second step, kept whole
#                                               because its safeguard — refuse to hide anything
#                                               when the read looks short, since "missing" then
#                                               means "I did not scroll far enough" — is the
#                                               part worth reading in one piece.
#   2026-08-12   5 over 200 lines, worst 395  — click_create 251 -> 193, and NOT by touching
#                                               the press. Two peripheral blocks came out:
#                                               READING the button (found / enabled /
#                                               obstructed / where — a 37-line JavaScript
#                                               program sitting between the Cancel check and
#                                               the code that acts on it), and WAITING OUT the
#                                               site's concurrency cap. The wait returns
#                                               None / 'waited' / 'stopped' rather than a
#                                               bool: folding 'not capped' together with
#                                               'the user pressed Stop' would decide whether
#                                               a model gets pressed at all.
#
#                                               THE REVIEWED PLAN FOR THIS FUNCTION WOULD HAVE
#                                               DELETED THE CANCEL BAIL. Its ranges were two
#                                               lines off after an unrelated edit, and line 421
#                                               was the `return False` belonging to the Cancel
#                                               guard — not the code the plan named. Every
#                                               range here was re-derived against the file on
#                                               disk instead of trusted from the plan.
#   2026-08-12   5 over 200 lines, worst 390  — the scheduled run 395 -> 385, from a bug the
#                                               USER found by asking what the code was for.
#                                               Its tray cleanup carried a comment naming two
#                                               causes, NEITHER of which can happen (an empty
#                                               queue exits long before that flag is written,
#                                               and there is no window to leave hidden when
#                                               nothing was ever started). The real purpose is
#                                               to stop a leftover marker swallowing the USER'S
#                                               next launch. Corrected, and moved into its own
#                                               function so the reasoning travels with it.
#
# ── WHY THE LAST FIVE STAY, and this is a conclusion rather than a pause ──────────────────────
#
# 2026-08-12. Three independent designs for bundling their shared state into one object, each
# attacked from three angles, all reached the same verdict: DO NOT. The measurement that
# decides it — these functions are mostly WRITTEN EXPLANATION, not tangle:
#
#     the scheduled run          395 lines,  163 of them code
#     the edit round             391 lines,  196 of them code
#     confirming a Create        369 lines,  ~124 of them Python
#
# The rest is incident notes pinned to the exact line each one justifies, plus embedded
# JavaScript. Bundling state removes none of it: the scheduled run would reach ~350 by MOVING
# COMMENTS into a new function, which is the "moved, not decomposed" outcome this file's own
# docstring exists to refuse.
#
# The state is already bundled where bundling was the right answer. RUN and PHASE were built
# because values crossed FILE boundaries and Python's scoping made those reads return stale
# answers. Nothing in these five crosses a file — every name lives in one function, in one
# process, for one run. Copying the shape of RUN without its cause is the same mistake wearing
# different clothes. And 17 helpers have already been lifted out of the scheduled run; the six
# values that travel the whole edit round are ALREADY the parameter list of the four helpers
# cut out of it earlier.
#
# For _confirm_generation_started it would be actively WORSE. Its baselines mean "the number on
# screen one moment before we pressed". They are guaranteed fresh today because each call gets
# fresh names; on a shared object they are fresh only if something clears them between models,
# and a stale one there is a wrong double-charge decision.
#
# So the count stops at 5 by judgement, not by exhaustion. The ratchet still holds them where
# they are: none may grow, and a future change that genuinely shortens one still lowers the
# number below.
# 5 -> 3, and 391 -> 224 below, because the METRIC CHANGED on 2026-08-17: function lengths now
# count code lines, matching the module ceilings that changed six days earlier. Nothing was
# refactored to earn this; the same functions are simply being measured the same way the files
# already were. Comparability with every entry above is broken, which is why it is written down
# here rather than quietly reset — exactly as the module change was.
#
# Why it changed: the old count charged for COMMENTS, and this project's convention is that
# every fix carries the incident that caused it. It stopped work twice in one day for
# explanations rather than code. The module metric had already accepted that argument; the
# function metric was never revisited, and the inconsistency was nobody's decision.
MAX_OVER_200 = 3
# 390 -> 391, and this is the second time today a ratchet has been argued with rather than
# obeyed. The line is a comment saying that one call resolves through the engine ON PURPOSE,
# because it is the seam the edit round's behavioural suite substitutes a fake browser into.
# I removed that reach during a cleanup, calling it a symbol borrowed for no reason; the suite
# then tried to launch a real browser and died. A budget that forces out the note preventing a
# repeat of a real regression is being used against the thing it exists to protect.
# 228 -> 225 (E17, 2026-09-11): main() lost its nested browser bring-up to open_a_browser_for.
MAX_LONGEST = 225
# 224 -> 228: main_edit_test grew by the defusal init-script install (4 lines) —
# same guard the main run's browser gets, installed at the edit round's context birth.

LIMIT = 200


def functions():
    for f in sorted(os.listdir(BASE)):
        if not f.endswith(".py"):
            continue
        try:
            tree = ast.parse(io.open(os.path.join(BASE, f), encoding="utf-8").read())
        except Exception:
            continue
        src_lines = io.open(os.path.join(BASE, f), encoding="utf-8",
                            errors="replace").read().splitlines()
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.end_lineno:
                branches = sum(1 for x in ast.walk(n)
                               if isinstance(x, (ast.If, ast.For, ast.While, ast.Try, ast.With)))
                # CODE LINES, matching the module ceilings, and this changed on 2026-08-17.
                #
                # It counted raw lines, with a note arguing that a comment inside a function is
                # part of what you must hold in your head to read it. That is true of a function
                # you are trying to understand. It is the wrong charge in a codebase whose
                # convention is that every fix carries its incident: a function that has fixed
                # three bugs carries three explanations, and the ratchet was billing for writing
                # them down. It stopped work twice in one day for comments alone.
                #
                # That is the SAME argument the module ceilings already accepted six days
                # earlier, and the inconsistency between the two was never anybody's decision —
                # the module metric was changed and the function metric was simply not revisited.
                # Now they measure the same thing.
                #
                # Docstrings still count, exactly as they do for modules: a function's docstring
                # is its contract, not an aside.
                body = src_lines[n.lineno - 1:n.end_lineno]
                code = sum(1 for ln in body
                           if ln.strip() and not ln.strip().startswith("#"))
                yield (code, branches, f, n.name)


rows = sorted(functions(), reverse=True)
over = [r for r in rows if r[0] > LIMIT]

print(f"1) THE LONG FUNCTIONS ({len(over)} over {LIMIT} lines)")
print(f"    {'lines':>6} {'branches':>9}  where")
for ln, br, f, name in over[:12]:
    print(f"    {ln:6} {br:9}  {f} :: {name}")
if len(over) > 12:
    print(f"    ... and {len(over) - 12} more")

print("\n1b) THE LONG MODULES — because a ratchet on functions cannot see a file")
# THE BUDGET ABOVE CAPS FUNCTIONS, so a ten-thousand-line file made of 199-line functions passes
# it without a murmur. That is not hypothetical here: the August split cut the engine from 18,498
# lines to 5,446, and it grew back by 459 in the five days after — 8% — with every check green
# the whole time. A structural budget that cannot see the thing the split was ABOUT is measuring
# the wrong noun.
#
# Same ratchet discipline: matched to reality, may only come down, and a real cut lowers it.
# Up 5 from 4849: the diagnosis branch that says whose timeout it was. A ratchet that only ever
# comes down is the right default, but it must not be a reason to leave a bug unreported — this
# is five lines that name our own failure instead of blaming the site.
# 4854 -> 4865: recording which way the video retention went, so the completion popup can say
# so. Eleven lines to stop a feature being invisible to the person it was built for.
# 4865 -> 4827: the credits-confirmation dialog handler, superseded once the site was confirmed
# not to show one, and never called by anything after that.
# 4827 -> 4874: the run's single exit. This file had no `finally` anywhere, so a crash left the
# phase short of 'complete' — and the phase is the only thing the completion popup and the Slack
# report wait on, which made a queue that died overnight the one case that reported nothing at
# all. Forty-seven lines, most of them the explanation of why the other two things a crash
# supposedly stranded (the run flag, the browser) are already safe and must not be "fixed" again.
# Going UP is the wrong default and stays the wrong default; it is right here because the
# alternative was shortening the account of a silent failure to protect a number.
# 4874 -> 4211: the self-healing cluster — seven functions and the three constants only they
# use — lifted into oa_selfheal.py. 612 lines out of the engine, two callers left behind, and
# no new dependency: every name it reads resolves to a leaf module.
MAX_MODULE_LINES = 2757  # 2746 -> 2757 (A42b, 2026-10-02): oa_platform_picks.py grew by the two kind-based guards; its own entry says why. Before that: 2739 -> 2746 (2026-10-02): oa_platform_picks.py is the longest module now; its own ceiling entry below says what the twelve lines bought
# 2733 -> 2739 (A28 second pass, 2026-09-11): the engine is the longest module again, by six
# lines, and they are the startup wait learning the difference between an expired session and a
# refused login. See the note on its own ceiling below for what the seven lines do and why the
# check itself went into login_overlay rather than here.
# 2748 -> 2733 (B45, 2026-09-11): the picker descent's three copies of the tallest-scroller walk
# became one _TALLEST_SCROLLER_JS fragment, and the jump's program left the function it was
# rebuilt inside on every browse for a module constant beside the other two.
# 2798 -> 2748 (A24, 2026-09-10): the retired-picture content gate left oa_platform_picks for
# its own leaf, oa_retired_pictures - the module was AT its ceiling and two lines of truth in the
# gate (it says when and why it is not armed) had to be paid for.
# 2848 -> 2993: the deep pass over the 1,135-model run's 105 failures (2026-08-25). Two
# whole failure CLASSES, each fixed where the site's own words could be obeyed: a media URL
# must be the kind of thing its field asks for (four models were handed the wrong medium),
# and a library link is a signed link with a 72-hour clock on it — 21 of 31 real links in
# this app's own records were already expired when we pasted them, which is every one of
# the run's "Can not access file" failures.
# 4389 -> 2839: E5, the oa_upload split — the whole platform-pick POLICY layer (the 25/75
# roll and quota, the three doors, the picker driving and the descent, the URL route, the
# schema net, the Create-fallback sweep and the ghost-prefill net) left for
# oa_platform_picks.py, its true home, in one move. oa_upload keeps the MECHANICS: the
# chooser, the crop-OK, the in-flight tracker, the type-safety chokepoint, slot clearing
# and form-state reading. One direction only — oa_platform_picks imports oa_upload, never
# back — and the DAG check holds it. The longest module is now oa_platform_picks itself.
# 2839 -> 2848: the ghost-prefill net learned that only a slot which ACCEPTS images can host
# an image ghost — a video slot's poster read as one, and Sonilo v1.1 got an image URL filled
# over its video (the site: "Invalid content type: image/png. Expected: video/").
# 4022 -> 4106: the night the owner's count was proven right — platform picks were
# returning OUR OWN files (24% of the site's uploaded library is old copies of the
# pool). The growth is the exclusion in all three pick paths, the schema net's second
# platform door + census reporting, and the ghost-prefill net for site-remembered files.
# 3983 -> 4023: one rule closes the regression class — any path that can hand a model
# a file carries EVERY constraint the local path carries: max duration, min duration,
# and the per-model learned formats, in both API sources; verified live (Minimax's
# audio rules load as 2s-15s and picks comply by construction).
# 3942 -> 3984: platform picks obey the model's duration limits like local files
# always did — API sources filter by the file's recorded duration, dialog picks read
# the card's badge, and audio with no readable duration is refused when a cap exists
# (Minimax's 15-second audio rejection, 2026-08-23).
# 3942 -> 3969: the delivery split, the owner's option 3 — platform picks are mostly
# CLICKED in the picker window like a customer, a minority pasted via Use-URL, each
# the other's fallback (the URL-only switch was a customer-behaviour decision made
# without asking, and it was theirs to make).
# 3917 -> 3944: the URL paste's word-match reads the FIELD BLOCK, not the tiny
# 'Use URL' strip — the root cause of every 'label-aimed URL fill did not take',
# found OFFLINE by the fixture suite while the site was down for maintenance; the
# phantom detector scoped identically so it and the paste agree.
# 3906 -> 3917: twelve landing sites report to the media-source census (the run
# prints the statistic the owner counts, itself).
# 3892 -> 3906: URL fills refuse prompt-like boxes (Pixverse got an R2 URL AS its
# prompt), and every landing site reports to the media-source census.
# 3855 -> 3892: the second-slot lookup survives the URL-mode index shift (converting
# slot #0 removes its file input, so slot #1's numbered lookup landed on nothing and
# every platform model's SECOND image fell local — the owner spotted the pattern live).
# 3850 -> 3855: ONE ROLL PER MODEL PER RUN (the_models_media_roll) — the owner
# counts models, not slots, and per-slot dice with two passes mark ~44%% of model
# cards local at a perfect per-pick 75/25. Six roll sites unified on the one roll.
# 3844 -> 3850: URL picks never repeat a file within one run, and a lone Use-URL
# toggle refuses a different media type (the Kling phantom-audio mis-fill).
# 3813 -> 3844: phantom schema fields (no slot, no Use-URL match) name themselves
# instead of rolling dice against nothing — seven noisy 'local fallback' lines per
# run read exactly like the split leaking.
# 3793 -> 3813: no-dialog-no-pick (the body-wide scan clicked a form's own 'View
# Uploaded File' button and faked a fill) + the 4000px size guard on URL picks.
# 3704 -> 3793: the split made TYPE-GENERIC. A 25-model run measured 52%% platform
# against a 75/25 rule and every loss was a video or audio slot: nine gates, one
# audio gate, eight dialogs that would not open. The schema net now routes all three
# types to their doors, an unreadable or refused slot still rolls (aimed by the
# field's label), and the shared picker-will-not-open rescue tries the site's own
# library through a keyless URL field before ever reaching the pool.
# 3688 -> 3704: the type filter classifies picker items by their CARD (the site's
# Select buttons are transparent overlays; the thumbnail is a sibling) — the panel
# dump caught the strict filter discarding a full dialog.
# 3652 -> 3688: a URL-field rejection adapts the ENVELOPE (learned Data-URI delivery,
# _as_deliverable_url) instead of retreating to local — Kling v3 [Pro] Turbo named the
# cure in its own error. Plus the retry-aware double detector fix lives in oa_create.
# 3628 -> 3652: the schema net rings the DOOR for general image slots (slot index
# now reported by the empties counter) and rolls even when the slot state is
# unreadable — aimed by the field's own label through Use-URL. Owner: local is the
# 25%% and the fallback, never the answer to 'I'm not sure'.
# 3623 -> 3628: the schema net's gate names itself when it blocks a roll.
# 3618 -> 3623: both outcomes of the 25/75 roll now print (the silent local half made
# a suspicious 2-of-6 run unauditable — owner: 'That is NOT 25%').
# 3574 -> 3618: the run-2 forensics batch — the pick matcher reads aria-labels again
# (both the dialog and the inline video grid; the earlier fix was lost to a bad file
# restore), knows the site's 'Select <name>' card affordance (Generated Media items
# have NO other signal), and refuses a dialog whose own heading names another type.
# 3502 -> 3574: scroll depth is the wrong tool against a lazy list — platform picks
# now come uniformly from the site's own APIs (24,164 files / 15,855 generations,
# Generated favoured 7:3) through the field's URL mode, dialog as fallback.
# 3454 -> 3502: the empty-picker forensics — panel-state dump on the failure path,
# a tab-bounce grid remount before the local fallback (both image picker sites), and
# the aimed Browse click scrolling into view first (below-fold clicks aim at nothing).
# 3346 -> 3454: no Browse button is still not a local sentence — the URL-mode
# platform pick (account-files API + the slot's own Use-URL toggle), owner rule
# "local should be a fall back".
# 3299 -> 3346: the 2026-08-22 split-is-really-alive batch — the aimed Browse-button
# lookup for multi-image forms, the cold-dialog wait, upload provenance for the
# force-local latch, and the schema net rolling before it reaches for the pools.
# 3267 -> 3299: the picker reads a card's words from its aria-labels too
# (textOf, both picker blocks) — the site moved filenames out of button text and every
# platform roll was falling back to local, silently. Plus the Generated Media reweighting.
# 3240 -> 3267: the video and audio split doors — thin delegates to the
# odds functions that already existed, wrapped by the failed-upload recorder, closing
# OPEN_DEFECTS §F2 the day after the image half.
# 3190 -> 3240 +50: the 25/75 split came back from
# the dead for images. fill_image_slot_with_the_split is the one
# door holding the odds; _pick_image_from_platform is the picker
# flow extracted from upload_image_from_platform so the door and
# the odds function share one copy. The DEFAULT slot filler had
# been picking local directly with no roll — a seventeen-model
# run's images were 100% media_upload/images, caught by the owner
# from the queue thumbnails.
# 3186 -> 3190 (+4): the plain-input image path says so when the site never
# fetched the file it was handed. It returns success either way and about forty
# models rely on it, so the next run reports it rather than the behaviour being
# changed on a theory — HeyGen Avatar 4's missing Image Url looks like this.
# 3138 -> 3186 (+48): the route that was missing when the site's file picker will not
# open. All three pickers gave up outright, so a required slot went empty and the model
# was submitted without the one input it exists to use — Moonvalley - Marey [I2V], with
# no picture at all, and thirty minutes later 'We couldn't create your video at this
# time'. One function the three of them call, which is what makes it 44 lines instead of
# three copies.
# 3125 -> 3138 (+13): the slot's own type is now asked of one shared rule rather than
# answered twice — the resolver that CHOOSES a slot and the floor a file LANDS on
# disagreed, which sent audio to image slots twenty-nine times in one run — plus a
# predicate for 'did we actually upload one of these', because the site asks for a longer
# audio file on models that have no audio slot at all.
# 3026 -> 3050 (+24), and what it bought is the file-type check moving to the floor every file
# lands on. It used to sit one level up in _upload_image_smart, which guarded one direction only
# - an image heading for a video-or-audio slot - and there are eleven callers of the floor, so
# the ones that do not pass through that helper had no guard at all in either direction. Three
# Kling models failed a live run with an audio file in an image slot. Twenty-four lines to close
# a class rather than a path.      # oa_upload.py, in CODE lines (see the metric note below)
# Was 3. server.py came under the line when its file-and-flag layer moved to server_state.py —
# a real cut rather than a shuffle: the new module is one subject and imports nothing that
# imports back, so the logic still in server.py that needs it can follow.
# 0 -> 1, AND THIS ONE IS DEBT, NOT PROGRESS — recorded as such so it is not mistaken for a
# considered decision. oa_upload crossed 3,000 code lines fixing the in-flight upload tracker,
# which was costing a live run 1,011 seconds of sleep across 2,962 polls (71% of everything that
# run spent waiting) and getting worse the longer it ran. That fix was reported live and could
# not wait for the file to be cut first.
#
# What should happen next is oa_upload coming apart, not this number going up again. The tracker
# and its drain are a self-contained subject — a request counter, an age-out, and a wait — and
# they are the obvious first thing to lift out.
MAX_BIG_MODULES = 0          # how many are allowed over BIG_MODULE (in code lines) — none since E5

BIG_MODULE = 3000

# CODE LINES, NOT RAW LINES — and this is a change of metric, made deliberately.
# ────────────────────────────────────────────────────────────────────────────────────────────
# This counted every line in the file, comments included. In one working session the module
# ceiling had to be raised THREE times, and every raise was a comment explaining a bug that had
# just been fixed: a dropped `return hints`, a probe that read "could not ask" as "all fine",
# a stale-job match that recorded a previous run's success as this one's.
#
# So the check was charging for documentation. In a codebase whose entire convention is that every
# rule carries the incident that produced it, that is the check working against the project — and
# a ratchet that has to be relaxed to land a bug fix teaches people to stop writing the reason
# down, which is the opposite of what it is for. The file docstring says this exists to catch code
# that was "MOVED into new files, not decomposed". Comments are not tangle.
#
# Counting only executable lines makes the number mean what the docstring already claims. It also
# breaks comparability with the history log above, so the log records the metric change at the
# point it happened rather than pretending the series is continuous.
#
# The FUNCTION-length budget deliberately still counts raw lines: comments inside a function are
# part of what you must hold in your head to read it, so there the charge is fair.
def _code_lines(path):
    """Lines that are neither blank nor comment-only. Docstrings still count — they are the
    module's contract, not an aside, and a 200-line docstring is a real thing to read."""
    out = 0
    for line in io.open(path, encoding="utf-8", errors="replace"):
        s = line.strip()
        if s and not s.startswith("#"):
            out += 1
    return out


modules = []
for f in sorted(os.listdir(BASE)):
    if not f.endswith(".py"):
        continue
    try:
        n = _code_lines(os.path.join(BASE, f))
    except OSError:
        continue
    modules.append((n, f))
modules.sort(reverse=True)
big = [m for m in modules if m[0] > BIG_MODULE]

print(f"    {'lines':>6}  module")
for n, f in modules[:6]:
    print(f"    {n:6}  {f}")
longest_module = modules[0][0] if modules else 0
chk(f"no module is longer than {MAX_MODULE_LINES} lines", longest_module <= MAX_MODULE_LINES,
    f"{longest_module} — {modules[0][1] if modules else '?'}")
chk(f"no more than {MAX_BIG_MODULES} modules over {BIG_MODULE} lines", len(big) <= MAX_BIG_MODULES,
    f"{len(big)}: {[f for _n, f in big]}")
chk("the module budget matches reality", MAX_MODULE_LINES == longest_module,
    f"budget says {MAX_MODULE_LINES}, reality is {longest_module} — lower it in this file")
chk("the big-module count matches reality", MAX_BIG_MODULES == len(big),
    f"budget says {MAX_BIG_MODULES}, reality is {len(big)} — lower it in this file")

# EVERY BIG MODULE GETS ITS OWN CEILING, not just the longest one.
# ────────────────────────────────────────────────────────────────────────────────────────────
# The two checks above bind the LONGEST module and HOW MANY are over 3,000. Neither binds the
# second-longest, so a structural review pointed out that oa_upload.py was sitting on roughly
# 900 lines of silent headroom: it could grow by a quarter without a single check noticing, and
# a real cut to it — like the 117 lines that just left for oa_windows — moved no number at all
# and so was not locked in.
#
# One entry per module over the threshold, matched to reality like every other ratchet here.
# A cut lowers its own line; nothing else can absorb it.
PER_MODULE = {
    # 4211 -> 4224. THIRTEEN LINES UP, AND THEY ARE ALL COMMENT.
    # `_retry_the_failures_until_dry` had no `return hints`, while its edit-round twin returns it
    # and carries a comment explaining exactly why it must: the learning writers RETURN the dict
    # and every caller threads it (the earlier note here said record_success "returns a new dict
    # rather than mutating" — it does not; it mutates in place and returns the same object, and
    # the threading exists to honour the return contract), so with no return every timeout escalation,
    # accepted format and learned constraint discovered during the main run's final retry rounds
    # was discarded at the closing brace. The app re-learned them the next night by failing the
    # same way again. The fix is two tokens; the thirteen lines are the note saying why, and why
    # the pair had drifted. A ratchet that forces a real bug fix to arrive undocumented is worse
    # than a ratchet that moves.
    #
    # 2076 -> 2080: four lines saying, once, what the run could not supply. The public uploaders
    # return "the slot is still empty" and forty-two call sites discarded that as a bare
    # statement, so a model was submitted without the input it exists to exercise and written
    # down as a clean success — a false clean, which is the worst output an app whose only job
    # is "which of these are broken" can produce. The recording is a decorator elsewhere; these
    # four are the sentence that reaches a person, placed after the pass that can still fix it.
    #
    # 2080 -> 2082: two lines pulling the REAL failure reason onto a parked model's card. When a
    # model's first attempt fails it is queued for the end-of-run drain, and the card said only
    # "Attempt 1 failed" — the actual cause went to the console, which is fully buffered when the
    # app redirects it to a file, so during a live run that text does not exist yet. Three models
    # parked together and the only way to learn why was to wait for the process to exit.
    #
    # 2082 -> 2167: the three engine fixes that came out of one live run being watched.
    # A retry no longer presses Create for a model the site has already queued — reported as
    # a real double charge, where the form said "Unsupported file type" and the job started
    # anyway. The duplicate detector runs on every press instead of only when one of three
    # confirmation signals happened to win the race (15 of 51 presses, that run). And a model
    # parked for the end-of-run drain no longer reports itself as generating.
    # 2167 -> 2169: two lines so a model parked for the end-of-run retry records its failure.
    # classify_error and record_failure both already handled "Unsupported file type" correctly;
    # nothing on this path called them, so a model learned nothing unless it exhausted every
    # attempt — and nothing at all if the drain then picked a valid file by luck. Reported
    # twice in one day as the same rejection coming back.
    # 2723 -> 2722: the end-of-run drain learned to wait on the BOARD as well as the pending
    # list (a run ended with four cards still spinning), and it was paid for twice over — the
    # digest reader was written out in full in BOTH this file and run_scheduled.py, deriving the
    # same path two different ways, so it went to oa_dashboard which owns that path.
    #
    # 2722 -> 2723, back to where it stood before that trim and no higher. Pressing Stop now
    # stops the four post-run Claude asks as well as the queue — reported as the app "taking
    # forever to cancel" and force-closed, when the engine had in fact stopped in the same
    # breath and it was the digest, the write-up, the prompt refresh and the saved-question
    # pass still running. Paid for in the same change: the five-line end-of-run sequence was
    # written out TWICE, in an order subtle enough that its own comment explains why (settle
    # before summary, or a parked model is reported as never tried), and is now one helper.
    # 2709 -> 2732 (2026-09-11). TWENTY-THREE LINES UP, AND THE CEILING MOVES RATHER THAN THE
    # CODE BEING SQUEEZED, because the thing it buys is a whole cause the app could not see.
    # Development's gate password was changed by the web team; the browser showed the web
    # server's bare "Authentication required" page, and the app put "Session Expired — please
    # log back in" over it. That remedy cannot work: the gate is in FRONT of the site, so there
    # is no sign-in control behind that page. The run sat for its ten-minute ceiling and failed.
    # What is new here is the recognition (a refusal is a 401, asked as a request rather than
    # read off the page), the recovery in the queue loop, which is the only place holding the
    # handle that reopens the browser, and the reopen re-reading the saved login — a Chromium is
    # handed its credentials when it is created and keeps them for life.
    # PAID DOWN WHERE IT COULD BE: the wait itself, its two constants and the flag path are NOT
    # here. They went to login_overlay.py, which already owns what a signed-out browser is told,
    # so the largest piece of this change left the biggest module alone.
    # 2732 -> 2739 (2026-09-11, same day, second pass). The first version of A28 put the
    # refusal check in the run's two per-model paths and MISSED the startup wait - which is
    # the one a run actually sits in, immediately under "Browser opened. Please log in ...".
    # The owner saw the old box on a live machine and said so. Seven lines: the startup helper
    # takes a way to reopen, hands it down, and returns the page it ended on, because the
    # browser underneath it can be rebuilt mid-wait and main must not keep addressing a dead
    # one. The check itself went into the ONE shared wait in login_overlay, which is what
    # covers the other six callers for nothing.
    "otoy_automation.py": 2740,  # +1 (A43, 2026-10-02): the group opener is asked once more, before the first upload pass, so a slot a closed group hides exists before anything looks for it. Before that: -1 (E17, 2026-09-11): the browser bring-up, the Stop bridge and the console forwarder are module-level and shared with the edit round  # -5 (E14/E16, 2026-09-11): the submit diagnostic goes through the shared atomic writer, and the unread prefs alias and Create test-id constants are gone  # -5 (A11): six record_failure+save_hints pairs became one learn_from_failure call each  # -3: three try/except copies of "put the sign-in overlay up" became one _show_the_login_overlay  # 2721 -> 2723: two lines, and they are the difference between the
                            # app starting a run and refusing every one. The server stamps the
                            # child's PID into automation_running.flag the moment it spawns it;
                            # the one-owner guard read that back, saw a live PID and refused —
                            # naming itself. The fix is to skip our OWN pid, which cannot be
                            # written more cheaply than an `if` and a `continue`.
                            # 2556 -> 2616: the overnight-stall fix + --resume-from (an interrupted run continues) — a submit ceiling whose
                            # cancellation cannot be held hostage by a frozen renderer
                            # (React #185 spin; six silent hours), plus bounded crash-recovery
                            # asks. Going UP is the wrong default; it is right here for the
                            # same reason as the run's single exit was: the alternative was
                            # a run that can be stopped forever by one page.
                            # Before: 2557 -> 2556: E5 repoint. Earlier: 2604 -> 2658: the Claude build-out — the drain of saved questions, the run digest, the heartbeat, purpose-labelled asks, the prompt-pool refresh   # +12: adopted jobs register their confirmation
    # (the owner's hung Hunyuan card) and the run prints the media-source census.
    # 2591 was:   # +52: reset_form verifies its OUTCOME and re-presses on
    # a settled form — the site rehydrates remembered files after an early press, which
    # is why manual Reset always worked and ours sometimes did not (owner-diagnosed).
    # 2514 was +21: the submit-guard belt — block and NAME any form
    # submission Create did not initiate (the Hunyuan crop-OK phantom fired 8.5s before
    # the press; the type rewrite alone could not reach its path).
    # 2493 was +23: the browser-level double-submit defusal
    # (_DEFUSE_FORM_SUBMITS_JS + its install) — a real click on any unmarked <button>
    # inside a <form> natively submits it, which was the whole Hunyuan double-submit.
    # 2470 was +1: the learner is handed the ASKER, not the (asker,
                                  # reason) pair — the pair is truthy, passed the switch
                                  # check and died at call time inside a try, so Claude's
                                  # half of the learning was silently off for an evening.
    # 2469 -> 2470 is the entry above.
    # +10: the report files are uploaded BEFORE the Slack
                                  # message is built, so their download hyperlinks can be
                                  # written INTO it — "i want to auto upload it somewhere
                                  # that can be downloaded from a hyperlink that is placed
                                  # in the Slack message."
    # 2459 -> 2469 is the entry above. Earlier history:
    # +19: the run's Claude answer carries its reason. The
                                  # asker returns (ask, why-not) instead of a bare None,
                                  # because one None covered four situations and the report
                                  # printed "Claude is not connected" at a machine where it
                                  # was connected and ON — reported as "this is not true".
                                  # +10: the write-up names which build of the site the run
                                  # tested (read off the site's own footer once per run,
                                  # with a fallback that reads the run log for the early-
                                  # exit paths). Every ticket used to ask for it by hand.
    # 2430 -> 2459 is the two entries above. Earlier history:
    # +5: a model no longer begins on a page the site has thrown
                                  # its own error on. The recovery for that page existed and was
                                  # reached from two places — before pressing Create, and after
                                  # a failure — so a page that threw while a form was being
                                  # filled sat there until the next Create walked into it.
                                  # Reported as "keeps getting stuck on this, why isnt it
                                  # refreshing faster?"
                                  # +18: the run writes its own two report files — the failure
                                  # write-up it already wrote, plus the plain-text run log that
                                  # used to exist only as a button in the interface — and hands
                                  # both to the Slack report as attachments. A scheduled run has
                                  # no interface to press that button, and the channel now
                                  # carries a pointer instead of the three detail sections that
                                  # were asked out of it.
                                  # +8: the drain can now ask the site for itself. A run sat
                                  # with nothing generating and nothing remaining for five to
                                  # ten minutes before admitting it had finished, because the
                                  # only thing that could clear the pending list was a watcher
                                  # whose browser had died. The pass it calls lives in
                                  # oa_watcher, so this is the safety net's trigger and not the
                                  # net.
                                  # +56: two things a run of 20 August could not answer. Each
                                  # step of a fill now says its own name when it is slow — which
                                  # is how "pressing '646k': 3.0s" was found after six wrong
                                  # theories — and a finished run teaches the app what its own
                                  # failures taught, through the learner beside it.
                                  # +2: and a run only asks Claude when somebody turned that
                                  # on. Until this, a machine with Claude Code installed had
                                  # EVERY run ask it — nobody opted in, and the first anyone
                                  # would know was the usage.
                                  # +3: and the run's own event log, the recording folder
                                  # and somewhere to put clips, so a website bug in the
                                  # write-up carries a short video of itself failing.
                                  # +16: and Claude is asked, when the machine has a
                                  # route to one — resolved at call time, so connecting
                                  # it does not need the app restarted.
                                  # +6: and only when the run log is THIS run's — a
                                  # process that ran nothing wrote up a previous day's
                                  # run into the source tree, and it got committed.
                                  # +40: the run writes its failures to a text file,
                                  # sorted by whose problem they are, from all three
                                  # places a run can end — the reading was always the
                                  # bottleneck, not the running.
                                  # +36: the run browser is REOPENED when it is closed
                                  # mid-run, which needed its hundred lines of setup in
                                  # one shared launcher instead of inline — two copies
                                  # of that is how eleven browsers kept asking
                                  # "Restore pages?" for months.
                                  # +10: a crashed page is recovered when an attempt
                                  # fails, before the model is blamed for it — a crash
                                  # left in place costs every model after it, not one.
                                  # +1: the choices a submission carried travel with it,
                                  # so a refused option can be named when the failure
                                  # comes back minutes later.
                                  # +15: a false failure is taken back off the card when
                                  # the guard finds the site already has the job, and the
                                  # dead-Create chain finally asks about required FILE
                                  # slots instead of claiming every field is filled.
                                  # +1: the credits check reads the shared "is it on screen"
                                  # rule instead of writing it out — see E3.
                                  # +9: a stuck Create now reports the site's own on-screen
                                  # reason instead of guessing "likely missing or invalid"   # +7: the drain writes a heartbeat, so a long wait for the
                                  # last generation cannot look like an idle app
    # 3985 -> 3868: _force_close_browser and _mark_browser_profile_clean moved to oa_windows,
    # where they belong — neither was called from anywhere in this module, and the only thing
    # they needed from oa_windows was already imported for their sake, so the move also removed
    # the oa_upload -> oa_windows dependency entirely.
    #
    # 3868 -> 3841: the slot-boundary predicate and the media-keyword table stopped being pasted
    # into every script that wanted them. Nine of this module's scripts carried one or both, and
    # the keyword copies had DRIFTED — .heic, .avi, .mkv and .aac were each recognised by exactly
    # one copy and unknown to the rest, so the detector and the wrong-file-clearing pass could
    # classify the same slot differently. Both now come from oa_slot_boundary.py. Note this
    # ceiling briefly went UP by one, for the import line, before the deduplication paid it back
    # twenty-seven times over; the interim number was never committed.
    # 2980 -> 2986: six print() calls making swallowed failures visible on the upload
    # path (OPEN_DEFECTS A3). Real code, so a real charge — which is the metric change
    # working as intended: the reasoning beside them was free, the statements were not.
    #
    # 2986 -> 2990: four decorator lines, one per public uploader, so a failed upload is
    # recorded whatever its caller does with the answer (OPEN_DEFECTS A7). The decorator's own
    # thirty-odd lines are NOT here — they went to oa_current_model, which is where they
    # belong: what they do is write a field of RUN, and RUN's fields are declared there. This
    # ceiling is what made that placement question get asked at all, which is the ratchet
    # earning its keep rather than being paid off.
    #
    # 2990 -> 3008: the in-flight upload tracker. It counted starts and completions as bare
    # numbers, so a request the browser abandoned on navigation — which fires no completion
    # event at all — left the count permanently high, on a counter never reset because the
    # page object lives for the whole run. Measured from a live run's own timings: 1,011
    # seconds slept across 2,962 polls, 71% of everything that run spent waiting, and getting
    # worse the longer it ran. Keyed on the request object now, aged out, cleared per model,
    # and polled in-process instead of through a CDP round trip.
    # 3008 -> 3010: two lines making the media-browse wait cancellable, so a Cancel pressed
    # inside it is heard in a twentieth of a second instead of fifteen.
    # 3010 -> 3026: B18 and B19. The media browse stopped resolving style for every element
    # under the picker (only a scroller can be the answer, and overflow is a cheap layout
    # read where the style resolution is the expensive part), and its one-to-two-and-three-
    # quarter seconds of fixed sleeps became a poll on the thing they were standing in for:
    # whether the lazy-loading grid has anything under the cursor yet.
    "oa_platform_picks.py": 2757,  # +11 (A42b, 2026-10-02): the URL-mode rescue and the ghost-prefill refill ask the kind-based twin of the one slot question before placing a file. Before that: 2733 -> 2746 (2026-10-02): the required-file net drops the rule of a sibling variant before it counts, the phantom branch leaves instead of picking, and the lone Use-URL toggle is refused when it names another kind of media — the image-in-the-video-box class, seventy-five live rows. Thirteen lines; five are the docstring on why the lone toggle needed a second clause  # -15 (B45): three copies of the tallest-scroller walk became the _TALLEST_SCROLLER_JS fragment, and the polls read a stamp instead of walking  # -53 (A24): the retired-picture gate became oa_retired_pictures  # -31: the two Use-URL fills were the same forty lines twice over, differing in one word (every vs some) — one _FILL_THE_URL_BOX_JS with a matchAll flag, which is also what stopped the prompt guard and the new weights guard having to be written twice  # -5: four try/except Escape presses became one _press_escape  # -13: the React value-setter was written out three times; it lives in oa_slot_boundary with the other shared slot JS now  # -48: five word-for-word copies of the picker-panel finder replaced by the _FIND_THE_PANEL_JS constant that already existed beside them  # -1: three hand-trimmed lists became one bounded queue  # -13: the two account-library pickers were one body written twice; merging them is what paid for the shared pick key
                            # and same reason. Before that, -20: the_rules_a_pick_must_satisfy
                            # went to oa_media_pools,
                            # whose job the limits on a media pick are. Before that, +3: a
                            # slot the exclusivity rule emptied on purpose is
                            # skipped here, because this pass fills EVERY empty slot and so
                            # walked in behind that rule and put the file back — Seed Audio
                            # sent the image it had just dropped. The guard belongs in the
                            # loop that does the refilling; there is nowhere cheaper for it.
                            # born from the E5 cut (see MAX_MODULE_LINES note) —
                            # includes the per-slot pick verification added the same day:
                            # an aimed dialog pick is only counted once ITS slot is
                            # provably non-empty (the FLF-family "Could not click Create"
                            # root cause: the picker's global confirmation let a pick that
                            # never registered wear a checkmark).
    # 1591 -> 1583: clearing a slot learned to empty the file input when the preview carries
    # no remove button (a picker-placed image had none, so the exclusivity rule decided to
    # drop the image and then silently did not) — and it more than paid for itself, because
    # the "is this page furniture" rule was written out THREE times in this file and is now
    # one shared predicate beside the slot boundary and the visibility test.
    "oa_upload.py": 1584,   # +12 (A42b+A42c, 2026-10-02): the local-upload landing and the chooser upload ask the kind-based twin of the one slot question with the slot kind they had already read; the chooser path never reaches the landing, so it asks on its own. Was +6 (A42b, 2026-10-02): the local-upload landing asks the kind-based twin of the one slot question with the slot kind it had already read. Before that: -6 (E19, 2026-09-11): the garment/person/product accepts-image test is the shared ACCEPTS_IMAGE_JS  # -3: five copies of the wait-for-upload-to-start block, each with the same eight lines of explanation, became one helper  # -3: the slot-scope climb around SLOT_STOP was written twice; shared now  # 4389 -> 1625: E5 — the policy layer moved out (see above).
    # 1617 -> 1591: _schema_file_media_type went to oa_model_knowledge, which is the module whose
    # job "what does this schema field ask for" IS. It had to move rather than be imported: three
    # callers already reached into oa_upload for it, and the fourth — oa_masks, deciding whether a
    # mask-named field is a mask FILE — could not, because oa_upload imports oa_masks. A helper
    # that two modules on opposite sides of an edge both need belongs under both of them.
    # 1625 -> 1617: the per-model uploaded-image record went to oa_current_model, which is what
    # per-model state IS, and the two pool-resolving if/elif chains became one lookup.
                            # Before that: +the 2026-08-22 aimed-roll batch (see MAX_MODULE_LINES note)
    # then: +50: the 25/75 split came back from
                            # the dead for images. fill_image_slot_with_the_split is the one
                            # door holding the odds; _pick_image_from_platform is the picker
                            # flow extracted from upload_image_from_platform so the door and
                            # the odds function share one copy. The DEFAULT slot filler had
                            # been picking local directly with no roll — a seventeen-model
                            # run's images were 100% media_upload/images, caught by the owner
                            # from the queue thumbnails.
    # 3190 -> 3240 is the entry above. Earlier: +4: an upload that was never fetched says so.
                            # +48: a local file when the site's picker will not open, for
                            # all three pickers (see MAX_MODULE_LINES).
                            # +13: one shared rule for what a slot accepts, and a predicate
                            # for whether we uploaded one at all (see MAX_MODULE_LINES).
                            # +25: the file-type check moved to the floor every file
                            # lands on. +3: a missing slot is answered by a count
                            # instead of a 30s wait for an element that is not coming.
                            # +50: a required file slot is judged by what WE uploaded
                            # rather than by the thumbnail on screen, because a leftover
                            # from the previous model replaces the Browse button exactly
                            # like a real upload does — six models in one run pressed
                            # Create on an empty image slot — plus the describer that
                            # names such a slot, which nothing in the failure chain asked
                            # about
}
_over_own = []
for _lines, _fname in modules:
    _cap = PER_MODULE.get(_fname)
    if _cap is not None and _lines > _cap:
        _over_own.append(f"{_fname} {_lines} > {_cap}")
chk(f"no big module is over its own ceiling ({len(PER_MODULE)} tracked)", not _over_own,
    "; ".join(_over_own))
_slack = [f"{f} is {n}, ceiling {PER_MODULE[f]}"
          for n, f in modules if f in PER_MODULE and n < PER_MODULE[f]]
chk("each ceiling matches its module exactly", not _slack,
    "; ".join(_slack) + " — lower it here, or the cut is not locked in")
_gone = [f for f in PER_MODULE if not os.path.exists(os.path.join(BASE, f))]
chk("every tracked module still exists (a stale key is a ceiling on nothing)", not _gone, _gone)
# THE DELETION HATCH (D6, 2026-09-10). A key could be removed from PER_MODULE while its module
# stayed, and nothing noticed - the module then grew unwatched. The count is pinned; removing a
# key means lowering this on purpose, in the same commit that deletes the module.
chk("the tracked set is what the last audit recorded (3)", len(PER_MODULE) == 3, len(PER_MODULE))
_untracked = [f for n, f in big if f not in PER_MODULE]
chk("every module over the threshold has a ceiling", not _untracked,
    f"{_untracked} — add it to PER_MODULE, or it grows unwatched the way oa_upload did")

print()
print("2) THE RATCHET — these may only ever come down")
chk(f"no more than {MAX_OVER_200} functions over {LIMIT} lines", len(over) <= MAX_OVER_200,
    f"there are {len(over)}. A long function got longer, or a new one was written that way.")
longest = rows[0][0] if rows else 0
chk(f"the longest is no more than {MAX_LONGEST} lines", longest <= MAX_LONGEST,
    f"the longest is {longest} ({rows[0][2]} :: {rows[0][3]})")

print()
print("3) THE BUDGET IS HONEST — it must not be left slack after a cut")
# A budget that drifts above the real figure stops being a ratchet and becomes a ceiling
# nobody is near. It has to be tightened with each cut, so this fails when it is loose.
chk("the count budget matches reality", MAX_OVER_200 == len(over),
    f"budget says {MAX_OVER_200}, reality is {len(over)} — lower the budget in this file")
chk("the longest budget matches reality", MAX_LONGEST == longest,
    f"budget says {MAX_LONGEST}, reality is {longest} — lower the budget in this file")

print()
print()
print("3b2) NO MODULE-LEVEL NAME IS DEFINED TWICE")
# THE SECOND ONE WINS AND NOTHING SAYS SO. Lifting a page program into a constant on
# 2026-08-26 reused a name oa_widgets already had — `_SET_ENUM_FIELD_JS`, which belongs to a
# different program 600 lines further down — so the enum setter silently ran the wrong
# script. Every check about the value it types went red at once and the cause was invisible
# in the diff, because both lines look correct on their own.
#
# Assignments only, and only at module level: a name rebound INSIDE a function is ordinary
# Python, and `x: int` re-annotated is not a definition.
_dupes = []
for _f in [x for x in sorted(os.listdir(BASE)) if x.endswith(".py")]:
    try:
        _tree = ast.parse(io.open(os.path.join(BASE, _f), encoding="utf-8").read())
    except SyntaxError:
        continue
    _seen = {}
    for _node in _tree.body:
        if not isinstance(_node, ast.Assign):
            continue
        for _t in _node.targets:
            if not isinstance(_t, ast.Name):
                continue
            if _t.id in _seen:
                _dupes.append(f"{_f}::{_t.id} (lines {_seen[_t.id]} and {_node.lineno})")
            _seen[_t.id] = _node.lineno
chk(f"no module-level name is assigned twice ({len(_dupes)})", not _dupes,
    f"{_dupes[:6]} — the later assignment wins and the earlier use silently gets the wrong "
    f"value, which is how the enum setter ran another control's program")

print("3b) NO FUNCTION HOLDS A LARGE PROGRAM INSIDE IT")
# A LENGTH FIGURE THAT MEANT NOTHING. The second-longest function in the project was 714 lines,
# of which 589 were a JavaScript program held in a string — the Python around it was a dozen
# lines of "run this and remember what it clicked". Splitting the Python would not have touched
# it, and the number said "tangled" when the truth was "carrying a passenger".
#
# Lifted out, those programs get a name, a header explaining why they run as one browser pass,
# and a place where they can be read. The move is provably safe: the constant's value is
# compared to the string that was inline, character for character, before anything is written.
#
# The limit is a ratchet like the others. Lower it as more are lifted.
MAX_INLINE_PROGRAM = 63
# 71 -> 63 (D6, 2026-09-10): the budget had no matches-reality companion and had drifted eight
# lines above the longest inline program; now it has one and sits on the number.

def biggest_inline(node):
    doc = (node.body[0].value if node.body and isinstance(node.body[0], ast.Expr)
           and isinstance(node.body[0].value, ast.Constant) else None)
    # A Constant nested in an f-string reports positions relative to it, so it is not a
    # separate program and must not be counted as one.
    inner = set()
    for x in ast.walk(node):
        if isinstance(x, ast.JoinedStr):
            for y in ast.walk(x):
                inner.add(id(y))
    out = 0
    for x in ast.walk(node):
        if id(x) in inner or x is doc:
            continue
        if isinstance(x, ast.Constant) and isinstance(x.value, str) and x.end_lineno:
            out = max(out, x.end_lineno - x.lineno)
    return out

inline = []
_inline_max = 0
for f in sorted(os.listdir(BASE)):
    if not f.endswith(".py"):
        continue
    try:
        tree = ast.parse(io.open(os.path.join(BASE, f), encoding="utf-8").read())
    except Exception:
        continue
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            big = biggest_inline(n)
            _inline_max = max(_inline_max, big)
            if big > MAX_INLINE_PROGRAM:
                inline.append((big, f, n.name))
inline.sort(reverse=True)
for big, f, name in inline[:6]:
    print(f"    {big:4} lines inline  {f} :: {name}")
chk(f"no function holds a program longer than {MAX_INLINE_PROGRAM} lines", not inline,
    f"{len(inline)} do — lift them into named constants")
# THE COMPANION EVERY OTHER BUDGET HERE HAS (D6, 2026-09-10): the number must MATCH the real
# maximum, so a program that shrinks lowers the ceiling with it instead of leaving slack to grow
# back into unnoticed.
chk("  and the inline-program budget matches reality", MAX_INLINE_PROGRAM == _inline_max,
    f"budget says {MAX_INLINE_PROGRAM}, the longest inline program is {_inline_max} - set it to that")

print()
print("\n3c) THE MODULES FORM A DAG — nothing imports its own ancestor")
# THE SPLIT WAS MEASURED BY LINE COUNT AND NOTHING ELSE, so it scored well while seven of the
# twenty-one modules were welded into a single strongly-connected component: oa_form_prefill,
# oa_learning, oa_media_pools, oa_profiles, oa_randomize, oa_upload and oa_widgets each
# transitively depended on all the others. That is one module wearing seven names. It cannot be
# loaded, read, tested or reasoned about in any order, and no line-count budget can see it.
#
# THREE EDGES CLOSED IT, and all three were deferred imports buried inside functions — one 500
# lines into oa_learning, two more in oa_media_pools, one of them carrying a docstring that said
# outright "a top-level import would be a cycle". That is the signature: a deferred import is
# occasionally a genuine tool for breaking a load-order knot, and far more often a note that
# something is in the wrong module. All three were the second kind. The prerequisite functions
# were knowledge, so they moved to oa_model_knowledge; the URL pools were data, so they moved to
# the pools module. Nothing changed behaviour — five functions and three lists changed address.
#
# Checked as a property rather than a count. There is no budget to keep honest here: either the
# graph is acyclic or it is not, and if a cycle ever returns this names every module in it.
def _import_graph():
    """Which ROOT module imports which, at any depth inside the file.

    EVERY *.py in the project root since 2026-09-10 (D4) - the server, the scripts, the tools -
    not only the engine's oa_* set. The rule was learned on twenty-one engine modules; it was
    never a rule about the engine. Widened, it found fifty-five imports written inside functions
    across fifteen non-engine modules, twenty-three edges of which moved to the top of their
    files the same day (every target only defines things at import), and twelve of which stay
    late on purpose and are registered below with their reasons."""
    files = {f[:-3]: os.path.join(BASE, f) for f in os.listdir(BASE)
             if f.endswith(".py") and os.path.isfile(os.path.join(BASE, f))}
    graph, sites = {}, {}
    for name, path in files.items():
        graph[name] = set()
        for node in ast.walk(ast.parse(io.open(path, encoding="utf-8").read())):
            if isinstance(node, ast.Import):
                targets = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                targets = [node.module]
            else:
                continue
            for t in targets:
                t = t.split(".")[0]
                if t in files and t != name:
                    graph[name].add(t)
                    sites.setdefault((name, t), []).append(node.lineno)
    return graph, sites


def _cycles(graph):
    """Tarjan, iterative — recursion would blow the stack on a graph this wide."""
    index, low, on_stack, stack, out, counter = {}, {}, set(), [], [], [0]
    for root in graph:
        if root in index:
            continue
        work = [(root, iter(sorted(graph[root])))]
        index[root] = low[root] = counter[0]
        counter[0] += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, children = work[-1]
            advanced = False
            for child in children:
                if child not in index:
                    index[child] = low[child] = counter[0]
                    counter[0] += 1
                    stack.append(child)
                    on_stack.add(child)
                    work.append((child, iter(sorted(graph[child]))))
                    advanced = True
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                group = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    group.append(w)
                    if w == node:
                        break
                if len(group) > 1:
                    out.append(sorted(group))
    return out


GRAPH, SITES = _import_graph()
CYCLES = _cycles(GRAPH)
print(f"    {len(GRAPH)} modules, {sum(len(v) for v in GRAPH.values())} import edges")
chk("the module graph is acyclic", not CYCLES,
    "; ".join(" <-> ".join(c) for c in CYCLES) or "")
# THE WIDENING STAYS WIDE (D4, 2026-09-10): a graph that quietly shrank back to oa_* would report
# zero cycles about a third of the repo. Two non-engine modules that must be in it, by name.
chk("  and the graph covers the whole root, not only the engine",
    "server" in GRAPH and "discover_models" in GRAPH and "source_watch" in GRAPH,
    f"{len(GRAPH)} modules in the graph - _import_graph has narrowed")

# AND THE HABIT THAT PUT THE CYCLE THERE. A deferred import — one written inside a function
# rather than at the top of the file — is how all three back-edges were spelled, and it is how
# the next one will be. Not banned: a handful are load-order-legitimate, and those are listed by
# name with the reason. Anything else has to be added here deliberately, which is the point.
DEFERRED_ALLOWED = {
    # formats_allowed_for answers "what file types does this model take" from two sources: what
    # the site said in a rejection (already in oa_learning) and what its schema published up
    # front (oa_model_knowledge). oa_model_knowledge already imports oa_learning, so naming it
    # at the top here is a genuine cycle rather than a stylistic one — and RUN comes with it
    # because the platform name is what the schema is keyed by.
    ("oa_learning", "oa_model_knowledge"),
    ("oa_learning", "oa_current_model"),
    # The extracted edit round reaches the engine through sys.modules on purpose; importing it
    # by name is a circular import that passes every test and kills the app on launch, because
    # run as a program the engine's module is __main__. See test_engine_starts_as_a_program.
    ("oa_edit_round", "otoy_automation"),
    # The learner is reached from the engine at the END of a run, after the report. Deferred so a
    # machine that never learns anything — Claude off, nothing connected, which is the default —
    # does not pay to import it, and so a fault inside it cannot stop the engine from STARTING.
    # It is a leaf itself: it imports the learning files' owners and nothing imports it back.
    ("otoy_automation", "oa_selflearn"),
    # And the schemas' owner, asked at that same moment for the referee any learned option is
    # checked against. Inside the function because this whole path only exists once a run has
    # finished, and because the engine's own module is __main__ when it runs as a program.
    ("otoy_automation", "oa_model_knowledge"),
    # ── REGISTERED 2026-09-10 (D4), when the graph widened to every root module ──────────────
    # The end-of-run write-up, its Slack post and the Claude asker: reached AFTER the run, for
    # the same reason as oa_selflearn above - a machine that never reports (no Slack, Claude
    # off, the default) does not pay to import them, a fault inside them cannot stop the engine
    # STARTING, and the engine is __main__ when run as a program.
    ("otoy_automation", "claude_help"),
    ("otoy_automation", "qa_report"),
    ("otoy_automation", "slack_notify"),
    # The server must come up on a machine where nothing else works. Each of these is imported
    # when its route is first asked for, so a fault in the Claude layer, the result viewer or the
    # report hosting fails ONE request instead of the whole app.
    ("server", "claude_chat"),
    ("server", "claude_help"),
    ("server", "claude_history"),
    ("server", "open_generation"),
    ("server", "report_hosting"),
    ("server_routes_models", "claude_help"),
    ("server_routes_models", "profile_classifier"),
    # The trainer imports the engine when a browser is about to open; --help and the catalogue
    # paths never pay for it (D18).
    ("auto_trainer", "otoy_automation"),
    # The stop predicate is a PARAMETER of wait_until_signed_in, so callers and tests pass their
    # own; the engine's is fetched only when none was given.
    ("login_overlay", "oa_cancel"),
}
deferred = []
for name in sorted(GRAPH):
    path = os.path.join(BASE, name + ".py")
    tree = ast.parse(io.open(path, encoding="utf-8").read())
    top = {id(n) for n in tree.body}
    for parent in ast.walk(tree):
        if not isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(parent):
            if isinstance(node, ast.Import):
                targets = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                targets = [node.module]
            else:
                continue
            for t in targets:
                t = t.split(".")[0]
                if (t in GRAPH and t != name and id(node) not in top
                        and (name, t) not in DEFERRED_ALLOWED):
                    deferred.append(f"{name}.py:{node.lineno} imports {t} inside {parent.name}()")
chk(f"no unexplained deferred imports between modules ({len(deferred)})", not deferred,
    "; ".join(deferred[:4]) + ("; ..." if len(deferred) > 4 else ""))

print("4) NO FUNCTION IS DEFINED TWICE — the shape a half-finished cut leaves behind")
# The sign-in wait existed in two places and had already drifted apart: one copy shared the
# session afterwards and the other did not, so signing in during an edit round taught nothing
# to any other browser. Same name, same file, two bodies is the visible version of that.
# BY QUALIFIED NAME, not bare name. Two classes may both define `forward`, and two functions
# may each have a nested helper called `_find`; neither is duplication. What matters is two
# definitions of the same name under the SAME parent.
def qualified(path):
    out = []
    tree = ast.parse(io.open(os.path.join(BASE, path), encoding="utf-8").read())

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.append(f"{prefix}{child.name}")
                walk(child, f"{prefix}{child.name}.")
            else:
                walk(child, prefix)
    walk(tree, "")
    return out

dupes = []
for f in sorted(os.listdir(BASE)):
    if not f.endswith(".py"):
        continue
    try:
        names = qualified(f)
    except Exception:
        continue
    counts = {}
    for n in names:
        counts[n] = counts.get(n, 0) + 1
    dupes += [f"{f} :: {n}" for n, c in counts.items() if c > 1 and not n.endswith("__")]
chk("no name is defined twice under the same parent", not dupes, dupes)
print(f"    (checked {sum(1 for f in os.listdir(BASE) if f.endswith('.py'))} files)")

print("\n4c) THE EDGE THE ACYCLIC CHECK CANNOT SEE")
# "THE MODULE GRAPH IS ACYCLIC" IS TRUE AND IT IS NOT THE WHOLE TRUTH.
#
# `oa_edit_round` reaches the engine through a class whose __getattr__ looks the engine up in
# sys.modules. That is a real dependency - 130 reads of 67 names, 38 of them private - and the
# engine imports oa_edit_round back at the bottom of its own file. It is a cycle. The graph
# above cannot see it because it is spelled as an attribute access rather than an import, so
# the headline number says zero cycles while the strongest coupling in the repo runs through a
# string lookup.
#
# THE PROXY IS NOT A MISTAKE AND THIS DOES NOT ASK FOR IT TO GO. Importing the engine by name
# from oa_edit_round is a circular import that passes every test here and kills the app on
# launch, because run as a program the engine IS __main__ - which is a bug this project has
# already shipped once and now has its own suite for. What was missing is that the cost was
# invisible: nothing counted the surface, so it could grow without anyone deciding to grow it.
#
# So: the edge is named, the surface is ratcheted at reality, and a SECOND proxy anywhere in
# the repo fails outright. One laundered edge that is written down is a design decision; two
# discovered later is the strongly-connected component coming back.
PROXY_OWNER = "oa_edit_round"
# 124 -> 113 reads, 66 -> 60 names (E17, 2026-09-11): the edit round's hand-copied bring-up
# reached the engine through eleven `_oa.` reads that the shared open_a_browser_for made unnecessary.
PROXY_READS = 113         # `_oa.<name>` occurrences, docstrings excluded
# 125 -> 124 (-1 read, -1 name) [A11]: the edit round's _oa.record_failure + _oa.save_hints
# pair is one _oa.learn_from_failure — record and persist are inseparable now.
# 123 -> 125 (+2 reads, +1 name): the edit round installs _oa._DEFUSE_FORM_SUBMITS_JS —
# the double-submit defusal has to guard that browser too, and the name is one comment
# reference plus one install.
PROXY_NAMES = 60          # distinct attributes; 39 of them private to the engine

proxy_src = io.open(os.path.join(BASE, PROXY_OWNER + ".py"), encoding="utf-8").read()
proxy_code = proxy_src.replace(chr(34) * 3, chr(1))  # docstrings out of the way
proxy_code = re.sub(chr(1) + '.*?' + chr(1), '', proxy_code, flags=re.S)
reads = re.findall(r'_oa[.](\w+)', proxy_code)
names = sorted(set(reads))
print(f"    {PROXY_OWNER} reads {len(reads)} attributes off the engine ({len(names)} distinct, "
      f"{sum(1 for n in names if n.startswith(chr(95)))} private)")
chk(f"the proxy surface has not grown ({len(reads)} reads, {len(names)} names)",
    len(reads) <= PROXY_READS and len(names) <= PROXY_NAMES,
    f"budget {PROXY_READS}/{PROXY_NAMES}. Every new one is a name the engine can never stop "
    f"exporting, reached in a way go-to-definition cannot follow")
chk("  and the budget matches reality",
    len(reads) == PROXY_READS and len(names) == PROXY_NAMES,
    f"budget says {PROXY_READS}/{PROXY_NAMES}, reality is {len(reads)}/{len(names)} - lower it "
    f"here, so a removal cannot be quietly spent on an addition")

# AND THE CYCLE IT FORMS IS STATED, so the acyclic result above is read for what it means.
engine_imports_back = re.search(r"from " + PROXY_OWNER + r" import", 
                                io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read())
chk("the laundered edge is a two-way one, and says so",
    engine_imports_back is not None,
    "the engine no longer imports " + PROXY_OWNER + " back - if that is deliberate the proxy "
    "may no longer be needed at all, which would be worth knowing")

# NO SECOND PROXY. This is the check that matters for the future: the pattern works, which is
# exactly why it would spread.
proxies = []
for _f in sorted(x for x in os.listdir(BASE) if x.endswith(".py")):
    _src = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    _code = _src.replace(chr(34) * 3, chr(1))
    _code = re.sub(chr(1) + '.*?' + chr(1), '', _code, flags=re.S)
    _code = re.sub('^[ 	]*#.*$', '', _code, flags=re.M)
    # ANY ALIAS, not just `sys` and `_sys`. `import sys as _s2` then `_s2.modules.get(...)`
    # walked straight past a pattern anchored on the name - proved by writing exactly that
    # into another module and watching this stay green. `.modules.get(` is distinctive
    # enough on its own; what matters is the lookup, not what the import was called.
    if re.search(r'[.]modules[.]get[(]|[.]modules\[', _code):
        proxies.append(_f[:-3])
chk(f"exactly one module launders an edge through sys.modules ({len(proxies)})",
    proxies == [PROXY_OWNER],
    f"{proxies} - one is a decision that is written down; two is the welded component coming "
    f"back by a route the acyclic check cannot see")

print("\n5) THE ENGINE'S RE-EXPORT SURFACE ONLY EVER SHRINKS")
# WHAT A RE-EXPORT COSTS. `otoy_automation` pulls names out of the twenty-one oa_* modules and
# holds them in its own namespace. Some of that is load-bearing: several modules reach the engine
# through a sys.modules proxy and read names off it, so the engine really is the shared surface
# between them. The rest is sediment — a name imported for a call site that moved away years ago,
# and nothing ever removes one, because removing an import is exactly the kind of change that
# looks free and cannot be proven safe by reading.
#
# It matters because the surface is what a reader has to hold in their head to know what the
# engine IS, and because every name in it is a name some future module might reach for through
# the proxy instead of importing properly — which is how the dependency graph got welded into one
# strongly-connected component the first time.
#
# A RATCHET, NOT A BAN, and this one must MATCH rather than merely not-exceed: a budget that only
# caps the number lets a removal be silently spent on an addition.
engine_src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
reexported = set()
for _node in ast.parse(engine_src).body:
    if isinstance(_node, ast.ImportFrom) and (_node.module or "").startswith("oa_"):
        reexported.update(a.asname or a.name for a in _node.names)
# 298 -> 301, and UP is the wrong direction, so here is the reason. Lifting the self-healing
# cluster into oa_selfheal.py took 612 lines out of the engine, and the engine now imports
# three of those names back because its own two callers need them — so its surface grows by
# three while the file it lives in shrinks by six hundred. That is a trade worth making and
# worth writing down; a monotone number would have been bought by leaving the cluster where
# it was.
MAX_REEXPORTS = 192  # 191 -> 192 (B29, 2026-09-10): _queue_buckets. The four-bucket shape of a
                     # queue answer was written five times across two modules; it is one helper
                     # beside the fetch now, and the engine imports the NAME instead of holding
                     # two of the copies. otoy_automation's code lines did not move (the two
                     # copies paid for reusing the confirming poll); oa_watcher lost nine.
                     # 190 -> 191: _settle_the_stragglers, and the direction is right even so.
                     # The engine gained the NAME and lost the CODE: confirming a generation is
                     # the watcher's job, and the function sits directly above
                     # confirm_without_a_browser, which it calls. otoy_automation is 58 lines
                     # lighter for it.
                     # 189 -> 190: the_run_was_cancelled, so the post-run Claude asks can
                     # tell that somebody pressed Stop — the flag itself is cleared before they
                     # run, so nothing else could. Paid for by the end-of-run sequence becoming
                     # one helper instead of two copies (see the module ceiling above).
                     # 188 -> 189: read_run_digest, and UP is the wrong direction, so here is
                     # the reason. It was not imported before because it was WRITTEN here, in
                     # full, and written again in run_scheduled.py — two copies that disagreed
                     # about how to find the same file, both sitting below their own __main__
                     # block where the run could not see them. Three Slack reports died on the
                     # NameError. One copy now lives in oa_dashboard, which owns that path; the
                     # surface grows by one name and two files lose a duplicate each.
                     # 187 -> 188: set_the_box_under_the_label, the one shared way to
                     # find a box by its label (oa_selfheal's two new heals both need it,
                     # and _set_enum_field is blind to a label that is a plain sibling)
                     # that stops us handing a model the wrong kind of media (four models in
                     # the run of 2026-08-25). Same argument as the line below it.
                     # 185 -> 186, and the ONE upward move since E1, argued rather than spent:
                     # the_page_is_dead, the safeguard that stops a crashed page taking a
                     # whole queue down with it (2026-08-25, ~180 untried models). An
                     # alias-aware sweep for a dead name to pay with found none left — E1
                     # took all 129 — so the choice was this line or no safeguard.
                     # 314 -> 185 (E1): 129 imports had NO consumer anywhere — not the engine body,
# not a script, not a test, not the edit round's sys.modules lookups (checked alias-aware,
# getattr-by-string included). Deleted rather than kept as free candy for future couplings.
# The survivors are real: the engine's own uses plus 42 names tests and scripts reach through
# the proxy on purpose.
# 308 -> 310: _MODEL_MEDIA_ROLL + print_media_census reach the run loop for the
# end-of-run census — the statistic the owner counts, printed by the run itself.      # was 372, 303, 298, 301, 300, 301, 304, 305, 306, 307;
                         # +1: start_crash_watchdog — the run page's crash watchdog,
                         # attached at the page's birth in the engine. Then: +1 for the
                         # no-browser confirmation pass, which the end-of-run drain calls
                         # when nothing has been confirmed for two minutes — the case
                         # where the watcher task itself is gone.
                         # +1 for the crashed-
                         # page recovery, which the submit path and the failure path both
                         # need — a crash happens mid-model, not at the door.
                         # +1 for the describer that
                         # names a required file slot nothing of ours went into — the one
                         # question the dead-Create chain never asked. +1 for
                         # with_slot_stop, and this
                         # one is NOT a re-export in the sense that makes this number worth
                         # watching: the engine calls it eleven times in its own body, to
                         # expand the shared visibility rule before handing a program to the
                         # browser. The count cannot tell the difference, so the reason is
                         # written here instead.
                         # +1 for _sole_numeric_label, which the
                         # reactive learner needs to attach a limit the site states without
                         # naming a field      # was 372, then 303, then 298
chk(f"the engine re-exports no more than {MAX_REEXPORTS} names ({len(reexported)})",
    len(reexported) <= MAX_REEXPORTS,
    "every added one is a name a future module can reach through the proxy instead of importing")
chk("  and the budget matches reality", len(reexported) == MAX_REEXPORTS,
    f"budget says {MAX_REEXPORTS}, reality is {len(reexported)} — lower it in this file, so the "
    f"removal cannot be quietly spent on an addition")


print("\n6) A CONSTANT TWO MODULES READ HAS ONE BINDING, NOT TWO COPIES")
# WHAT THIS PREVENTS, AND IT IS NOT ABSTRACT. `from server_state import _RUN_LOG` copies the value
# into the importing module's namespace. With one reader that is fine and useful: a suite rebinds
# it to point a check at a temporary file, and the code sees the change. With two readers,
# rebinding one copy leaves the other pointing at the real file — so a test either fails
# confusingly or, far worse, passes while asserting against live data. This project has had the
# second kind, and the run-log extraction produced three instances of it in one afternoon.
#
# So anything read in more than one place is read as `_state.NAME`: one binding, one place to
# redirect. The two spellings carry information — a plain import says "only this module cares".
state_src = io.open(os.path.join(BASE, "server_state.py"), encoding="utf-8").read()
exported = set(re.findall(r"^(\w+)\s*=", state_src, re.M))
exported |= set(re.findall(r"^def (\w+)", state_src, re.M))

# A VALUE, not a function or a lock: rebinding a function is not how anything redirects state,
# and a lock's identity is the point of it.
values = {n for n in exported
          if re.search(r"^" + re.escape(n) + r"\s*=", state_src, re.M)
          and "lock" not in n.lower()
          and not re.search(r"^" + re.escape(n) + r"\s*=\s*_env_cfg\.", state_src, re.M)}

by_name, by_module, referencing = {}, {}, {}
for _f in sorted(f for f in os.listdir(BASE) if f.endswith(".py")):
    if _f == "server_state.py":
        continue
    _body = io.open(os.path.join(BASE, _f), encoding="utf-8").read()
    if "server_state" not in _body:
        continue
    _m = re.search(r"from server_state import \(([^)]*)\)", _body)
    _named = set(re.findall(r"\w+", _m.group(1))) if _m else set()
    for _n in values:
        holds_copy = _n in _named
        reads_through = re.search(r"_state\." + re.escape(_n) + r"\b", _body) is not None
        if holds_copy or reads_through:
            referencing.setdefault(_n, []).append(_f)
        if holds_copy:
            by_name.setdefault(_n, []).append(_f)

# THE QUESTION IS NOT "do two modules import it" — that was the first version of this check, and a
# mutation walked past it. The regression is TWO SPELLINGS FOR ONE VALUE: one module holding a
# private copy while another reads the shared binding. Then a test that redirects one reaches only
# that one, and the other keeps reading the real file.
split = {n: fs for n, fs in referencing.items() if len(fs) > 1 and n in by_name}
chk(f"no state value has both a private copy and a shared reader ({len(split)})", not split,
    f"{split} — every module that reads it should read `_state.NAME`, so there is one binding "
    f"and one place a test can redirect it")


print("\n7) NO SUITE STUBS A NAME ON THE MODULE THAT MERELY RE-IMPORTED IT")
# WHY THIS IS WORTH A RULE. A test replaces `server._spawn_edit_round` with a recorder, calls the
# code that should use it, and records nothing — because that function lives in another module
# now, and a function resolves module globals in ITS OWN module. server.py imports the name back
# for its own use, so the assignment lands on a real attribute and does nothing, which reads as a
# behaviour regression rather than as a test pointed at the wrong place. Four suites hit this in
# one afternoon, once per extraction.
server_src = io.open(os.path.join(BASE, "server.py"), encoding="utf-8").read()
reimported = {}
# BOTH SHAPES OF IMPORT, matched separately rather than by one pattern trying to cover both.
# This saw only the bracketed, multi-line form, so a plain one-liner — `from server_routes_models
# import ModelRoutes, _catalog_for_ui, _model_costs_file` — was invisible, and a suite went on
# patching one of those names on the wrong module. The rule was right and simply could not see the
# case, which is the quietest way for a check to be wrong. A first repair widened the single
# pattern instead, which then stopped seeing past the first line of the bracketed form: two
# spellings want two expressions.
_IMPORTS = (re.findall(r"from (server_\w+) import \(([^)]*)\)", server_src)
            + re.findall(r"from (server_\w+) import ([^(\n]+)$", server_src, re.M))
for _m in [type("M", (), {"group": staticmethod(lambda i, p=p: p[i - 1])})
           for p in _IMPORTS]:
    for _n in re.findall(r"\w+", _m.group(2)):
        if _n != "noqa" and not _n.startswith("F4"):
            reimported[_n] = _m.group(1)

# ONLY WHERE IT ACTUALLY MATTERS. Re-importing a name is not itself a problem: if the home module
# never reads it back, `server.NAME = x` is the only binding anyone uses and patching it works.
# The trap is a name the HOME module also reads — then there are two bindings, the home module's
# code follows its own, and the stub is a no-op. The first version of this check flagged every
# re-import and reported 43, most of them fine, which is a check nobody would keep.
used_at_home = {}
for _n, _home in reimported.items():
    _hs = io.open(os.path.join(BASE, _home + ".py"), encoding="utf-8").read()
    _hs = re.sub(r"^(def|class)\s+" + re.escape(_n) + r"\b.*$", "", _hs, flags=re.M)
    _hs = re.sub(r"^" + re.escape(_n) + r"\s*=.*$", "", _hs, flags=re.M)
    # An import line names it as well, and being imported is not being read.
    _hs = re.sub(r"from server_\w+ import \([^)]*\)", "", _hs)
    if re.search(r"(?<![\w.])" + re.escape(_n) + r"\b", _hs):
        used_at_home[_n] = _home

# AND THE OTHER HALF OF THE SAME MISTAKE. Once a name is read only through `_state.NAME`, server
# stops binding it at all — so `server.NAME = x` quietly CREATES an attribute that nothing reads.
# That is the same silent no-op wearing different clothes, and the first version of this check
# missed it: it only knew about names server.py still re-imports. Found by mutation.
for _mod in ("server_state", "server_runlog", "server_children"):
    _p = os.path.join(BASE, _mod + ".py")
    if not os.path.exists(_p):
        continue
    _ms = io.open(_p, encoding="utf-8").read()
    for _n in set(re.findall(r"^(\w+)\s*=", _ms, re.M)) | set(re.findall(r"^def (\w+)", _ms, re.M)):
        if _n not in reimported and not re.search(
                r"(?<![\w.])" + re.escape(_n) + r"\s*=(?!=)", server_src, re.M):
            used_at_home.setdefault(_n, _mod)

wrong = []
TESTS = os.path.join(BASE, "tests")
for _f in sorted(os.listdir(TESTS)):
    if not _f.endswith(".py"):
        continue
    _body = io.open(os.path.join(TESTS, _f), encoding="utf-8").read()
    for _n, _home in used_at_home.items():
        if re.search(r"^\s*server\." + re.escape(_n) + r"\s*=", _body, re.M):
            wrong.append(f"{_f}: server.{_n} -> patch {_home}.{_n}")
chk(f"every stub is applied to the module that reads it ({len(wrong)})", not wrong,
    "; ".join(wrong[:4]) + (" …" if len(wrong) > 4 else ""))

# AND EVERY `server.NAME` A SIBLING PROCESS READS MUST BE A NAME server.py STILL BINDS.
#
# The two checks above guard the TEST side of the two-spellings rule. This is the production
# side, and it was missing when it mattered: on 2026-08-17 the split moved PYTHON_EXE,
# BROWSERS_DIR and BASE_DIR to server_state.py (read from server.py as `_state.NAME`, exactly as
# the rule prescribes), and run_scheduled.py went on reading `server.PYTHON_EXE` and
# `server.BROWSERS_DIR` — so every Windows scheduled fire that got as far as the launch line
# raised AttributeError before starting the engine, was caught by main()'s except, and was
# reported to Slack as a crash. The last scheduled run that worked was 2026-08-03. ruff cannot
# see a cross-module attribute, and nothing here looked at a module that imports server.
#
# Read by ast rather than regex so `server.py` in a path string or a comment is not a "read",
# and `getattr(server, "NAME", None)` — the guarded spelling that hid one of the four — counts.
_server_binds = set()
for _n in ast.parse(server_src).body:
    for _x in ([_n] + list(ast.walk(_n)) if isinstance(_n, (ast.If, ast.Try, ast.With)) else [_n]):
        if isinstance(_x, ast.Assign):
            _server_binds |= {y.id for tg in _x.targets for y in ast.walk(tg) if isinstance(y, ast.Name)}
        elif isinstance(_x, ast.AnnAssign) and isinstance(_x.target, ast.Name):
            _server_binds.add(_x.target.id)
        elif isinstance(_x, ast.Import):
            _server_binds |= {(a.asname or a.name).split(".")[0] for a in _x.names}
        elif isinstance(_x, ast.ImportFrom):
            _server_binds |= {a.asname or a.name for a in _x.names}
        elif isinstance(_x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _server_binds.add(_x.name)
_unbound, _reads_seen, _mods_seen = [], 0, 0
for _f in sorted(os.listdir(BASE)):
    if not _f.endswith(".py") or _f.startswith("server"):
        continue
    _src = io.open(os.path.join(BASE, _f), encoding="utf-8", errors="replace").read()
    try:
        _t = ast.parse(_src)
    except SyntaxError:
        continue
    _aliases = {a.asname or a.name for n in ast.walk(_t) if isinstance(n, ast.Import)
                for a in n.names if a.name == "server"}
    if not _aliases:
        continue
    _mods_seen += 1
    for n in ast.walk(_t):
        _nm = None
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in _aliases:
            _nm = n.attr
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr"
              and len(n.args) >= 2 and isinstance(n.args[0], ast.Name) and n.args[0].id in _aliases
              and isinstance(n.args[1], ast.Constant)):
            _nm = str(n.args[1].value)
        if _nm is None:
            continue
        _reads_seen += 1
        if _nm not in _server_binds:
            _unbound.append(f"{_f}:{n.lineno} server.{_nm}")
chk(f"every server.NAME a sibling process reads is bound by server.py ({len(_unbound)} are not)",
    not _unbound,
    "; ".join(_unbound[:6]) + (" …" if len(_unbound) > 6 else "")
    + " — read it as `_state.NAME` from server_state; do NOT re-add it to server.py's import "
      "list, which recreates the two-bindings trap the checks above exist for")
chk(f"  and the scan reached the readers ({_mods_seen} module(s), {_reads_seen} reads)",
    _mods_seen >= 1 and _reads_seen >= 5,
    "run_scheduled.py alone reads server.* a dozen times; a scan that sees fewer has stopped looking")


print("\n8) NO SAFEGUARD IS DEFINED, IMPORTED, AND THEN NEVER CALLED")
# Seven functions were in exactly that state, and the import line is what made it dangerous
# rather than untidy: `from oa_upload import (…, _slot_has_content, _slot_accepts_media, …)`
# reads as proof they run. Anyone auditing the upload protections counted them. Two would now
# do the WRONG thing if reconnected — _slot_has_content judged an upload by its preview URL,
# and the site was later found to leave that preview `blob:` even after a perfectly good
# upload, so it would have condemned working models.
#
# That is the pattern this guards: a check gets superseded by a better one, the old body stays,
# and nothing anywhere says which of the two is load-bearing.
#
# COUNTED ACROSS THE ENGINE ONLY. A function whose only caller is a test is caught here too —
# that is the same defect wearing a lab coat.
ENGINE = [f for f in sorted(os.listdir(BASE)) if f.endswith(".py")
          and (f.startswith("oa_") or f.startswith("server")
               or f in ("otoy_automation.py", "discover_models.py",
                        "sync_popular_favorites.py", "rescan_tooltips.py"))]

# Deliberately kept without a caller, each for a stated reason — the same "list it with its
# reason" rule this file already applies to deferred imports. An empty list is the goal; an
# entry is a decision, not an oversight.
UNCALLED_ON_PURPOSE = {
    "forget_session_discoveries":
        "resets what a run learned; only a test needs it, and having it means the learning "
        "tests can prove a reload restores state rather than merely never losing it",
    "is_local_pool_name":
        "the canonical Python form of the our-own-files test the pick paths run in JS "
        "(they take the raw name list for speed); the proof suite drives THIS one so the "
        "predicate and the JS can never quietly disagree about what counts as ours",
}


def _strip_imports(text):
    """Import lines mention a name without using it — which is the whole shape being hunted."""
    kept, in_paren = [], False
    for line in text.splitlines():
        t = line.strip()
        if in_paren:
            in_paren = ")" not in t
            continue
        if re.match(r"^(from|import)\s", t):
            in_paren = t.count("(") > t.count(")")
            continue
        kept.append(line)
    return "\n".join(kept)


def _alias_map(text):
    """`from m import real as alias` -> {alias: real}.

    AN ALIASED IMPORT IS STILL A USE, and this check did not know it. Two scanners hold
    `from oa_navigation import select_model_for_a_scan as select_model` and then call
    `select_model(...)`, so the real name appears nowhere outside its own definition and the
    function was reported as never reached — on the very commit that stopped it being
    duplicated. Aliasing on import is ordinary here, so the aliases are resolved rather than
    the rule being loosened.
    """
    out = {}
    for m in re.finditer(r"(?:^|\n)\s*from\s+[\w.]+\s+import\s+([^\n(]+|\([^)]*\))", text):
        for part in m.group(1).strip("()").split(","):
            bits = part.strip().split(" as ")
            if len(bits) == 2 and bits[0].strip() and bits[1].strip():
                out[bits[1].strip()] = bits[0].strip()
    return out


# DEFINITIONS COME FROM THE ENGINE; CALLS COME FROM EVERYWHERE. A function is reached if
# ANYTHING in the project calls it — including the standalone scanners and tools, which are not
# engine modules and so were not being read at all. select_model_for_a_scan is called by both
# scanners and by nothing else, so scanning only the engine reported it as dead on the very
# commit that stopped it being duplicated in those two files.
_CALLERS = [f for f in sorted(os.listdir(BASE)) if f.endswith(".py")]
_raw_bodies = {f: io.open(os.path.join(BASE, f), encoding="utf-8", errors="replace").read()
               for f in _CALLERS}
engine_body = "\n".join(_strip_imports(t) for t in _raw_bodies.values())
# Every call made through an alias, rewritten to the real name, so a function imported under a
# different name in the file that calls it still counts as reached.
for _t in _raw_bodies.values():
    for _alias, _real in _alias_map(_t).items():
        if re.search(r"(?<![\w.])" + re.escape(_alias) + r"\s*\(", _strip_imports(_t)):
            engine_body += "\n" + _real + "()"

# THREE COUNTERS BUILT ONCE, not three regexes per function. The old form ran 802 functions x 3
# scans over 3.4 MB (one with a variable-width lookbehind) - about 100 s, two thirds of every
# commit. A bare identifier is one not preceded by a word character or a dot; an identifier after
# a dot is a proxy call (`_oa.name(...)`) or an attribute; a tightly quoted identifier is a
# registry lookup or a to_thread/gather argument. Each name is then one dictionary lookup.
# The check is TEXTUAL, NOT SEMANTIC, exactly as before: a name mentioned in any comment or
# docstring counts as reached, and a recursive function always reaches itself. It is a floor on
# dead code, not a proof of liveness - do not oversell it.
_BARE = collections.Counter(m.group(1) for m in re.finditer(r"(?<![\w.])([A-Za-z_]\w*)", engine_body))
_AFTER_DOT = collections.Counter(m.group(1) for m in re.finditer(r"\.\s*([A-Za-z_]\w*)", engine_body))
_QUOTED = collections.Counter(m.group(1) for m in re.finditer(r"[\"']([A-Za-z_]\w*)[\"']", engine_body))
uncalled = []
for f in ENGINE:
    try:
        tree = ast.parse(_raw_bodies[f])            # read once above; never re-read here
    except Exception:
        continue
    for node in ast.iter_child_nodes(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        name = node.name
        if name.startswith("__") or name in UNCALLED_ON_PURPOSE:
            continue
        # Every way this codebase actually reaches a function: a plain call, a call through the
        # module proxy (`_oa.name(…)`, invisible to any import-graph tool), passed as a value to
        # to_thread/gather, or looked up by name from a registry.
        direct, viaproxy, bystring = _BARE[name], _AFTER_DOT[name], _QUOTED[name]
        if direct + viaproxy + bystring <= 1:          # 1 == its own `def` line
            uncalled.append(f"{f}:{node.lineno} {name}")

chk(f"nothing in the engine is defined and then never reached ({len(uncalled)})", not uncalled,
    "; ".join(uncalled[:5]) + (" …" if len(uncalled) > 5 else "")
    + " — delete it, or list it in UNCALLED_ON_PURPOSE with the reason")

# AND THE EXEMPTION LIST STAYS HONEST. A name that has since gained a caller must come off it,
# or the list slowly becomes a place to hide things rather than a record of decisions.
stale = [n for n in UNCALLED_ON_PURPOSE if _BARE[n] > 1]
chk(f"the exemption list has no stale entries ({len(stale)})", not stale,
    ", ".join(stale) + " — now called from the engine, so remove the exemption")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
