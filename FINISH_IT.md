# Finish it — the one prompt

> Paste the block at the bottom. Everything above it is the reasoning, so the prompt itself can
> stay short and you can re-paste it as many times as it takes.

## Why the scores were falling, in one paragraph

The panel score is not a total of what is right — it is a judgement formed from what is still
**findable**. A reviewer never awards points for a bug that is absent; the bug simply goes
unmentioned. And each reviewer has a fixed budget of attention: it reads for ten minutes and
surfaces about five significant gaps. Clear the shallow ones and it goes deeper and finds five
deeper ones, so the count of gaps stays flat and the score stays flat. Meanwhile every fix here
ships with a comment explaining the defect, which hands the next reviewer a map of the weak spots.
Measured against the peak round on the identical instrument, five categories moved **87→84, 86→82,
78→74, 82→78, 78→87** — average 82.2 → 81.0.

**The one that rose is the one that was finished.** Documentation was worked end to end: +9. The
four that were skimmed each lost about four. That is the whole instruction: **finish a category
before starting the next one.**

## What "finished" means

A category is finished when every item for it in `OPEN_DEFECTS.md` is either

- **closed** — fixed, with a check that goes red if it comes back, and that check mutation-proven
  (break the guarded thing, see it fail, restore); or
- **refused** — with the reason written into the file, because some items are wrong (three already
  were: a "dead cache" that works, three "dead scripts" that are working CLI tools, and one
  reviewer's pool counts that were simply miscounted); or
- **escalated** — in section G, because it is the owner's call and not a code question.

Nothing else counts. A partial pass on five categories reads as no progress at all.

## Order, and why

1. **Section A — correctness and data safety.** Wrong results are worse than slow ones, and this
   app's entire output is a verdict about whether a model works. Two of these fail *open*: a
   credits gate that turns "not enough credits" into "Create accepted", and six helpers that
   answer permissively when they throw.
2. **Section D — testing.** Until the suite can catch a regression, every later fix is unverified.
   ~37 assertions currently cannot fail; the detector that should find them sees only two shapes.
3. **Section B — performance.** Mostly mechanical and mostly large: pretty-printing on two hot
   files costs 4× the serialisation, and the catalogue is written once per model in a loop where
   the fix already exists 70 lines above.
4. **Section C — look.** Then **E — structure**, then **F — documentation** (already the strongest).

## The scoring rule

Do not re-run reviewer panels to check progress. It was tried five times; on identical code the
same category read **61, 78, 68, 70, 64**. Score by counting closed items in `OPEN_DEFECTS.md`.

Run the peak panel **once**, at the end, when a section is genuinely finished. The five prompts are
saved in `tests/peak_panel_prompts/`; they are neutral, carry an explicit 100/90/75/50/25 scale,
say *"do not grade generously and do not grade harshly"*, and mention no previous score. Any
deviation from those five files is a different instrument and the comparison is void.

---

## THE PROMPT

```
Work OPEN_DEFECTS.md in this order: A, D, B, C, E, F. Finish each section
completely before starting the next — a partial pass across all of them is what
made the scores flat, and the one category that was finished gained 9 points.

For every item:
  - Fix the CLASS, not the instance. Sweep for every other place the same defect
    exists and tell me what else the fix covered. Nearly every bug found here has
    been one of a pair where only one half was fixed.
  - Add or repair a check that goes red if it returns, and MUTATION-PROVE it:
    break the guarded thing, confirm red, restore. A check you have not seen fail
    has not been tested.
  - Tick the item off in OPEN_DEFECTS.md, or mark it refused with the reason.
    Some items are wrong; say so rather than inventing a fix.

Run the gate after every item and build.bat after any frontend change. Commit per
section, not per item. Never leave the tree red.

Section G is mine to decide. Ask, don't guess. Same for anything that changes how
the app looks or spends credits.

Do not re-run reviewer panels to measure progress — score by items closed. When a
section is finished, run the five prompts in tests/peak_panel_prompts/ verbatim
and give me the before/after against 87/86/78/82/78.

Stop and tell me if an item is wrong, already fixed, or would break something.
Three already were.
```

---

## Two things outstanding that are mine, not the code's

- **69 orphaned Windows scheduled tasks** under `\OTOY Automation\`, created by test sweeps on
  2026-08-16, all set to fire at 19:42. Each will spawn a process, find no matching schedule,
  delete itself and exit — self-healing but messy, and the suite should not be creating them.
  `tests/README.md` says leaving one behind is "worse than no test". Needs cleaning and a fix at
  the source; deleting 69 entries from your Task Scheduler is your call.
- **Three tracked junk files at the repo root**: a 1.6MB file literally named `.json`, plus
  `g.json` and `rev.json` — refactoring-tool dumps. `rev.json` has zero references; the other two
  need checking before removal.
