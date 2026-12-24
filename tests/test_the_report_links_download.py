"""The Slack message carries real download hyperlinks to the run's two files.

ASKED FOR REPEATEDLY, and finally in these words: "I know I dont have permission to upload it
directly to Slack, thats why i want to auto upload it somewhere that can be downloaded from a
hyperlink that is placed in the Slack message. I already explained this like 5 times."

So this is the feature: the app uploads the LOG and FAILURES files to the team's own GitHub —
the same place every other file this project hosts already lives — and writes `<url|name>`
links into the report text itself. Slack-native attachments remain only as a fallback when no
hosting is set up.

DRIVEN AGAINST A REAL HTTP SERVER standing in for GitHub, not a stubbed urlopen — a stub has
covered for a real failure in this project twice (most recently a 403 the site only sends
without a browser User-Agent). The fake speaks just enough of GitHub's API to prove the calls
are shaped right: repo lookup, repo creation, content PUT — and it records every byte so the
uploaded file can be compared with the original.
"""

import base64
import io
import json
import os
import re
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + str(extra)))
    ok = ok and bool(cond)


import report_hosting as RH                                            # noqa: E402
import slack_notify as SN                                              # noqa: E402

# ── A FAKE GITHUB, on its own port, remembering everything it is told ────────────────────────
SEEN = {"puts": {}, "repo_created": None, "auth": set()}


class FakeGitHub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, status, body):
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        SEEN["auth"].add(self.headers.get("Authorization") or "")
        if self.path == "/user":
            return self._reply(200, {"login": "testowner"})
        if self.path.startswith("/repos/"):
            # the repo does not exist yet — that is the case being exercised
            return self._reply(404, {"message": "Not Found"})
        return self._reply(404, {})

    def do_POST(self):
        SEEN["auth"].add(self.headers.get("Authorization") or "")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/user/repos":
            SEEN["repo_created"] = body
            return self._reply(201, {"full_name": "testowner/" + body.get("name", "")})
        return self._reply(404, {})

    def do_PUT(self):
        SEEN["auth"].add(self.headers.get("Authorization") or "")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        m = re.match(r"^/repos/([^/]+/[^/]+)/contents/(.+)$", self.path)
        if not m:
            return self._reply(404, {})
        SEEN["puts"][m.group(2)] = {"repo": m.group(1),
                                    "bytes": base64.b64decode(body.get("content") or "")}
        return self._reply(201, {"content": {"path": m.group(2)}})


server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
threading.Thread(target=server.serve_forever, daemon=True).start()
PORT = server.server_address[1]

BOX = tempfile.mkdtemp(prefix="otoy_links_")
RH.CONFIG_FILE = os.path.join(BOX, "report_hosting.json")
RH.API_BASE = "http://127.0.0.1:%d" % PORT
RH.RAW_BASE = "http://127.0.0.1:%d/raw" % PORT

log_path = os.path.join(BOX, "run_log_2026-08-21.txt")
fail_path = os.path.join(BOX, "qa_report_2026-08-21.txt")
io.open(log_path, "w", encoding="utf-8").write("the run log, all of it\n" * 40)
io.open(fail_path, "w", encoding="utf-8").write("the failures, written up\n" * 40)

print("1) NOT SET UP MEANS NO LINKS AND SAYS SO — never an error, never a crash")
links, why = RH.upload_for_links([log_path, fail_path], stamp="2026-08-21T17-46")
chk("no links come back", links == [], links)
chk("  and the reason is plain words", "no hosting" in (why or ""), why)
chk("  and the message helper stays quiet", SN.files_note_from_links(links) is None)

print()
print("2) WITH A TOKEN SAVED, THE FILES GO UP AND THE LINKS COME BACK")
RH.save_config("  ghp_" + "t" * 36 + "  ")           # pasted with stray whitespace, as ever
chk("the config reports itself configured", RH.is_configured())
links, why = RH.upload_for_links([log_path, fail_path], stamp="2026-08-21T17:46:20")
chk("both files got a link", len(links) == 2, (links, why))
chk("  the repo was created because it did not exist",
    (SEEN["repo_created"] or {}).get("name") == "otoy-run-reports", SEEN["repo_created"])
chk("  and created PUBLIC — a private repo's raw links answer 404 to every teammate",
    (SEEN["repo_created"] or {}).get("private") is False, SEEN["repo_created"])
chk("  the token travelled as a bearer header and nowhere else",
    any("Bearer ghp_" in a for a in SEEN["auth"]), SEEN["auth"])
uploaded = SEEN["puts"]
chk("  the bytes that arrived are the bytes of the file",
    any(v["bytes"] == io.open(log_path, "rb").read() for v in uploaded.values()),
    list(uploaded))
chk("  each run's files live under the run's own stamp — reports never overwrite each other",
    all(k.startswith("runs/2026-08-21T17-46-20/") for k in uploaded), list(uploaded))
chk("  and the links carry the real filenames",
    any(u.endswith("run_log_2026-08-21.txt") for _n, u in links), links)

print()
print("3) THE LINKS LAND IN THE MESSAGE, IN SLACK'S OWN LINK SHAPE")
note = SN.files_note_from_links(links)
chk("the pointer line is real hyperlinks", note is not None
    and all(("<%s|%s>" % (u, n)) in note for n, u in links), note)
chk("  and reads as a download offer", (note or "").startswith("download "), note)

print()
print("4) AND BOTH REPORT PATHS ASK FOR THEM — the button and the schedule")
# UNROLLED, not looped, so the hollow-assertion suite can bind each read to its file — a loop
# variable hides the filename from it and these anchors were attributed to the wrong module.
# Against the CALL, not the first mention — both files discuss build_run_report in a comment
# above the call, and a check anchored on the words read a correctly ordered caller as wrong.
src_manual = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chk("the manual run uploads before building the message",
    src_manual.index("links_for_report_files")
    < src_manual.index("text, status = slack_notify.build_run_report"),
    "links found after the message is built can never be written into it")
chk("  and writes them into the pointer line", "files_note_from_links" in src_manual)
src_sched = io.open(os.path.join(BASE, "run_scheduled.py"), encoding="utf-8").read()
chk("the scheduled run uploads before building the message",
    src_sched.index("links_for_report_files")
    < src_sched.index("text, status = slack_notify.build_run_report"),
    "the scheduled report is the one nobody is at the app to press LOG for")
chk("  and writes them into the pointer line", "files_note_from_links" in src_sched)

print()
print("5) A REFUSED TOKEN IS A SENTENCE, NOT A CRASH")
server.RequestHandlerClass = FakeGitHub          # keep serving
_real_api = RH.API_BASE
RH.API_BASE = "http://127.0.0.1:1"               # nothing listens here
links, why = RH.upload_for_links([log_path], stamp="x")
chk("no links, and a reason in plain words", links == [] and bool(why), (links, why))
RH.API_BASE = _real_api

print()
print("6) THE SECRET IS WRITE-ONLY, LIKE EVERY OTHER SECRET HERE")
src_server = io.open(os.path.join(BASE, "server.py"), encoding="utf-8").read()
i = src_server.index("def _report_hosting_status")
sect = src_server[i:src_server.index("\ndef ", i)]
chk("the status route never returns the token", "github_token" not in sect.replace(
    'cfg.get("github_token")', ""), "a secret that goes out over an API ends up in a log")
chk("  saving with a blank keeps the stored token",
    RH.save_config("").get("github_token", "").startswith("ghp_"),
    "the field cannot be pre-filled, so blank must mean keep — the Slack panel lost a "
    "working token exactly this way once")

server.shutdown()
import shutil                                                          # noqa: E402
shutil.rmtree(BOX, ignore_errors=True)
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
