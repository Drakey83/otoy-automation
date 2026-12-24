# Models to Review Together

> **STATUS: HISTORY.** This is a record of work that was planned and has since been
> done, changed, or dropped. It is written in the imperative present, which reads as
> live; it is not. Where it states a fact about the code, check the code.
> `README.md` lists which documents are current.


These models are NOT deactivated or deleted — just flagged for us to look at
together later, per your request. Two buckets: likely site-side bugs, and
models I may not be driving correctly (wrong inputs/settings for a valid pass).

## ⚠️ TOP PRIORITY — intermittent "Create didn't actually submit" (NEW, affects many models)

The most important reliability issue found so far, and it's NOT the confirmation
logic (that's now solid). Observed live: **Boogu Image succeeded in one run
(81.9s) but in the very next run its Create click produced NO generation at all**
— no error shown, but no row ever appeared in Usage History (confirmed both by
the user watching the site AND by the watcher searching it 3× and finding only
old rows). Same silent no-submit seen for Sana and ElevenLabs.

So submission itself is intermittently failing for some models/runs. Likely
causes to investigate:
  - The React "Create" click being silently swallowed (this app is known to
    swallow synthetic clicks; even real coordinate clicks may miss if the
    button moved/re-rendered between locating and clicking).
  - Create being clicked before the prompt/form is fully populated/valid, so
    the site no-ops it.
  - A form field left in an invalid state by the randomizer.
The confirmation system correctly reports these as failed ("never appeared"),
so no false positives — but the goal is to make the *submission* reliable so
these models actually generate. This is the clear next thing to fix together.

## Stale / name-drifted catalog entries (model no longer exists on the site under this exact name)

Discovery re-scan (1090/1091 succeeded) flagged these as "could not select" because
the site's model picker no longer lists that exact name. NOT a selection bug — the
catalog name has drifted from the live site. NOT deleted (per your guidance) — listed
here for you to confirm the correct current name, or to be cleaned up by a site-driven
full refresh ("Update All Models", which rebuilds from actual site names).

- **Maya - Stream** (text-to-audio) — picker now shows only "Maya" and "Maya - Batch"; no "- Stream" variant exists.
- **Sana** (text-to-image) — site shows "Sana v1.5 : 1.6b (Lightweight)" / "Sana v1.5 : 4.8b", not plain "Sana".
- **Alibaba - Happy Horse** (video) — site shows "Alibaba - Happy Horse v1.1".

## Repeatedly failed "never appeared in Usage History" — likely site-side or genuinely never submitted

- **ElevenLabs - Eleven v3** (text-to-audio)
  - Failed on **every single run tonight (6/6)**, including the very first run
    before ANY of tonight's code changes existed. That consistency across code
    versions strongly points to something specific to this model or its inputs
    on the dev site, not our confirmation logic.
  - Symptom: clicks Create, no local error, but no matching row ever appears in
    Usage History. Either the submission silently no-ops, or the generation is
    rejected before it ever creates a history row.
  - For review: try generating it manually on the site to see if it works at
    all right now, or if it errors in a way our automation isn't surfacing.

## Real validation errors from the site — I may not be filling their forms correctly

These DID create Usage History rows, but the site rejected them with specific
validation messages — suggesting our randomized inputs violated a real
constraint, i.e. I may need training on these models' actual requirements:

- **Chrono (Edit)** (image-to-image)
  - Site error: *"The number of temporal reasoning steps must be 12 or less."*
  - Our randomizer likely set that field above 12. Needs a per-model cap.

- **Qwen image (Edit Plus : LoRA Integrate Product)** (image-to-image)
  - Site error: *"The image format you chose isn't supported. Please select a
    different format."*
  - ✅ **CONFIRMED LEGITIMATE SITE BUG** (user verified). This is a real
    defect on the website's side, NOT an automation issue — user is writing
    it up for the site developers. **EXCLUDED FROM TEST ROTATION** until the
    site devs fix it. Do NOT include this model in any test-run queue.

## Video input-clearing issue (noticed in logs, separate from confirmation logic)

- Several V2V/I2V models logged `clear_slot(video): clicked but thumbnail
  persists — returning False` repeatedly. The automation couldn't clear a
  stale video file field before re-uploading. This is a real input-handling
  bug that could cause genuine submission failures for video-input models,
  independent of the confirmation system. Worth a dedicated look.

---
*Generated during the overnight reliability-testing session. Update as we
review each item together.*
