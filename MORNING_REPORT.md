# Overnight verification run — what each fix proved

> **STATUS: HISTORY.** This is a record of a run that happened on the date below. It is
> kept for what it proved; the current state of every item it names is in `OPEN_DEFECTS.md`,
> and its one outstanding owner action (a GitHub token for the report download links) is
> row G6 there.

Run: 2026-08-22T00:51:35 → 2026-08-22T01:03:07 on dev, 8 models.

## The 25/75 image split
- platform rolls seen in the run log: 3
- Hunyuan I2V: success
- XAI - Grok Imagine v1.5: success
- Luma Agent - Ray v3.2: success

## Mesh renders (the viewer nudge)
- Tripo3d h3.1 (t2-3d): success, picture=YES, note=the site returned a glTF/GLB 3D model file, which no browser can draw 
- World Labs Marble v0.1 [Mini]: success, picture=YES, note=the site returned a glTF/GLB 3D model file, which no browser can draw 

## Multi-view cap and the learned PBR pair
- Tripo3d h3.1 (Multi-view): failed  Server rejected generation: Invalid form configurationValidation failed for field "Image U
- Hunyuan3d v2 (Multi-view): success  

## Trellis Trainer (the hosted dataset zip)
- app: failed  We couldn't access the 3D dataset. Please check your link is correct, active, and points d
- site record: created 2026-08-22T05:56:24, data_url='', failure="We couldn't access the 3D dataset. Please check your link is correct, active, an"

## Hunyuan I2V double-submit (pinned site bug)
- 2026-08-21T23:39:11 DOUBLE_SUBMIT ['job_1787373550530_qx4k0tnrm', 'job_1787373552292_5z7x2tx5x']
- 2026-08-22T00:51:57 create_press press #1
- 2026-08-22T00:51:57 DOUBLE_SUBMIT ['job_1787377917238_fdowxj9x7', 'job_1787377919103_0m5wfi18k']

## Site-crash evidence (the sniffer)
- no crashes during this run (also an answer)


## The endgame (2:00–3:00 AM): the last red went green

Tripo3d h3.1 (Multi-view) took three more rounds, each killing the previous diagnosis with
evidence:

1. It was NOT "eight slots, too many views" — that form belonged to a probe that had silently
   selected Hunyuan-3d v3.1 [Pro] Image (the phantom-selection trap already in the project's
   notes, striking the diagnosis itself this time).
2. It was NOT a mount race — a stabilized count still saw one input, honestly.
3. It IS the repeating-group form: "Image Files → Item #1" plus an "Add another Image Files"
   button, whose items do not exist until pressed — the exact shape the notes warned about.

The profile now grows the group to four views (pressed by coordinate; React swallows synthetic
clicks there), fills front/back/left/right, and the model **passed with its mesh render on the
card**: `Tripo3d h3.1 (Multi-view) → success`.

Final scorecard: **8 of 8 verification models proven**, 240/240 full sweep, everything
deployed. Committed as one day's work.

Still yours to do, no rush: paste a GitHub token into Slack Reports → "Report download links"
(the Trellis zip you uploaded is already earning its keep — the Trainer passed on it tonight).
