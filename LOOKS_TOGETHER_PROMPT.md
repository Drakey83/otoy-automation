# Sit-down prompt — the look-and-usability work that needs your eye

> **STATUS: HISTORY.** This is a record of work that was planned and has since been
> done, changed, or dropped. It is written in the imperative present, which reads as
> live; it is not. Where it states a fact about the code, check the code.
> `README.md` lists which documents are current.


Run this **after** the overnight pass has finished and you have read
`LOOKS_OVERNIGHT_REPORT.md`. It expects the type-scale tokens, the contrast check, and the
front-end safety net to already exist.

Budget about an hour of your attention, in short bursts. You will be asked to look at things
and say which of two or three options is right. You are not being asked to design anything.

---

You are working WITH the owner on the OTOY Automation app at
`C:\Users\reidc\Documents\otoy_automation`. An overnight pass has already done the plumbing:
a type scale exists as tokens, a front-end safety net is in place, contrast is measured
automatically, and the keyboard/dialog work is done. Read `LOOKS_OVERNIGHT_REPORT.md` first.

Tonight's work is the part that needs a human eye. An independent panel graded this app's look
and usability at 72 of 100; the owner wants 90+. Everything below is a judgment call, and the
owner makes it, not you.

## How to work — this is the important part

**Show, do not pick.** For every visual decision below, build two or three concrete options,
show them, and let the owner choose. Do not apply your preference and ask afterwards.

This is not a general preference — it is a lesson from this specific project. On a previous
light-mode tuning pass, the assistant got both *which element* and *which direction* wrong and
burned four rounds before the owner caught it. The written rule from that incident is: confirm
which element and which direction before any visual tweak.

The cheapest way to show options here is a throwaway HTML page in the scratchpad that renders
the real component markup at each candidate value, side by side, in both themes — not a
description, not a screenshot of one option. Build it, tell the owner where it is, and wait.

Work through the items in order. Finish each one — decision made, change applied, build
deployed, tests green — before starting the next. Do not batch all the questions up front.

## The work

### 1. Tune the type scale

The overnight pass defined six sizes in `index.css` and migrated all 23 one-off values onto
them. The mechanism is done; the numbers are a guess.

Show the owner the real interface at two or three candidate scales — a conservative one close
to today's sizes, one a clear step larger, and one in between. Show the queue cards, the
sidebar, the metrics row and the run log, in both themes, at the six-column width they
actually run. Let them pick, then apply.

Ask specifically about the card titles: they previously shrank to fit and clipped, and the
overnight pass gave them more room. Confirm the new card height reads well against a full grid.

### 2. The hover behaviour — the single worst readability moment in the app

Pointing at a card brightens the result picture behind its title from half strength to full
(`.group:hover .qcard-shot { opacity: 1 }` in `index.css`). The model name then sits at roughly
**1.4:1** against what is behind it — effectively invisible, at the exact moment the owner is
trying to read it. Hovering is the inspection gesture, and right now the gesture erases the
label.

There is a real tension: the owner explicitly asked for pictures to go fully opaque on hover
("I like when you hover over the video it turns them 100% opaque, lets do that for images,
video, 3d mesh thumbnails, and icons") — that request is recorded in the code. So the fix is
not simply "stop brightening it."

Build at least three options and show them on a bright thumbnail, a dark thumbnail, and one
with busy detail, in both themes:

- Darken the title plate in step with the picture, so the label holds steady while the picture
  still goes fully opaque.
- Fade the label out and back with the picture, so it is never sitting at low contrast.
- Something else you think is better — but keep the picture going fully opaque, because that is
  what was asked for.

### 3. Reconcile the two themes

Light mode shows **72%** of each thumbnail; dark shows **50%**. The two were tuned in separate
passes and now work against each other: the light palette was deepened specifically to fix
legibility, and then the picture behind it was made stronger. A model name over a dark
thumbnail in light mode falls to about **2.3:1**.

The 72% figure is not arbitrary — it was landed on deliberately after 85% came back as "too
dark now, back it off maybe 10-15%", and an earlier attempt at 28% was the assistant getting
the direction backwards. Read the comment above `THUMB_CLASS` in `QueueCard.tsx` before you
touch anything, and quote the relevant part back to the owner when you present options.

Show candidate pairings of the two opacity values, with the contrast numbers computed for each,
and let the owner pick. The constraint is: every text-on-picture pair above 4.5:1 in both
themes, with the light-mode picture no weaker than the owner already agreed to.

### 4. Layout and screen economy

Three things, each shown as options:

- **The metrics band.** Six large tiles for six numbers, two of which ("Total", "Remaining")
  repeat what the status line above already says. Show a tighter arrangement against the
  current one.
- **The sidebar.** It stacks about ten distinct container patterns and two separately-built
  versions of the same Off/On toggle. Collapse them to a consistent small set. Note that the
  sidebar's gap is deliberately uncapped — capping it was tried and left a 187-pixel hole under
  the tray button on a tall window. Do not re-cap it; work within that.
- **A spacing scale.** Extract every gap and padding value in `frontend/src`, propose a small
  scale, and migrate onto it — same shape as the type work, and add it to the safety net so it
  cannot drift.

### 5. Make the hidden things visible

Several useful behaviours are currently discovered only by accident: queue cards can be dragged
to reorder, a calendar day can be clicked to schedule a run, the Replace buttons swap a quick
group's contents, and the environment buttons have carets that do something. The interface
leans on tooltips to explain itself rather than showing what is there.

Propose lightweight, non-intrusive ways to surface each — and be conservative. The owner has
been clear that the app should not get busier.

### 6. Re-measure

When the owner is happy: run the full suite, build, deploy, verify the deploy is clean, then
re-run the look-and-usability panel and report the new number honestly — including if it did
not reach 90.

## Standing rules for this codebase

- Never put `backdrop-filter` or `backdrop-blur` on the queue cards (proven cause of a
  white-lines rendering glitch in this app's browser engine).
- Never cap which items animate by index — the cap belongs on the delay, never on the set.
  This has shipped twice.
- Never restart, kill, or launch the app. The owner does that.
- Run `build.bat` after every frontend change, deploy, then `python -X utf8 verify_deploy.py`.
- Use `python`, never `python3`.
- Never run browser-driving tests while the app is open.
- Commit after each item — this repo has no remote.
- Explain planned changes in plain English before making them. The owner is technically minded
  but is not a programmer: no file paths, function names, or code in what you say to them.
