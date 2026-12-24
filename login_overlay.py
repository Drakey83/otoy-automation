"""The "please sign in" overlay drawn into the automation browser.

ONE definition, shared by everything that opens that browser. It used to live only in
otoy_automation.py, so a run showed it and nothing else did — pressing "Sync Popular &
Favorites" opened the browser, found no session, printed "please log in" to a console
nobody can see, and then waited. From the user's side a browser simply sat there doing
nothing, on a page that gives no hint anything is waiting on them.

The console is never the place for this: the window the user is looking at is the BROWSER,
which is a different window from whatever produced that line — and under a scheduled run
there is no visible console at all.

Anything that opens the automation browser and might find it signed out belongs here:
a run, a discovery scan, a Popular/Favourites sync, and anything added later.
"""

# hoisted 2026-09-10 (D4): these were imported inside functions; every target only defines things at import
import os as _os
import asyncio
import time
import browser_session as _bsess
import environment_config as _env_cfg
from oa_cancel import _stop_requested

_LOGIN_OVERLAY_JS = """() => {
    const ID = '__otoy_login_overlay__';
    const DISMISSED = '__otoyLoginOverlayDismissed';
    if (document.getElementById(ID)) return;
    // RESPECT A DISMISSAL.
    //
    // Callers REDRAW this every few seconds, because the site's own navigation wipes it
    // and a prompt that vanishes is no use. But "is it on screen right now" was the only
    // check, so pressing the button simply cleared the way for the next redraw three
    // seconds later — reported as the box reappearing seconds after every dismissal, over
    // and over, on a fresh install.
    //
    // The dismissal is recorded in sessionStorage rather than a page variable so it
    // survives the sign-in navigation the redraw exists for. It lasts 10 minutes, which is
    // the same ceiling the callers wait for a login, and it is cleared the moment login is
    // detected — so a genuinely NEW session expiry later still gets a fresh prompt.
    // TWO records, because neither alone is enough. A window variable cannot survive the
    // sign-in navigation; sessionStorage THROWS on an opaque origin (about:blank, a data
    // URL) and would silently record nothing there — which is how the first version of
    // this fix still let the redraws win.
    const recent = (v) => v && (Date.now() - v) < 10 * 60 * 1000;
    if (recent(window.__otoyLoginOverlayDismissedAt)) return;
    try {
        if (recent(parseInt(sessionStorage.getItem(DISMISSED) || '0', 10))) return;
    } catch (e) {}
    const el = document.createElement('div');
    el.id = ID;
    el.style.cssText = [
        'position:fixed','inset:0','z-index:2147483647',
        'background:rgba(7,7,15,0.92)','backdrop-filter:blur(8px)',
        'display:flex','align-items:center','justify-content:center',
        'font-family:system-ui,-apple-system,sans-serif',
        // The OUTER overlay passes clicks through to the real page (so the
        // dimmed backdrop never blocks the site's own Sign In control,
        // wherever it happens to be) — but the CARD re-enables pointer
        // events on itself (see inline style below) so its own dismiss
        // button stays clickable. Confirmed live: without the outer
        // pointer-events:none, the overlay blocked every click on the page,
        // with no way to reach Sign In at all.
        'pointer-events:none'
    ].join(';');
    el.innerHTML = `
      <div style="pointer-events:auto;background:#0d0d1a;border:1px solid rgba(245,158,11,0.4);border-radius:14px;
                  padding:36px 40px;max-width:440px;width:90%;text-align:center;
                  box-shadow:0 0 0 1px rgba(245,158,11,0.12),0 24px 64px rgba(0,0,0,0.7);">
        <div style="font-size:36px;margin-bottom:16px;">⚠️</div>
        <div style="font-size:19px;font-weight:600;color:#f59e0b;margin-bottom:10px;">
          Session Expired
        </div>
        <div style="font-size:14px;color:#9ca3af;line-height:1.65;margin-bottom:20px;">
          Your OTOY Studio session has expired.<br>
          Please <strong style="color:#dde1f0;">log back in</strong> to resume automation.<br><br>
          <span style="font-size:12px;color:#6b7099;">
            Automation is paused and will continue automatically once you are logged in.
          </span>
        </div>
        <button id="__otoy_login_overlay_dismiss__" style="cursor:pointer;background:rgba(245,158,11,0.14);
                border:1px solid rgba(245,158,11,0.4);border-radius:8px;color:#f59e0b;font-weight:600;
                font-size:13px;padding:9px 18px;font-family:inherit;">OK, I'm logging in now</button>
      </div>`;
    document.body.appendChild(el);
    // Lets the user dismiss the overlay themselves the instant they've clicked
    // through to Sign In, rather than only auto-clearing once login-detection
    // confirms it (harmless either way — the polling loop still owns the
    // real removal-on-login-detected path; this is just a manual escape hatch).
    const dismissBtn = document.getElementById('__otoy_login_overlay_dismiss__');
    if (dismissBtn) dismissBtn.onclick = () => {
        const now = Date.now();
        window.__otoyLoginOverlayDismissedAt = now;          // beats the redraws
        try { sessionStorage.setItem(DISMISSED, String(now)); } catch (e) {}  // beats navigation
        el.remove();
    };
}"""


_CREDENTIALS_REFUSED_JS = """() => {
    const ID = '__otoy_credentials_refused__';
    if (document.getElementById(ID)) return;
    // NO DISMISSAL HERE, unlike the sign-in box above. That one is dismissable because the
    // user has somewhere to go — the site's own Sign In control is behind it and the overlay
    // would be in the way. There is nothing behind this one: the gate refused the request, so
    // the page under it is the server's bare "Authentication required" text and there is
    // nothing on it to click. The only way out is the app window, and this box says so.
    const el = document.createElement('div');
    el.id = ID;
    el.style.cssText = [
        'position:fixed','inset:0','z-index:2147483647',
        'background:rgba(7,7,15,0.92)','backdrop-filter:blur(8px)',
        'display:flex','align-items:center','justify-content:center',
        'font-family:system-ui,-apple-system,sans-serif'
    ].join(';');
    el.innerHTML = `
      <div style="background:#0d0d1a;border:1px solid rgba(245,158,11,0.4);border-radius:14px;
                  padding:36px 40px;max-width:460px;width:90%;text-align:center;
                  box-shadow:0 0 0 1px rgba(245,158,11,0.12),0 24px 64px rgba(0,0,0,0.7);">
        <div style="font-size:36px;margin-bottom:16px;">&#128274;</div>
        <div style="font-size:19px;font-weight:600;color:#f59e0b;margin-bottom:10px;">
          The saved Development login was refused
        </div>
        <div style="font-size:14px;color:#9ca3af;line-height:1.65;">
          Development sits behind a username and password, and the one saved on this
          machine is no longer accepted &mdash; it has most likely been changed.<br><br>
          <strong style="color:#dde1f0;">Enter the new one in the OTOY Automation window.</strong><br><br>
          <span style="font-size:12px;color:#6b7099;">
            Signing in again will not help: this gate sits in front of the site, so there is
            no sign-in page behind it. The run is paused and continues on its own the moment
            the new login is saved.
          </span>
        </div>
      </div>`;
    document.body.appendChild(el);
}"""


# THE FLAG THE APP WINDOW WATCHES, named here because this module owns the whole of what a
# refused login looks like - the box in the browser, and the ask in the app. server_state
# names the same path for the reader that reports it; the two derive it from the same
# BASE_DIR, which is what makes them the same file.
_CREDENTIALS_REFUSED_FLAG = _os.path.join(_env_cfg.BASE_DIR, "credentials_refused.flag")

# How long a run waits for a new username and password after the environment's gate refused the
# saved one. DELIBERATELY LONGER THAN THE TEN-MINUTE SIGN-IN CEILING beside it, because the two
# waits are not the same wait. A session expiry is cleared by the person at the keyboard, who
# already has what they need; a refused gate is cleared by someone ELSE changing a password and
# passing it on, which is a conversation with another team rather than a click.
_CREDENTIALS_WAIT_S = 30 * 60
_CREDENTIALS_POLL_S = 3


async def show_credentials_refused(page):
    """Draw the refused-login box. Callers redraw it, like the sign-in one."""
    try:
        await page.evaluate(_CREDENTIALS_REFUSED_JS)
    except Exception:
        pass


async def the_gate_refused_our_login(page, url):
    """True only when the site's own gate answered 401 to the credentials we sent.

    THE THIRD CAUSE. "Not signed in" has always been read as one thing and it is three:
    the session really did expire, the SITE is broken (`_wait_for_site_recovery` was written
    for that one and runs first), or the username and password the browser was opened with
    were REFUSED. All three arrive here looking identical — no "Signed in" element on the
    page — and for years the third was answered with the sign-in overlay, which cannot
    possibly help: the gate sits in FRONT of the site, so what is on screen is the server's
    bare "Authentication required" and there is no sign-in control behind it to click. The
    run then sat for its full ten-minute ceiling and failed the model.

    Asked as a real request rather than by reading the page, because the page's text is the
    web server's and changes with its configuration, while the status code is the protocol.
    `page.request` carries the browser context's own credentials, so this asks exactly the
    question the browser itself just got an answer to.

    Anything other than a 401 is False, INCLUDING an error: a probe that could not be sent is
    not evidence the login is wrong, and answering True would put an unclearable box over a
    run whose credentials were fine.
    """
    try:
        answer = await page.request.get(url, timeout=15000)
        return answer.status == 401
    except Exception:
        return False


_SIGNED_IN_JS = """() =>
    !!document.querySelector('[aria-label*="Signed in"], [aria-label*="credits available"]')
"""


async def already_signed_in(page):
    """The immediate answer, with no waiting — for callers that check on a hot path.

    Shared so there is ONE definition of what signed-in looks like. The engine's own
    per-model check used a NARROWER test, `[aria-label*="credits available"]` alone, and
    that difference had teeth: a page rendering "Signed in as …" without the credits
    element read as signed OUT, so a per-model check drew the session-expired overlay and
    blocked for up to ten minutes on a browser that was signed in the whole time, then
    raised "Login timeout: session not restored within 10 minutes".
    """
    try:
        return bool(await page.evaluate(_SIGNED_IN_JS))
    except Exception:
        return False


async def wait_until_signed_in(page, ctx=None, *, redraw=None, why="this browser",
                               stop_requested=None, deadline_s=None, reopen=None):
    """Block until the site says we are signed in. Returns True, or False on a Stop.

    deadline_s bounds the wait for callers that must not block forever — the run checks the
    session before every model, and a mid-run expiry that never resolves has to become a
    reported failure rather than a hang. Returns False when it expires. Omit it and the wait
    is patient, which is right at STARTUP: a scan or a first run is often the thing waiting
    for the user to come back and sign in, and there is nothing to fail into.

    ONE WAIT, FOR EVERY BROWSER THE APP OPENS. This existed four times over — in the run, the
    edit round, the catalogue scan and the Popular/Favourites sync — with the same polling loop
    written out each time. They had drifted in exactly the way copies do, and not cosmetically:

      * the run shared the session afterwards, so signing in there taught every other browser;
      * the edit round and the sync did NOT, so signing in during either taught nothing and the
        user was asked again next time, in a different window, for no visible reason.

    Sharing has to work in every direction or it does not work at all — so it happens here,
    once, for whoever calls this.

    WHAT IT WATCHES. The site's own signed-in markers: an element whose accessible name carries
    "Signed in" or "credits available". Nothing else on the page is a reliable signal — the
    account control renders identically either way until its label is read.

    INTERRUPTIBLE. Checked every three seconds, in ten short waits rather than one long one, so
    pressing Stop while a browser sits on a login page does not have to wait out the interval.

    redraw: called each time we are still signed out. The site's own navigation and any reload
    wipe the overlay, and a prompt that vanishes is no better than never having drawn one.

    stop_requested: THE CALLER'S OWN STOP CHECK, and getting this wrong was a real regression.
    There are THREE stop flags in this app, one per job — stop_automation.flag for a run,
    stop_discovery.flag for a catalogue scan, stop_sync.flag for a Popular/Favourites sync —
    and the button that cancels each writes only its own. The first version of this shared
    wait imported the RUN's check and used it for everybody, which broke two things at once:

      * pressing Cancel while a SCAN sat on the sign-in overlay did nothing at all, because
        the wait was watching a flag that Cancel never writes. It would have waited forever.
      * and the reverse: a stale stop_automation.flag left on disk by an earlier run made this
        return False for a scan that had not been cancelled, and the caller then carried on
        against a signed-out page.

    That is what a shared helper must never do — assume its caller's context. Each job passes
    the check that belongs to it; the default is the run's, because the run is the only caller
    that legitimately means that flag.

    reopen: how to open a NEW browser, for the one case where waiting cannot work — the
    environment's gate refused the username and password this browser was opened with. A new
    login cannot reach a context that already exists, so a caller that can rebuild one passes
    the means to here and the wait carries on against the new page. A caller that cannot says
    so and returns False, rather than polling a page that will refuse it until its ceiling.
    """
    if stop_requested is None:
        from oa_cancel import _stop_requested as stop_requested

    signed_in = False
    waited = 0
    while not signed_in:
        if deadline_s is not None and waited >= deadline_s:
            return False
        for _ in range(10):                 # 3s, in interruptible pieces
            if stop_requested():
                break
            await page.wait_for_timeout(300)
        waited += 3
        if stop_requested():
            return False
        signed_in = await already_signed_in(page)
        # WAS IT EVEN A SIGN-IN QUESTION? Asked HERE, in the one wait every browser the app
        # opens goes through, because the bug it fixes was not in any one caller. A gate that
        # refuses the saved username and password produces a page with no signed-in marker on
        # it, exactly like an expired session — so all seven callers drew the sign-in box and
        # waited, patiently and forever at startup, on a page with no sign-in control to click.
        # Reported live on 2026-09-11 with both windows on screen. The first fix put the check
        # in the run's own two paths and missed this one, which is the one a run actually sits
        # in: `Browser opened. Please log in ...` is printed immediately above this loop.
        if not signed_in and await the_gate_refused_our_login(page, _env_cfg.base_url()):
            if not await wait_for_a_new_login(page):
                return False
            # A NEW LOGIN CANNOT REACH A BROWSER THAT IS ALREADY OPEN — Chromium is handed its
            # credentials when the context is created and keeps them for life. A caller that
            # can reopen hands us the means to; one that cannot is told plainly rather than
            # being left to poll a page that will refuse it until the ceiling runs out.
            if reopen is None:
                print("  The new login is saved. It takes effect the next time this browser "
                      "opens — start this again to use it.")
                return False
            page = await reopen()
            continue
        if not signed_in and redraw is not None:
            try:
                await redraw()
            except Exception:
                pass

    if ctx is not None:
        try:
            await _bsess.save_async(ctx, f"after signing in ({why})")
        except Exception as _e:
            print(f"  [session] could not share this sign-in ({_e})")
    return True


async def wait_for_a_new_login(page):
    """The environment's gate refused what we sent. Park, ask for a new login, wait for it.

    Returns True when a different username and password have been saved, False on a Stop or
    when the ceiling above runs out. THE CALLER MUST THEN REOPEN THE BROWSER: a Chromium
    context is handed its credentials when it is created and keeps them for life, so a run
    that carried on with the page it already has would be refused on every single request.

    Two things are raised, because two windows matter and the person is looking at one of
    them. The box in the BROWSER explains what happened, since that is where the bare
    "Authentication required" page is. The flag is what the APP window polls, and it is what
    puts the boxes for the new login on screen — the browser cannot offer those, because
    anything typed into a page served by the gate goes to the gate.
    """
    before = _env_cfg.get_http_credentials()
    try:
        with open(_CREDENTIALS_REFUSED_FLAG, "w", encoding="utf-8") as _cf:
            _cf.write(str(_os.getpid()))
    except OSError:
        pass            # the browser box still says what happened; only the app dialog is lost
    print("\n" + "=" * 60)
    print("  THE SAVED LOGIN FOR THIS ENVIRONMENT WAS REFUSED")
    print("  It has most likely been changed. Enter the new one in the app window.")
    print("  The run is paused and continues on its own once it is saved.")
    print("=" * 60 + "\n")
    deadline = time.monotonic() + _CREDENTIALS_WAIT_S
    try:
        while time.monotonic() < deadline:
            if _stop_requested():
                return False
            # Redrawn every poll, exactly like the sign-in box: the gate's page is the server's
            # own, and anything that reloads it takes the box with it.
            await show_credentials_refused(page)
            now = _env_cfg.get_http_credentials()
            # A DIFFERENT login, not merely a present one — this runs because the present one
            # was refused, so "there is a username saved" is the state we are already in and
            # would return instantly, reopen the browser with the same refused password, and
            # come straight back here in a loop nobody asked for.
            if now and now != before:
                print("  A new login was saved — reopening the browser with it.\n")
                return True
            await asyncio.sleep(_CREDENTIALS_POLL_S)
        print("  No new login arrived in time — stopping.\n")
        return False
    finally:
        # ALWAYS, including on a Stop and on the timeout: the flag is what keeps the dialog on
        # screen, and one left behind asks the user for a password that nothing is waiting for.
        try:
            _os.remove(_CREDENTIALS_REFUSED_FLAG)
        except OSError:
            pass
