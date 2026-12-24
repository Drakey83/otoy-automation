# Overnight prompt — the look-and-usability work that needs no human eye

> **STATUS: HISTORY.** This is a record of work that was planned and has since been
> done, changed, or dropped. It is written in the imperative present, which reads as
> live; it is not. Where it states a fact about the code, check the code.
> `README.md` lists which documents are current.


Paste everything below the line into Claude Code and leave it running.

**Before you start: close the OTOY Automation app.** Several of the checks drive a real
browser, and they fight the app for its signed-in session if it is open. The run will refuse
to start those checks rather than kill your app, and you will lose half the night's work.

---

You are doing an unattended overnight pass on the OTOY Automation app at
`C:\Users\reidc\Documents\otoy_automation`. Read this whole brief before starting. Everything
you need is here — nobody is awake to answer questions.

## The goal

An independent nine-reviewer panel graded this app's LOOK AND USABILITY at **72 out of 100**
(range 47–84). Six lenses scored it: type and readability 47, controls and keyboard access 58,
colour and contrast 64, layout and screen economy 70, task flow 79, interface copy 82. The
owner wants 90+.

Your job tonight is **every part of that which has one right answer** — the plumbing, the
access work, and the defects where no taste is involved. A separate session with the owner
handles the visual judgment calls. Do not make those calls yourself. Where a change needs an
eye, your job is to build the mechanism and expose the value as a single token the owner can
tune in one place tomorrow, and to write down what you would have chosen and why.

## Work, in order

### 1. A safety net for the front end — do this first, everything else rides on it

About 10,000 lines of interface code have no automatic checks of any kind. Every guardrail this
project is proud of covers only the Python automation engine. This is the top finding of the
structure review, and it is why the type-scale work below is safe to do at all.

Build it to match how this project already tests itself — look at `tests/run_all.py` and a few
existing suites first and follow their shape, their naming, and their habit of explaining the
incident that motivated each check in the file's docstring. At minimum:

- **A size budget for the interface**, mirroring `tests/test_structural_budget.py`: a ratchet
  over `frontend/src` that records the current worst offenders and refuses to let them grow.
  `Dashboard.tsx` and `QueueCard.tsx` are the big ones. Ratchets only come down.
- **A type-scale check** (see item 3) that fails when a font size outside the approved scale
  appears anywhere in `frontend/src`.
- **A contrast check** that computes real WCAG ratios from the tokens in `index.css` for every
  text/background pair that matters, in BOTH themes, and fails below 4.5:1 for body text and
  3:1 for large text. Compute it — do not eyeball it, and do not hardcode a ratio you
  calculated once.
- **A keyboard/access check** covering the rules in item 4: every dialog handles Escape, traps
  focus, and carries the right roles; no interactive control is reachable only by hovering.
- **Wire all of it into `tests/run_all.py`** so it runs with everything else.

Every check must be mutation-proven before you move on: break the thing it guards, confirm the
check fails, restore, confirm it passes. State the mutation you used in your final report. This
project's single most repeated defect is a check that cannot fail — do not add another.

### 2. Fix the defects that have exactly one right answer

- **The failed marker.** In `QueueCard.tsx`'s `BADGE_CLASS`, `failed` is `bg-err text-white` at
  2.77:1 — the only status dot that does not use near-black ink. Its four siblings (waiting,
  running, success_pending, success) all do. Make it match them. It is the most important dot
  in an app whose whole job is telling you what broke.
- **Two file-name leaks in text the owner reads.** `OfflineBanner.tsx` renders
  "⚠ Server unreachable — restart server.py if this persists". The owner is not a programmer
  and does not run `server.py` by hand. Find both leaks and rewrite them in plain English that
  says what to actually do. Search all of `frontend/src` for any other place a file name,
  script, process, or flag reaches the screen.
- **The three-way naming split.** The app's most important status is called something different
  in at least three places. Find them, pick the name the owner already uses out loud
  ("Confirmed" / "Success (2 of 2)" — check `StatusLegend.tsx`, `QueueCard.tsx`, `RunLogPanel.tsx`
  and the Slack report), and make every surface agree.
- **Two competing tooltip mechanisms.** The interface has more than one way of doing hover
  tips. Consolidate onto one, keeping the behaviour of whichever is better (the portal-based
  one escapes clipping, which the CSS one cannot). Do not lose any tip's content.

### 3. Systematize the type scale — build the mechanism, leave the numbers tunable

There are 23 distinct font sizes in `frontend/src` and no shared scale. The smallest text a
user must READ is 6.5px. Card titles use a shrink-to-fit rule (`titleFit` in `QueueCard.tsx`)
that steps down to 8px and clamps to three lines, and they still clip.

Do this:

- Define **six sizes** as CSS custom properties in `index.css`, in one clearly-marked block, with
  a comment above each saying what it is for. Pick sensible starting values with a floor around
  9–10px for anything a user must read, and say in a comment that the owner is expected to tune
  these — that block is the one place tomorrow's session will touch.
- **Migrate every one of the 23 sizes** onto the scale. Where a value does not map cleanly,
  choose the nearest scale step and note the ones you were unsure about in your report.
- **Give card titles the room they need** so the shrink-to-fit steps and the clipping both go
  away. That means the title plate gets taller and the card grows — check the grid still reads
  well at the six-column width the owner runs, and at the 1200px and 900px breakpoints.
- Do the same for **weights** (there are already only four — verify and lock it) and **letter
  spacing**.

**Do not** invent a new visual direction. The app has a settled look — glass panels, teal
accent, 13px radius — and you are making its type consistent, not redesigning it.

### 4. Keyboard, focus and dialogs — an entire lens at 58, and none of it is visual taste

- **Visible focus.** There is no keyboard focus ring anywhere. Add one, from the existing accent
  token, on every interactive element. It must be visible in both themes.
- **Dialogs.** `Modal.tsx` (70 lines, used by 14 files) has no Escape handler, no focus trap, no
  `role="dialog"`, no `aria-modal`, and no autofocus. Fix all five. Only `DateField.tsx` and
  `TimeField.tsx` currently carry dialog roles — bring the rest in line.
- **Hover-only controls.** The heart and the × on each queue card appear only on hover
  (`opacity-0 group-hover:opacity-100`). They must be reachable another way — keyboard focus at
  minimum. Search for every other hover-only affordance and do the same.
- **Hit targets.** The Rows slider in `RunLogPanel.tsx` is `h-1` — four pixels tall. Give it a
  real target without changing how it looks (a transparent padded wrapper is the usual answer).
  Check the calendar day cells in `ScheduleMiniCalendar.tsx` too.
- **Labels.** Anything that is icon-only needs an accessible name.

### 5. Report and stop

Write `LOOKS_OVERNIGHT_REPORT.md` in the repo root covering:

- What you changed, grouped by the five items above.
- **Every check you added, and the mutation you used to prove it can fail.**
- The type scale you chose, the six values, and your reasoning — flagged clearly as the thing
  the owner is expected to tune.
- Anything you found that needs the owner's eye, with your recommendation. In particular:
  the hover behaviour that brightens the picture behind a card's title (the name drops to about
  1.4:1 — see `.group:hover .qcard-shot` in `index.css`), and light mode showing 72% of each
  thumbnail against dark mode's 50%. **Do not fix either of those tonight.** Measure them,
  write down what you would do, and leave them.
- Anything you attempted and backed out of, and why.
- The suite count at the end, and the deploy-check result.

## Hard rules for this codebase — breaking any of these does real damage

- **Never put `backdrop-filter` or `backdrop-blur` on the queue cards.** It was proven to cause
  a white-lines rendering glitch in this app's browser engine. Large single panels are fine; a
  grid of hover-transformed cards is not.
- **Never cap which items animate by index.** A limit on the set of animated elements shows as
  a visible line across the grid. This has now shipped twice. The cap belongs on the delay
  (`--cascade-cap`), never on the set.
- **Never restart, kill, or launch the app.** If it turns out to be running, skip the checks that
  need a browser, do everything else, and say so in the report.
- **Run `build.bat` after every frontend change**, then deploy the changed files to
  `%LOCALAPPDATA%\Programs\OTOY Automation` and run `python -X utf8 verify_deploy.py` until it
  reports clean.
- **Use `python`, never `python3`** — `python3` triggers a Microsoft Store popup on this machine.
- **Commit after each of the five items**, with a message explaining what and why. This repo has
  no remote and about ninety commits live on one disk, so a lost step is lost for good. Run
  `python -X utf8 backup_history.py` before you start.
- **Run `python -X utf8 tests/run_all.py --fast` after every item** and do not proceed on a
  failure. Run the full sweep before you finish.
- **Do not touch the Python automation engine tonight.** Tonight is the interface only.

## How to work

You are operating autonomously. The owner is asleep and cannot answer questions, so asking
"Want me to…?" or "Shall I…?" will block the work. For anything reversible that follows from
this brief, proceed without asking. If you genuinely cannot complete an item, do the rest and
say plainly in the report what is missing and why.

Before ending your turn, check your last paragraph. If it is a plan, a question, a list of next
steps, or a promise about work you have not done, do that work now with tool calls. End only
when all five items are complete or you are blocked on something only the owner can decide.

Deliver what is asked at the scope asked. Do not add features, refactor beyond what these items
require, or introduce abstractions for hypothetical future needs. If you think an item here is
mistaken, say so in the report in a sentence and do it anyway.

Verify your own work as you go — but do not add verification scaffolding to the codebase beyond
the checks specified in item 1, and do not use subagents to double-check yourself. Verification
belongs in your main loop.
