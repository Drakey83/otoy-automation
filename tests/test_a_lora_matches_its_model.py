"""A LoRA is handed only to the model it was trained against.

FLUX.2 [klein] 4B (LoRA) and 4B Base (LoRA) failed with the site saying exactly what was wrong:

    The LoRA you're using isn't compatible with the current model. Please ensure the LoRA was
    trained for this specific model or a compatible architecture.

They were being given the klein-9B file. The comment beside the pool had said for a month that
this could not work — "4B LoRAs won't attach to the 9B" — and the code below it returned the 9B
entry for every klein model regardless of size. The run split on precisely that line: 9B (LoRA)
and 9B Base (LoRA) succeeded, both 4B variants failed.

WHY IT MATTERS BEYOND FOUR MODELS. A LoRA is trained against one transformer's weights, so
"which model is this" is the whole question, and the pool is keyed by architecture for that
reason. Getting it wrong does not degrade the result — the site refuses the job outright — so a
mismatch is always a wasted attempt and never a quiet one.

THE 4B FILE IS A PLAIN STYLE LoRA, like the 9B entry, rather than one of the control LoRAs also
published for klein-4B (depth, pose, outpaint). Those expect conditioning we do not supply, so a
failure would say more about our prompt than about the model.
"""

import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_randomize as rnd                                              # noqa: E402
from oa_current_model import RUN                                        # noqa: E402


def lora_for(name):
    RUN.begin_model(name=name, platform_name=name, model_type="T2I",
                    text_fields=[], help_tooltips={}, started_at=0)
    return rnd._lora_url_for_current_model()


print("1. EACH KLEIN SIZE GETS ITS OWN FILE")
# Every klein LoRA variant in the catalogue, both sizes and both the plain and Edit forms — the
# Edit ones were failing the same way and were simply not in that day's queue to prove it.
for name in ("FLUX.2 [klein] 4B (LoRA)", "FLUX.2 [klein] 4B Base (LoRA)",
             "FLUX.2 [klein] 4B (Edit : LoRA)", "FLUX.2 [klein] 4B Base (Edit : LoRA)"):
    got = lora_for(name) or ""
    chk("%s gets a 4B LoRA" % name, "4b" in got.lower(),
        "handed %r — a 9B file does not attach to a 4B model and the site refuses the job "
        "outright" % got.rsplit("/", 1)[-1])

for name in ("FLUX.2 [klein] 9B (LoRA)", "FLUX.2 [klein] 9B Base (LoRA)",
             "FLUX.2 [klein] 9B (Edit : LoRA)"):
    got = lora_for(name) or ""
    chk("  %s keeps the 9B one" % name, "4b" not in got.lower() and got.endswith(".safetensors"),
        "handed %r — these four were the ones that WORKED, and a fix that changed them would "
        "have traded two failures for two more" % got.rsplit("/", 1)[-1])

print("2. AND NOTHING ELSE CHANGED")
# The LTX family and the "not a LoRA model at all" case are the rest of this function's job.
chk("an LTX 19B model still gets the 19B LoRA",
    "19b" in (lora_for("LTX v2 19B (LoRA)") or "").lower(),
    "the LTX pool was disturbed by a change that should only have touched klein")
chk("  and a model with no LoRA in its name gets nothing",
    lora_for("FLUX.2 [klein] 4B") is None,
    "a LoRA is being forced onto a model that never asked for one")

print("3. THE SIZE IS READ AS A WORD, NOT AS A SUBSTRING")
# "4b" appears inside plenty of things that are not a model size — a hash, a hex fragment, a
# version like 14b. Matching it loosely would send the wrong file to a model whose name merely
# contains those two characters.
chk("a 14B model is not mistaken for a 4B one",
    "4b" not in (lora_for("FLUX.2 [klein] 14B (LoRA)") or "").lower()
    or lora_for("FLUX.2 [klein] 14B (LoRA)") == lora_for("FLUX.2 [klein] 9B (LoRA)"),
    "a substring match on '4b' catches 14b, 24b and any hex that happens to contain it")

print("4. AND EVERY POOLED LoRA IS REACHABLE")
# A LoRA url that 404s fails the model exactly as a mismatched one does, and the pool is the one
# place a dead link would sit unnoticed — nothing else reads these files.
import urllib.error                                                     # noqa: E402
import urllib.request                                                   # noqa: E402
import oa_media_pools as mp                                             # noqa: E402
# AND "THE HOST SAID NO" IS NOT "WE COULD NOT ASK". Judging both as dead made this suite
# refuse a commit twice on 2026-08-26 over links that were fine: it passed in isolation and
# failed inside the full sweep, where many suites probe the network at once and a 30-second
# HuggingFace fetch is the first thing to give. A 404 is the host telling us the link is
# gone — a real defect. A timeout is us failing to ask, and says nothing about the link.
for key, url in sorted(mp._LORA_URL_POOL.items()):
    unanswered = None
    try:
        req = urllib.request.Request(url, headers={"Range": "bytes=0-1023"})
        with urllib.request.urlopen(req, timeout=30) as r:
            alive = r.status in (200, 206)
    except urllib.error.HTTPError as e:
        # ONLY "GONE" MEANS GONE. An HTTPError is the host answering, but most of what it can
        # answer is about US, not about the link: 429 is rate limiting, 5xx is the host having a
        # moment. Counting those as a dead link refused a commit a third time on 2026-08-27 —
        # all four files returned 206 by hand a minute later, and the whole sweep hits
        # HuggingFace at once, which is exactly when a 429 arrives. 404/410 are the host saying
        # the file is not there, which is the defect this check exists to catch.
        if e.code in (404, 410):
            alive, r = False, e                 # answered, and the answer was no
        else:
            alive, r, unanswered = False, e, e  # answered about itself, not about the link
    except Exception as e:
        alive, r, unanswered = False, e, e      # no answer reached us
    if unanswered is not None:
        print(f"  {key:<16} could not be asked ({str(unanswered)[:44]}) — not counted "
              f"against the link")
        continue
    chk("  %-16s is fetchable" % key, alive,
        "%s — a dead link fails the model just as a mismatched LoRA does, and nothing else "
        "reads these files, so it would sit here unnoticed" % url)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
