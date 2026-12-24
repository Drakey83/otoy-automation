"""The run is screen-recorded, and the interface now says so.

WHAT WAS ALREADY TRUE AND ENTIRELY SILENT. Every run records the browser, so a failure can be
watched back instead of guessed at from an error message. When nothing fails the footage is
deleted, because there is nothing to debug. Both halves are right and neither was mentioned
anywhere on screen — so the recordings existed only for somebody who already knew to go looking,
which is nobody on the night it would have helped.

WHAT IS ASSERTED. That the run writes down which of the two happened; that the completion popup
tells you; and that the way to reach the folder is a button rather than a path printed for you to
retype. The last one is not a style preference — this project's own wording rule is that the
reader should be able to act on what they are shown.

AND THAT THE POLICY ITSELF IS UNCHANGED. Keeping the footage on failure and deleting it on
success is the owner's verified decision. This suite would fail if a later change quietly
inverted it.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


def read(*p):
    return io.open(os.path.join(BASE, *p), encoding="utf-8").read()


engine = read("otoy_automation.py")
board = read("oa_dashboard.py")
modal = read("frontend", "src", "components", "RunCompleteModal.tsx")
app = read("frontend", "src", "App.tsx")
srv = read("server.py")


print("1) THE POLICY IS STILL KEEP-ON-FAILURE, DELETE-ON-SUCCESS")
# The owner verified this behaviour; the point of asserting it is that a later change to the
# reporting must not quietly change the policy underneath it.
chk("recording is on for the run", "record_video_dir=_VIDEO_DIR" in engine)
chk("  at the size that was chosen deliberately",
    '"width": 1280, "height": 720' in engine,
    "720p is the owner's call — lowering it was measured and costs MORE cpu, not less, "
    "because every frame then has to be downscaled first")
_block = engine[engine.index("_had_failures = any("):]
_block = _block[:2000]
chk("  nothing failed -> the footage is deleted",
    "if not _had_failures:" in _block and "_os.remove(_vp)" in _block)
chk("  something failed -> it is kept",
    re.search(r"else:.*?\"kept\": len\(_session_video_paths\)", _block, re.S) is not None,
    "the failure branch must record that it kept them")


print("\n2) THE RUN WRITES DOWN WHICH HAPPENED")
chk("the dashboard carries a verdict", "self.videos = {}" in board)
chk("  and it reaches the run log", "'videos': self.videos," in board,
    "the interface reads the run log; a field that is never written cannot be shown")
# BOTH BRANCHES, not either. The success and failure paths each record the folder, and a check
# that accepts one of them passes while the other is broken — which is exactly what a mutation
# showed on the first version of this line.
chk("  including where the folder is, on both paths",
    engine.count('"folder": _VIDEO_DIR') == 2,
    "expected the kept branch and the deleted branch to BOTH record where the folder is")


print("\n3) THE POPUP SAYS SO")
chk("the completion popup has a recordings line", "function Recordings(" in modal)
chk("  it is shown on the single-phase popup",
    modal.count("<Recordings videos={videos} />") >= 2,
    "a run without an edit round is the common case and must not be the silent one")
chk("  the wording covers BOTH outcomes",
    "kept" in modal and "deleted" in modal,
    "saying only 'kept' would leave a clean run wondering where its recording went")
chk("  and App hands it the answer", "videos={runLog?.videos}" in app)


print("\n4) A BUTTON, NOT A PATH TO RETYPE")
chk("the popup offers to open the folder",
    "/api/open-recordings-folder" in modal,
    "printing the location leaves the reader copying it out by hand")
chk("  the server has that route", '"/api/open-recordings-folder"' in srv)
# AND IT CANNOT BE TURNED INTO "open anything". The handler builds the path itself, from the one
# app-owned name for the artifacts folder (environment_config.ARTIFACTS_DIR, B48 - it was the
# server's own BASE_DIR joined with the folder's name until 2026-09-11); nothing from the request
# reaches the filesystem call.
_h = srv[srv.index("def _open_recordings_folder"):]
_h = _h[:_h.index("\n    def ", 10)]
chk("  the folder is not taken from the request",
    "self._body(" not in _h and "os.path.join(_env_cfg.ARTIFACTS_DIR" in _h,
    "a path from the caller would make this 'open any folder on this machine'")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
