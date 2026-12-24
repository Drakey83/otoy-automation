"""One shared cookie jar for every browser this app opens.

THE PROBLEM THIS SOLVES. Two profiles exist on disk — browser_profile for a run, and
browser_profile_discovery for a scan — because Chrome takes an exclusive lock on a
profile directory, so two processes cannot point at the same one. Two profiles means two
separate cookie stores, and that was directly visible: signing in to Beta-Prod during an
environment sync stored the session in the DISCOVERY profile, and the run that followed
minutes later opened the other profile, found no session, and put up "Session Expired".
Same environment, same evening, already signed in — and asked again.

A login is supposed to be cached once and cover everything afterwards.

The folders still cannot be shared, so the SESSION is shared instead. Cookies are
exported to one file whenever a browser is known to be signed in, and loaded into any
browser that opens afterwards. Both profiles keep their own directory; they just stop
keeping their own logins.

Cookies are stored for every domain at once rather than per environment. They are already
domain-scoped by the browser, so dev/beta-prod/production sessions coexist in one file
without being able to leak into each other — and one file means signing in to a new
environment is remembered everywhere too, which is the whole point.

NEVER packaged or copied anywhere: this file holds live session cookies and is treated
exactly like browser_profile itself (see .gitignore / the packaging list).
"""

import json
import os
import time

import environment_config as _env_cfg

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SESSION_FILE = os.path.join(BASE_DIR, "browser_session.json")

# Cookies older than this are not worth restoring. A stale jar is not harmful — the site
# rejects it and the login prompt appears exactly as it would have — but reloading
# month-old cookies on every launch is noise, and it makes a genuinely expired session
# harder to tell from a broken restore.
_MAX_AGE_S = 30 * 24 * 3600


# ---------------------------------------------------------------- launch arguments

# "Restore pages? Chromium didn't shut down correctly."
#
# EVERY browser this app opens is killed rather than closed — the app is quit, a run is
# cancelled, the machine is shut down mid-generation — so Chromium finds the "did not exit
# cleanly" marker in the profile next time and offers to restore the tabs. It is correct about
# the facts and completely useless to us: there is nothing worth restoring, and the bubble sits
# over the page covering exactly the results the window was opened to show.
#
# Two flags rather than one, on purpose. --hide-crash-restore-bubble is the current name and
# --disable-session-crashed-bubble is the older one; Chromium has renamed this before, and an
# unrecognised flag is ignored, so carrying both costs nothing and survives the next rename.
#
# The other two are unrelated to the bubble but belong to the same class of "a browser we drive
# should not ask us questions": the first-run walkthrough and the default-browser prompt.
_QUIET_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--hide-crash-restore-bubble",
    "--disable-session-crashed-bubble",
    "--no-first-run",
    "--no-default-browser-check",
]


def launch_args(*extra):
    """The arguments every browser we open should have, plus whatever this caller needs.

    ONE LIST, TWELVE CALLERS. Each launch site used to write its own args, which is why the
    restore bubble had to be fixed in twelve places or in none. Anything that belongs on all of
    our browsers goes here and reaches every one of them.
    """
    out = list(_QUIET_ARGS)
    for e in extra:
        if not e:
            continue
        out.extend(e if isinstance(e, (list, tuple)) else [e])
    return out


# Chromium's own file caches — safe to delete because Chromium rebuilds them on demand, and
# NONE of them holds a sign-in. Deliberately does not include Cookies, Local Storage, Login Data
# or IndexedDB: those are the session, and losing them costs a manual sign-in mid-run.
_REBUILDABLE = ("Cache", "Code Cache", "GPUCache", "DawnGraphiteCache", "DawnWebGPUCache",
                "ShaderCache", "GrShaderCache")

# Trim above this. Measured on the machine that prompted it: 717MB, of which 633MB was these
# caches — the profile had been accumulating for weeks of runs while a person's browser carries
# a fraction of that.
#
# WHAT THIS DOES AND DOES NOT FIX. The site's own storage quota — the thing that produces its
# "Application error" screen when exhausted — counts IndexedDB and the Cache API, NOT Chromium's
# HTTP or code caches. So this is disk hygiene, and it is honest to say so: it reclaims most of
# the profile without touching the 96MB that actually counts against the quota, because that is
# where a session can live.
_TRIM_ABOVE_MB = 400


def _folder_mb(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total / (1024 * 1024)


def trim_profile_caches(user_data_dir, above_mb=_TRIM_ABOVE_MB):
    """Delete Chromium's rebuildable caches when the profile has grown past `above_mb`. MB freed.

    ONLY EVER CALLED WITH NO BROWSER ON THE PROFILE — before a launch. Chromium holds these
    files open while it runs, so a delete mid-session would either fail or corrupt the profile.

    Never raises and never touches the session: a machine where this cannot run keeps a big
    profile, which is exactly what it had before.
    """
    try:
        if not os.path.isdir(user_data_dir):
            return 0.0
        before = _folder_mb(user_data_dir)
        if before < above_mb:
            return 0.0
        import shutil as _sh
        for parent in (user_data_dir, os.path.join(user_data_dir, "Default")):
            for name in _REBUILDABLE:
                p = os.path.join(parent, name)
                if os.path.isdir(p):
                    _sh.rmtree(p, ignore_errors=True)
        freed = before - _folder_mb(user_data_dir)
        if freed > 1:
            print(f"  browser profile: {before:.0f}MB — cleared {freed:.0f}MB of rebuildable "
                  f"cache (the sign-in and the site's own storage are untouched)")
        return freed
    except Exception:
        return 0.0


def mark_profile_clean(user_data_dir):
    """Tell the profile it exited cleanly, so there is nothing for Chromium to offer to restore.

    BELT AND BRACES WITH THE FLAG ABOVE, and worth having separately: the flag hides the bubble,
    this removes the reason for it. A profile that still believes it crashed can also restore
    tabs on its own and reopen whatever was on screen when the app was last killed — pages we
    never asked for, in a window opened to show one result.

    Silent on every failure. A profile that does not exist yet (first launch), a Preferences
    file mid-write, a read-only directory — none of those are worth refusing to open a browser
    over, and the flag still covers the bubble itself.
    """
    try:
        prefs = os.path.join(user_data_dir, "Default", "Preferences")
        if not os.path.exists(prefs):
            return False
        with open(prefs, encoding="utf-8") as f:
            data = json.load(f)
        profile = data.setdefault("profile", {})
        if profile.get("exit_type") == "Normal" and profile.get("exited_cleanly") is True:
            return False                      # already clean — do not rewrite for nothing
        profile["exit_type"] = "Normal"
        profile["exited_cleanly"] = True
        _env_cfg.atomic_write_json(prefs, data, indent=None)   # atomic: a half-written Preferences is a dead profile
        return True
    except Exception:
        return False


def save(context, why=""):
    """Write this browser's cookies to the shared jar. Never raises."""
    try:
        cookies = context.cookies()
    except Exception as e:
        print(f"  [session] could not read cookies ({e})")
        return False
    return _write(cookies, why)


async def save_async(context, why=""):
    try:
        cookies = await context.cookies()
    except Exception as e:
        print(f"  [session] could not read cookies ({e})")
        return False
    return _write(cookies, why)


def _write(cookies, why):
    if not cookies:
        return False
    try:
        _env_cfg.atomic_write_json(SESSION_FILE, {"saved_at": time.time(), "cookies": cookies},
                                   indent=None)                  # never leave a half-written jar
        try:
            os.chmod(SESSION_FILE, 0o600)      # best-effort; Windows ACLs differ
        except OSError:
            pass
        print(f"  [session] saved {len(cookies)} cookie(s) for the other browser to use"
              + (f" ({why})" if why else ""))
        return True
    except OSError as e:
        print(f"  [session] could not save the shared session ({e})")
        return False


def _load_cookies():
    if not os.path.exists(SESSION_FILE):
        return []
    try:
        with open(SESSION_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        print(f"  [session] shared session unreadable ({e}) — signing in again")
        return []
    if time.time() - (data.get("saved_at") or 0) > _MAX_AGE_S:
        print("  [session] shared session is too old to be worth restoring")
        return []
    return data.get("cookies") or []


def cookies_for(url):
    """The shared session's cookies as a `Cookie:` header value for this URL, or "".

    WHY A BROWSER IS NOT ALWAYS THE RIGHT TOOL. The confirmation watcher asks the site one
    authoritative question — /api/account/queue — and it asked it through a browser page, so a
    browser that died took the answer with it. Measured live on 21 August: the hidden page died,
    every relaunch ran out of its two-minute budget, and three generations the site had already
    finished sat unconfirmed with nothing else able to ask. An ordinary HTTP request with these
    cookies answers the same question and cannot be taken away by a browser crash.

    Domain matching follows the cookie rules rather than guessing: a host-only cookie must match
    exactly, a dot-prefixed one covers its subdomains, and a Secure cookie is withheld from
    http://. Nothing is sent for a URL the jar has no cookies for.
    """
    try:
        from urllib.parse import urlsplit
        parts = urlsplit(url)
        host, scheme = (parts.hostname or "").lower(), (parts.scheme or "").lower()
    except Exception:
        return ""
    if not host:
        return ""
    out = []
    for c in _load_cookies():
        dom = (c.get("domain") or "").lower()
        if not dom:
            continue
        if dom.startswith("."):
            if host != dom[1:] and not host.endswith(dom):
                continue
        elif host != dom:
            continue
        if c.get("secure") and scheme != "https":
            continue
        name, val = c.get("name"), c.get("value")
        if name and val is not None:
            out.append("%s=%s" % (name, val))
    return "; ".join(out)


def restore(context, why=""):
    """Load the shared cookies into this browser. Never raises."""
    cookies = _load_cookies()
    if not cookies:
        return False
    try:
        context.add_cookies(cookies)
    except Exception as e:
        print(f"  [session] could not restore the shared session ({e})")
        return False
    print(f"  [session] restored {len(cookies)} cookie(s) from the last signed-in browser"
          + (f" ({why})" if why else ""))
    return True


async def restore_async(context, why=""):
    cookies = _load_cookies()
    if not cookies:
        return False
    try:
        await context.add_cookies(cookies)
    except Exception as e:
        print(f"  [session] could not restore the shared session ({e})")
        return False
    print(f"  [session] restored {len(cookies)} cookie(s) from the last signed-in browser"
          + (f" ({why})" if why else ""))
    return True
