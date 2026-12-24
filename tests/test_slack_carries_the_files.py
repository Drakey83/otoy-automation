"""The Slack report is the summary and the failures, with the run's own two files attached.

ASKED FOR AFTER READING ONE: "Summary and failures with a message to download the log failure
files for more information, can we auto upload these somewhere and make them downloadable?" —
and, about the section listing every press of Create: "dont add all of this to slack."

WHAT CHANGED. Three sections came out of the channel — what the site said, anything markedly
slower than its own history, and anything that generated twice. None of them was wrong; all
three are questions about the APP, and the channel is where the team hears about the SITE. They
are still written, and the first two are in the file now attached to the message.

SLACK HOSTS THE FILES ITSELF, which is the answer to "somewhere": no bucket, no expiring link,
nothing to keep alive, and the attachment sits inside the message the team is already reading.
It needs one permission this workspace has not granted yet — measured against the real token:
chat:write, chat:write.customize and chat:write.public are there, files:write is not — so the
whole path is written to DEGRADE. The report always goes; the files come with it when they can,
and the message says which.

NOTHING HERE POSTS TO THE REAL CHANNEL. OTOY_NO_SLACK is set for the whole suite, which is the
one switch every post in the app funnels through. A verification script has posted into the
team's channel before, twice, and this file is not going to be the third.
"""

import io
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
# BEFORE THE IMPORT, so there is no window in which a post could leave.
os.environ["OTOY_NO_SLACK"] = "1"
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import qa_report as Q                                                    # noqa: E402
import slack_notify as S                                                 # noqa: E402

RESULTS = {
    "Tada 3B": {"status": "success", "duration": 1155.0},
    "Stable Audio v2.5": {"status": "success", "duration": 10.5},
    "Mirelo Ai - SFX v1.6 (Inpaint Audio)": {
        "status": "failed", "duration": 6.8,
        "error": "The start time must be earlier than the end time. Please check your start "
                 "and end time values to ensure the start is before the end."},
}

print("1) THE MESSAGE IS THE SUMMARY AND THE FAILURES")
text, status = S.build_run_report(RESULTS, env_label="dev", credits_spent=1449)
chk("the counts are there", "2 succeeded" in text and "1 failed" in text, text[:120])
chk("  and the failure is named",
    "Mirelo" in text and "start time must be earlier" in text)
for gone, why in (("What the site said", "the site's own words, now in the attached report"),
                  ("Generated twice", "asked for directly: do not put this in Slack"),
                  ("Slower than it used to be", "a question about the app, not the site")):
    chk("  %-26s is not in the channel" % gone, gone not in text, why)
chk("  and it is a failure verdict", status == "failure")

print()
print("2) IT ALWAYS SAYS WHERE THE REST IS")
chk("with no attachment possible, it names the app",
    "in the app" in text and "LOG and FAILURES" in text,
    "the message trimmed the detail and then did not say where the detail went: %s"
    % text[-200:])
attached, _st = S.build_run_report(RESULTS, env_label="dev",
                                   files_note="attached to this message.")
chk("  and when they can be attached, it says so",
    "attached to this message" in attached and "in the app" not in attached,
    "the wording has to follow what actually happened, or the channel is told to look for an "
    "attachment that is not there")

print()
print("3) THE RUN LOG IS A FILE, WITH EVERY MODEL IN IT")
box = tempfile.mkdtemp(prefix="otoy_slackfiles_")
log = Q.write_run_log_text(RESULTS, os.path.join(box, "run_log.txt"),
                           env_label="dev", started_iso="2026-08-21T15:41:24",
                           credits_spent=1449)
body = io.open(log, encoding="utf-8").read()
chk("it was written", bool(log) and os.path.getsize(log) > 0)
for name in RESULTS:
    chk("  %-38s is in it" % name[:38], name in body,
        "this is the file that answers 'what actually happened, in order' — a missing model "
        "makes it the one thing it must not be, which is incomplete-looking-complete")
# READ AS A PERSON READS IT — the lines, in order — rather than by string offsets. Anchoring on
# offsets into a file this suite wrote also trips the hollow-anchor checker, which cannot tell a
# temporary file's text from a production module's source, and it is the clearer check anyway.
_rows = [ln.split(None, 1)[1].strip() for ln in body.splitlines()
         if ln.split(" ")[0] in ("FAILED", "SUCCESS", "SUCCESS_PENDING")]
chk("  the failure comes first", bool(_rows) and _rows[0].startswith("Mirelo"),
    "somebody opening this file came for the failures; the order was %s" % _rows[:3])
chk("  the whole message is in it, not the first line of it",
    "start is before the end" in " ".join(body.split()),
    "cut short, which is what was reported about the other file")
chk("  and the credits are stated", "1,449" in body)

print()
print("4) AN UPLOAD THAT CANNOT HAPPEN COSTS THE ATTACHMENT AND NOTHING ELSE")
sent, why = S.upload_files([os.path.join(box, "run_log.txt")])
chk("with posting switched off, nothing is sent", sent == [] and "disabled" in why, why)
del os.environ["OTOY_NO_SLACK"]
try:
    sent, why = S.upload_files([])
    chk("  no files means nothing to say", sent == [] and "no files" in why, why)
    sent, why = S.upload_files([os.path.join(box, "does_not_exist.txt")])
    chk("  a missing file is not an error either", sent == [] and "no files" in why, why)
finally:
    os.environ["OTOY_NO_SLACK"] = "1"

# AND THE REPORT STILL GOES. This is the property that matters most: the message is the point
# and the attachment is a convenience on top of it.
src = io.open(os.path.join(BASE, "slack_notify.py"), encoding="utf-8").read()
i = src.index("def send_report_with_files(")
sender = src[i:i + 1800]
chk("the message is posted before anything is uploaded",
    sender.index("post_message(") < sender.index("upload_files("),
    "an upload that hangs or fails takes the report with it")
chk("  and a failed post stops there", "if not ok:" in sender,
    "it would try to attach files to a message that was never sent")
chk("  a missing permission is named, since it is one setting away",
    "files:write" in sender and "reinstall" in sender,
    "the channel silently loses its attachments and nobody is told why")

print()
print("5) BOTH RUN PATHS SEND THEM")
eng = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
sch = io.open(os.path.join(BASE, "run_scheduled.py"), encoding="utf-8").read()
for name, s in (("the manual run", eng), ("a scheduled run", sch)):
    chk("  %s posts with its files" % name, "send_report_with_files(" in s,
        "one path attaches them and the other does not, which is the drift this app keeps "
        "finding between those two callers")
    chk("    and words the pointer from what is possible", "files_are_attachable()" in s)
chk("the manual run writes the log file", "write_run_log_text(" in eng)
chk("  and the scheduled run finds the pair it wrote", "_report_files_for(" in sch,
    "a scheduled run posts a pointer to files nothing produced")

import shutil                                                            # noqa: E402
shutil.rmtree(box, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
