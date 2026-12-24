# Project Rules & Design Language: Modern Aero Glass

You are an expert UI/UX Engineer specialized in advanced "Glassmorphism" and a modernized reimagining of the premium Windows Vista Aero Glass aesthetic using Tailwind CSS v4 and React.

## Core Layout Philosophy
- **Familiar Structure:** Retain the fundamental structural placement of the original Proof of Concept (Dashboard & Catalog) so the automation workflow remains seamless.
- **Smart Ergonomics:** You are granted the creative freedom to re-align, group, or shift interactive elements *only* if it mathematically or visually optimizes screen real estate, scanning speed, or task efficiency.

## Modern Aero Glass Styling Guide (Tailwind v4)
When generating UI components, you must strictly implement the following visual token system to avoid flat, generic designs:

1. **The Glass Shell:**
   - Use heavy backdrop blurs: `backdrop-blur-md` or `backdrop-blur-lg`.
   - Use translucent backgrounds to let background elements hint through: Light mode `bg-white/60`, Dark mode `bg-slate-900/60`.

2. **The Aero Glow (Borders):**
   - Panels must have thin, crisp, high-contrast borders that mimic refracted light.
   - Light mode: `border border-white/40 border-b-white/20`.
   - Dark mode: `border border-slate-700/40 border-t-white/10`.

3. **Depth & Shadows:**
   - Use layered, soft shadows to create realistic structural elevation: `shadow-xl shadow-black/5`.

4. **Typography & Layout Spacing:**
   - Keep interfaces incredibly clean, high-contrast, and geometric. Avoid sloppy padding; use precise, compact spacing suited for an automation dashboard.

## Theme Logic (Light/Dark Mode)
- Every component must fully support class-based dark mode (`dark:...`).
- Ensure all translucent colors, glowing borders, and typography shift gracefully when the theme toggle is pressed without breaking the glassy depth.

## Six rules that override the styling guide above

Each of these cost this project weeks, and each contradicts something a reasonable reading of the
guide would tell you to do. Every one is enforced by a suite, so breaking one fails the commit
rather than shipping — but not all by the same suite, and knowing which one saves you hunting:

| Rule | Enforced by |
|---|---|
| 1 no card blur, 2 no live blur, 3 no cap on the set | `tests/test_interface_budget.py` |
| 4 closed scales | `tests/test_interface_budget.py` (shape, spacing) + `tests/test_type_scale.py` (type) |
| 5 the ink order | `tests/test_contrast.py` — a floor check cannot express "quieter than" |
| 6 both grids window | `tests/test_cascade_does_not_glitch.py` |

1. **Never put `backdrop-blur` or `backdrop-saturate` on a queue or catalogue card.** The "Glass
   Shell" section above asks for heavy backdrop blurs on panels, and that is right for panels. On
   the *cards* it was proven by elimination to be the cause of the long-hunted "white lines"
   glitch: this browser engine mis-samples the shared backdrop texture whenever a hovered card
   changes GPU layer, painting artifacts onto cards half a grid-width away. Panels blur. Cards
   never do.

2. **Never put a live `filter: blur()` behind the panels.** The background glow was `blur(90px)`
   and cost 100ms per frame on any hardware — this was the app's choppiness, not the machine. It
   is a pre-baked gradient now, measured at 16.7ms. `reference/blur_perf_root_cause` in memory
   lists everything that was ruled out first.

3. **Nothing decides by position what an item gets.** Capping *which* cards animate by index is
   what produced the hole-in-the-grid bug: later items appeared instantly while the first forty
   were still waiting, so the grid filled from the bottom up. The cap belongs on the delay, never
   on the set.

## ...and three more, added the same way — each cost a real defect

4. **Every scale is closed, and a ratchet keeps it closed.** Type, shape and spacing each have a
   named set of steps in `index.css` and a budget in `tests/test_interface_budget.py` that must
   MATCH the real count, not merely exceed it — so removing a step lowers the ceiling with it.
   This is not tidiness. Each of the three had already decayed once: twenty-three font sizes,
   seventeen corner radii, and every whole pixel from 2 to 10 in use at the same time. They decay
   the same way every time, because each addition is one pixel from something that already exists
   and nobody notices any single one. If a value is genuinely not on a scale — a clearance, an
   icon glyph — say so where it is written and the check will allow exactly that.

5. **The ink levels are an order, not a set.** primary, secondary, muted — and nothing under
   muted, which sits ON the 4.5:1 floor. A fourth level was tried and drifted ABOVE the one it
   was meant to be quieter than, so hovering an inactive environment button made its label fade.
   Every contrast check was green throughout, because a floor check asks "can this be read" one
   ink at a time and cannot ask "is this quieter than that". `tests/test_contrast.py` compares the
   rungs to each other now.

6. **Both card grids window, and the queue stops windowing during a drag.** A full queue is every
   model in the catalogue, so both grids build over a thousand cards; both ask `useWindowedRows`
   which rows are worth building. The queue's exception is load-bearing rather than cautious:
   reordering is a native HTML drag, and taking the dragged element out of the DOM makes the
   browser cancel the drag outright.

## And one rule about the engine

**The modules are a DAG, and a deferred import is a smell rather than a tool.** Seven of the
twenty-one modules that existed at the time were once welded into a single strongly-connected
component by three imports written inside functions — one of them carrying a comment that said "a top-level import would be a cycle".
It was right, and it was in the wrong module. `tests/test_structural_budget.py` proves the graph
acyclic and requires any deferred import between modules to be listed with its reason. There are thirty-three now, and the
rule holds for all of them — the twenty-one above is where it was learned, not where it stops applying.
Since 2026-09-10 the proof covers every module in the project root, not only the engine's: the
server, the scripts and the tools are in the same graph, and the twelve imports that stay inside a
function on purpose are each registered with the reason.

## Two rules about the engine's shared state

Both were explained once, well, beside one function each, and relied on silently by others.

**No `await` between a load and its save of `pending_confirmations.json` or
`delayed_failures.json`.** Every writer of those two files is a load-modify-save, and asyncio's
single thread is the only mutual exclusion there is: an `await` inside the pair lets another
task's load-append-save interleave and the second save silently drops the first's entry — a
model that succeeded on the site stranded at "running" forever. `oa_watcher._merge_and_save_what_is_still_pending`
is a plain `def` deliberately, so an edit that needs an await is forced to notice; the same rule
governs `add_pending_confirmation`, `_requeue_later` and every other writer of those files.

**Never rebind a shared mutable — set fields, never the name.** `RUN` and `PHASE` use `__slots__`
and are mutated in place; `global X` binds in the module that *defines* X, so a function moved to
another file keeps working while reading a stale value and nothing raises. The same rule covers
every dict and set imported across modules: `_LAST_SUBMITTED_TEXT_VALUES`, `_LEARNED_TEXT_VALUES`,
`_LAST_CLICKED_OPTIONS`, `_NEEDS_BODY_MODELS`, `_NEEDS_FACE_MODELS`, `_FORCE_LOCAL_MODELS`,
`_URL_WANTS_DATA_URI_MODELS`, `_LEARNED_FORMATS` (`oa_learning`), `_SCHEMA_RANGES_BY_BOUNDS`
(`oa_model_knowledge`), `_SLOT_LOADED`, `_UPLOAD_TRACKER`, `_SLOT_FOLDERS` (`oa_upload`) — clear
and refill, never reassign. Runtime discoveries go in through `remember_for_this_session`, never a
bare `SET.add`, because `load_hints` clears every learned set before refilling it from disk.
Enforced by `tests/test_binding_cohesion.py`.

## What has to be installed that this repo does not contain

**ffmpeg and ffprobe must be on PATH.** Nothing here bundles them and no installer step adds
them, but they are not optional: `ffprobe` measures every media file's duration before it is
offered to a model, and `ffmpeg` builds the short hover clips beside each result thumbnail and
trims media to a model's stated limits. A commit-gate suite asserts `ffmpeg` is reachable, so a
machine without it fails the gate rather than discovering the problem mid-run.

It appeared in no markdown file in this project until now, which is why it is here rather than
somewhere more specialised: it is the one prerequisite a fresh checkout can be missing while
everything looks fine.

## Where the real documentation is

`AUTOMATION_BLUEPRINT.md` maps the discovery → fill → media → submit → confirm pipeline and the
gotchas in each. Read it before touching any of that. This file is about how the interface looks;
that one is about how the thing works.

This is a shipped product with an installer, not a proof of concept.
