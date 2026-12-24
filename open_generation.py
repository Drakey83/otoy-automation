"""Open a result on the site IN OUR OWN BROWSER, with the generation already open.

WHAT THIS IS FOR. A card's link lands on the site's history page filtered to that one model,
which is as close as the site allows: there is no address for a single generation (checked
2026-08-11 — the URL does not change when you open one, the panel does not survive a reload,
and /history/<id>, /generation/<id>, /share/<id> and friends all 404). But we drive a browser
ourselves, so the last step the site cannot express in an address, we can simply perform:
land on the filtered page and click the result open.

WHY A SEPARATE PROFILE, AND WHY THAT IS THE WHOLE SAFETY STORY. A Chromium profile directory
can be held by exactly one browser at a time. The automation run owns `browser_profile`, and
opening a window on it — even to look at something — would either fail or take the lock away
from a live run. This viewer therefore has its own directory, seeded with the same signed-in
cookies. It can be opened during a run, mid-generation, with no interaction at all.

ONE WINDOW, REUSED. Clicking six cards should not leave six browsers behind. The first request
starts this process, which then listens on a fixed loopback port; every later request is handed
to the window already open and becomes a new tab. When the user closes the window, this exits.
The port is bound before the browser starts, so two clicks in quick succession cannot race into
two viewers — the loser simply hands its target to the winner.

IT NEVER BLOCKS THE APP. The dashboard's request returns the moment the target is accepted; the
navigating and clicking happen here. A slow site cannot make a card feel unresponsive.
"""
import browser_session as _bsess
import argparse
import asyncio
import json
import os
import socket
import sys
import threading

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
import oa_windows as _win  # noqa: E402
import environment_config as _env_cfg  # noqa: E402

# Fixed loopback port. Not configurable on purpose: the server has to be able to find an
# already-running viewer without a handshake file that could go stale after a hard kill.
VIEWER_PORT = 8767

# The viewer's own signed-in profile — NEVER browser_profile, which a run holds open.
VIEWER_PROFILE = os.path.join(BASE_DIR, "browser_profile_viewer")


def viewer_is_running(timeout=0.35):
    """Is a viewer already listening? Used by the server before it starts one."""
    try:
        with socket.create_connection(("127.0.0.1", VIEWER_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def hand_to_viewer(target, timeout=1.5):
    """Give an already-running viewer a new target. True if it took it."""
    try:
        with socket.create_connection(("127.0.0.1", VIEWER_PORT), timeout=timeout) as s:
            s.sendall((json.dumps(target) + "\n").encode("utf-8"))
            s.shutdown(socket.SHUT_WR)
            return s.recv(64).strip() == b"ok"
    except OSError:
        return False


# ---------------------------------------------------------------- the browser side

# FINDING THE RIGHT TILE, AND A SPOT ON IT THAT IS NOT A BUTTON.
#
# WHICH TILE. "First tile" is not good enough and produced exactly the failure it sounds like:
# clicking the Seedream v4 card opened Seedream v4 (Edit). The site's search matches both names,
# the Edit ran later, so the newest tile was the wrong generation. The card's own picture was
# right there on screen disagreeing with what opened.
#
# So the tile is identified, never guessed at:
#   1. by generation id, when the card has one (recorded on every result from now on); else
#   2. by the PREVIEW PATH of the picture the card is showing. Every result's preview URL ends
#      in a UUID unique to that generation, the card stores it, and the history tile's <img>
#      carries the same one. Verified live: for Seedream v4 the matching tile was index 5, not 0.
#      This works on cards recorded long before ids were kept, which is all of them today.
#   3. only when the card has NO identifier at all — a failure, which never produced a preview —
#      does the first tile get used, and those are searched with status=failed to narrow it.
#
# If an identifier IS known and no tile matches, NOTHING is clicked. Opening some other
# generation is worse than opening none: it is the bug this exists to prevent, and it looks like
# success. The filtered page is left up instead.
#
# WHERE ON THE TILE. Not the first button: ordered as the site orders them that is "Click to
# View Mesh" on a mesh, "Play video"/"Play audio" on a video or audio, and "Add to favorites" on
# a plain image — so the old code played results and silently favourited them. Not the centre
# either, which is where the play button sits. The point is chosen by asking the page what is
# actually underneath it, starting at the bottom of the tile: below the play control, and below
# the mesh overlay, which matters because pressing that overlay opens the mesh SMALL inside the
# gallery while the tile below it opens the full-screen viewer.
_FIND_CLICK_POINT_JS = """
(want) => {
    const tiles = [...document.querySelectorAll('[data-generation-id]')];
    if (!tiles.length) return {how: 'no-tiles'};

    const srcOf = (t) => {
        const m = t.querySelector('img,video,source');
        return m ? (m.currentSrc || m.src || m.getAttribute('src') || '') : '';
    };

    let tile = null, how = 'first';
    if (want.gid) {
        tile = tiles.find(t => t.getAttribute('data-generation-id') === want.gid) || null;
        if (tile) how = 'exact (id)';
    }
    if (!tile && want.thumbKey) {
        tile = tiles.find(t => srcOf(t).includes(want.thumbKey)) || null;
        if (tile) how = 'exact (picture)';
    }
    if (!tile && (want.gid || want.thumbKey)) {
        // Known which one we want, and it is not on the page yet. Say so; the caller scrolls
        // and asks again rather than settling for whichever tile happens to be first.
        return {how: 'not-found-yet'};
    }
    if (!tile) tile = tiles[0];

    tile.scrollIntoView({block: 'center'});
    // Marked so every later step addresses THIS tile and no other.
    tiles.forEach(t => t.removeAttribute('data-otoy-open'));
    tile.setAttribute('data-otoy-open', '1');

    const r = tile.getBoundingClientRect();
    const spots = [[0.5, 0.88], [0.12, 0.88], [0.88, 0.88], [0.12, 0.12],
                   [0.5, 0.12], [0.88, 0.12], [0.25, 0.5], [0.75, 0.5]];
    for (const [fx, fy] of spots) {
        const x = r.left + r.width * fx, y = r.top + r.height * fy;
        const el = document.elementFromPoint(x, y);
        if (!el || !tile.contains(el)) continue;
        if (el.closest('button,a,[role=button],[role=menuitem]')) continue;
        return {how, x, y, via: 'tile'};
    }
    return {how, x: r.left + r.width / 2, y: r.top + r.height / 2,
            via: 'tile centre (nothing clear found)'};
}
"""


# Bring the media up full screen once it is open — "whatever thumbnail we click on needs to open
# up that full picture, video, 3d, audio, whatever in full screen". The control lives in two
# places depending on the result type, so both are tried, and it is scoped to the opened dialog
# so it cannot reach a control belonging to a tile behind it.
_FULLSCREEN_JS = """
() => {
    const dlg = document.querySelector('[role=dialog]') || document;
    const isFull = (b) => /full ?screen|expand|maximi[sz]e/i.test(
        (b.getAttribute('aria-label') || '') + ' ' + (b.getAttribute('title') || '') + ' ' +
        (b.textContent || ''));
    let hit = [...dlg.querySelectorAll('button,[role=menuitem]')].find(isFull);
    if (hit) { hit.click(); return true; }
    const more = [...dlg.querySelectorAll('button')].find(
        b => /more actions/i.test(b.getAttribute('aria-label') || ''));
    if (more) { more.click(); return 'menu'; }
    return false;
}
"""


# Opening the Edit form for a generation, used for FAILURES. A failed generation has no output
# to look at, so landing on its picture is useless; what is worth seeing is the form that
# produced it, filled in with exactly the settings we submitted. That is what the site's own
# Edit does. Tried in the details panel first, then in the tile's "More actions" menu, because
# the control exists in both places and which one is reachable depends on the result type.
_OPEN_EDIT_JS = """
() => {
    const hit = [...document.querySelectorAll('button,a,[role=menuitem]')].find(
        b => /^edit$/i.test((b.textContent || '').trim()) ||
             /^edit$/i.test(b.getAttribute('aria-label') || ''));
    if (!hit) return false;
    hit.click();
    return true;
}
"""


async def _open_edit_form(page):
    """Get to the Edit form for whatever generation is open. Best effort by design."""
    for _ in range(12):
        try:
            if await page.evaluate(_OPEN_EDIT_JS):
                return True
        except Exception:
            pass
        # Not on the panel? The same action lives behind the tile's "More actions" menu.
        try:
            more = page.locator('button[aria-label="More actions"]')
            if await more.count():
                await more.first.click()
                await page.wait_for_timeout(600)
                if await page.evaluate(_OPEN_EDIT_JS):
                    return True
        except Exception:
            pass
        await page.wait_for_timeout(400)
    return False


# The play control INSIDE the opened dialog, never one of the tiles behind it. An audio page
# carries a "Play audio" button on every tile — 24 of them on a filtered page — so anything that
# reaches for "the play button" plays the wrong generation, quietly, while the right one sits
# silent.
_START_AUDIO_JS = """
() => {
    const dlg = document.querySelector('[role=dialog]');
    if (!dlg) return 'no dialog';
    const btn = [...dlg.querySelectorAll('button')].find(
        b => /^play/i.test(((b.getAttribute('aria-label') || '') + ' ' +
                            (b.textContent || '')).trim()));
    if (btn) { btn.click(); return 'played'; }
    // No button, but the element itself is there: play it directly. Allowed because opening the
    // generation was a real click a moment ago, and a browser only blocks audio that starts
    // without the user having done anything.
    const a = dlg.querySelector('audio,video');
    if (a && typeof a.play === 'function') { a.play(); return 'played (element)'; }
    return 'nothing to play';
}
"""


async def _start_audio(page):
    """Start the sound as soon as an audio result opens — asked for directly.

    IT ONLY WAITS FOR THE DIALOG, not for a sound that is never coming. This retried eight times
    at 400ms whatever the answer, so a result with nothing to play — a still image, a mesh —
    spent three and a quarter seconds discovering that, on every single open. Once the dialog is
    up, "nothing to play" is a final answer and waiting longer cannot change it.
    """
    for _ in range(8):
        try:
            what = await page.evaluate(_START_AUDIO_JS)
            if what.startswith("played"):
                return what
            if what != "no dialog":
                return what          # the dialog is open and has nothing to play. Done.
        except Exception:
            pass
        await page.wait_for_timeout(400)
    return "nothing to play"


def _preview_key(thumb_url):
    """The part of a preview URL that identifies WHICH generation made it.

    Every result's preview ends in a UUID of its own — the two Seedream v4 entries differ only
    there — and the history tile's picture carries the same one. Signed URLs are re-signed with
    different query strings, so only the path is used.
    """
    try:
        import urllib.parse as _up
        path = _up.urlparse(str(thumb_url or "")).path
        last = [p for p in path.split("/") if p]
        return last[-1] if last else None
    except Exception:
        return None


async def _snap_left(page, ctx):
    """Left half of the screen, matching the run's own browser.

    Same mechanism the run uses (_apply_window_position): Chrome's own setWindowBounds, in its
    native coordinate space, with the screen size read from the page — so it lands correctly on
    any resolution or DPI scaling rather than at some remembered pixel size. Asked for directly:
    "can we snap the secondary browser to the left hand side like it does when doing its runs".

    Done AFTER the first navigation, because Chrome applies its own session-restore geometry on
    load and would otherwise overwrite this a moment later.
    """
    try:
        cdp = await ctx.new_cdp_session(page)
        wid = (await cdp.send("Browser.getWindowForTarget"))["windowId"]
        try:
            sc = await page.evaluate(
                "() => ({aw: screen.availWidth, ah: screen.availHeight})")
            aw, ah = int(sc["aw"]), int(sc["ah"])
        except Exception:
            aw, ah = 2560, 1400
        await cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {
            "left": 0, "top": 0, "width": aw // 2, "height": ah, "windowState": "normal"}})
        return True
    except Exception:
        return False


def _hide_window():
    """Minimize this browser out of the way, with no taskbar button.

    A pre-warmed window must not be something the user has to notice, let alone close. The run's
    own tray helper already does exactly this to the automation browser — same mechanism, same
    profile lookup — so it is reused rather than re-derived.
    """
    try:
        hwnd = _win._win_find_automation_hwnd("browser_profile_viewer")
        if hwnd:
            # MARKED BEFORE IT IS HIDDEN, so there is no tick in between where the tray
            # restore can see a tool-window it thinks it owes a restore to.
            _win._win_mark_prewarm_hidden(hwnd, True)
            _win._win_set_tray_hidden(hwnd, True)
            return True
    except Exception:
        pass
    return False


def _raise_window():
    """Bring THIS browser's window to the front of everything else.

    page.bring_to_front() only picks a tab within the browser; it does nothing about the
    browser sitting behind the app, the editor and whatever else is open — which is what
    "have it bring that browser window to the front" is about. The run's own helper already
    solves the hard part (a plain SetForegroundWindow is usually refused across processes),
    so it is reused rather than re-derived.
    """
    # RECORDED BEFORE ANYTHING ELSE, so a raise that has to fight the window search still counts
    # as "asked for" — the tray watcher reads this on its next tick either way.
    _ASKED_FOR_BY_HAND.set()
    try:
        hwnd = _win._win_find_automation_hwnd("browser_profile_viewer")
        if not hwnd:
            # A PRE-WARMED WINDOW IS HIDDEN, AND THE SEARCH ABOVE ONLY RETURNS VISIBLE ONES.
            #
            # This is the whole of "clicking a thumbnail does not open the generation": the
            # viewer received every click and did the work — the log shows "exact (id) via tile"
            # each time — and then could not find its own window to bring forward, because the
            # window it was looking for was the one it had deliberately hidden.
            #
            # It used to be rescued by accident. The tray watcher restored anything carrying the
            # hidden style on every tick, which included the pre-warmed window; stopping that
            # was the fix for "a secondary browser pops up non stop", and it also removed the
            # only thing that was un-hiding this. Both halves are needed: the tray must leave it
            # alone, and the click must be able to reach it.
            try:
                _cands = _win._win_our_chrome_windows(include_hidden=True)
                hwnd = _cands[0] if _cands else None
            except Exception:
                hwnd = None
        if hwnd:
            # UN-HIDE FIRST, or a pre-warmed window is raised while still styled as a hidden
            # tool window: it comes to the front with no taskbar button, which is a window the
            # user cannot get back to once anything else is clicked. Harmless on a window that
            # was never hidden — this is the same call the tray Restore makes.
            try:
                # NO LONGER MERELY PRE-WARMED. Somebody asked for this window, so it stops
                # being one the tray restore has to step around.
                _win._win_mark_prewarm_hidden(hwnd, False)
                _win._win_set_tray_hidden(hwnd, False)
            except Exception:
                pass
            _win._win_raise_to_front(hwnd)
            return True
    except Exception:
        pass
    return False


async def _land_on_the_filtered_page(page, url):
    """Go to the page, put it in front, switch to grid view, and wait for its tiles.

    GRID, NOT LIST. A result's own picture — and a mesh's render — only exists in the grid; the
    list view shows rows. The watcher forces list view for its own scraping and that choice is
    shared between tabs, so it has to be re-asserted here rather than assumed.

    THE WAIT IS A POLL, NOT A SLEEP. Tiles arrive with the data, not with the document. On a
    filtered page they are usually there inside a second, and sleeping three "just in case" is
    three seconds of someone looking at an empty page.
    """
    import time as _t
    _g0 = _t.monotonic()
    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    _g1 = _t.monotonic()
    await page.bring_to_front()          # the right TAB within the browser
    _raise_window()                      # ...and the browser itself, above everything else

    await page.wait_for_timeout(400)
    try:
        await page.evaluate("""() => {
            const b = [...document.querySelectorAll('button[aria-label]')].find(
                x => /grid/i.test(x.getAttribute('aria-label') || ''));
            if (b && b.getAttribute('aria-pressed') !== 'true') b.click();
        }""")
    except Exception:
        pass

    for _ in range(40):
        try:
            if await page.locator("[data-generation-id]").count():
                print(f"    [viewer] navigate {_g1 - _g0:.1f}s, tiles appeared "
                      f"{_t.monotonic() - _g1:.1f}s later", flush=True)
                return True
        except Exception:
            pass
        await page.wait_for_timeout(250)
    return False


async def _click_the_generation_open(page, want):
    """Find this exact generation's tile and click it open. Returns (clicked, how).

    KEEPS LOOKING RATHER THAN SETTLING. The tile may be below the fold, or its picture may not
    have loaded on a page that lazy-loads. Scrolling and asking again is cheap; opening the
    WRONG generation is the bug this whole path exists to prevent, and it looks like success.
    """
    try:
        spot = await page.evaluate(_FIND_CLICK_POINT_JS, want)
        for _ in range(8):
            if spot.get("how") != "not-found-yet":
                break
            await page.mouse.wheel(0, 900)
            await page.wait_for_timeout(500)
            spot = await page.evaluate(_FIND_CLICK_POINT_JS, want)
        how = spot.get("how", "?")
        clicked = "x" in spot
        if clicked:
            # A REAL mouse click, at a point worked out a moment ago on a page that is not
            # moving. React ignores a synthesised element.click() on plenty of controls — the
            # site is full of them — so this has to be a genuine pointer event.
            await page.mouse.click(spot["x"], spot["y"])
            how += f" via {spot.get('via')}"
            # DID IT ACTUALLY OPEN? If the panel is not there a moment later, the one other
            # thing worth trying is the mesh overlay — the only control on a tile that is safe
            # to press blind, and scoped to the tile we chose so it cannot reach a neighbour.
            # ASK REPEATEDLY RATHER THAN WAIT THE WHOLE TIME. This was a flat 1.2s sleep
            # before checking, so every result that opened promptly — which is nearly all of
            # them — still stood there for the full second and a bit. Same ceiling, same
            # question, answered as soon as it is true.
            _opened = False
            for _ in range(12):
                _opened = await page.evaluate(
                    "() => /Generation Details/i.test(document.body.innerText)")
                if _opened:
                    break
                await page.wait_for_timeout(100)
            if not _opened:
                try:
                    mesh = page.locator(
                        '[data-otoy-open="1"] button:has-text("Click to View Mesh")')
                    if await mesh.count():
                        await mesh.first.click()
                        how += " + mesh overlay"
                except Exception:
                    pass
        try:
            await page.evaluate(
                "() => document.querySelectorAll('[data-otoy-open]')"
                ".forEach(t => t.removeAttribute('data-otoy-open'))")
        except Exception:
            pass
        return clicked, how
    except Exception as e:
        return False, f"could not open it ({e.__class__.__name__})"


async def _make_the_most_of_it(page):
    """Full screen, and start the sound. Returns what it managed, for the log.

    A thumbnail is clicked to SEE the thing, so the media is brought up full screen where the
    site offers that. Both steps are best effort: several result types have no fullscreen
    control, and their panel view is already the whole picture.

    Audio needs no type check — with no play control in the dialog, starting it does nothing.
    """
    note = ""
    try:
        hit = await page.evaluate(_FULLSCREEN_JS)
        if hit == "menu":                 # it was behind "More actions" — now open
            await page.wait_for_timeout(600)
            hit = await page.evaluate(_FULLSCREEN_JS)
        if hit is True:
            note += " + full screen"
    except Exception:
        pass

    played = await _start_audio(page)
    if played.startswith("played"):
        note += " + playing"
    return note


async def _search_in_place(page, target):
    """Reach the next result by typing in the site's own search box, on the page already open.

    WHY THIS EXISTS: it is four seconds a click, measured rather than guessed.

        navigating to /history?search=<model>   5.7s until the wanted generation is on screen
        typing the same thing into the site's
        own search box, on the page already up  1.7s

    Almost all of the difference is the site's application booting from scratch. A fresh tab has
    to load and start it again before it can even ask for the results, and it does that on every
    single click; a page that is already running just fetches the new list. Nothing about the
    site is slow here — we were throwing away a running copy of it each time.

    THE COST, stated plainly: results no longer each get their own tab. The window shows the one
    you asked for last. That is a real trade and it is reversible in one line.

    Returns True only if the wanted generation is genuinely on screen afterwards. Anything at all
    unexpected returns False and the caller opens a tab the old way, so the fast path can never
    be the reason a card fails to open.
    """
    import urllib.parse as _up
    try:
        q = _up.parse_qs(_up.urlparse(target.get("url") or "").query)
        term = (q.get("search") or [""])[0]
        if not term:
            return False
        # A previous result is still open over the grid. Escape is how the site closes it; if
        # something is still covering the page afterwards, this is not a situation to force.
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(120)
        if await page.locator('[role=dialog]').count():
            return False
        box = page.locator('input[type="search"], input[placeholder*="earch"]').first
        if not await box.count() or not await box.is_visible():
            return False
        await box.fill("")
        await box.type(term, delay=0)
        # WAIT FOR THE ONE WE WANT, not merely for the list to change. The old list is still on
        # screen while the new one is fetched, so "something is showing" is true the whole time
        # and would have made this look instant while showing the previous model's results.
        want_gid = target.get("gid")
        for _ in range(60):
            if want_gid:
                if await page.locator(f'[data-generation-id="{want_gid}"]').count():
                    return True
            else:
                # No id recorded — fall back to the tiles having settled on this search.
                if await page.locator("[data-generation-id]").count():
                    await page.wait_for_timeout(400)
                    return True
            await page.wait_for_timeout(100)
        return False
    except Exception:
        return False


async def _show(page, target):
    """Open one generation: land on its filtered page, click it open, and present it."""
    import time as _t
    _t0 = _t.monotonic()
    url = target.get("url") or ""
    want_edit = bool(target.get("edit"))
    await _land_on_the_filtered_page(page, url)
    _t_page = _t.monotonic()

    # The card's own identity: its generation id when it has one, and the UUID at the end of the
    # preview URL it is showing, which every result has and which is unique to that generation.
    want = {"gid": target.get("gid") or None,
            "thumbKey": _preview_key(target.get("thumb"))}
    clicked, how = await _click_the_generation_open(page, want)
    _t_click = _t.monotonic()

    if clicked and not want_edit:
        how += await _make_the_most_of_it(page)

    if clicked and want_edit:
        # A FAILURE opens its Edit form rather than stopping at the result, because there is no
        # result: what is worth seeing is the settings that produced it, which is what the site
        # fills that form with.
        opened = await _open_edit_form(page)
        how += " + edit form" if opened else " (no Edit control found)"

    # WHERE THE TIME WENT, every time. Reported as a complaint before it was ever measured, and
    # the three phases have completely different cures: the site's page load is theirs, the tile
    # poll is ours to tighten, and presenting it is ours to skip.
    _t_end = _t.monotonic()
    print(f"  [viewer] {url} -> {how}"
          f"   [page {_t_page - _t0:.1f}s · find+click {_t_click - _t_page:.1f}s"
          f" · present {_t_end - _t_click:.1f}s]", flush=True)
    # Left OPEN on purpose when nothing could be clicked: the filtered page is still the right
    # page and still better than the full history. Closing it or bouncing elsewhere would take
    # away the thing that did work.


# CAN THIS VIEWER ACTUALLY SHOW ANYTHING. Set the moment the browser is up, cleared the moment
# its window is gone — and read by the listener below before it agrees to take a target.
#
# WHY IT HAS TO EXIST. "ok" used to mean "queued", and nothing checked that anything was still
# there to take it off the queue. A viewer whose browser had gone — or whose loop had stopped
# consuming — kept answering "ok" to every click, for as long as its process held the port. The
# app dutifully reported "opened: existing window" in thirty milliseconds and the card did
# nothing. Measured on the running app: HTTP 200 {"opened": true, "how": "existing window"},
# and NEITHER viewer log recorded a single line. Every click for eighteen hours went into a
# process from the previous afternoon.
#
# A cross-thread Event rather than a variable, because the listener is a thread and the flag is
# written from the event loop.
_CAN_SHOW = threading.Event()

# SOMEBODY CLICKED A RESULT, so this window is wanted on screen even though the app has been
# sent to the tray. The tray watcher re-asserts hidden every 0.4s while that flag file is there,
# so without this the click raised the window and lost it again half a second later — the
# generation playing with nothing to look at. Cleared when Minimize to Tray is pressed afresh.
_ASKED_FOR_BY_HAND = threading.Event()


class _Listener(threading.Thread):
    """Accepts targets from the app and drops them on the event loop.

    IT ONLY AGREES WHEN IT CAN DELIVER. `ok` is the app's whole basis for saying a card was
    opened, so it must not be sent by a viewer that cannot show anything — see _CAN_SHOW above.
    """

    def __init__(self, sock, loop, queue):
        super().__init__(daemon=True)
        self.sock, self.loop, self.queue = sock, loop, queue

    def run(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                try:
                    data = b""
                    while b"\n" not in data and len(data) < 8192:
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    target = json.loads(data.decode("utf-8").strip() or "{}")
                    if not _CAN_SHOW.is_set():
                        # NOTHING LEFT TO SHOW IT WITH. Say so — the app takes anything other
                        # than "ok" as a refusal and starts a fresh viewer — and then get out of
                        # the way, because that fresh viewer needs this port.
                        conn.sendall(b"dead")
                        print("  [viewer] asked to open a result with no window left — saying "
                              "so and exiting so the port is free", flush=True)
                        try:
                            self.sock.close()
                        except OSError:
                            pass
                        # HARD EXIT, DELIBERATELY. The state this handles is a loop that has
                        # stopped consuming, so asking it to shut down cleanly is asking the
                        # part that is wedged to do the work. The process holds one socket and
                        # a browser it can no longer reach; there is nothing to flush.
                        os._exit(0)
                    if target.get("url"):
                        self.loop.call_soon_threadsafe(self.queue.put_nowait, target)
                        conn.sendall(b"ok")
                    else:
                        conn.sendall(b"no")
                except Exception:
                    try:
                        conn.sendall(b"no")
                    except OSError:
                        pass


async def main(first_target, env=None):
    """Open one generation, or — with first_target None — start up warm and wait.

    THE COLD CLICK IS THE SITE, NOT US. Measured against dev: opening a result in a window that
    is already up takes 2.5s; the first one, which has to start a browser, takes 6.8s, and 5.8
    of those are dev.example.com booting its own history page before it will show a single tile.
    Our share is about a second either way, and there is nothing further to trim from it.

    So the remaining saving is to have that boot already done. In pre-warm mode this starts the
    browser, signs it in, loads the history page and then MINIMIZES itself — no window in the
    way, no taskbar button, the site's application running and ready. The first real click then
    takes the same in-place path every later click takes, and costs the same 2.5s.

    Asked for directly after the numbers above were measured; the memory cost is a browser
    sitting idle, which on this machine is nothing.
    """
    env = (first_target or {}).get("env") or env
    creds = _env_cfg.get_http_credentials(env) if env else _env_cfg.get_http_credentials()

    # BIND BEFORE LAUNCHING. Two cards clicked a moment apart both find no viewer and both
    # start one; whichever loses the bind must not open a second window, so it hands its target
    # to the winner and leaves. Without this the "one window" promise holds only when clicks
    # are slow.
    # AND IT WAITS A MOMENT FOR A LEAVING VIEWER. The refusal above is what makes a viewer with
    # no window quit, and quitting takes a moment — so the replacement being started at the same
    # instant would otherwise find the port still held and give up. Six tries over three seconds
    # covers the handover; beyond that the port really is somebody else's.
    sock = None
    for _try in range(6):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", VIEWER_PORT))
            sock.listen(8)
            break
        except OSError:
            sock.close()
            sock = None
            # A LIVE viewer is the ordinary case: hand it the target and leave. Only when
            # nothing usable answers is the port worth waiting for.
            if hand_to_viewer(first_target):
                print("  [viewer] a window was already open — handed it over", flush=True)
                return 0
            await asyncio.sleep(0.5)
    if sock is None:
        print("  [viewer] the port is taken and nothing usable answered on it", flush=True)
        return 1

    # REMOVE THE REASON FOR THE BUBBLE, not just the bubble. The flags hide "Restore pages?",
    # but a profile that still believes it crashed can also reopen whatever was on screen when
    # the app was last killed — pages nobody asked for, in a window opened to show one result.
    # Every browser here is killed rather than closed, so this is the normal case, not the odd
    # one. Silent if the profile does not exist yet.
    _bsess.mark_profile_clean(VIEWER_PROFILE)

    from playwright.async_api import async_playwright
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()
    _Listener(sock, loop, queue).start()

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=VIEWER_PROFILE,
            headless=False,
            no_viewport=True,
            # No hardcoded size here: _snap_left sizes it to the real screen once the first
            # page has loaded, exactly as the run's browser does. A fixed 1500x1000 is wrong on
            # every monitor that is not the one it was written on.
            args=_bsess.launch_args(),
            http_credentials=creds,
        )
        # Same signed-in session the app itself uses. A brand-new profile would land on a login
        # page, which is a worse outcome than the plain link it replaced.
        try:
            await _bsess.restore_async(ctx, "result viewer")
        except Exception as e:
            print(f"  [viewer] could not restore the session ({e}) — may need a sign-in",
                  flush=True)

        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        closed = asyncio.Event()
        # THE ONE PLACE THAT KNOWS. From here on this viewer can show a result, and the instant
        # the browser goes it cannot — and the listener reads exactly this before it agrees to
        # take a click. Set after the launch rather than at startup so a viewer that never got a
        # browser is never mistaken for one that can show something.
        _CAN_SHOW.set()

        def _gone(*_):
            _CAN_SHOW.clear()
            closed.set()

        ctx.on("close", _gone)

        # IT GOES TO THE TRAY WITH THE APP. This is a browser the app opened, so "Minimize to
        # tray" has to take it along — otherwise sending the app away leaves a stray window
        # sitting on the desktop, which is the opposite of what that button is for. Exactly the
        # same watcher the run's own Chrome window uses, pointed at this profile: the flag file
        # the desktop shell writes is the single source of truth, so the two windows can never
        # disagree about whether they are hidden.
        _tray = None
        try:
            _tray = asyncio.ensure_future(
                _win._watch_tray_minimize(
                    page, ctx, profile_name="browser_profile_viewer",
                    leave_alone=_ASKED_FOR_BY_HAND.is_set,
                    on_new_tray_request=_ASKED_FOR_BY_HAND.clear))
        except Exception as e:
            print(f"  [viewer] tray minimize not wired ({e}) — the window stays visible",
                  flush=True)

        current = page          # the tab a later result can reuse instead of booting a new one
        if first_target is None:
            # PRE-WARM: load the site so its application is running, then get out of the way.
            # The page is left on the unfiltered history grid, which is exactly what the
            # in-place path below expects to find.
            try:
                cfg = (_env_cfg.get_environment(env) if env
                       else _env_cfg.get_active_environment())
                await _land_on_the_filtered_page(page, f"{cfg['base_url']}/history")
            except Exception as e:
                print(f"  [viewer] pre-warm could not reach the site ({e})", flush=True)
            await _snap_left(page, ctx)
            # BACK TO PRE-WARMED, so nobody is waiting on this window any more.
            _ASKED_FOR_BY_HAND.clear()
            _hide_window()
            print("  [viewer] warmed and waiting — the next result opens without a cold start",
                  flush=True)
        else:
            await _show(page, first_target)
            await _snap_left(page, ctx)
            _raise_window()

        while not closed.is_set():
            get = asyncio.ensure_future(queue.get())
            shut = asyncio.ensure_future(closed.wait())
            done, pending = await asyncio.wait({get, shut},
                                               return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            if shut in done:
                break
            target = get.result()
            try:
                # THE PAGE ALREADY OPEN IS WORTH FOUR SECONDS. Every result used to get a fresh
                # tab, and a fresh tab has to boot the site's whole application again before it
                # can ask for anything — 5.7s to reach the wanted generation, against 1.7s for a
                # page that is already running. Measured both ways rather than reasoned about.
                #
                # An edit target is deliberately excluded: it leaves the browser on a form
                # rather than the history grid, so there is nothing to search in place.
                if (not target.get("edit") and current is not None
                        and not current.is_closed()
                        and "/history" in (current.url or "")
                        and await _search_in_place(current, target)):
                    clicked, how = await _click_the_generation_open(current, {
                        "gid": target.get("gid") or None,
                        "thumbKey": _preview_key(target.get("thumb"))})
                    if clicked:
                        how += await _make_the_most_of_it(current)
                        _raise_window()
                        print(f"  [viewer] {target.get('url')} -> {how} [in place]", flush=True)
                        continue
                # Otherwise a new tab, exactly as before — a first result, an edit form, or
                # anything the fast path could not do.
                tab = await ctx.new_page()
                current = tab
                await _show(tab, target)
            except Exception as e:
                print(f"  [viewer] could not open that one ({e})", flush=True)
                if "closed" in str(e).lower():
                    break

    # AND IT STOPS BEING ABLE TO SHOW ANYTHING HERE TOO, whichever way the loop ended — a
    # closed window, a broken page, an exception. Clearing it before the socket closes means a
    # click arriving in the gap is refused rather than swallowed.
    _CAN_SHOW.clear()
    if _tray:
        _tray.cancel()
    sock.close()
    print("  [viewer] window closed", flush=True)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Open a generation in our own browser window.")
    ap.add_argument("--url", default=None, help="the site page to land on")
    ap.add_argument("--prewarm", action="store_true",
                    help="start the window hidden with the site already loaded, so the first "
                         "real click costs a search instead of a cold browser")
    ap.add_argument("--gid", default=None, help="the generation's own id, when we know it")
    ap.add_argument("--thumb", default=None,
                    help="the preview URL the card is showing — identifies WHICH generation")
    ap.add_argument("--env", default=None, help="environment key, for HTTP credentials")
    ap.add_argument("--edit", action="store_true",
                    help="a FAILURE: open its Edit form rather than stopping at the result")
    a = ap.parse_args()
    if a.prewarm:
        sys.exit(asyncio.run(main(None, env=a.env)))
    sys.exit(asyncio.run(main({"url": a.url, "gid": a.gid, "thumb": a.thumb,
                               "env": a.env, "edit": a.edit})))
