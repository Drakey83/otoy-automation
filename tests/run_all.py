"""Run every suite and print one summary. Measurement harnesses are skipped by default —
they take minutes and produce numbers to read, not pass/fail.

  python -X utf8 tests/run_all.py            every suite (the real gate — run before deploying)
  python -X utf8 tests/run_all.py --fast     only the suites that never start a browser
  python -X utf8 tests/run_all.py <name>     just the suites whose filename contains <name>

WHY --fast EXISTS, and what it actually excludes. Forty-three of these suites drive a real
Chromium. Only FOUR of them reach for the app's own signed-in profile, and those are the ones
that can derail a job costing credits by fighting it for that session. The other thirty-nine get
a fresh throwaway browser that has never heard of the app, so the session argument does not
apply to them — only the clock does.

That distinction was worth making because of where the money assertions live. A review broke the
double-charge guard, made the watcher resubmit a job the queue already showed as ours, and
stopped Create presses reaching the ledger — then ran the whole commit gate against each. All
three survived, and all three are caught by suites excluded for mentioning Playwright. Those
suites cost between 0.9 and 2.7 seconds each.

So --fast now defers two things: the four that share the app's session, and any suite MEASURED
slower than the commit budget. Nothing here is a hand-maintained list of names — that is exactly
what went stale in build_windows.bat and shipped a broken installer. Which browser a suite uses
is read from the file; how long it takes is remembered from the last time it ran.

HONEST ABOUT THE CLOCK, because this docstring was not. It claimed --fast took "seconds". The
suites it runs total about 114 seconds on this machine and have for a long time; the sentence
was written when it was true and never remeasured. Admitting the real number the commit gate
costs about 155 seconds, and buys every money-path assertion on every commit."""
import json, os, pathlib, re, subprocess, sys, time

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
import source_watch                                        # noqa: E402  the one watch-list (D16)
# Leading underscore = a shared helper module, not a suite. _editround_harness.py has no
# ALL PASS banner, so the runner counted it as a failing suite the moment it was added.
SKIP_PREFIX = ("measure_", "audit_", "run_all", "_")

# NOTHING run from here may touch Windows' real scheduled tasks.
#
# This is not hypothetical. Both copies of this app — the repo one and the installed one
# — share a single Task Scheduler folder while keeping SEPARATE schedule lists, so a
# server started against one list prunes every task belonging to the other. A routine
# test run deleted a schedule the user had created in the installed app minutes earlier,
# and it happened twice before the cause was found: the runs simply never fired, and
# looked like the scheduler being broken.
#
# Asking each suite to isolate its own schedules file was the first attempt and was not
# enough — three of them start a server without doing so, and a new suite would have to
# remember. One switch, set here for every child process, cannot be forgotten.
os.environ["OTOY_NO_TASK_SYNC"] = "1"

# And nothing run from here may post to the team's Slack channel.
#
# Same lesson, learned the same way: a script rehearsing the scheduled-run flow posted
# "Scheduled run had nothing to run" into the real channel — twice — because test
# harnesses read the same slack_config.json the app does, so being a dry run protected
# nothing. slack_notify honours this at the single point every post funnels through.
os.environ["OTOY_NO_SLACK"] = "1"


# Anything that CALLS Playwright starts a browser. Read from the file itself so this cannot
# drift out of date.
#
# A CALL, NOT A MENTION — the same distinction test_no_restore_pages_bubble.py already argues
# for about the engine, and it applies just as much to the suites. Matching the bare name swept
# in two files that never open anything: one builds the launch ARGUMENTS and asserts on them,
# and one replaces `async_playwright` with a stub that raises, precisely so it can prove what a
# run does when the browser will not start. Both were being skipped by --fast, which is where
# they most belong: they are the cheap suites, and --fast is the mode used while the app is open.
_BROWSER_MARKERS = (r"async_playwright\s*\(", r"sync_playwright\s*\(", r"chromium\.launch",
                    r"launch_persistent_context\s*\(",
                    # IMPORTED, not merely named. The harness marker had the same hole the others
                    # did, and it bit immediately: the very next suite added — which checks the
                    # documentation and could not start a browser if it tried — mentioned the
                    # harness in a comment and was skipped by --fast for it.
                    r"(?:^|\n)\s*(?:import|from)\s+_editround_harness")


def starts_a_browser(path):
    try:
        body = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True          # unreadable -> assume the expensive case, never the cheap one
    return any(re.search(m, body) for m in _BROWSER_MARKERS)


# WHOSE BROWSER, NOT WHETHER A BROWSER.
# ────────────────────────────────────────────────────────────────────────────────────────────
# "Starts a browser" was doing two jobs and they are not the same job. The reason --fast exists
# is that the app signs in with ONE profile and a suite fighting it for that session can derail
# a run that is spending credits. That argument applies to suites reaching for `browser_profile`.
# It does NOT apply to a suite calling p.chromium.launch(), which gets a fresh throwaway browser
# that has never heard of the app.
#
# The split matters because of where the money assertions live. A review broke three real
# behaviours — the double-charge guard reporting success, resubmitting a job the queue already
# shows as ours, and Create presses never reaching the ledger — and ran the whole commit gate
# against each. All three survived. All three are caught by suites that were excluded for
# mentioning Playwright, and every one of those suites makes its own browser and finishes in
# about a second:
#
#     test_no_double_submit  1.4s     test_file_type_scope       1.0s
#     test_robustness        2.7s     test_one_model_end_to_end  0.9s
#
# Four suites genuinely share the app's session. Thirty-nine do not.
def shares_the_app_profile(path):
    """True when a suite reaches for the app's own signed-in browser profile."""
    try:
        body = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True          # unreadable -> assume it contends, never that it is safe
    return "browser_profile" in body


# HOW SLOW IS TOO SLOW FOR A COMMIT. A gate that takes minutes is a gate people bypass, which is
# the whole reason the fast tier exists — so an own-browser suite joins it only if it has been
# MEASURED cheap. Four of the thirty-nine are not (48s, 22s, 20s, 10s) and stay in the full
# sweep. Deliberately not a hand-maintained list of names: that is exactly what went stale in
# build_windows.bat and shipped a broken installer. The runner times every suite it runs and
# remembers, so the set maintains itself and a suite that gets slower drops out on its own.
COMMIT_BUDGET_S = 6.0



# Where the last full sweep is remembered. Beside the suites, not in the repo root, because it
# describes the suites; gitignored, because it describes one machine's history and not the code.
STAMP = pathlib.Path(__file__).with_name(".last_full_sweep.json")


def _source_files():
    """Everything a browser suite could be affected by: the engine, the server, the interface,
    and the SHELL AND PACKAGING that decide what any of it looks like when it actually runs.

    THE LAST TWO WERE MISSING, and their absence meant a whole class of change created no
    coverage debt at all. Editing the Rust shell, the installer script, a .bat entry point or
    package.json left the sweep still claiming the browser suites had passed against this code —
    while every one of those decides what the window IS. The tray icon, the window chrome, what
    gets copied into the install, which script the shortcut runs: change any of them and the
    suites that opened a window were looking at something else.

    This project has been bitten there specifically: installer.nsi is what ships (not Tauri's
    own hooks), a NSIS-to-PowerShell string can fail silently, and Windows 11 hides a tray icon
    by default. All three are shell-and-packaging defects that no Python or CSS file could have
    warned about.
    """
    # ONE LIST, BUILT ONCE, IN source_watch.py (D16, 2026-09-10). This and verify_deploy's copy
    # were hand-synchronised and had drifted; a rule with two writers is how rules are lost.
    root = pathlib.Path(__file__).resolve().parent.parent
    return [pathlib.Path(p) for p in source_watch.watched_source_files(str(root))]


def _left_a_section_out(results):
    """Passing suites that quietly skipped part of themselves.

    A NAMED FUNCTION rather than an expression inside main(), so it can be called by
    tests/test_the_gate_knows_what_it_missed.py instead of pattern-matched out of this file.
    The same reason _sync_schedule_tasks came out of server.run: a rule with no seam can only
    be checked by reading it, and reading it passes just as happily against a rule that is
    computed and then ignored — which is precisely the bug this one fixes.

    Whole-suite skips are deliberately excluded: `skips` already carries those, and counting
    them here would name the same suite twice under two different reasons.
    """
    return [name for name, passed, _secs, detail, skipped in results
            if passed and not skipped
            and any("skipped one section" in str(d) for d in (detail or []))]


def _read_stamp():
    try:
        d = json.loads(STAMP.read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _known_durations():
    """How long each suite took the last time it ran here, so the tier can maintain itself."""
    d = _read_stamp().get("durations")
    return d if isinstance(d, dict) else {}


def _record_coverage(fast, durations):
    """A full green sweep is the only thing that clears the debt.

    Timings are remembered on EVERY run, fast or full — they are how the commit tier decides
    what it can afford, and a number only the full sweep could refresh would go stale in exactly
    the mode that needs it."""
    stamp = _read_stamp()
    keep = dict(_known_durations())
    keep.update(durations)
    stamp["durations"] = keep
    if not fast:
        try:
            stamp["when"] = time.time()
            stamp["source_mtime"] = max((p.stat().st_mtime for p in _source_files()), default=0)
        except OSError:
            pass
    try:
        STAMP.write_text(json.dumps(stamp), "utf-8")
    except OSError:
        pass                              # a stamp we cannot write must not fail the sweep


def _report_debt(fast, deferred=()):
    """Say what has not been checked, in files rather than in adjectives."""
    if not fast:
        print("  every suite ran — the browser ones included")
        return
    if deferred:
        print(f"  ({len(deferred)} suite(s) deferred to the full sweep — named above)")
    stamp = _read_stamp()
    if "source_mtime" not in stamp:
        print("  NOT COVERED: the deferred suites have never completed a full sweep on this "
              "machine.")
        print("  Close the app and run:  python -X utf8 tests/run_all.py")
        return
    since = stamp.get("source_mtime", 0)
    changed = sorted((p for p in _source_files() if p.stat().st_mtime > since),
                     key=lambda p: -p.stat().st_mtime)
    if not changed:
        print("  the deferred suites last passed against exactly this code")
        return
    days = (time.time() - stamp.get("when", 0)) / 86400
    print(f"  NOT COVERED: {len(changed)} source file(s) have changed since the browser suites "
          f"last passed ({days:.1f} days ago).")
    for p in changed[:5]:
        print(f"      {p.name}")
    if len(changed) > 5:
        print(f"      ...and {len(changed) - 5} more")
    print("  Close the app and run:  python -X utf8 tests/run_all.py")


def main():
    argv = sys.argv[1:]
    fast = "--fast" in argv
    only = [a for a in argv if not a.startswith("--")]
    suites = sorted(f for f in HERE.glob("*.py")
                    if not f.name.startswith(SKIP_PREFIX)
                    and (not only or any(o in f.name for o in only)))
    deferred = []
    if fast:
        seen = _known_durations()

        def affordable(f):
            """Runnable on a commit: it does not fight the app for its session, and it is
            either known-cheap or has never been timed here (in which case it runs once and
            times itself, rather than being excluded forever on a guess)."""
            if shares_the_app_profile(f):
                return False, "shares the app's signed-in browser profile"
            took = seen.get(f.stem)
            if took is not None and took > COMMIT_BUDGET_S:
                return False, f"takes {took:.0f}s, over the {COMMIT_BUDGET_S:.0f}s commit budget"
            return True, ""

        keep, own = [], 0
        for f in suites:
            if not starts_a_browser(f):
                keep.append(f)
                continue
            can, why = affordable(f)
            if can:
                keep.append(f)
                own += 1
            else:
                deferred.append((f, why))
        suites = keep
        print(f"--fast: running {len(suites)} suites ({own} of them driving their own throwaway "
              f"browser), deferring {len(deferred)}.")
        if deferred:
            print("        Run without --fast before deploying — these are NOT covered:")
            for f, why in deferred:
                print(f"          {f.stem:36} {why}")
        print()
    results = []
    for f in suites:
        t0 = time.time()
        # CREATE_NO_WINDOW, so running the suites doesn't flash console windows at whoever
        # is using the machine. capture_output already keeps THIS child quiet, but suites
        # spawn their own children — servers, browsers, schtasks — and each of those popped
        # a white box on screen ("Why do white boxes keep popping up?!" — reported live,
        # mid-run, and indistinguishable from the app misbehaving). A console-less parent
        # passes that on, so one flag here covers the whole tree.
        _flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        # A PER-SUITE TIMEOUT. There was none, so one suite that hung hung the entire run
        # forever with no indication which one — and several of these wait on real clocks,
        # real browsers and real file locks. 180s is comfortably above the slowest real suite
        # (~46s) and far below "I'll go and see what happened".
        timed_out = False
        try:
            r = subprocess.run([sys.executable, "-X", "utf8", str(f)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               creationflags=_flags, timeout=180)
            out = (r.stdout or "") + (r.stderr or "")
            code = r.returncode
        except subprocess.TimeoutExpired as e:
            timed_out = True
            out = ((e.stdout or "") if isinstance(e.stdout, str) else "") \
                + ((e.stderr or "") if isinstance(e.stderr, str) else "")
            out += "\n!! TIMED OUT after 180s — the suite hung rather than failing."
            code = -1

        # PASS REQUIRES BOTH: the banner AND a clean exit. Checking only the banner meant a
        # suite could print "ALL PASS" and then die in its own cleanup — or crash before ever
        # reaching an assertion — and still be counted as passing.
        # THREE ANSWERS, NOT TWO. A suite that could not run — no browser driver, no built
        # interface, no ffmpeg, the app already open — is neither a pass nor a failure, and
        # forcing it into either loses the only thing worth knowing about it: nobody checked.
        # Before this, three suites printed ALL PASS on that path (a green having verified
        # nothing, in the deploy gate) and four exited quietly (a red on a healthy tree).
        skipped = (not timed_out) and code == 0 and "SUITE SKIPPED" in out
        passed = (not timed_out) and code == 0 and "ALL PASS" in out and not skipped

        # WHY IT FAILED, ALWAYS. This kept only lines containing "FAIL", so a suite that
        # CRASHED (a ValueError from a .index() anchor that no longer matches, say) printed
        # "FAIL <name>" and nothing else — the traceback was thrown away, and the one thing
        # needed to fix it was the thing discarded. Now: the matching lines if there are any,
        # otherwise the tail of whatever it did say.
        detail = [l.strip() for l in out.splitlines() if "FAIL" in l][:3]
        if not passed and not detail:
            detail = [l for l in out.strip().splitlines()[-15:] if l.strip()]
            if code != 0 and not timed_out:
                detail.insert(0, f"(exited {code} without printing ALL PASS)")
        if skipped:
            why = next((ln.strip() for ln in out.splitlines() if "SUITE SKIPPED" in ln), "")
            detail = [why.split("SUITE SKIPPED", 1)[-1].strip(" -—:") or "no reason given"]
        # A SECTION LEFT OUT OF A PASSING SUITE IS WORTH SAYING, and it was being thrown away:
        # `detail` keeps only FAIL lines, so for a green suite it is empty and the suite's own
        # "(skipped one section: ...)" line went nowhere. Four suites can do it — no built
        # stylesheet, no catalogue on disk, not Windows — and each is a real hole. Surfacing it
        # here is also what lets the coverage stamp below know not to claim the code is covered.
        elif passed:
            detail = [ln.strip() for ln in out.splitlines() if "skipped one section" in ln][:3]
        results.append((f.stem, passed, time.time() - t0, detail, skipped))
        print(("  SKIP  " if skipped else "  PASS  " if passed else "  FAIL  ")
              + f"{f.stem:28} {time.time()-t0:5.0f}s")
        for l in detail:
            print(f"          {l[:110]}")
    bad = [n for n, p, _, _d, sk in results if not p and not sk]
    skips = [(n, _d) for n, _p, _, _d, sk in results if sk]
    print()

    # ZERO SUITES IS A FAILURE, NOT A CLEAN SWEEP.
    #
    # "0/0 suites passed" and exit 0 is the most dangerous result this file can produce: it is
    # indistinguishable from success to anyone reading the last line, and to any script that
    # only checks the exit code. Every way of reaching it is plausible — a mistyped path, a
    # renamed tests/ directory, a SKIP_PREFIX widened by one character, running from the wrong
    # working directory — and the consequence is that a change ships with nothing checked while
    # the log says everything passed.
    #
    # The floor is deliberately not 1 but a real count, so a discovery bug that finds only a
    # handful is caught too. Raise it as suites are added; that edit is the point at which
    # someone notices the number.
    # --fast deliberately runs a subset, so the floor moves with it. Still a REAL floor, not
    # a waiver: a discovery bug that found three suites must fail in fast mode too.
    # 30/50 -> 118/142, because the old numbers were not a floor, they were a formality. 122
    # suites run in fast mode and 146 in a full sweep, so ninety of them could have stopped
    # being discovered and this would still have reported success — which is the exact failure
    # the paragraph above describes, sitting inside the guard against it.
    #
    # A SMALL MARGIN, NOT AN EXACT MATCH, and that is the one real difference from the ratchets
    # elsewhere in this project. Those assert equality because their subject is stable. This
    # number moves every time anybody adds a suite, and a floor that fails on the good change
    # gets raised without being read. Four suites of slack is enough to absorb a day's work and
    # far too little to hide a discovery bug.
    # 149/176 -> 155/185. Both floors track the suite count, which grew by a dozen in one
    # session of bug fixes; a floor thirteen below reality is a formality rather than a floor,
    # and the check in test_the_gate_knows_what_it_missed says so out loud.
    # 179/209 -> 183/213: 222 suites exist now. Six were added closing the run of 20 August's
    # own failures — the audio slot, the URL boxes, the oversized picture, the picker that would
    # not open, the clip in a ticket, and the write-up's two lists.
    # 183/213 -> 187/217: 226 exist. Two more — the required slider that showed a number the form
    # did not have, and headings with no room above them, reported three times.
    # 187/217 -> 191/225: 230 exist. Four more — the app being whole with no Claude at all, the
    # learner that turns our own failures into remembered values, only pressing buttons that are
    # on the form, and the chat route's switches.
    # 191/225 -> 186/225, and the fast one went DOWN, which is worth reading. It was raised by
    # counting the new suites, and four of them are slow enough to be deferred on a commit — so
    # the fast floor ended up ABOVE the 190 that fast mode actually runs, and --fast would have
    # refused to report success on a perfectly good sweep. Both numbers are measured now rather
    # than incremented: the fast set is whatever run_all's own two rules keep (190), the full
    # set is every suite (230), and each floor sits four below its own measurement.
    # %s -> %d/%d: eight suites added closing the run of 21 August's own reports — the
    # confirmation that survives a dead browser, a start that comes before its end, the
    # Slack report carrying its own files, saved conversations, a later generation not
    # being ours, no success without evidence, a clicked result outranking the tray, and
    # a mesh card that never stays blank.
    # 234 -> 243 / 194 -> 200: the deep pass over the 1,135-model run added suites
    # 243 -> 250 / 200 -> 210: part 10 added seven, one per cure, each driving a real
    # page — the label-reader bug they found could not have been caught any other way
    # 250 -> 256 / 210 -> 213: part 11, the cures the live verification run exposed
    # (the site-says-it-once learning rules, the resumed-run contract). The floor is a
    # floor, not a target: it is raised with each addition so a discovery bug that
    # silently stops finding suites still fails the gate.
    # 256 -> 257 / 213 -> 212: the repeating-row and ratio fixes
    # 259 -> 264 / 217 -> 222: the 2026-08-30 batch — the values that find a control the
    # page never names, the upscaler multiplier, the segment gap, and a refused value being
    # dropped instead of re-rolled. Four new suites, and this floor is the one number here
    # that RISES: every ratchet in test_structural_budget may only come down, and this may
    # only go up, because the failure it exists to catch is discovery quietly finding fewer
    # suites than there are.
    # 264 -> 265 / 222 -> 223: a pair the schema never mentions (Wan v2.7 [I2V])
    # 265 -> 267 / 223 -> 225: the slot's own accept attribute, and "temporary"
    # ceasing to be believed once it has never lifted
    # 267 -> 268 / 225 -> 226: no card decodes a picture bigger than a card
    # 268 -> 273 / 226 -> 231: the run of 31 August — the picker opening another way, a style
    # taken back to Auto, a specimen refused as a lesson, a number sent to the number setter,
    # and both pick routes naming a pick the same
    # 273 -> 275 / 231 -> 233: both pick routes naming a pick the same, and the descent
    # really descending
    # 275 -> 276 / 233 -> 234: a Slack report that fails says so
    # 276 -> 277 / 234 -> 235: a mask matches what it masks
    # 277 -> 278 / 235 -> 236: a mask matches what it masks (the silhouette work)
    # 278 -> 280 / 236 -> 238: Stop always lands, and a field that states its own shape
    # 280 -> 281 / 238 -> 239: nothing is defined after the start line — the NameError that
    #                          silently killed three Slack reports in a row
    # 281 -> 282 / 239 -> 240: a run ends when the BOARD is settled, not when one list is
    # 282 -> 283 / 240 -> 240: a list you can add a row to is recorded (browser suite, so it
    #                          joins the full sweep and not the fast tier)
    # 283 -> 284 / 240 -> 241: a frame pair is not always the same pair — the apple that
    #                          fifty-three models were handed every run
    # 284 -> 286 / 241 -> 243: the profile trims its own cache; the healer learns more words
    # 286 -> 290 / 243 -> 246: a LoRA path is not a picture box; a heal signs its work; no
    #                          marker reaches the page unexpanded; and a script is handed the
    #                          shape its signature asks for. The last two are source readers
    #                          and join the fast tier; they found TWO passes that had never
    #                          once run, each hidden by the same try/except reporting
    #                          "nothing found" where the truth was "it threw".
    # 290 -> 291 / 246 -> 247: the secondary browser takes the left half — a remembered
    #                          515x572 had been restoring itself run after run, in four
    #                          separate copies of the same restore.
    # 291 -> 292 / 247 -> 248: a thumbnail is named what it is — a C2PA-signed PNG was
    #                          cached as .svg because '<svg' appears inside its
    #                          Content Credentials, and three cards showed a broken
    #                          icon while reporting thumbnail_ok.
    # 292 -> 293 / 248 -> 249: the site owns its style list — dev renamed Auto to None
    #                          with the new dropdown, three places hard-coded the word,
    #                          and the vocabulary was held in two lists that had drifted.
    # 293 -> 294 / 249 -> 250: every in-page program is defined - the TypeScript parser over
    #                          all 371 page.evaluate programs, 2.8 s, commit tier. Found the
    #                          randomize sweep dead (_f/_flat never written) and the discovery
    #                          deep scan blanking every new model (DEEP_SCAN_JS unwrapped).
    # 309 -> 310 / 265 -> 266: every rejection the site has actually sent still files in the same
    #                          bucket and reaches the same cure - 26 real messages replayed against
    #                          a page with nothing on it, no browser (D20, 2026-09-10).
    # 310 -> 311 / 266 -> 267: the engine's hot path pays once - a program expanded once, a
    #                          speculative miss that costs nothing, the ledger filtered before it
    #                          is parsed, the confirming queue answer reused (B24/25/27/29).
    # 311 -> 312 / 267 -> 268: discovery asks the page instead of waiting on it, and asks once -
    #                          the tooltip capture polls with ceilings (1.48 h of fixed sleep per
    #                          re-scan gone) and one composite read replaces four (B41/B42).
    # 316 -> 318 / 272 -> 274 (2026-10-02): a sibling variant's schema rule is dropped before
    #                          the net counts it and a phantom is LEFT (the image-in-the-video-
    #                          box class); and the shared sign-in returns one shape from every
    #                          exit (the 2026-09-28 crash that read as the browser force-closing).
    MIN_SUITES = 278 if fast else 322
    # NOT IN SINGLE-SUITE MODE (D2, 2026-09-10): `run_all.py <name>` runs one suite on purpose and
    # always exited 1 against a floor of hundreds - the documented mode could never report green.
    if len(results) < MIN_SUITES and not only:
        print(f"  {len(results) - len(bad)}/{len(results)} suites passed")
        print(f"\n  REFUSING TO REPORT SUCCESS: only {len(results)} suite(s) ran, and there "
              f"should be at least {MIN_SUITES}.")
        print("  Nothing was verified. Check the tests/ directory, SKIP_PREFIX, and the "
              "working directory.")
        return 1

    print(f"  {len(results) - len(bad) - len(skips)}/{len(results) - len(skips)} suites passed"
          + (f" — failing: {', '.join(bad)}" if bad else "")
          + (f"   ({len(skips)} could not run)" if skips else ""))

    # A SKIP IS NOT A PASS, AND IT IS NOT NOTHING. Named, with the reason, every time — because
    # "everything skipped" reads exactly like "everything passed" to anyone glancing at the last
    # line, which is the failure this whole file exists to make impossible.
    if skips:
        print()
        print(f"  {len(skips)} suite(s) COULD NOT RUN — nobody checked these:")
        for _n, _d in skips:
            print(f"      {_n:34} {(_d[0] if _d else '')[:70]}")

    # WHAT WAS NOT CHECKED, AND HOW LONG IT HAS NOT BEEN CHECKED FOR.
    #
    # This line used to read "(--fast: the browser suites listed above have NOT run)", which is
    # true, unmissable, and completely ineffective — it printed on every commit for months and
    # became part of the scenery. A notice that appears when nothing is wrong cannot signal that
    # something is.
    #
    # So the fact is recorded instead of announced. A full green sweep stamps the moment it
    # happened; a fast sweep compares that stamp against the source tree and says how much has
    # changed since — a number that is zero when there is nothing to worry about and grows on
    # its own when there is. verify_deploy.py refuses to call a deploy verified while it is
    # non-zero, which is the point at which it actually matters.
    #
    # The debt exists because it HAS to: four of these suites drive a Chromium that shares the
    # app's signed-in profile, so they cannot run while the app is open — and the app being open
    # for hours at a time is the entire point of the app. (It read "34" for a long time, from
    # before the throwaway-browser suites were told apart from the four that actually contend.)
    # A SKIP MUST NOT STAMP THE SWEEP AS COVERED.
    # ────────────────────────────────────────────────────────────────────────────────────────
    # This was `if not bad`, and `bad` excludes skips — so a full sweep in which every browser
    # suite printed SUITE SKIPPED (no built interface, no playwright, no ffmpeg, no node: fifteen
    # suites have that path) still wrote the stamp. After which --fast printed "the browser
    # suites last passed against exactly this code" and verify_deploy printed "every suite,
    # browser ones included, has passed" — both of them true only of a sweep that ran none of it.
    #
    # The one mechanism whose entire job is managing this blind spot could certify the blind spot.
    # AND A SECTION SKIPPED INSIDE A SUITE COUNTS TOO. The rule above catches a suite that could
    # not run at all; it did not catch a suite that ran and quietly left a piece out. Four do
    # that today — no built stylesheet, no catalogue on disk, not Windows — and each prints
    # "(skipped one section: ...)" and then exits 0, so the sweep read them as complete and
    # stamped the code as fully covered.
    #
    # What that certifies away is not small. The badge suite's skipped section is the one that
    # reads the BUILT stylesheet, so on a machine that has not run build.bat the interface rules
    # are unchecked and the stamp says otherwise. Same shape as the bug above it: the mechanism
    # whose whole job is managing this blind spot was certifying the blind spot.
    #
    # Green, not red — the suite genuinely passed what it could run, and failing it would punish
    # a machine for not having a catalogue. It is the COVERAGE CLAIM that is withheld.
    # AND A NAMED-SUITE RUN IS NOT A SWEEP EITHER (D21, 2026-09-11). Same shape as the two rules
    # above, found at the Pass 9 gate. `run_all.py <name>` sets fast=False, so a green single-suite
    # run reached _record_coverage(fast=False) and wrote `when`/`source_mtime` — the full-sweep
    # stamp — on the strength of one suite. `only` was never consulted here. It was reachable from
    # inside the gate: test_the_gate_knows_what_it_missed runs one suite live (D13), so EVERY
    # commit silently refreshed the stamp, the forty deferred browser suites could never be
    # reported stale, and verify_deploy printed "every suite, browser ones included, has passed
    # against exactly this code" on the back of it. Timings still count — they are per-suite and a
    # named run measures them as honestly as a sweep does. The COVERAGE CLAIM is what is withheld.
    partial = _left_a_section_out(results)
    _durations = {n: t for n, _p, t, _d, _s in results}
    if not bad and not skips and not partial:
        _record_coverage(fast or bool(only), _durations)
    else:
        # Timings are still worth keeping — they are how the commit tier sizes itself, and a red
        # suite is not a mis-measured one. The coverage claim is what a skip invalidates.
        _record_coverage(True, _durations)
        if (skips or partial) and not fast:
            print()
            _why = []
            if skips:
                _why.append(f"{len(skips)} suite(s) could not run")
            if partial:
                _why.append(f"{len(partial)} left a section out ({', '.join(partial)})")
            print(f"  The sweep is NOT recorded as covering this code: {' and '.join(_why)}.")
    _report_debt(fast, deferred)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
