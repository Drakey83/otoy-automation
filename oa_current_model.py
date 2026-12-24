"""The model currently being exercised, as ONE object that is never replaced.

WHY THIS FILE EXISTS
--------------------
`global X` binds inside the module that DEFINES X. Move a function that reads a run-varying
global into another file and it keeps working, keeps passing every test, and quietly reads a
stale value. Nothing raises. That single rule is what has held the remaining engine together
as one 18,000-line file: eight pieces of state, read from all over it, none of them movable.

An ATTRIBUTE has no such rule. `from oa_current_model import RUN` binds the OBJECT, so every
module sees every later `RUN.model_name = ...` because the identity never changes. This is not
a new trick here — _UPLOAD_TRACKER in the engine already works exactly this way, which is
precisely why it survives being moved while the names below could not.

THE ONE RULE: RUN IS NEVER REASSIGNED.
Not per run, not in main(), not in a test. A new run calls RUN.reset_for_run(); a new model
calls RUN.begin_model(). Rebinding RUN recreates the exact bug this removes — one module would
hold the old object while another holds the new — and tests/test_binding_cohesion.py fails the
build if anyone does it.

WHY NOT A ContextVar
--------------------
Three flows need ONE shared value, not isolation, and each would break silently:

  * The confirmation watcher task is created ONCE, before the first model runs, and
    asyncio.create_task COPIES the context — a ContextVar set later in run_model would be
    invisible to it forever.
  * _install_submit_recorder's request handler is dispatched from Playwright's OWN task
    (the handler is attached to the browser context). Its write of last_observed_submit_at
    would land in Playwright's context and never reach the guard, so the double-charge
    detector would go permanently quiet with nothing raising.
  * _model_fail_counts is shared between the main loop and the watcher on purpose; isolating
    it makes the attempt cap unenforceable, so a broken model would resubmit forever.

Only one form is ever filled at a time, so there is nothing to isolate in the first place.

WHY NOT PARAMETERS
------------------
Measured before this was written: 30 of 32 reader functions have no model-ish parameter today,
the transitive closure is 90 of 258 top-level functions, and 215 call sites would need a new
argument. All 34 profile_* handlers would have to change signature together, because the
dispatcher calls them uniformly as `await handler(page)` while only 2 of them read this state.

And it still would not finish the job: the Playwright request handler has a fixed signature,
so the globals would survive anyway and the file would end up carrying both mechanisms.
"""


# WHICH PASS LAST WROTE EACH TEXT BOX, keyed by the heading the page shows above it.
#
# Written by _timed (the one wrapper that knows a pass's name), read by the submission census.
# "What did the form hold" was answerable and "who put it there" was not, so finding a writer
# cost a live run and a guess each time — four were found that way in one evening, one at a
# time, and a fifth was still unaccounted for.
#
# Cleared per model by RUN.reset, so it never describes the previous model's form.
FIELD_WRITER = {}


class _CurrentModel:
    # __slots__ so a mis-typed field (RUN.platform_nmae = x) raises AttributeError instead of
    # quietly creating a dead attribute nobody reads — which is the same silent failure this
    # file exists to end, and exactly how the ledger redirect broke earlier today.
    __slots__ = ("model_name", "platform_name", "model_type", "text_fields",
                 "help_tooltips", "work_started_at", "last_observed_submit_at", "step",
                 "media_upload_failures", "enum_choices",
                 # Where this model's uploads came from ({media_type: 'platform'}), written by
                 # oa_learning.note_upload_source and recorded into the pending item at submit,
                 # so a failure the watcher confirms minutes later is judged by ITS OWN uploads,
                 # not by whichever model is current then (A17, 2026-09-10).
                 "upload_sources",
                 # Media kinds a published rule deliberately emptied — the
                 # create-truth pass must not "correct" them back. See
                 # _resolve_fields_that_cannot_coexist.
                 "slots_left_empty_on_purpose")

    def __init__(self):
        self.reset_for_run()

    def reset_for_run(self):
        """Back to between-runs state. Called once at the top of each phase."""
        # INTERNAL catalog name, WITH the [T2V]/[I2I] suffix that the website never shows.
        self.model_name = ''
        # The name the SITE shows. Schemas, constraints and history rows key on THIS one.
        # Keeping both spelled out is deliberate: confusing the two is this project's most
        # repeated silent failure, and there are ten places that read them as a pair.
        self.platform_name = ''
        self.model_type = 'T2I'
        self.slots_left_empty_on_purpose = set()
        FIELD_WRITER.clear()
        # Reassigned wholesale, never mutated in place.
        self.text_fields = []
        self.help_tooltips = []
        # When the current model's form work began, and when the site was last seen submitting
        # a generation (set from the real network request). Comparing the two answers "did a
        # generation already go out for THIS model, before we pressed Create?" without waiting
        # on the account queue to catch up. This pair is the double-charge guard.
        self.work_started_at = 0.0
        self.last_observed_submit_at = 0.0
        # Diagnostics only, so it can never affect a run.
        self.step = 'idle'
        # Uploads this model ASKED FOR and did not get. Not "slots left empty" — leaving an
        # optional slot empty is deliberate (see _finalize_form_against_create's part B, which
        # fills a few at random on purpose, like a curious person would). This is the narrower
        # and genuinely wrong case: a profile called for an image, the upload returned "still
        # empty", and the return value was thrown away as a bare statement at forty-two call
        # sites. The model then submitted without the input it exists to exercise and was
        # recorded as a clean success, so the report said a model works when the interesting
        # half of it was never tried.
        self.media_upload_failures = []
        # See begin_model for why this is recorded at all.
        self.enum_choices = {}
        self.upload_sources = {}

    def begin_model(self, *, name, platform_name, model_type, text_fields,
                    help_tooltips, started_at):
        """The single moment a model becomes 'the current model'.

        Every argument is keyword-only with NO default, deliberately: the edit round used to
        set three of these and leave three at their between-models value, and nothing on the
        page said so. It now has to say so, in one word per field.
        """
        self.model_name = name
        self.platform_name = platform_name
        self.model_type = model_type
        self.text_fields = text_fields
        self.help_tooltips = help_tooltips
        self.work_started_at = started_at
        # Per MODEL, not per run: a failure carried over from the previous model would be
        # reported against this one. Reassigned wholesale rather than cleared in place, so a
        # list handed to a result somewhere else is not emptied underneath it.
        self.media_upload_failures = []
        # WHICH OPTION WE PICKED FOR EACH CHOICE FIELD, so a refused one can be named.
        #
        # The picks are made in the browser, at random, and until now only the word "picked"
        # came back — so when the site refused the choice, nothing on our side knew what it
        # had been. Kling Video v1 [Standard] Effects and v1.5 [Pro] Effects each failed three
        # times with "The feature you're trying to use isn't supported yet": the site naming no
        # feature, and us unable to name the setting either. Both offer the same eight effects
        # as v1.6, which succeeds, so the answer was always "which of the eight" — and it was
        # unknowable from either end.
        #
        # Per MODEL for the same reason as the line above: the previous model's choices
        # reported against this one would be worse than no record at all.
        self.enum_choices = {}
        self.upload_sources = {}


RUN = _CurrentModel()


# WHEN A REPAIR WAS TRIED AND COULD NOT BE APPLIED, THE CARD SAYS SO.
#
# THE DEFECT THIS ENDS, and it is a defect in the DIAGNOSTICS rather than in any repair. The
# site rejected Meshy v5 (Multi) three times in one run for turning PBR on without texturing.
# The healer read that rejection correctly, worked out which switch to flip, went looking for
# it - and could not find it, because a wording change had left it hunting a control called
# 'texturingfirst'. It printed exactly that, to stdout, into a console log nobody opens. What
# reached the screen was three identical failures with no hint that the mechanism built to
# prevent them had run at all.
#
# So the same failure looked like a site problem three times over. Had the first card said 'we
# tried to turn on texturingfirst and this form has no such control', the bug would have been
# obvious on the first occurrence rather than the third - the name is visibly wrong the moment
# you see it.
#
# A LIST, MUTATED IN PLACE, never rebound - the same discipline as every other shared record
# here, so a module that imported it early cannot end up holding a stale copy. It lives in this
# leaf module because the passes that WRITE it (the form fillers, the healer) and the code that
# READS it (the watcher, composing a failure) must not import each other.
_HEAL_GAPS = []


def note_heal_gap(text, about=None):
    """Record that a repair was attempted and could not be applied. Never raises.

    `about` is the rejection the note was written about. Pass it whenever it is known: a
    note kept without one attaches to whatever the model finally failed with, and one
    model's attempts can raise three different rejections."""
    try:
        # `str(None)` is "None", which is truthy and was being recorded as a note.
        t = str(text).strip() if text is not None else ''
        if t and not any(t == n for n, _ in _HEAL_GAPS):
            _HEAL_GAPS.append((t, (str(about).strip().lower() if about else None)))
            del _HEAL_GAPS[:-4]        # the last few; a run must not accumulate forever
    except Exception:
        pass


def _the_same_rejection(a, b):
    """Are these two rejections the same complaint? Compared on the first sentence, since
    the run wraps the site's words in its own ("Create stayed disabled — the site says: …",
    "· attempt 2/3 — will retry")."""
    if not a or not b:
        return False
    def core(s):
        # ONLY THE LEAD IS STRIPPED, and only because it pushes the site's sentence past
        # the cut below — "Server rejected generation: " is 28 characters, so a complaint
        # of ordinary length no longer fits in 90 and the comparison misses.
        #
        # A TRAILING "· attempt 2/3 — will retry" needs no stripping at all: the untrimmed
        # complaint is a PREFIX of the wrapped one, and containment already sees that.
        # There was a loop here removing trails, and deleting it changed no result — which
        # is the only way to find out. Code that no test can distinguish from its absence
        # is not caution, it is something else to maintain.
        s = str(s).strip().lower()
        for lead in ('the site says: ', 'server rejected generation: ',
                     'create stayed disabled — ', 'the site said: '):
            if lead in s:
                s = s.split(lead, 1)[1]
        return s.strip()[:90]
    ca, cb = core(a), core(b)
    return bool(ca) and bool(cb) and (ca in cb or cb in ca)


def take_heal_gaps(for_error=None):
    """The notes for the model being worked on, and clear them.

    TAKEN rather than read, so a note cannot be attached to a later model that had nothing to
    do with it - which would be a worse bug than the silence it replaces.

    AND ONLY THE NOTES ABOUT THIS REJECTION, which is the same bug one scope smaller. The
    notes were accumulating across every attempt on a model and then gluing themselves to
    whichever rejection came last, so Bria - Fibo (Edit) reported

        "The guidance scale must be 5 or less · we could not tell which control the site
         meant - it mentions useurl"

    — a note about a URL switch, written during a different attempt, attached to a sentence
    about a number. It cost real time chasing 'useurl' before the mismatch was spotted, and
    a note that can appear under an unrelated failure is worse than no note: it says the
    healer is confused about something it was never asked about.

    Notes recorded with no `about` still surface, because a caller that cannot say which
    rejection it was answering is no worse off than before.
    """
    out = [n for n, ab in _HEAL_GAPS
           if ab is None or for_error is None or _the_same_rejection(ab, for_error)]
    del _HEAL_GAPS[:]
    return out


def _records_a_failed_upload(what):
    """Note on RUN when a PUBLIC uploader gives up with the slot still empty.

    THE DEFECT. Each of those returns False to mean "I tried every route and the slot is still
    empty", and forty-two call sites discarded that as a bare statement — `await
    upload_image_from_platform(page)` with nothing reading the answer. profile_gpt_image_2_edit
    is the plainest example: an EDIT model whose whole point is the image it edits, submitting
    without one and being recorded as a clean success. The report then says a model works when
    the interesting half of it was never exercised, which is the one thing this app exists to
    get right.

    NOT "AN EMPTY SLOT IS A PROBLEM", which would be wrong and noisy. Leaving optional slots
    empty is deliberate — _finalize_form_against_create's part B fills a few at random, on
    purpose, the way a curious person would. What is recorded here is narrower: an upload that
    was ASKED FOR and did not happen. Intent, then failure.

    ON THE PUBLIC ENTRY POINTS ONLY. Their internal helpers (_upload_local_file,
    _upload_image_via_label_chooser, _upload_image_smart) return False constantly and correctly
    — it is how the local-file path hands over to the platform picker, and every one of those
    call sites already checks it. Recording there would report a routine, successful fallback
    as a failure. Only the outermost function knows every route has been spent.

    A DECORATOR, not thirteen edits: between them those four have thirteen separate `return
    False` exits, and the fourteenth added later would have been the one nobody remembered.

    IN THIS MODULE rather than beside the uploaders, for the reason at the top of this file:
    what it does is write a field of RUN, and RUN's fields are declared here in __slots__. Its
    other home would have pushed oa_upload.py over the 3,000-line ceiling that
    tests/test_structural_budget.py holds, which was the nudge — but the placement is right on
    its own terms, and oa_upload already imports RUN from here so nothing new is coupled.
    """
    def wrap(fn):
        async def inner(*args, **kwargs):
            result = await fn(*args, **kwargs)
            if result is False:
                # WITHHELD, NOT MISSING. The door leaves a slot empty when the schema says no
                # file of ours belongs there — a format no pool holds, or the side this model
                # drops from a pair it cannot send together — and writes that decision down.
                # Recording it here as a failed upload made the submit summary say "could
                # not be supplied" about a choice (Seed Audio, run 5 of 2026-10-02).
                _kind = next((k for k in ('image', 'video', 'audio') if k in what), None)
                if _kind and _kind in RUN.slots_left_empty_on_purpose:
                    print(f"  {what} was asked for, and the slot was left empty on purpose — "
                          f"the schema says no file of ours belongs there")
                    return result
                RUN.media_upload_failures.append(what)
                print(f"  !! {what} was asked for and the slot is still empty — this model is "
                      f"about to be submitted without it")
            return result
        inner.__name__ = fn.__name__
        inner.__doc__ = fn.__doc__
        inner.__wrapped__ = fn          # so the source checks can still find the real body
        return inner
    return wrap


# THE PICTURE WE SENT, for the model being filled right now. Mutated in place, never rebound.
#
# Every card is supposed to fall back to the photo that went in when the result itself has no
# preview — a mesh with no render, an audio model, a job the site never finished. That fallback
# came from the SITE's copy of our input, read off the generation record, so it only existed
# once the record did. A job that finished as "started, never confirmed" has no record, so the
# card had nothing at all: no render, no photo, not even the icon.
#
# We know perfectly well what we uploaded — it is a file on this machine. Remembering the first
# image we send makes the fallback available immediately and unconditionally, with no dependency
# on the site having caught up.
_LAST_UPLOADED_IMAGE = {}


def record_uploaded_image(path):
    """Remember the FIRST image we uploaded for a model, keyed by that model.

    Keyed rather than kept as a single value because the fallback is needed at the END of the
    run, long after this model has been filled and eighty others have gone through — a single
    slot would hold whatever ran last."""
    try:
        name = str(getattr(RUN, "model_name", "") or "")
        if path and name and name not in _LAST_UPLOADED_IMAGE:
            _LAST_UPLOADED_IMAGE[name] = str(path)
    except Exception:
        pass


def last_uploaded_image(model_name):
    """The first image we uploaded for `model_name`, or None."""
    try:
        return _LAST_UPLOADED_IMAGE.get(str(model_name))
    except Exception:
        return None


# WHAT EACH MODEL'S FORM HELD WHEN CREATE WAS PRESSED, keyed by model name.
#
# Not a field on RUN: the watcher confirms a generation seconds or minutes after the fact,
# by which time RUN describes whichever model is being filled now. A record that answers
# "what did we send for THIS model" has to be keyed by the model.
#
# Written by click_create, read by the watcher when a model fails. Bounded by the queue.
FORM_AT_SUBMIT = {}
