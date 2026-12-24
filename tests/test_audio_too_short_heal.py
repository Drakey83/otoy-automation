"""The 'audio is too short' rejection now teaches the automation what to change.

The real failure: AI Avatar (single-text) speaks the sentence typed into its Text Input box
and lip-syncs a video of that length. We asked for ~133 frames (5.32s at 25fps) while
typing a ~40-character sentence (~3s of speech), and the site said so plainly:

  "The audio is too short. Please provide audio that is at least 5.32 seconds long, or
   reduce the number of frames requested."

Nothing in the self-healing layer matched that message, so the advice was thrown away and
the next attempt made the same mistake. Two cures, in the order the site offers them:
lengthen what gets spoken, or shorten the video.

Runs against a stand-in page built to the same shape as the real form (a main prompt with
Clear/Sample above it, a separate Text Input, a frames slider with no usable label), so it
tests our logic without touching the live site.
"""
import asyncio, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(SCRATCH, exist_ok=True)
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import otoy_automation as o  # noqa: E402
import oa_selfheal as _sh    # noqa: E402  (for LEARNED — a lesson is not a repair)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False

ERROR = ("The audio is too short. Please provide audio that is at least 5.32 seconds "
         "long, or reduce the number of frames requested.")

# The real form's shape: the main prompt is the box with Clear and Sample above it, the
# spoken line is a separate box, and the frames slider carries no useful label.
FORM = """
<div style="padding:20px">
  <div>
    <div><button>Clear</button><button>Sample</button></div>
    <textarea aria-label="Enhance" placeholder="Enter your prompt here...">a slow push in on the subject</textarea>
  </div>
  <div>
    <label>Text Input</label>
    <textarea aria-label="Text Input">Apply a slow hold and then release.</textarea>
  </div>
  <div>
    <label>Number of Frames</label>
    <input type="range" min="41" max="251" step="1" value="133">
  </div>
  <div>
    <label>Guidance Scale</label>
    <input type="range" min="1" max="10" step="0.5" value="7.5">
  </div>
  <div>
    <label>Seed value for generation</label>
    <input type="number" value="1117352276">
  </div>
</div>
"""

# Same form with no spoken-text box at all — an uploaded-audio model, where the only
# available cure is to shorten the video.
FORM_NO_TEXT = FORM.replace('<label>Text Input</label>', '<label>Style Id</label>') \
                   .replace('aria-label="Text Input"', 'aria-label="Style Id"')


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page()

        print("1) it recognises the message at all")
        await pg.set_content(FORM)
        healed = await o._reactive_self_heal(pg, ERROR)
        chk("the error is acted on rather than ignored", healed is True, healed)

        print("\n2) the spoken line is lengthened (the site's first suggestion)")
        state = await pg.evaluate("""() => ({
            spoken: document.querySelector('[aria-label="Text Input"]').value,
            prompt: document.querySelector('[aria-label="Enhance"]').value,
            frames: document.querySelector('input[type=range]').value,
            guidance: document.querySelectorAll('input[type=range]')[1].value,
            seed: document.querySelector('input[type=number]').value,
        })""")
        # We have been wrong twice about which cure matters, so both are applied: the frame
        # count is reduced AND the spoken line is grown, on the same attempt.
        chk("the frame count was reduced to the slider's floor",
            state["frames"] == "41", state["frames"])
        chk("the spoken line was grown well past its original 35 characters",
            len(state["spoken"]) >= 340, len(state["spoken"]))
        chk("the main prompt was left alone",
            state["prompt"] == "a slow push in on the subject", state["prompt"])
        chk("the guidance slider was not touched", state["guidance"] == "7.5", state["guidance"])
        chk("the seed was not touched", state["seed"] == "1117352276", state["seed"])


        print("\n3) with no spoken box, it shortens the video instead")
        await pg.set_content(FORM_NO_TEXT)
        healed = await o._reactive_self_heal(pg, ERROR)
        chk("it still heals", healed is True, healed)
        after = await pg.evaluate("""() => ({
            frames: document.querySelector('input[type=range]').value,
            guidance: document.querySelectorAll('input[type=range]')[1].value,
            seed: document.querySelector('input[type=number]').value,
        })""")
        chk("the frame count dropped to the slider's minimum",
            after["frames"] == "41", after["frames"])
        chk("it picked the FRAMES slider, not the guidance one",
            after["guidance"] == "7.5", after["guidance"])
        chk("and not the seed field", after["seed"] == "1117352276", after["seed"])

        print("\n4) unrelated errors are still left alone")
        await pg.set_content(FORM)
        healed = await o._reactive_self_heal(pg, "Your account has insufficient credits.")
        chk("a credits error is not treated as this one", healed is False, healed)
        untouched = await pg.evaluate(
            """() => document.querySelector('[aria-label="Text Input"]').value""")
        chk("nothing was rewritten",
            untouched == "Apply a slow hold and then release.", untouched)

        print("\n5) a random slider value lands on a step the control accepts")
        # The other half of the bug: a step:1 frames slider was being sent 133.47.
        vals = [o._snap_to_step(v, 41, 251, 1) for v in (41.4, 133.47, 250.9, 199.5)]
        chk("whole numbers for a whole-number slider",
            all(isinstance(v, int) for v in vals), vals)
        chk("and always inside the allowed range",
            all(41 <= v <= 251 for v in vals), vals)
        halves = [o._snap_to_step(v, 1, 10, 0.5) for v in (7.53, 1.1, 9.99)]
        chk("half-steps are respected too",
            all(abs(v * 2 - round(v * 2)) < 1e-9 for v in halves), halves)

        print("\n6) the site asks for a file this model does not have")
        # THE WORDING THAT COST NINE FAILURES, verbatim from AI Avatar (multi-text) in the run of
        # 20 August. It is the same complaint as section 1, worded as an upload:
        #
        #   "Your audio is too short. Please upload an audio file that is at least 5 seconds
        #    long, or reduce the number of frames you are requesting."
        #
        # That model has one image slot and two text boxes — the speech is TYPED and the site
        # makes the audio from it. Reading the words alone, this is plainly about an upload, so
        # the cure chosen was "remember this model needs audio of at least 5.2s and pick a longer
        # clip next time". There is no clip. It reported success and RETURNED, which stopped the
        # two cures that do apply. Nine attempts, all identical.
        UPLOAD_WORDED = ("Your audio is too short. Please upload an audio file that is at "
                         "least 5 seconds long, or reduce the number of frames you are "
                         "requesting.")
        import oa_upload as up
        import oa_model_knowledge as mk
        from oa_current_model import RUN
        up.reset_slot_record()                      # nothing of ours in any slot
        # THE MODEL'S OWN STATED RANGE, as a real run has it. The log line from that run reads
        # "slider 'Number of Frames': using the schema's stated range (81-129, not the control's
        # 41-251)", so the frames control is found by matching those bounds rather than by any
        # label — the arithmetic route cannot do it once the form has been re-randomised, which
        # is a real limitation and the reason the schema route exists.
        RUN.model_name = "AI Avatar (multi-text)"
        RUN.platform_name = "AI Avatar (multi-text)"
        mk._SCHEMA_RANGES_BY_BOUNDS["AI Avatar (multi-text)"] = [
            {"declared": (41, 251), "min": 81, "max": 129, "title": "Number of Frames"}]
        await pg.set_content(FORM)
        healed = await o._reactive_self_heal(pg, UPLOAD_WORDED)
        chk("it is still acted on", healed is True, healed)
        state = await pg.evaluate("""() => ({
            spoken: document.querySelector('[aria-label="Text Input"]').value,
            frames: document.querySelector('input[type=range]').value,
        })""")
        chk("  the spoken line is lengthened, not a clip looked for",
            len(state["spoken"]) >= 340, len(state["spoken"]))
        chk("  and the frame count is reduced to the model's own floor",
            state["frames"] == "81", state["frames"])
        # AND THE OTHER HALF: when there really IS an uploaded clip, the file cure is right and
        # must still win. Without this, "look for a longer file" could be deleted outright.
        up.reset_slot_record()
        up.record_slot_upload(0, "audio")
        await pg.set_content(FORM)
        healed = await o._reactive_self_heal(pg, UPLOAD_WORDED)
        # The file cure here REMEMBERS the floor for the next attempt (the media layer honours
        # it); the page is untouched, so the answer is LEARNED — a repair of the page would be
        # True, and that is the one answer that presses Create again.
        chk("  but a model that DID upload audio gets the file cure (LEARNED: a floor for next time)",
            healed is _sh.LEARNED, healed)
        after = await pg.evaluate(
            """() => document.querySelector('[aria-label="Text Input"]').value""")
        chk("  and its typed text is left alone",
            after == "Apply a slow hold and then release.", after[:60])
        up.reset_slot_record()
        mk._SCHEMA_RANGES_BY_BOUNDS.pop("AI Avatar (multi-text)", None)
        RUN.model_name = RUN.platform_name = None

        await b.close()


asyncio.run(run())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
