"""Where ffmpeg and ffprobe are, decided once (E12, 2026-09-11).

FIVE MODULES EACH LOCATED THEM THEIR OWN WAY. PATH plus the winget install folder in two
(oa_dashboard, and oa_masks copied it because importing upward is the cycle the structure gate
refuses); a bare shutil.which in two more (oa_media_pools, oa_bug_clip); and a bare 'ffprobe'
string in oa_model_knowledge that could only work with ffprobe on PATH. So one machine could
measure a clip's length and fail to trim it, or find ffmpeg for the hover clips and not for the
frame pair, depending on which module asked.

ONE ANSWER, cached per tool for the process: PATH first - CLAUDE.md names it as the
prerequisite and the commit gate asserts it - then the winget install folder, which is where a
machine that installed ffmpeg the documented way keeps it when the shell that started the app
never saw the refreshed PATH. Nothing else is searched: the Playwright ffmpeg under browsers/ is
a build made for screen recording, and whether it can stand in for the real one is untested.

A LEAF. This imports nothing of ours, so every module above may read it.
"""
import functools
import glob
import os
import shutil


@functools.lru_cache(maxsize=None)
def find_tool(name):
    """Full path of `name` ("ffmpeg" or "ffprobe"), or None when neither PATH nor the winget
    folder has it. Cached: the answer does not change within one process, and one of the old
    copies re-globbed the whole winget tree on every call."""
    found = shutil.which(name)
    if found:
        return found
    pattern = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages",
                           "Gyan.FFmpeg*", "**", name + ".exe")
    for path in glob.glob(pattern, recursive=True):
        return path
    return None
