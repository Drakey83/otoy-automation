# Tests

Playwright suites that drive the **real app** (they start `server.py` on a spare port with an
isolated prefs/catalog copy) plus measurement harnesses for any performance claim.

    python -X utf8 tests/run_all.py            # every suite, summary at the end
    python -X utf8 tests/run_all.py cascade    # only the suites whose filename contains "cascade"

**Run one suite through the runner, not as a file.** `run_all.py` sets `OTOY_NO_TASK_SYNC` and
`OTOY_NO_SLACK` before any suite starts; a suite file run directly gets neither, and those two
are what stopped a suite deleting a real Windows scheduled task and posting twice into the
team's Slack channel. `--fast` skips the suites that start a browser, and is the mode to use
while the app is open.

## Rules these follow, and must keep following

- **Isolated.** Own port, own copy of `ui_prefs.json` and the catalog, throwaway files in
  `tests/_tmp`. A suite must never touch the real prefs, the real catalog, or `run_log.json`.
- **They clean up.** Any suite that registers a Windows scheduled task removes it in a `finally`.
  A test that leaves a task behind on the owner's machine is worse than no test.
- **No browser windows at the user.** Every one appends `--no-browser` to `sys.argv` BEFORE importing
  `server`, or importing it opens a real browser window on their screen.

## Traps that have produced confidently wrong results here

- `page.set_content()` runs inline `<script>` only on the FIRST call — `goto("about:blank")` first,
  or your stand-in has no handlers and the code under test looks broken.
- `!important` in a rule beats a keyframe, so an injected "test" override can silently disable the
  animation you meant to measure and invent an improvement.
- Measure the element you actually mean. A check on the header's title row once reported a
  rock-steady position for a bar that was visibly bouncing.
- **This harness is not the app**: no title bar, the tray button is null outside Tauri (one fewer
  control, different header height), frames are throttled. It cannot reproduce the header
  oscillation or real-world drag feel. Directional perf numbers are usable; absolute ones are not.
  When it matters, have the running app report its own numbers.
