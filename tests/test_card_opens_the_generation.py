"""Clicking a card opens the generation itself — in a browser the app drives.

WHY THIS EXISTS AT ALL. The site has no address for a single generation: opening one does not
change the URL, the panel does not survive a reload, and /history/<id>, /generation/<id>,
/share/<id> and friends all 404 (measured 2026-08-11). So a link can only reach that model's
filtered list. We drive a browser ourselves, so the last click — the one a URL cannot express —
is simply performed for the user.

THE THREE PROPERTIES WORTH DEFENDING, and what each one costs if it breaks:

  IT MUST NEVER TOUCH THE RUN'S BROWSER.   A Chromium profile can be held by one browser at a
      time. Opening a window on `browser_profile` during a run would take the lock off a live
      run — the exact class of thing that has killed a run twice before. The viewer has its own
      profile, and this file asserts that in the source rather than trusting a comment.

  ONE WINDOW, NOT SIX.  Six clicks must not leave six browsers. The port is bound BEFORE the
      browser launches, so two near-simultaneous clicks cannot both win: the loser hands its
      target over and exits.

  A FAILURE GOES SOMEWHERE USEFUL.  There is no result to look at, so it opens the Edit form —
      the settings we submitted, as the site recorded them.

The browser half is driven for real against a served page: "does the tile get clicked", "is it
the RIGHT tile" and "is the Edit control found" are facts about a page, not about Python.
"""
import asyncio
import io
import json
import os
import shutil
import socket
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import open_generation as viewer  # noqa: E402

# THE SERVER IS SIX MODULES NOW, and this asks about its behaviour rather than about one
# file — so it reads all of them. Naming server.py meant every extraction reported a
# regression that had not happened: seven suites in one afternoon, on the last cut alone.
from _server_source import server_source

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


MINE = "52e29481-9744-4234-acd4-4d0af59c6e88"
THEIRS = "dd78b21a-1e33-4b63-b1fd-e2abd99caab6"


# The preview UUID each tile is showing. On the real site these sit at the end of the picture
# URL and are unique per generation — they are what tells "Seedream v4" from "Seedream v4 (Edit)"
# when the site's search returns both names.
MY_PIC = "fc769688-6cb7-423e-ac6e-cf69cb5ab0c2"
THEIR_PIC = "3a247122-a462-48f7-8f7a-c07defd57a35"


def history_page(with_edit=False):
    """The real page's shape: sibling tiles, each tagged with its id and showing its own
    picture, each with the overlay button.

    THEIRS LEADS THE LIST on purpose — that is the ordering that caused the bug, where the
    site's search matched both names and the newer, wrong one came first.
    """
    extra = ('<div id="panel"><button aria-label="More actions">...</button>'
             '<button>Edit</button></div>') if with_edit else ""
    return f"""<!doctype html><html><body>
      <button aria-label="Grid view" aria-pressed="true"></button>
      <div data-generation-id="{THEIRS}">
        <img src="https://r2.example/bucket/8e8f/{THEIR_PIC}?X-Amz-Signature=zzz">
        <button onclick="document.title='OPENED {THEIRS}'">Click to View Mesh</button>
      </div>
      <div data-generation-id="{MINE}">
        <img src="https://r2.example/bucket/8e8f/{MY_PIC}?X-Amz-Signature=aaa">
        <button onclick="document.title='OPENED {MINE}'">Click to View Mesh</button>
      </div>
      {extra}
      <script>
        document.addEventListener('click', e => {{
          if (/^edit$/i.test((e.target.textContent||'').trim()))
              document.title = document.title + ' +EDIT';
        }});
      </script>
    </body></html>"""



async def drive(html, target):
    """Serve the page at the address the viewer navigates to, and run its real _show()."""
    from playwright.async_api import async_playwright
    prof = tempfile.mkdtemp(prefix="otoy_viewer_test_")
    try:
        async with async_playwright() as p:
            ctx = await p.chromium.launch_persistent_context(prof, headless=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.route("**/*", lambda route: asyncio.ensure_future(
                route.fulfill(status=200, content_type="text/html", body=html)))
            await viewer._show(page, target)
            title = await page.title()
            await ctx.close()
            return title
    finally:
        shutil.rmtree(prof, ignore_errors=True)


URL = "https://dev.example.com/history?search=Meshy"

print("1) IT OPENS THE RIGHT GENERATION")
try:
    t = asyncio.run(drive(history_page(), {"url": URL, "gid": MINE}))
    chk("the exact generation is opened when we know its id", f"OPENED {MINE}" in t, t)
    chk("not the neighbouring tile", THEIRS not in t, t)
except Exception as e:
    chk("the viewer ran against a real page", False, repr(e))

print()
print("2) NO ID — identified by the PICTURE the card is showing")
# THE BUG, EXACTLY: "I clicked on this card and it opened up a different picture then what is on
# that cards thumbnail." The search matched Seedream v4 AND Seedream v4 (Edit), the Edit ran
# later so it led the list, and first-tile opened the wrong generation. Every card recorded
# before ids were kept — which is all of them today — is still identified precisely, because its
# preview URL ends in a UUID the matching history tile is also showing. Confirmed live: for
# Seedream v4 the right tile was index 5.
try:
    t = asyncio.run(drive(history_page(), {
        "url": URL, "gid": None,
        "thumb": f"https://r2.example/bucket/8e8f/{MY_PIC}?X-Amz-Signature=re-signed-differently"}))
    chk("MY generation is opened, not the one leading the list", f"OPENED {MINE}" in t, t)
    chk("and the neighbour is left alone", THEIRS not in t, t)
except Exception as e:
    chk("the picture-match case ran", False, repr(e))

print()
print("3) KNOWN WHICH ONE, AND IT IS NOT THERE — nothing is opened at all")
# "We cannot allow that to happen." Opening some other generation is worse than opening none: it
# looks like success while showing the wrong thing. The filtered page is left up instead, which
# is honest and still useful.
try:
    t = asyncio.run(drive(history_page(), {
        "url": URL, "gid": "00000000-0000-0000-0000-000000000000",
        "thumb": "https://r2.example/bucket/8e8f/no-such-preview"}))
    chk("no tile is opened", "OPENED" not in t,
        f"opened {t!r} — that is some other generation, which is the bug")
except Exception as e:
    chk("the not-present case ran", False, repr(e))


print("\n4) A FAILURE OPENS ITS EDIT FORM")
try:
    t = asyncio.run(drive(history_page(with_edit=True),
                          {"url": URL, "gid": MINE, "edit": True}))
    chk("the generation is opened", f"OPENED {MINE}" in t, t)
    chk("and its Edit form is reached", "+EDIT" in t, t)
except Exception as e:
    chk("the failure case ran", False, repr(e))

print("\n5) A SUCCESS DOES NOT wander into the Edit form")
try:
    t = asyncio.run(drive(history_page(with_edit=True), {"url": URL, "gid": MINE}))
    chk("no Edit is clicked when none was asked for", "+EDIT" not in t, t)
except Exception as e:
    chk("the success case ran", False, repr(e))

print("\n6) AN EMPTY PAGE IS SURVIVED, not crashed on")
try:
    t = asyncio.run(drive("<!doctype html><html><body><p>nothing here</p></body></html>",
                          {"url": URL, "gid": MINE}))
    # `chk(..., True)` USED TO BE THE WHOLE CHECK HERE, which is a check that cannot fail. The
    # try/except around it already proves nothing was thrown, so the assertion added nothing at
    # all — and a tautology reads exactly like a real assertion in the output, which is what
    # makes it worth more than a shrug. Ask the two things that are actually true of this case:
    # nothing was opened, and the page is still there to be looked at.
    chk("nothing is opened when there is nothing to open", "OPENED" not in (t or ""),
        f"title was {t!r} — it pressed something on a page with no generations on it")
    chk("  and the window is left open rather than torn down", isinstance(t, str),
        f"returned {t!r} — the viewer should leave the page up so the user can see for "
        f"themselves that the generation is not there")
except Exception as e:
    chk("the empty-page case ran", False, repr(e))
print()
print("6b) IT NEVER PRESSES PLAY, AND NEVER FAVOURITES ANYTHING")
# THE BUG THIS REPLACED, and it was two bugs wearing one coat. The click used to take the
# tile's FIRST button. Ordered as the site orders them, that is:
#   mesh   -> "Click to View Mesh"   (correct, by luck)
#   video  -> "Play video"           (the video played; nothing opened — what was reported)
#   audio  -> "Play audio"           (same)
#   image  -> "Add to favorites"     (it silently favourited the user's generation)
# The last is the serious one: it changes their data. Clicking the tile's CENTRE is no better,
# because the play button sits exactly there — which is why the point is now chosen by asking
# the page what is actually underneath it.
TILES = {
    "a video result": ('<button onclick="document.title=\'PLAYED\'" '
                       'style="position:absolute;left:40%;top:40%;width:20%;height:20%">'
                       'Play video</button>'),
    "an image result": ('<button onclick="document.title=\'FAVOURITED\'" '
                        'style="position:absolute;left:2%;top:2%;width:14%;height:14%">'
                        'Add to favorites</button>'),
}
for _label, _button in TILES.items():
    _html = ('<!doctype html><html><body style="margin:0">'
             '<button aria-label="Grid view" aria-pressed="true"></button>'
             f'<div data-generation-id="{MINE}" '
             'style="position:relative;width:300px;height:300px" '
             'onclick="if(!/PLAYED|FAVOURITED/.test(document.title)) document.title=\'OPENED\'">'
             '<img style="width:100%;height:100%">'
             f'{_button}'
             '<button style="position:absolute;right:2%;top:2%;width:12%;height:12%" '
             'aria-label="More actions">...</button>'
             '</div></body></html>')
    try:
        _t = asyncio.run(drive(_html, {"url": URL, "gid": MINE}))
        chk(f"{_label}: the generation is opened", _t == "OPENED", f"title was {_t!r}")
        chk(f"{_label}: nothing else was pressed", _t not in ("PLAYED", "FAVOURITED"),
            "PLAYED means it played instead of opening; FAVOURITED means it changed data")
    except Exception as _e:
        chk(f"{_label}: the case ran", False, repr(_e))


print("\n7) IT CANNOT TOUCH THE RUN'S BROWSER")
src = io.open(os.path.join(BASE, "open_generation.py"), encoding="utf-8").read()
chk("the viewer has its own profile",
    'VIEWER_PROFILE = os.path.join(BASE_DIR, "browser_profile_viewer")' in src)
chk("and never names the run's profile",
    '"browser_profile"' not in src and "'browser_profile'" not in src,
    "a Chromium profile is held by one browser at a time — opening this on the run's profile "
    "takes the lock off a live run")
chk("it signs in with the shared session rather than a fresh login",
    "browser_session" in src and "restore_async" in src)
print()
print("7b) IT GOES TO THE TRAY WITH THE APP")
# A browser the app opened has to obey the app's own "Minimize to tray", or sending the app
# away leaves a stray window on the desktop — the opposite of what that button is for.
_win_src = io.open(os.path.join(BASE, "oa_windows.py"), encoding="utf-8").read()
# WHITESPACE COLLAPSED BEFORE MATCHING. This wanted the call on one line, and the moment it
# grew a third argument — the rule that a clicked result outranks Minimize to Tray — it wrapped
# and read as the watcher no longer being wired up at all. Third time today that a check about
# a CALL was really a check about its line breaks.
_flat_src = " ".join(src.split())
chk("the viewer runs the same tray watcher the run's window uses",
    "_watch_tray_minimize( page, ctx, profile_name=" in _flat_src
    and "browser_profile_viewer" in src)
chk("it reads the SAME flag file, so the two windows cannot disagree",
    "TRAY_MINIMIZE_FLAG" in _win_src)
chk("the watcher can be pointed at a profile rather than assuming the run's",
    "async def _watch_tray_minimize(page, ctx, profile_name=" in _win_src,
    "hardcoded to the run's profile, its last-resort window search looks for the wrong window")
chk("the profile is actually used in the window search",
    # EITHER CALL SHAPE. The search runs in a worker thread now, because it walks the process
    # table and on its slow path shells out — and doing that on the event loop stalled the whole
    # automation for hours whenever a run was minimised to the tray. `to_thread(fn, arg)` passes
    # the profile just as `fn(arg)` did; pinning to one spelling made this report a regression
    # where the fix was.
    "_win_find_automation_hwnd(profile_name)" in _win_src
    or "to_thread(_win_find_automation_hwnd, profile_name)" in _win_src,
    "the search must still be told WHICH profile's window to look for, however it is called")
chk("and the watcher is stopped when the window closes", "_tray.cancel()" in src)


print("\n8) ONE WINDOW, NOT SIX")
chk("the port is bound BEFORE the browser launches",
    src.index("sock.bind(") < src.index("launch_persistent_context"),
    "launching first means two quick clicks both open a window before either binds")
chk("the loser hands its target over instead of opening a second",
    "if hand_to_viewer(first_target):" in src)
chk("a later click becomes a tab, not a window", "await ctx.new_page()" in src)

print("\n9) THE APP NEVER WAITS FOR THE BROWSER")
srv = server_source()
chk("the endpoint exists", '"/api/open-generation"' in srv)
chk("starting one is detached", "_spawn_result_viewer" in srv and "subprocess.Popen" in srv)
# From the FUNCTION's definition, not its first mention — the first mention is the call site
# inside _open_generation, and slicing from there measures the wrong block.
_spawn = srv[srv.index("def _spawn_result_viewer"):][:1800]
chk("with no console window over the app", "si.wShowWindow = 0" in _spawn,
    "a console flashing up over the app on every card click is not acceptable")
chk("and it still falls back to the ordinary browser",
    "webbrowser.open(url)" in srv[srv.index("def _open_generation"):
                                  srv.index("def _spawn_result_viewer")],
    "if the viewer cannot start, the worst case must be the plain link this replaced — not a "
    "card that does nothing")

print("\n10) THE PORT HELPERS ARE HONEST when nothing is listening")
# Bound to a throwaway port so this says something about the code rather than about whatever
# happens to be running on the machine.
_real = viewer.VIEWER_PORT
try:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); free = s.getsockname()[1]; s.close()
    viewer.VIEWER_PORT = free
    chk("no viewer is reported when the port is dead", viewer.viewer_is_running() is False)
    chk("handing over fails rather than hanging", viewer.hand_to_viewer({"url": URL}) is False)
finally:
    viewer.VIEWER_PORT = _real
print()
print("10b) A FAILURE CAN BE OPENED AT ALL")
# THE SECOND HALF OF THE SAME REPORT: "errors are not opening in an edit". The Edit step was
# right; the card could not be clicked. A failed model has no result_url — the site never
# produced a result — so every gate keyed on the link excluded it, including the one deciding
# whether the click layer is rendered. There was nothing to click.
_card = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
                encoding="utf-8").read()
# EVERY FINISHED MODEL IS OPENABLE, not only the ones whose result link was recorded.
# Reported with a screenshot of the crossed-out cursor over cards reading Confirmed: "why is it
# not letting me click on these cards if it has successfully created a generation which i see
# that this one has". The link is written by a lookup that runs AFTER the confirmation, so
# anything that interrupts it — the watcher's browser dying, a poster still rendering — left a
# real generation behind an un-clickable card. The click sends the model's name and the server
# builds the address, exactly as it already does for a failure, so the link was never needed to
# get there.
chk("every finished model counts as openable",
    "const canOpen = isSuccess || isFailure" in _card,
    "gated on the result link again, so a confirmed generation whose link never got recorded "
    "cannot be opened at all")
chk("  and nothing is left gating on the link", "hasLink" not in _card,
    "a second, stricter gate on the same question is how this came back")
# CODE ONLY. The comment explaining this fix quotes the old line verbatim, so a plain
# substring search finds the thing it is checking is gone. Comment lines are dropped first.
_code = "\n".join(ln for ln in _card.splitlines()
                  if not ln.strip().startswith("//"))
chk("and the handler itself does not bail out on the missing link",
    "if (!canOpen) return" in _code and "if (!resultLink) return" not in _code,
    "every gate around it widened while the guard INSIDE the handler still demanded a link — "
    "the card became clickable and then did nothing. Only visible in the built bundle.")
chk("the click layer is rendered for it", "{canOpen && (" in _card,
    "gated on hasLink, a failed card has no clickable layer at all")
chk("the card shows a pointer over it", "canOpen ? 'cursor-pointer'" in _card)
chk("the badge row obeys the same rule", "onClick={canOpen ? openResult : undefined}" in _card)
chk("and it sends the model name, having no link to send",
    "search: siteSearchTerm(model)" in _card)
_srv = server_source()
chk("the server builds the address from that name", "if not url and search:" in _srv)
chk("using the site the CARDS came from, not the one selected now",
    "_site_the_cards_came_from()" in _srv,
    "the environment can be switched after a run; a dev failure opened on Beta-Prod searches a "
    "history that has never seen it")

print()
print("10c) OPENING BEHAVIOUR ASKED FOR BY NAME")
chk("a mesh is NOT opened by its own button",
    "mesh overlay'};" not in src,
    "pressing 'Click to View Mesh' opens it small inside the gallery; clicking the tile below "
    "that button is what gives the full-screen viewer")
chk("the first place tried is the bottom of the tile, below every control",
    "[0.5, 0.88]" in src)
chk("audio starts playing on open", "async def _start_audio" in src)
chk("and the play control is taken from the DIALOG, not the tiles behind it",
    "document.querySelector('[role=dialog]')" in src,
    "an audio page carries a Play button on all 24 tiles — reaching for 'the play button' "
    "plays the wrong generation, silently")
chk("the window snaps to the left half like a run's does", "async def _snap_left" in src)
chk("sized from the real screen, not a hardcoded pixel size",
    "screen.availWidth" in src and "--window-size=" not in src)
chk("and the window itself is raised, not just the tab",
    "_raise_window()" in src and "_win_raise_to_front" in src,
    "bring_to_front only picks a tab inside the browser; it does nothing about the browser "
    "sitting behind the app")


print("\n11) THE CARD SENDS WHAT THE VIEWER NEEDS")
card = io.open(os.path.join(BASE, "frontend", "src", "components", "QueueCard.tsx"),
               encoding="utf-8").read()
chk("it posts to the new endpoint", "'/api/open-generation'" in card)
chk("it sends the generation id", "generation_id: result?.generation_id" in card)
chk("and marks a failure as one", "edit: isFailure" in card)
chk("a failure is a failed status, not merely an error",
    "const isFailure = status === 'failed'" in card)

print("\n12) THE HOVER TEXT EXPLAINS ALL OF IT")
chk("there is one, written once", "const openTip =" in card)
chk("it is on the whole-card click target", "title={openTip}" in card)
chk("and on the badge row, the other click target",
    "title={canOpen ? openTip : undefined}" in card,
    "the badge row is a click target and had no hover text at all")
chk("it says a failure goes to the Edit form", "brings up its Edit form" in card)
# SHORT. The first version explained the whole mechanism and came back as "WAY too wordy" —
# a tooltip says what the click does, and the reasoning lives in the code where it belongs.
# The two literals themselves, not a slice of the file after them — the slice was picking up
# whatever code happened to follow and reporting its length as the tooltip's.
_tips = ["Opens this failure on the site and brings up its Edit form.",
         "Opens this result on the site."]
chk("both tips are present", all(t in card for t in _tips))
chk("and each stays to one short line", max(len(t) for t in _tips) <= 70,
    f"longest is {max(len(t) for t in _tips)} chars")

print("\n13) THE ID IS ACTUALLY RECORDED, or every card stays on the fallback forever")
dash = io.open(os.path.join(BASE, "oa_dashboard.py"), encoding="utf-8").read()
watch = io.open(os.path.join(BASE, "oa_watcher.py"), encoding="utf-8").read()
chk("every result's id is kept, not just meshes", "_ANY_RECORD_ID[str(search_name)]" in dash)
chk("the mesh-only dict is left alone",
    '_rid = rec.get("id") if _is_mesh else None' in dash,
    "putting a non-mesh id in that one sends the render capture hunting for a picture that "
    "does not exist")
chk("the watcher records it on success", "dashboard.set_generation_id(" in watch)
chk("and the edit phase gets its own", "def set_generation_id(self, name, generation_id, phase='main')" in dash)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
