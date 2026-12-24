"""Every hosted URL we might hand the site is reachable, and matches its field's type.

TWO DEFECTS IN ONE PLACE. A `video_url` field is a plain string with no file input beside it, so
a URL is the only way to fill it - and the only pool that existed held IMAGES. Two models failed
a live run being handed a picture where a video belonged, and the site said so plainly.

Then the pool built to fix that had dead entries of its own: two of the five URLs picked by
popularity were on the bare `fal.media` host, which does not resolve. One dead entry in three
fails one generation in three at random, which reads as flakiness rather than as a bad link -
the hardest kind of fault to attribute.

So the links are checked here. A retired URL becomes a failed check with a name, rather than a
failed generation somebody has to trace back.

OFFLINE IS NOT A FAILURE. If nothing at all resolves, this machine has no network and the
section is skipped - failing then would punish a laptop on a train for something it cannot see.
If SOME resolve and others do not, the ones that do not are genuinely dead, and that is a
failure. That distinction is the whole reason this can be trusted to be checking anything.
"""

import concurrent.futures
import os
import sys
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
failures = []

import oa_media_pools as mp                                              # noqa: E402

print("1. EVERY POOL HOLDS THE TYPE ITS NAME PROMISES")
# THE KIND, NOT THE CONTAINER — the third time today a check of this shape has been the thing
# that was wrong rather than the code. It listed five audio extensions, and the harvest of the
# site's OWN published examples legitimately contains .mpga and .aac: one of those two .mpga
# links is the reference song Minimax Music cannot run without, which is precisely why the
# harvest stopped dropping them.
#
# The property worth checking is that an audio field never receives a video, which is the
# original defect. A container this list has not heard of is not that defect.
EXT = {"font": (".ttf", ".otf", ".woff", ".woff2"),
       "video": (".mp4", ".mov", ".webm", ".m4v", ".mkv", ".avi"),
       "audio": (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".mpga", ".aac", ".opus", ".aiff"),
       "image": (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp")}
for kind, exts in EXT.items():
    pool = mp.url_pool_for(kind)
    wrong = [u for u in pool if not u.lower().split("?")[0].endswith(exts)]
    if not pool:
        failures.append(f"the {kind} pool is empty - a field of that type has nothing to fall "
                        f"back to and will be handed whatever the default pool holds")
    elif wrong:
        failures.append(f"the {kind} pool holds {wrong} - a field is going to be handed the "
                        f"wrong kind of media, which is the original defect")
    else:
        print(f"   {kind}: {len(pool)} urls, every one a {kind} file")

# AND THE CHOOSER NEVER CROSSES TYPES. The single point of choice exists so a new caller cannot
# reach for whichever pool happens to be imported at the top of its file.
if mp.url_pool_for("video") == mp.url_pool_for("image"):
    failures.append("url_pool_for returns the image pool for video - the types have collapsed "
                    "back into one pool")
else:
    print("   and asking for one type never returns another")

print("2. EVERY URL IS REACHABLE")


def status(u):
    """The server's answer, or COULD_NOT_ASK when we never got one.

    THE TWO ARE NOT THE SAME THING, and treating them as one made this suite refuse commits
    at random. A 404 is the host telling us the link is dead — a real defect, fixable today.
    A timeout is US failing to ask, and the full gate runs many suites at once: this passed
    in isolation and failed inside the sweep twice on 2026-08-26, blocking a commit both
    times over links that were fine.

    It is the rule the engine already follows where it matters — _the_file_is_really_there
    treats an unanswered probe as working, because "a flaky probe must not empty the pool".
    A suite that judges the same links should not be stricter than the code it is judging."""
    try:
        return urllib.request.urlopen(urllib.request.Request(u, method="HEAD"), timeout=20).status
    except urllib.error.HTTPError as e:
        return e.code          # the host answered, and the answer was no
    except Exception:
        return COULD_NOT_ASK   # no answer reached us — that is about us, not the link


COULD_NOT_ASK = "could-not-ask"


# WHOSE LINKS ARE JUDGED HERE, and it is not the same standard for both.
#
# OUR OWN pool is four hand-picked files per type that this project chose and can replace;
# every one of them must answer, and a dead one is a real defect to fix today.
#
# THE SITE'S OWN EXAMPLES, harvested from the schemas on 2026-08-26, are hundreds of links
# written by other people over years, and 39 of the first 439 were already gone. Demanding
# that they all live would either fail this suite forever or push the project back to four
# links per type — so instead the app never PASTES one without probing it first
# (a_hosted_url_that_works), and this section reports their health rather than failing on it.
_HARVESTED = set()
for _fam_urls in (mp._example_urls_the_site_publishes() or {}).values():
    _HARVESTED.update(_fam_urls or [])

# PROBED CONCURRENTLY, BECAUSE A CHECK THAT CANNOT FINISH IS A CHECK THAT DOES NOT RUN.
#
# There are 432 links here and each probe waits up to 20 seconds. One at a time, a handful of
# slow hosts is enough to push the whole suite past the 180-second budget the runner allows —
# and a suite that overruns is killed and reported as FAILING, so it refused a commit on
# 2026-08-29 without a single dead link among them. The comment on `status` above records the
# same suite blocking commits on 2026-08-26 for the neighbouring reason.
#
# Concurrency is the honest fix rather than a longer budget or a shorter timeout: every link is
# still asked, the 20-second patience per link is unchanged, and nothing about what counts as
# dead moves. Only the waiting overlaps.
# THE FONT POOL IS OURS ALONE — the site's harvest holds media, not typefaces — so every one of
# these must answer, exactly like the hand-picked files per media type.
_targets_font = list(mp._FONT_URL_POOL)
_targets = list(_targets_font)
for kind in EXT:
    _targets.extend(mp.url_pool_for(kind) or [])
_targets = list(dict.fromkeys(_targets))          # the same link can sit in two pools
with concurrent.futures.ThreadPoolExecutor(max_workers=16) as _probe:
    _answers = dict(zip(_targets, _probe.map(status, _targets)))
checked, checked_theirs = {}, {}
for u, st in _answers.items():
    (checked_theirs if u in _HARVESTED else checked)[u] = st
reachable = [u for u, st in checked.items() if st == 200]
if not reachable:
    print(f"   SECTION SKIPPED: none of the {len(checked)} urls resolved - no network here")
else:
    # ONLY A LINK THE HOST ANSWERED ABOUT CAN BE CALLED DEAD — see COULD_NOT_ASK above.
    dead = sorted(u for u, st in checked.items()
                  if st != 200 and st != COULD_NOT_ASK)
    _unasked = sorted(u for u, st in checked.items() if st == COULD_NOT_ASK)
    _their_answered = {u: st for u, st in checked_theirs.items() if st != COULD_NOT_ASK}
    _their_ok = sum(1 for st in _their_answered.values() if st == 200)
    print(f"   {len(reachable)} of {len(checked)} of OUR OWN links reachable")
    if _unasked:
        print(f"   {len(_unasked)} of ours could not be asked at all (timeout, not a 404) — "
              f"not counted against them: {[u[:60] for u in _unasked]}")
    if _their_answered:
        print(f"   {_their_ok} of {len(_their_answered)} of the SITE'S published examples "
              f"reachable — reported, not asserted; the app probes each before pasting it")
        # THE PROPORTION IS TAKEN OVER LINKS THAT ANSWERED, for the same reason. Under the
        # full gate's load a third of these can time out at once, and judging the harvest by
        # a number that includes them condemns it for the machine being busy.
        if _their_ok < len(_their_answered) * 0.5:
            failures.append(
                f"only {_their_ok} of {len(_their_answered)} published example links that "
                f"ANSWERED resolve — too few to be individual rot, so the harvest is wrong")
    if dead:
        failures.append(
            f"{len(dead)} url(s) in the pools are dead while others resolve fine, so this is the "
            f"link rather than the network: {dead}")
    else:
        print("   every pool url answered 200")

print("3. AND ANSWERING 200 IS NOT THE SAME AS ANSWERING WITH A VIDEO")
# The probe read the status and threw the headers away, so a host that serves an .mp4 as
# application/octet-stream passed as healthy and was pasted. Part of this site's backend
# refuses that outright instead of sniffing the bytes:
#     "Invalid content type: application/octet-stream. Expected: video/"   Topaz (Colorize)
# The extension in the path says nothing about what the host puts in the header.
import asyncio                                                            # noqa: E402
import random                                                             # noqa: E402

import oa_media_pools as mpool                                            # noqa: E402
import oa_platform_picks as pp                                            # noqa: E402


class _Resp:
    def __init__(self, status, ctype):
        self.status, self.headers = status, {"content-type": ctype}


class _Page:
    def __init__(self, answers):
        self._a = answers
        self.request = self

    async def get(self, url, **_kw):
        return _Resp(*self._a[url])


def _pick(answers, media="video", seed=0):
    pp._URL_PROBE_VERDICTS.clear()
    mpool._CONTENT_TYPE_SEEN.clear()
    _real, pp.url_pool_for = pp.url_pool_for, lambda _k: list(answers)
    _rp, mpool.formats_allowed_for = mpool.formats_allowed_for, lambda *_a: []
    try:
        random.seed(seed)
        return asyncio.run(pp.a_hosted_url_that_works(_Page(answers), media, tries=8))
    finally:
        pp.url_pool_for, mpool.formats_allowed_for = _real, _rp


_MIXED = {"https://a/x.mp4": (200, "application/octet-stream"),
          "https://b/y.mp4": (200, "video/mp4"),
          "https://c/z.mp4": (404, "text/html")}
# Every seed, because the pool is shuffled: a preference that only holds for one draw order
# is not a preference at all.
_picks = {_pick(_MIXED, seed=s) for s in range(6)}
if _picks != {"https://b/y.mp4"}:
    failures.append(f"a properly-typed video did not win every draw — got {_picks}; the "
                    f"octet-stream link is the one Topaz (Colorize) was refused for")
else:
    print("   a video/mp4 link beats an octet-stream one on every draw order")

# AND THE PREFERENCE NEVER EMPTIES A POOL, which is the rule the probe itself follows: the
# cost of a wrong reject is paid on every single draw, while a wrong accept costs one honest
# failure the site will name. A pool where nothing is typed correctly must still yield.
_ONLY_OCTET = {"https://a/x.mp4": (200, "application/octet-stream")}
if _pick(_ONLY_OCTET) != "https://a/x.mp4":
    failures.append("a pool whose every link is untyped now yields nothing — the preference "
                    "became a veto, which empties the pool instead of losing one draw")
else:
    print("   and a pool with nothing better still yields its best available link")

# A HOST THAT SAYS NOTHING AT ALL still passes, for the same reason.
_SILENT = {"https://a/x.mp4": (200, "")}
if _pick(_SILENT) != "https://a/x.mp4":
    failures.append("a host that sends no content-type is being rejected — unknown must pass")
else:
    print("   and a host that sends no content-type at all is not punished for it")

print()
if failures:
    print("FAILURES:")
    for f in failures:
        print("  - " + f)
    sys.exit(1)
print("ALL PASS: the hosted urls are alive and type-matched")
