# How much of this project the suite actually executes

**20%** — 3,832 of 19,215 executable lines, reached by the 122 non-browser suites.
Measured 2026-08-17 with `python -X utf8 tests/measure_coverage.py`.

There was no number before this. The tracer had been written, documented and never run, so
"is that tested?" was answerable only by reading — which is how 147 suites came to exist
alongside three modules that no suite imported at all. A suite count says how much has been
written, not how much is reached.

## What the number is not

A line that RAN is not a line that was CHECKED. `oa_phase.py` reads 100% because importing it
executes all eight of its lines, and until today nothing asserted a single thing about it. Read
this as **a floor on what is untested**, never as a claim about what is tested.

The browser suites are excluded — tracing them costs minutes each and adds little, since they
exercise the interface rather than the engine. So the real figure across everything is higher
than 20%, and unknowable without a much slower run.

## The part that is unambiguous

**16 files were never executed at all.** This is the honest half of the report, because zero
means zero however the counting is done:

```
install_hooks.py          generate_image.py        tray_watch.py
record_model.py           backup_history.py        sign_in_all_environments.py
backfill_model_costs.py   rescan_tooltips.py       analyze_run.py
overnight_training.py     scan_models.py           run_scan_pipeline.py
open_generation.py        playwright_mcp_server.py pipeline_zero123plus.py
sync_popular_favorites.py
```

Most are one-shot tools a person runs by hand — `backfill_model_costs`, `rescan_tooltips`,
`sign_in_all_environments`. Two are not, and are worth knowing about: **`scan_models.py`** writes
the master field/requirements reference every model fill depends on, and
**`sync_popular_favorites.py`** decides which models carry the popular and favourited badges.

## The engine is the thin part

| | reached | |
|---|---|---|
| `otoy_automation.py` | 11% | 184 of 1,611 |
| `oa_profiles.py` | 11% | 108 of 962 |
| `oa_upload.py` | 14% | 184 of 1,289 |
| `discover_models.py` | 15% | 163 of 1,113 |

These are the four biggest files in the project and the four that do the actual work, and they
are the four least reached. That is not a surprise — most of what they contain only runs against
a live site with a real model selected — but it is the number to argue with, not around.

## Re-running it

```
python -X utf8 tests/measure_coverage.py            everything (tens of minutes)
python -X utf8 tests/measure_coverage.py oa_upload  one module
```

Deliberately **not** part of the commit gate. It is slow and blunt; a slow gate gets skipped,
and a skipped gate is worse than an honest report. Update the figure at the top of this file
when you re-run it, and say what changed.
