"""A generation that finished and produced nothing viewable is WARNED, never re-labelled.

THE INSTRUCTION, given twice and then confirmed a third time when I turned it back into a
question: warn that there might be something wrong with the website, on the cards and in the
logs, for image and video models — and KEEP the success status.

Both halves matter and they pull against each other, which is why this exists.

  KEEP THE SUCCESS. The run did exactly what it was asked. It filled the form, pressed
  Create, the site accepted the job, ran it, and reported it finished. Calling that a failure
  would be false, would put a wrong number in front of the team, and would make a model look
  broken when the automation and the model both worked.

  BUT SAY SO. "All 85 models succeeded" when three of them handed back a file nothing can
  open is a true sentence that leaves a false impression. The standing rule is that a
  site-side problem stays visible for the web team rather than being smoothed over — and this
  one was found by eye on 2026-08-04 (Veo 3.1 [Lite]) by comparing the app against the site's
  own history page, because nothing on screen distinguished it from four models beside it
  that had really worked.

WHAT COUNTS AS EVIDENCE — the part that must not become a guess. Not "no thumbnail": audio
models have nothing to show by nature and some 3D results are a mesh no browser draws, and
flagging those would be wrong. The signal is the SITE's own verdict, recorded by the backend,
which fetches the first bytes of the preview URL the site returned and writes thumbnail_ok
False with a plain-English reason when nothing can decode it — a QuickTime .mov, a 404, an
unrecognised container. A never-visual model never produces that verdict.
"""
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


import slack_notify  # noqa: E402

RESULTS = {
    "Good A":  {"status": "success", "thumbnail_ok": True, "duration": 12},
    "Good B":  {"status": "success", "duration": 9},          # never checked; not implicated
    "Hollow":  {"status": "success", "thumbnail_ok": False, "duration": 30,
                "thumbnail_note": "the site returned a QuickTime .mov, which no browser can "
                                  "draw a preview frame from"},
}

print("1) SLACK SAYS NOTHING ABOUT IT — by request")
# This section originally asserted the opposite: a headline count and a named list in the
# report. Asked for plainly afterwards — "i also dont want it mentioned on slack" — so the
# report is back to what it was. The card and the run log are where this is documented; the
# team's channel is not.
report = slack_notify.build_run_report(RESULTS)
text = report if isinstance(report, str) else (report[0] if isinstance(report, tuple) else str(report))

chk('the successes are still reported as successes', '3 models succeeded' in text, text[:120])
chk('nothing is reported as failed', 'failed' not in text.lower())
chk('no headline count of hollow successes', 'produced nothing' not in text.lower(), text[:160])
chk('and no list of them either', 'nothing viewable' not in text.lower(), text[:160])
chk('the hollow model is not singled out at all', '*Hollow*' not in text,
    'the run worked and the site said yes; the channel does not need to hear about it')

print("\n2) A CLEAN RUN says nothing about it")
clean = slack_notify.build_run_report({"A": {"status": "success", "thumbnail_ok": True}})
clean = clean if isinstance(clean, str) else str(clean[0] if isinstance(clean, tuple) else clean)
chk("no warning when every preview was fine", "produced nothing" not in clean, clean[:160])
chk("still an ordinary clean sweep", "succeeded" in clean)

print("\n3) NEVER-VISUAL MODELS are not implicated")
# An audio model has nothing to show and never gets a thumbnail_ok verdict. It must read as
# an ordinary success — this is the false-positive that would have made the warning useless.
audio = slack_notify.build_run_report({
    "Chatterbox (audio)": {"status": "success", "duration": 8},
    "Some 3D":            {"status": "success", "duration": 20},
})
audio = audio if isinstance(audio, str) else str(audio[0] if isinstance(audio, tuple) else audio)
chk("a model with no preview verdict is never flagged", "produced nothing" not in audio,
    "audio has nothing to show by nature; flagging it would teach everyone to ignore this")

print()
print("4) SCOPED BY WHAT A MODEL CAN PRODUCE — the thing that was actually wrong")
# Ten cards were flagged as having produced nothing, and every one was an AUDIO model:
# Kokoro, Zonos, Dia TTS, ElevenLabs. All had worked perfectly. An audio model has nothing
# to show by nature — its card carries a music-note icon, exactly as it always has — so the
# preview check fetching its .wav and failing to decode it as a picture is the EXPECTED
# answer, not a finding.
#
# The card was already scoped correctly. The backend writing the log entry was not, and
# neither was the dashboard counter (since removed entirely, by request).
dash_src = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
chk("the backend knows each model type", "self.model_types" in dash_src)
# 3D IS NOW INCLUDED, and audio is the only thing excluded.
#
# 3D was left out when a mesh's only preview was a .glb nothing could draw — no evidence of
# anything wrong. That is no longer true: the site DOES render meshes, and its own history
# showed a BROKEN IMAGE where Hyper3D - Rodin's render should have been. A mesh with no render
# is now worth reporting, in the same "might" wording, because some meshes legitimately have
# none.
#
# Audio stays out for the original reason, which has not changed: it has no thumbnail by
# nature, and flagging it is what made the first version useless (ten cards reported, every one
# an audio model that had worked perfectly).
chk("audio is the only kind excluded",
    "_t.startswith('T2A') or _t.startswith('A2A')" in dash_src,
    "3D belongs in the warning now — the site renders meshes and sometimes fails to")
# SLICED AT THE DEFINITION, and this was hollow until it was. `split("_flag_missing_result_
# previews")[1]` splits at the FIRST occurrence of the name, which is a COMMENT seven hundred
# lines above the function, inside something else entirely. The 2,000 characters this then
# examined were unrelated code the function does not contain, so the assertion could not have
# seen an I23D exclusion however plainly one was written. It printed PASS regardless.
_start = dash_src.index("def _flag_missing_result_previews")
_body = dash_src[_start:]
_end = _body.find("\ndef ", 1)
_body = _body[:_end if _end > 0 else len(_body)]
chk("the function body was actually found", len(_body) > 500 and "dashboard" in _body,
    f"{len(_body)} characters — the slice is not the function")
chk("and 3D is no longer excluded from it", "_t.startswith('I23D')" not in _body,
    "a mesh with no render is exactly what the user pointed at")

row = io.open(os.path.join(BASE, "frontend/src/components/MetricsRow.tsx"), encoding="utf-8").read()
chk("there is no No Output counter on the dashboard", "No Output" not in row,
    "asked for plainly: no counter for it")
prog = io.open(os.path.join(BASE, "frontend/src/hooks/useRunProgress.ts"), encoding="utf-8").read()
chk("and nothing counts it behind the scenes", "producedNothing" not in prog)

print("\n5) THE CARD says it too, and the run log records it")
card = io.open(os.path.join(BASE, "frontend/src/components/QueueCard.tsx"), encoding="utf-8").read()
chk("the card carries the warning", "nothing to show" in card)
# THE INTENT, NOT THE SPELLING. This used to require the literal "thumbUnusable ||", which is
# one arrangement of the same condition — and it went red when the condition was split to tell
# "the site produced nothing" apart from "we never found it", while remaining perfectly correct.
# What matters is that thumbUnusable can fire ON ITS OWN: the first version of the card ANDed it
# with "and no preview url exists", and every success has one, so it was dead code.
_cond = card[card.index("const siteProducedNothing"):]
_cond = _cond[:_cond.index("const producedNothing")]
chk("the card's condition can actually fire", "thumbUnusable" in _cond,
    "thumbUnusable is no longer part of the condition at all, so a preview that cannot be "
    "drawn no longer turns the card tan")
chk("  and fires on its own, not only alongside a missing preview",
    any("thumbUnusable" in part and "!resultThumb" not in part
        for part in _cond.split("||")),
    "every branch mentioning thumbUnusable also requires the preview url to be absent — and "
    "every success has one, which is exactly the dead code this check was written for")
chk("the card reads the backend's verdict, not its own guess",
    "result?.no_thumbnail === true" in card,
    "a card with no result preview is GIVEN the photo we uploaded, so working it out from "
    "the pictures it has would answer 'fine' for every card")
chk("and the card turns tan", "border-unpublished/45 bg-unpublished/12" in card,
    "asked for directly: green reads as 'all fine, the picture is just slow'")
chk("the message says it might be the site",
    "may be a site issue" in card and "might be something wrong with the site" in card)
chk("the message can actually be hovered",
    "producedNothing || editSkipped ? 'z-30' : 'z-10'" in card
    or "hasFullError || producedNothing || editSkipped ? 'z-30' : 'z-10'" in card,
    "the whole card is covered by an invisible link overlay at z-20; a caption below it never "
    "receives the pointer, so hovering the warning showed the LINK's tooltip instead and the "
    "truncated message could not be read at all")
chk("and clicking it still opens the generation",
    "onClick={canOpen ? openResult : undefined}" in card,
    "lifting the caption above the overlay takes the click with it, so the caption has to hand "
    "the click back. The gate widened from hasLink to canOpen when failures became openable — "
    "a failed model has no result_url, so hasLink excluded it and clicking one did nothing.")
chk("and does not call it an error",
    "Not called an error" in card,
    "some 3D results legitimately have no render — the wording has to stay at 'might'")

dash = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
chk("the run log gets an entry", "'no_output'" in dash,
    "it was only ever printed to stdout, so the log the user reads showed an unbroken "
    "column of successes while the cards sat blank")
chk("and that entry is not filed as a failure",
    "'status': 'no_output'" in dash and "'status': 'failed'," not in
    dash[dash.index("'status': 'no_output'") - 400:dash.index("'status': 'no_output'")])

print()
print("6) THE FLAGGING ITSELF, driven — including the case found in a real run")
# MEASURED, not supposed: "Meshy v6" and "Meshy v6 (Multi Image)" both reported success and
# NEITHER appears anywhere in the site's own history — checked by queue id against 170
# generations. The job completed and produced nothing at all. That is a stronger statement than
# "the preview would not draw", so it is worded differently.
import oa_dashboard as _dash  # noqa: E402


class _D:
    def __init__(self, results, types):
        self.results, self.edit_results = results, {}
        self.model_types = types
        self.log_entries = []
        self.saved = 0

    def _save_log(self):
        self.saved += 1


d = _D({
    "Nothing At All":   {"status": "success"},                                  # no record found
    "Undrawable":       {"status": "success", "result_url": "x",
                         "thumbnail_url": "y", "thumbnail_note": "a QuickTime .mov"},
    "Mesh No Render":   {"status": "success", "result_url": "x", "thumbnail_url": "y"},
    "Worked Fine":      {"status": "success", "local_thumb": "/_thumb_cache/a.jpg"},
    "An Audio Model":   {"status": "success"},
    "Broke":            {"status": "failed", "error": "site said no"},
}, {
    "Nothing At All": "I23D", "Undrawable": "T2V", "Mesh No Render": "I23D",
    "Worked Fine": "I23D", "An Audio Model": "T2A", "Broke": "I23D",
})
_dash._flag_missing_result_previews(d)

chk("a success with no record at all is flagged", d.results["Nothing At All"].get("no_thumbnail") is True)
chk("and the note says the site has no record of it",
    "no record of this generation" in (d.results["Nothing At All"].get("thumbnail_note") or ""),
    d.results["Nothing At All"].get("thumbnail_note"))
chk("an undrawable preview is flagged too", d.results["Undrawable"].get("no_thumbnail") is True)
chk("and keeps the reason the site gave",
    "QuickTime" in (d.results["Undrawable"].get("thumbnail_note") or ""))
chk("a MESH with no render is flagged — the reported case",
    d.results["Mesh No Render"].get("no_thumbnail") is True,
    "the site renders meshes; its own history showed a broken image for Rodin")
chk("a card that got its render is NOT flagged",
    not d.results["Worked Fine"].get("no_thumbnail"))
chk("an audio model is never flagged",
    not d.results["An Audio Model"].get("no_thumbnail"),
    "no thumbnail by nature — flagging it is what made the first version useless")
chk("a failure is not flagged", not d.results["Broke"].get("no_thumbnail"),
    "it is already red and already counted; this warning is only for successes")

statuses = [e["status"] for e in d.log_entries]
chk("the run log gets one entry per flagged model", len(d.log_entries) == 3, statuses)
chk("each is its own status, never 'failed'", set(statuses) == {"no_output"}, statuses)
chk("and the wording stays at 'might'",
    all("may be a problem" in e["error"] for e in d.log_entries),
    [e["error"][:60] for e in d.log_entries])
chk("nothing is reported twice", len({e["model"] for e in d.log_entries}) == 3)

d2 = _D({"All Good": {"status": "success", "local_thumb": "/x.jpg"}}, {"All Good": "T2I"})
_dash._flag_missing_result_previews(d2)
chk("a clean run writes nothing at all", d2.log_entries == [] and d2.saved == 0)


print()
print("7) AND THE CARD ACTUALLY SHOWS THE FLAG, which is where it was still being lost")

# WHAT WENT WRONG. Longcat Video (720p) came back flagged AND carrying a thumbnail_url the site
# had marked usable. Those two disagree, and the picture branches were tried in url-first order,
# so the card drew a <video> of a generation that had produced nothing — blank picture, tan
# warning underneath, no crossed-out icon. Reported as "why isn't this using the fallback broken
# image icon", with a second, correctly-marked card beside it for comparison.
#
# CHECKED AS AN ORDERING, NOT AS A SPELLING. Asserting the guard appears somewhere in the file
# would pass on a guard written into the wrong branch, which is precisely the defect. Each
# declaration is located and read on its own.
import re as _re


def _decl(name):
    m = _re.search(r"const " + name + r"\s*=(.*?)\n\s*(?:const|//|/\*)", card, _re.S)
    return m.group(1) if m else ""


# showImageThumb IS NO LONGER IN THIS LIST BECAUSE IT NO LONGER DRAWS ANYTHING. It rendered the
# site's own thumbnail_url — the full generation at full size — and one of those measured
# 13202x13202, 665 MB decoded into a card 171 pixels wide, which killed two finished runs. A
# flagged result cannot draw a picture of nothing when no branch draws a remote picture at all,
# so the concern this check exists for is settled more completely than the check could ask.
# Asserted directly below rather than dropped, so "it stands aside" cannot quietly become
# "it came back".
chk("the remote-still branch draws nothing at all (it is gone, and no <img> shows the site's picture)",
    "showImageThumb" not in card
    and not any("resultThumb" in t for t in _re.findall(r"<img\b[^>]*>", card, _re.S)),
    "a full-resolution generation in a 171px card is the Out of Memory crash")
for branch in ("showVideoThumb",):
    chk("%s stands aside for a flagged result" % branch, "!producedNothing" in _decl(branch),
        "the site's own url wins over the end-of-run verdict, so a card that produced nothing "
        "tries to draw a picture of it and shows nothing at all")

# AND THE ONE THAT MUST NOT BE GUARDED. A cached still is a picture we captured ourselves, so it
# is evidence rather than a claim — blanking it would lose a real preview. Pasting the guard onto
# all three is the obvious over-correction and this is what stops it.
chk("  but a picture we captured ourselves is still shown",
    "!producedNothing" not in _decl("showLocalThumb"),
    "the local still was suppressed too — that one is a render we took off the site, and it is "
    "the only picture a flagged mesh will ever have")

chk("  and the crossed-out icon is what a flagged card falls to",
    "(producedNothing || localDead) ?" in card,
    "the fallback branch is no longer keyed on the flag, so nothing catches the card")

print()
print("8) AND NOTHING CLAIMS TO BE RETRYING AFTER THE RUN HAS ENDED")

# REPORTED against four cards left showing an amber spinner and "Slight hiccup - retrying" once
# the run was over. The run log had called them failed the whole time; only the card disagreed.
# The calm amber presentation is justified by another attempt being on the way, so it is tied to
# the thing that justifies it rather than to the wording of the error alone.
chk("the retrying presentation needs the run to still be going",
    "!runFinished" in _decl("transientRetry"),
    "a transient error keeps its amber 'retrying' label forever once the run stops, so a "
    "finished failure reads as work in progress and is never counted")

# ONE FLAG, THREE SURFACES. The spinner, the colour and the caption all read the same value, so
# the fix cannot half-apply. If any of these stopped using it, gating it would leave a card that
# says "retrying" in red, or spins while calling itself failed.
for what, needle in (("the caption", "transientRetry ? `Slight hiccup"),  # template literal since the caption gained the retry count (2/6)
                     ("the spinner", "{transientRetry ? '\u21bb'"),
                     ("the amber colour", "transientRetry ? 'text-warn'")):
    chk("  %s reads that same flag" % what, needle in card,
        "this surface decides for itself, so the card can disagree with itself")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)