# The interface

React 19 + Tailwind v4, rendered inside a Tauri/WebView2 window that loads it from the app's own
local server. This replaced the Vite starter text that sat here, which described Oxlint config for
a project this is not.

## Building it

```
build.bat          (from the repo root)
```

That runs the React build and copies the output into `_ui\`, which is what the window loads. For an
everyday interface change that is all you need — rebuild, then reload the window. You do **not**
need to rebuild the native shell unless `src-tauri\` changed, which is `build_shell.bat`.

`npm run build` alone is not enough: it writes to `frontend\dist\` and the window never looks there.
`verify_deploy.py` will tell you if you make that mistake, and it has caught it twice.

## Where the decisions live

| | |
|---|---|
| `src/index.css` | Every design token, in one `@theme` block: the type scale, the shape scale (radii and letter-spacing), both colour themes, every animation. Values are tuned here and nowhere else. |
| `src/ui.ts` | What a button looks like, what a section heading looks like. Exported as class strings rather than components — the elements carry their own handlers and layout, and the note in that file explains why. |
| `src/components/` | One component per thing. `Modal.tsx` owns dialog behaviour for all twenty-two dialogs, across seventeen files; `BadgeTip.tsx` is the tooltip that escapes a card's clipping. |
| `src/hooks/` | Polling, mount pacing, window measurement. Most carry a comment naming the incident behind them; `useTheme`, `useMyFavorites` and `useEditVerificationPref` carry none, because nothing went wrong in them. Read that as "a comment means there is a story", not "every hook has one". |

## Six rules that override anything else you read

They are in `CLAUDE.md` with the full reasoning, and each is a check that fails the commit — though
not all in the same suite, which is worth knowing before you go looking for one:

1. **No `backdrop-blur` on a queue or catalogue card.** Panels blur; cards never do. It is the
   proven cause of the white-lines glitch. *(`test_interface_budget.py`)*
2. **No live `filter: blur()` behind the panels.** It cost 100ms a frame. The glow is a pre-baked
   gradient now. *(`test_interface_budget.py`)*
3. **Nothing decides by position what an item gets.** Capping *which* items animate — or render, or
   get a delay — is the hole-in-the-grid bug, and it has arrived by three different routes.
   *(`test_interface_budget.py`)*
4. **Every scale is closed, and the budget must match reality exactly.** Type, shape and spacing.
   Removing a step lowers the ceiling with it; adding one fails until you edit the budget, which is
   the point. *(`test_interface_budget.py` for shape and spacing, `test_type_scale.py` for type)*
5. **The ink levels are an order, not a set.** primary, secondary, muted — and nothing below muted,
   which sits on the 4.5:1 floor. A fourth level drifted *above* the one it was meant to be quieter
   than while every contrast check stayed green, because a floor check asks "can this be read" one
   ink at a time and cannot ask "is this quieter than that". *(`test_contrast.py`)*
6. **Both card grids window, and the queue stops windowing during a drag.** A full queue is the
   whole catalogue. The drag exception is load-bearing rather than cautious: reordering is a native
   HTML drag, and taking the dragged element out of the DOM cancels it outright.
   *(`test_cascade_does_not_glitch.py`)*

There is a seventh, about the engine rather than the interface — the modules are a DAG and a
deferred import is a smell rather than a tool. `CLAUDE.md` has it.

<!-- MAP:START -->
## The map: what renders what, and where the state is

Generated from the tree rather than written from memory — `tests/test_the_interface_is_mapped.py`
rebuilds this section and fails if a component is added, renamed or removed without it appearing
here. There was no map at all before, which is why a 1,205-line card and a 940-line modal could sit
in the tree with nothing pointing at them.

**State starts in one place and travels down.** There is no context and no store: `App.tsx` calls
16 of the 39 hooks and passes what they return down as props. That is a real
design position, not an oversight — every value has exactly one owner and the path from a change to
a repaint is readable — but it is why the prop counts below are what they are. Anything wanting to
share state between the two pages has to go through App.

| Renders | Lines | Props | Rendered by |
|---|---|---|---|
| `App` | 875 | — | `main` |
| `Dashboard` | 1081 | 20 | `App` |
| `Catalog` | 383 | 10 | `App` |
| `AddModelsPanel` | 397 | 4 | `Dashboard` |
| `AnimationsToggle` | 25 | 2 | `App` |
| `AnswerText` | 152 | 2 | `ClaudePage` |
| `AppHead` | 171 | 3 | `Catalog`, `ClaudePage`, `Dashboard` |
| `BadgeTip` | 59 | — | `FavoriteHeart`, `ModelCard`, `QueueCard`, `TypeBadge`, `UnpublishedBadge` |
| `BatchActionsBar` | 70 | 9 | `Catalog` |
| `BatchDeleteModal` | 51 | 5 | `Catalog` |
| `CatalogKey` | 36 | — | `Catalog` |
| `ClaudePage` | 232 | 4 | `App` |
| `ClaudeRow` | 307 | 4 | `Dashboard` |
| `ConversationList` | 146 | 1 | `ClaudePage` |
| `CredentialsRefusedModal` | 99 | 3 | `App` |
| `CreditBalance` | 86 | 3 | `App` |
| `CreditIcon` | 40 | 1 | `App`, `CreditBalance` |
| `DateField` | 281 | 4 | `ScheduleFormModal` |
| `DiscoveryResultModal` | 162 | 4 | `App` |
| `DontShowAgain` | 26 | 2 | `EditVerificationToggle`, `SlackReportToggle` |
| `EditVerificationToggle` | 96 | 2 | `Dashboard` |
| `EnvironmentButton` | 60 | 6 | `EnvironmentSelector` |
| `EnvironmentEditPanel` | 160 | 7 | `EnvironmentSelector` |
| `EnvironmentSelector` | 152 | 3 | `Dashboard` |
| `EnvironmentSwitchConfirmModal` | 66 | 5 | `EnvironmentSelector` |
| `FavoriteHeart` | 94 | 4 | `ModelCard`, `QueueCard` |
| `FullRefreshModal` | 42 | 3 | `Catalog` |
| `GridMessage` | 59 | 3 | `Catalog`, `Dashboard` |
| `InfoTip` | 40 | 2 | `ClaudePage`, `ClaudeRow`, `Dashboard`, `EditVerificationToggle`, `EnvironmentEditPanel`, `MinimizeToTrayButton`, `QuickGroups`, `QuickGroupsCompact`, `ReportHostingField`, `RunControls`, `RunCostEstimate`, `ScheduleCalendarModal`, `ScheduleFormModal`, `ScheduleMiniCalendar`, `SlackReportToggle`, `SlackSetupModal`, `StatusLegend` |
| `MetricsRow` | 96 | 2 | `Dashboard` |
| `MinimizeToTrayButton` | 72 | — | `Catalog`, `Dashboard` |
| `Modal` | 279 | 9 | `BatchDeleteModal`, `ClaudeRow`, `CredentialsRefusedModal`, `Dashboard`, `DiscoveryResultModal`, `EditVerificationToggle`, `EnvironmentSelector`, `EnvironmentSwitchConfirmModal`, `FullRefreshModal`, `RunCompleteModal`, `ScheduleCalendarModal`, `ScheduleFormModal`, `ShortcutSheet`, `SlackReportToggle`, `SlackSetupModal`, `SyncModal`, `WelcomeModal` |
| `ModelCard` | 186 | 9 | `Catalog` |
| `OfflineBanner` | 33 | 1 | `App` |
| `PillBar` | 116 | 6 | `AddModelsPanel`, `Catalog` |
| `QueueCard` | 1421 | 19 | `Dashboard` |
| `QuickGroups` | 105 | 3 | `Dashboard` |
| `QuickGroupsCompact` | 172 | 5 | `Dashboard` |
| `ReportHostingField` | 80 | 3 | `SlackSetupModal` |
| `RunCompleteModal` | 164 | 9 | `App` |
| `RunControls` | 165 | 5 | `Dashboard` |
| `RunCostEstimate` | 82 | 4 | `App` |
| `RunLogPanel` | 387 | — | `Dashboard` |
| `SaveButton` | 84 | 5 | `RunLogPanel` |
| `ScanProgressBar` | 184 | — | `App` |
| `ScheduleCalendarModal` | 392 | 10 | `Dashboard` |
| `ScheduleFormModal` | 989 | 14 | `Dashboard` |
| `ScheduleMiniCalendar` | 273 | 4 | `Dashboard` |
| `SearchField` | 61 | 7 | `AddModelsPanel`, `Catalog` |
| `ShortcutSheet` | 42 | — | `App` |
| `SlackReportToggle` | 147 | 4 | `Dashboard` |
| `SlackSetupModal` | 248 | 7 | `Dashboard` |
| `SplitButton` | 98 | 7 | `BatchActionsBar` |
| `StatusBar` | 93 | 2 | `Dashboard` |
| `StatusDot` | 29 | 2 | `ReportHostingField`, `ScheduleCalendarModal`, `ScheduleFormModal`, `SlackSetupModal` |
| `StatusLegend` | 258 | 2 | `Dashboard` |
| `Switch` | 49 | 4 | `AnimationsToggle`, `ThemeToggle` |
| `SyncButton` | 87 | 1 | `Dashboard` |
| `SyncModal` | 42 | 2 | `App` |
| `ThemeToggle` | 18 | 2 | `App` |
| `TimeField` | 548 | 3 | `ScheduleFormModal` |
| `TruncationTip` | 64 | 5 | `ModelCard`, `QueueCard` |
| `TypeBadge` | 85 | 2 | `AddModelsPanel`, `BatchDeleteModal`, `DiscoveryResultModal`, `ModelCard`, `QueueCard`, `RunLogPanel` |
| `UnpublishedBadge` | 32 | — | `AddModelsPanel`, `ModelCard`, `QueueCard` |
| `WelcomeModal` | 34 | — | `App` |

A component whose only parent is itself, or none, is either the entry point or something reached by
a string rather than a tag — check before assuming it is dead.
<!-- MAP:END -->

## The scales are enforced, not suggested

`tests/test_type_scale.py` and `tests/test_interface_budget.py` ratchet the number of font sizes,
corner radii, letter-spacings and retyped shapes, each asserted to match reality exactly. A tidy-up
that removes one lowers the ceiling with it; adding one fails. If you need a new value, the edit is
to the budget file, which is the point.

## Testing it

The interface suites are Python, in `tests\`, and run with everything else via `tests\run_all.py`.
Four of them share the app's signed-in browser and cannot run while it is open. A commit-time
sweep (`--fast`) defers a suite on EITHER of two grounds, not just that one: it shares the
session, or it has been timed on this machine and took longer than the commit budget. A suite
that has never been timed here runs anyway and times itself, so nothing is excluded on a guess.
The runner names what it deferred and why, and says whether the deferred set last passed against
exactly this code.
