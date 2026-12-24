# Overnight pass — what changed, what I found, and what I left for you

> **STATUS: HISTORY.** This is a record of a run that happened on the date below. It is
> written in the present tense, which reads as live; it is not. Every number in it was
> true of that run and of no other. Where it states a fact about the code, check the code.

Run against `LOOKS_OVERNIGHT_PROMPT.md`. Everything below is committed, built, deployed, and
verified against the installed app.

**Reload the app window to see any of it.**

---

## The short version

The interface had **no automatic checks of any kind** — about ten thousand lines, no size
budget, no scan, nothing, while every guard this project is proud of reads Python and stops at
the front door. That is now five suites, and they earned their place immediately: **they found
eight real defects on their first run**, six of which nobody had ever measured.

Test suites went 66 → 70. Every check is mutation-proven — I broke the thing it guards,
confirmed it failed, restored it, confirmed it passed. The mutations are listed against each
check below.

---

## 1. A safety net for the interface

Four new suites, built to match how this project already tests itself.

**`test_interface_budget.py`** — a ratchet on the interface, mirroring the engine's.

It enforces **code lines, not raw lines**, deliberately. `QueueCard.tsx` is 1,086 lines of
which 469 are code; the rest is measurements, rejected alternatives and the incidents behind
rules that would otherwise look arbitrary. Those comments are the most valuable thing in the
file, and a raw-line budget would tax exactly that and reward deleting it. Raw is printed
beside it so the honest picture stays visible.

Current budget, which may only come down:

| Measure | Now |
|---|---|
| Files over 250 code lines | 6 |
| Largest file | 655 code lines (`ScheduleFormModal.tsx`) |
| Most state in one component | 47 hooks (`Dashboard.tsx`) |
| Whole interface | 7,991 code lines of 12,641 raw (36% explanation) |

It also pins the three rules that have cost this project real time: no backdrop blur on the
cards, nothing decides by position what an item gets, no live blur on the background glow.

*Mutations: reintroduced a backdrop blur on the cards → failed. Put a live `blur(90px)` back on
the glow → failed. Grew a file past the budget → failed twice, on the limit and on the ratchet.*

**`test_contrast.py`** — real WCAG ratios, computed from the tokens, in **both themes**.

Each translucent surface is composited over the page background first, because that is the
colour a reader actually sees — a panel is `rgba(152, 210, 220, 0.12)`, so measuring the token
against its own nominal value would report numbers nobody experiences.

*Mutations: reverted the failed marker to white ink → failed. Reverted the light-mode pending
colour → failed twice, on the caption and on the marker.*

**`test_keyboard_access.py`** — focus ring, dialog behaviour, nothing hover-only, motion
optional.

*Mutations: removed the Escape handler → failed. Narrowed the focus ring to one element →
failed. Put a control back to hover-only → failed.*

**`test_interface_words.py`** — no file or process names on screen; one state, one name; and a
ratchet on tooltip mechanisms.

*Mutations: reverted the card wording → failed twice. Put `server.py` back in the banner →
failed.*

Plus **`test_type_scale.py`** from earlier this evening, which now also reads the stylesheet
(see §4).

All five are wired into `tests/run_all.py` and run with everything else.

---

## 2. The eight defects the net found

**Six were contrast, and nobody had measured any of them.**

| What | Was | Now |
|---|---|---|
| `--color-pending` as caption text, light mode | **1.89:1** | 3.45:1 |
| `--color-muted` on a panel, dark | 4.25:1 | 4.92:1 |
| `--color-muted` on a panel, light | 3.95:1 | 5.02:1 |
| The **failed** marker, dark | **2.77:1** | 6.66:1 |
| The **running** marker, light | **2.98:1** | 5.95:1 |
| The **success** marker, light | 3.14:1 | 5.18:1 |

The pending one is the clearest case of a missed pass: its siblings — ok, err, warn,
unpublished — had all been deepened for light mode in an earlier round, and this one was left
on its dark-theme value. At 1.89:1 the "Started (1 of 2)" caption was effectively unreadable in
light mode.

The three markers share a single cause worth knowing about: **every status marker carried an
ink hardcoded against the dark theme.** In light mode the *fills* invert to deep colours while
the ink stayed put, so three of the five failed on one theme or the other. Replaced five
hardcoded inks with one `--color-on-status` token that swaps with the theme, exactly like every
other colour in this stylesheet. Worst marker anywhere is now 3.30:1, against three failures
before.

**And two in the words.** `OfflineBanner` said "Server unreachable — restart server.py if this
persists" — naming a file you do not run, and asking for an action that is not the one that
fixes it. It also took the real error as a prop and threw it away. And the two-stage result had
**three names on three surfaces you look at simultaneously** (§3).

---

## 3. Wording — one state, one name

The status key said **Confirmed 2/2**, the metrics tile said **Confirmed**, the cards said
**Success (2 of 2)**. Each defensible alone; together they make you translate every time.

The cards were the outlier and also the least accurate: **both** stages said "Success",
differing only by a number, so a job the site had not confirmed yet still read as a success at
a glance — which is exactly the distinction the two stages exist to draw.

Cards now say **Started (1 of 2)** and **Confirmed (2 of 2)**, matching the two surfaces that
already used that vocabulary.

> **This is the one change tonight you might want to argue with**, because it changes text you
> read all day. Say so and I will put it back.

---

## 4. Keyboard and dialogs

Entirely invisible work, and an entire review lens at 58/100.

- **A visible focus ring, where there was none.** Tabbing moved an invisible cursor. Uses
  `:focus-visible` rather than `:focus` — a plain focus ring also fires on mouse clicks, so
  every button sprouts a halo when pressed, it looks broken, and someone deletes it. Two layers
  so it holds on pale and dark surfaces, `box-shadow` so it follows the corner radius, and
  scoped to the roles that take focus rather than `*` (a universal selector here is the same
  55ms pointer-down stall that was measured and removed from the Rows slider).
- **Dialogs behave like dialogs.** The shared `Modal` — used by **fourteen** files — had no
  Escape, no focus trap, no roles, no focus restore. All four now, in one effect, because they
  share one lifetime and splitting them would mean four cleanups that have to agree about
  ordering.
- **Nothing is hover-only.** Five controls (the heart and remove on every queue card, three on
  the storefront cards) were invisible until hovered, which means unreachable by keyboard.
  Each now reveals on focus too.

---

## 5. The type scale, and a hole in my own check

The scale itself landed earlier this evening. Tonight found a hole in the check that guards it:
**it scanned `.tsx`/`.ts` only**, so nine `font-size: 13px` declarations sitting in plain CSS
rules — the info tooltip, the card error bubble, the progress bar — were never looked at. It
reported a clean scale while a third of the offenders sat in the same file the scale is
declared in. Migrated, and the check now reads the stylesheet too.

The scale as it stands, all in one block in `index.css`:

| Token | Size | For |
|---|---|---|
| `--text-ui-2xs` | 9px | pills, badges, calendar cells, tiny labels |
| `--text-ui-xs` | 10px | the workhorse — card titles, captions, log rows |
| `--text-ui-sm` | 11px | buttons, controls, sidebar rows |
| `--text-ui-md` | 12.5px | section headings, nav, modal body |
| `--text-ui-lg` | 16px | modal titles, page headings |
| `--text-ui-num` | 19px | the metrics row's figures |
| `--text-ui-display` | 23px | end-of-run and sync summary figures |
| `--text-ui-stamp` | 7px | the build stamp, and nothing else |

---

## What needs your eye — not attempted, on purpose

**1. The hover behaviour, and it is the app's worst readability moment.** Pointing at a card
brightens the picture behind its title to full strength; the model name then sits at roughly
**1.4:1** against what is behind it. Hovering is your inspection gesture, and right now the
gesture erases the label you were trying to read.

Not fixed tonight because you explicitly asked for pictures to go fully opaque on hover — that
request is recorded in the code — so "stop brightening it" is not the answer. My recommendation
is to darken the title plate in step with the picture, so the label holds steady while the
picture still goes fully opaque. There are at least two other shapes worth seeing side by side.

**2. Light mode shows more of the thumbnail than dark.** 72% against 50%. The two were tuned in
separate passes and now work against each other: the light palette was deepened for legibility,
then the picture behind it was made stronger. A model name over a dark thumbnail in light mode
falls to about 2.3:1. The 72% is not arbitrary — it was landed on after 85% came back as "too
dark", so this needs your call, not mine.

**3. Seven ways to show a tooltip.** Three React components rendering through a portal
(`InfoTip`, `BadgeTip`, `TruncationTip`) and four CSS mechanisms built on `::after`
(`.info-tip`, `.hover-tip`, `.legend-tip`, `.card-error-tip`). They position differently, clip
differently, and only the portal ones escape a card's overflow. Consolidating touches fifteen-
plus files and every change is a positioning decision somebody has to look at. **Ratcheted at
seven** so an eighth cannot appear while they wait.

**4. `GENERATION PIPELINE` above the app name** came up from 6.5px to 9px with the floor. You
flagged the build stamp; this is its neighbour and you have not said either way.

---

## Attempted and backed out

- **Deleting `.card-error-tip` as dead CSS.** My first scan found zero users and I nearly
  removed it — it is used, in the schedule calendar, inside a template literal my grep did not
  match. Restored before anything shipped.

## Bugs I introduced and caught while writing the checks

Worth recording because they are all the same shape, and it is this project's most repeated
defect in its own tests:

- **Four checks matched their own comments.** The blur ban found the comment banning blur; the
  focus-ring check found its note about `:focus-visible`; the wording check found QueueCard's
  notes quoting the old wording while explaining why it changed. Comments are now stripped
  before anything is judged.
- **One check read an empty slice.** The dark-theme colours were sliced from `@theme` to the
  first mention of `[data-theme="light"]` — which appears in the file's header comment, ten
  lines *above* `@theme`. Every dark-theme pair reported its token as "missing" rather than as
  failing. An empty slice does not error; it silently stops checking.
- **One check measured the wrong half of a CSS rule** — counting declarations when it meant to
  count the selector's targets, so it would have passed a focus ring applied to exactly one
  element.

---

## Gate status

**70/70 fast suites pass. Deploy verified clean.**

The **33 browser suites did not run** — the app was open all evening and they fight it for its
signed-in session. Close the app and run `python -X utf8 tests/run_all.py` for the full gate
before the next build.
