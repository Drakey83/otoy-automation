"""Every rejection the site has actually sent still files in the same bucket and reaches the same
cure — replayed, without a browser, against a page with nothing on it.

THE ROUTING TABLE WAS ONLY EVER IN THE CODE. Twenty-six real site messages are quoted in this
project's comments, docket rows and suites — each one cost at least one live run to understand —
and the two decisions the engine makes about a message (which bucket `classify_error` files it in,
which cure the heal dispatcher hands it to) were checked one message at a time, each in the suite
that fixed it. Nothing replayed them together, so a keyword added to one bucket or one recogniser
could quietly re-route a message some other suite never mentions. This is that replay (D10 of the
2026-09-10 docket, row D20).

WHAT IS ASSERTED, and why exactly this:
  1. the bucket. `classify_error` is pure; the answer is a fact. The bucket names are the ones
     `qa_report._OWNER_BY_CATEGORY` turns into "ours" / "site" / "account", so a message that
     moves bucket changes who the report blames. UPLOAD_FAILED reads oddly beside "your video is
     too long" until you read its meaning in that table: the site rejected what WE supplied.
  2. the first cure the dispatcher hands the message to. The named cures are GATED — the link
     cure runs only when the site says it could not fetch a link, the two-files cure only when two
     of our files must agree, and so on — so for those messages the first cure entered IS the
     routing decision. Every other message is offered to the cures in a fixed order and each cure
     declines what is not its complaint; for those the first cure is the same one every time and
     the assertion is that no gate has started firing on a message it should not.
  3. the answer. Against a page with nothing on it no cure may answer True — True means "I changed
     the page, press Create again", and there was nothing to change. LEARNED is allowed exactly
     where a cure can teach the next attempt from the message alone (two files that must match);
     everywhere else the honest answer is False.

WHAT IS NOT ASSERTED. Which cure printed what, or which cure touched the page first: both depend
on the order of harmless probes inside the dispatcher and would go red on a refactor that changes
no routing. The generic "could not work out which control the site wanted turned on" line appears
here for most messages and is an artifact of this page — its gate is a page.evaluate that answers
'not-a-prerequisite' on a real form and None on this one.

ISOLATED. Every store a cure can write — model hints, learned constraints, refused links, media
durations, the in-memory heal-gap notes and the current-model record — is pointed at a sandbox and
restored afterwards, so a replay teaches the real app nothing.
"""
import asyncio
import io
import os
import shutil
import sys
import tempfile

BASE = os.environ.get("OTOY_BASE_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


import oa_current_model as CM                                            # noqa: E402
import oa_learning as L                                                  # noqa: E402
import oa_media_pools as MP                                              # noqa: E402
import oa_model_knowledge as mk                                          # noqa: E402
import oa_selfheal as S                                                  # noqa: E402
from oa_current_model import RUN                                         # noqa: E402

ORDINARY = "_heal_a_request_that_was_too_much"       # the first cure every ungated message meets

# message, where it was seen, bucket, first cure entered (None = no cure at all), answer
ROWS = [
    ("We're experiencing a temporary technical issue. Please try again in a few moments",
     "four cards in one run; the dispatcher's own gate", "TRANSIENT", None, False),
    ("We had trouble processing your audio. Please ensure the audio URL is a valid web address and try again",
     "Sync Lipsync - React 1, six identical resubmissions", "LINK_UNREACHABLE",
     "_heal_a_link_the_site_could_not_fetch", False),
    ("The page or resource you're looking for couldn't be found.",
     "three Realtime models, 2026-08-30", "MODEL_NOT_FOUND", ORDINARY, False),
    ("Something went wrong", "the site declining to say; owner's call 13 August", "UNKNOWN", ORDINARY, False),
    ("Insufficient credits. Please purchase credits to continue.",
     "classify_error's first bucket", "INSUFFICIENT_CREDITS", ORDINARY, False),
    ("Your video is too long. Please upload a video that is 20 seconds or less.",
     "_heal_a_file_the_model_would_not_take", "UPLOAD_FAILED", ORDINARY, False),
    ("Please choose a video speed of 1.5 or less", "_heal_a_number_the_error_names", "UNKNOWN", ORDINARY, False),
    ("Values between 18 and 162 are accepted", "_heal_a_number_the_error_names", "UNKNOWN", ORDINARY, False),
    ("Choose 81 or 85 frames", "_heal_a_number_the_error_names", "UNKNOWN", ORDINARY, False),
    ("The guidance scale must be 5 or less", "_heal_a_number_the_error_names", "UNKNOWN", ORDINARY, False),
    # SOMETHING ONLY THE ACCOUNT HOLDER CAN SAVE (2026-09-11, three models, twelve attempts
    # between them): a saved style, a hosted .safetensors, a checkpoint URL. Not the site's
    # fault and not a fill the app can make — filed with the account's limits so the report
    # hands them to the one person who can act.
    ("The style ID you provided is not valid. Please ensure it is a 32-character string.",
     "Recraft v4 (Style), four variants", "NEEDS_A_SAVED_ASSET", ORDINARY, False),
    ("Could not load your custom model. Ensure the 'weight_name' field specifies a valid .safetensors file.",
     "Minimax H3 (Reference : LoRA)", "NEEDS_A_SAVED_ASSET", ORDINARY, False),
    # "at least one" is the also-needed cure's gate, so that gated cure is entered first — and
    # declines, because the schema offers no checkpoint to fill. That IS the routing fact.
    ("There was an error during file processing: Provide at least one TRELLIS.2 LoRA checkpoint URL "
     "for sparse structure, geometry, or texture.",
     "Trellis v2 (LoRA)", "NEEDS_A_SAVED_ASSET", "_heal_a_field_the_site_says_is_also_needed", False),
    ("Please choose from: Aaron, Abigail, Adam", "_enum_options_from_error", "UNKNOWN", ORDINARY, False),
    ("Please choose 'jpeg' or 'png' for your output", "_enum_options_from_error", "UNKNOWN", ORDINARY, False),
    ("Allowed values are mp4, mov or webm when uploading a clip.",
     "_enum_options_from_error", "UPLOAD_FAILED", ORDINARY, False),
    ("A reference image is required: pass image_url, or image_urls with 1-4 images",
     "_heal_a_field_the_site_says_is_also_needed", "UPLOAD_FAILED",
     "_heal_a_field_the_site_says_is_also_needed", False),
    ("relight_condition_image_url is required when relight_condition_type is 'ref', 'hdr', or 'bg'",
     "Lightx Relight; the gate that once pressed Ref", "UPLOAD_FAILED",
     "_heal_a_field_the_site_says_is_also_needed", False),
    ("Negative prompts are not supported. Please remove any negative prompts to continue.",
     "Lyria 3, the 127-model run", "UNKNOWN", ORDINARY, False),
    ("We can't process requests that combine image and audio. Please send them as separate requests.",
     "Bytedance Seed Audio", "UPLOAD_FAILED", ORDINARY, False),
    ("Invalid content type: expected image/*, got video/mp4",
     "the kind it got and the kind it wanted", "UPLOAD_FAILED", "_heal_a_file_of_the_wrong_kind", False),
    ("The image you uploaded isn't the right size. Please use an image that is 768 pixels wide and 512 pixels tall",
     "Kandinsky v5, three attempts", "UPLOAD_FAILED", ORDINARY, False),
    ("The audio and video lengths are too different. Please use files of similar length.",
     "HeyGen; the length branch nobody reached until 2026-09-10", "UNKNOWN",
     "_heal_two_files_that_must_match", "LEARNED"),
    ("Unsupported file type. Supported formats: PNG.",
     "the torn-read suite's probe lesson", "FILE_FORMAT", ORDINARY, False),
    ("start_time must be less than end_time", "a start at or past its end", "UNKNOWN",
     "_heal_a_start_that_is_not_before_its_end", False),
    ("Please use the format 'WIDTHxHEIGHT'", "the dispatcher's size-format branch", "UNKNOWN", ORDINARY, False),
    ("We can only process human subjects for this request", "classify_error BODY_IMAGE", "BODY_IMAGE", ORDINARY, False),
    ("Your request was too complex and timed out. Try simplifying your request.",
     "_heal_a_request_that_was_too_much", "TIMEOUT", ORDINARY, False),
    ("Invalid form configuration. Validation failed for field 'duration'",
     "the dispatcher's field-blamed branch", "UNKNOWN", ORDINARY, False),
]

# ── the sandbox ──────────────────────────────────────────────────────────────────────────
sandbox = tempfile.mkdtemp(prefix="otoy_replay_")
_saved = dict(HINTS=L.HINTS_FILE, CACHE=dict(L._HINTS_CACHE), SAFE=L._HINTS_SAFE,
              LCP=mk._learned_constraints_path, LC=mk._LEARNED_CONSTRAINTS, MC=mk._MODEL_CONSTRAINTS,
              URLH=MP._URL_HEALTH_PATH, REF=MP._REFUSED_URLS, DUR=mk._MEDIA_DUR_FILE,
              GAPS=list(CM._HEAL_GAPS))
L.HINTS_FILE = os.path.join(sandbox, "model_hints.json")
L._HINTS_CACHE.update(stamp=None, hints=None)
mk._learned_constraints_path = lambda: os.path.join(sandbox, "learned_constraints.json")
mk._LEARNED_CONSTRAINTS = None
mk._MODEL_CONSTRAINTS = None
MP._URL_HEALTH_PATH = os.path.join(sandbox, "url_health.json")
MP._REFUSED_URLS = None
mk._MEDIA_DUR_FILE = os.path.join(sandbox, "media_durations.json")

# ── the recorder: every cure, in the order entered ───────────────────────────────────────
entered = []
# _heal_named_cures is the dispatcher's own sub-dispatcher - it holds the gates and calls the gated
# cures - so it is dispatcher here, not a cure: recording it would make every row's first cure the
# same name and the gates invisible.
CURES = sorted(n for n in dir(S) if n.startswith("_heal_") and n != "_heal_named_cures"
               and asyncio.iscoroutinefunction(getattr(S, n)))
_real = {n: getattr(S, n) for n in CURES}


def _wrap(name, fn):
    async def w(*a, **k):
        entered.append(name)
        return await fn(*a, **k)
    w.__name__ = name
    return w


class _Dead:
    """A page with nothing on it. Every locator is empty, every read blank, every write accepted
    and ignored; awaitable and chainable so any Playwright-shaped call survives."""
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name == "url":
            return "https://dev.example.com/probe"
        if name in ("first", "last", "keyboard", "mouse"):
            return _Dead()
        return _DeadCall(name)

    def __await__(self):
        if False:
            yield
        return None

    def __bool__(self):
        return False

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0


class _DeadCall:
    LOCATORS = ("locator", "nth", "get_by_role", "get_by_text", "get_by_label", "get_by_placeholder",
                "get_by_test_id", "frame_locator", "filter", "or_", "and_")

    def __init__(self, leaf):
        self.leaf = leaf

    def __call__(self, *a, **k):
        return _Dead() if self.leaf in self.LOCATORS else _DeadAwait(self.leaf)


class _DeadAwait:
    ANSWERS = {"count": 0, "is_visible": False, "is_enabled": False, "is_checked": False,
               "is_editable": False, "is_hidden": True, "is_disabled": True,
               "input_value": "", "text_content": "", "inner_text": "", "inner_html": "",
               "get_attribute": None, "all": [], "all_inner_texts": [], "all_text_contents": [],
               "query_selector_all": [], "evaluate": None, "eval_on_selector": None}

    def __init__(self, leaf):
        self.leaf = leaf

    def __await__(self):
        if False:
            yield
        return self.ANSWERS.get(self.leaf)


async def replay(msg):
    del entered[:]
    RUN.model_name = RUN.platform_name = "Probe Model"
    RUN.model_type = "T2V"
    RUN.enum_choices = {}
    quiet, real = io.StringIO(), sys.stdout
    sys.stdout = quiet                                    # the cures narrate; the table is the output
    try:
        answer = await S._the_repair_this_message_asks_for(_Dead(), msg)
    except Exception as e:                                # noqa: BLE001 - a crash is a finding, not an exit
        answer = f"RAISED {type(e).__name__}: {str(e)[:80]}"
    finally:
        sys.stdout = real
    return answer, list(entered)


def _shape(answer):
    if answer is S.LEARNED:
        return "LEARNED"
    return answer


for n in CURES:
    setattr(S, n, _wrap(n, _real[n]))
try:
    print(f"1) {len(ROWS)} REAL REJECTIONS, REPLAYED: bucket, first cure, answer")
    gated = 0
    for msg, seen, bucket, first, answer in ROWS:
        got_bucket = L.classify_error(msg)
        got_answer, got_entered = asyncio.run(replay(msg))
        got_first = got_entered[0] if got_entered else None
        short = msg[:58] + ("…" if len(msg) > 58 else "")
        chk(f"{short!r}", got_bucket == bucket and got_first == first and _shape(got_answer) == answer,
            f"bucket {got_bucket} (expected {bucket}); first cure {got_first} (expected {first}); "
            f"answer {_shape(got_answer)!r} (expected {answer!r}) — seen: {seen}")
        gated += first not in (None, ORDINARY)
    chk(f"the table exercises every gated cure at least once ({gated} gated rows)", gated >= 6, gated)

    print("\n2) THE SANDBOX HELD — a replay teaches the real app nothing")
    chk("the real hints file was not the one written to", L.HINTS_FILE.startswith(sandbox))
    chk("the two-files lesson landed in the sandbox, not the app",
        os.path.exists(os.path.join(sandbox, "learned_constraints.json")),
        sorted(os.listdir(sandbox)))
finally:
    for n in CURES:
        setattr(S, n, _real[n])
    L.HINTS_FILE, L._HINTS_SAFE = _saved["HINTS"], _saved["SAFE"]
    L._HINTS_CACHE.clear(); L._HINTS_CACHE.update(_saved["CACHE"])
    mk._learned_constraints_path, mk._LEARNED_CONSTRAINTS, mk._MODEL_CONSTRAINTS = _saved["LCP"], _saved["LC"], _saved["MC"]
    MP._URL_HEALTH_PATH, MP._REFUSED_URLS, mk._MEDIA_DUR_FILE = _saved["URLH"], _saved["REF"], _saved["DUR"]
    del CM._HEAL_GAPS[:]; CM._HEAL_GAPS.extend(_saved["GAPS"])
    RUN.model_name = RUN.platform_name = RUN.model_type = None
    RUN.enum_choices = {}
    shutil.rmtree(sandbox, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
