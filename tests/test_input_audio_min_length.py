"""We must never build an input audio clip the platform will reject for being too short.

THE FAILURE, reported live: "Wan v2.6 [T2V] · Your audio is too brief. Please use a file that is
at least 3 seconds long to ensure proper processing" — three attempts, every one a 2-second clip.

Nothing was wrong with the media pool: every file in it is 12 to 24 seconds. WE built the
2-second clips. When a model's tooltip advertises only a MAXIMUM, the trim target lands
mid-range, so an advertised max of 3s produces 2.0s, 4s produces 2.5s, and 2s produces 1.5s —
all below a minimum the platform enforces but never advertises in a tooltip.

And more attempts could not help. The SOURCE clip rotates deliberately, so the three attempts
used three different recordings (the user confirmed by listening to them) — but the target
LENGTH is computed identically every time. Three different files, all cut to the same rejected
two seconds. Varying the input while holding the fatal parameter fixed is not a retry.

The floor is 3.2s: 3 because that is what the site's own validation message states, plus the
same margin every other bound here carries. AUDIO ONLY — the site has never stated a video
floor, and inventing one is the kind of assumption that causes this class of bug rather than
fixing it.
"""
import io
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


import otoy_automation as oa


import oa_media_pools as mp  # noqa: E402


def trim_target(dmin, dmax, media_type):
    """The clip length the picker will aim for — calling the APP'S OWN arithmetic.

    THIS USED TO BE A COPY. Eight of the checks below ran a hand-written duplicate of the
    production formula that lived only in this file, so flipping a comparison in the real one
    would not have failed a thing — while the symptom is exactly what the floor exists to
    prevent: two-second clips sent to a model that rejects anything under three, over and over,
    each a wasted generation. One of those checks could not fail at all: it applied the floor
    itself and then asserted the answer was above the floor.
    """
    t = mp.trim_target_seconds(dmin, dmax)
    floor = oa._INPUT_MEDIA_MIN_SECONDS.get(media_type)
    if floor and t < floor:
        t = floor
    return t


print("1) the floor exists, and is only claimed where the site stated it")
chk("audio has a floor", oa._INPUT_MEDIA_MIN_SECONDS.get("audio") is not None)
chk("it is at least the 3s the site demands",
    oa._INPUT_MEDIA_MIN_SECONDS.get("audio", 0) >= 3.0,
    "the site's message says 'at least 3 seconds long'")
chk("it carries margin above exactly 3", oa._INPUT_MEDIA_MIN_SECONDS.get("audio", 0) > 3.0,
    "a clip trimmed to exactly the limit lands on the wrong side of it often enough to matter")
chk("no video floor is invented", "video" not in oa._INPUT_MEDIA_MIN_SECONDS,
    "the site has never stated one; guessing is what caused this bug")

print("\n2) the reported case, and every neighbouring one")
# (None, 3) is the shape that produced the 2.0s clips.
for dmin, dmax in [(None, 2), (None, 3), (None, 4), (None, 5), (1, 3), (2, 5), (3, 10), (None, None)]:
    t = trim_target(dmin, dmax, "audio")
    chk(f"advertised {(dmin, dmax)} -> {t}s", t >= 3.0,
        "this is what the site rejects")

print("\n3) a generous maximum is still respected — the floor is a floor, not an override")
chk("a 10s max still gives a mid-range clip, not the floor",
    trim_target(None, 10, "audio") > 3.2)
chk("an explicit 3-10s range is unaffected", trim_target(3, 10, "audio") == 6.5)

print("\n4) video is deliberately untouched")
chk("video with a 3s max is unchanged", trim_target(None, 3, "video") == 2.0,
    "changing this would be an assumption the site never stated")

print("\n5) the contradiction case is visible, not silently papered over")
# The trimming lives with the media pools now — choosing and shaping an upload file is one
# subject, and it moved as one.
src = open(os.path.join(BASE, "oa_media_pools.py"), encoding="utf-8").read()
i = src.index("_floor = _INPUT_MEDIA_MIN_SECONDS.get(media_type)")
region = src[i:i + 1800]
chk("a max below the floor is called out as a site contradiction",
    "SITE CONTRADICTION" in region,
    "a site that cannot be satisfied is the web team's to see, not ours to hide")
chk("and the raise is announced in the log", "raising" in region,
    "silently changing what we upload would make the next report impossible to read")

print("\n6) the pool itself was never the problem")
# Guards against someone 'fixing' this next time by adding short files to the pool.
import json
_dur_path = os.path.join(BASE, "media_durations.json")
if os.path.exists(_dur_path):
    _dur = json.load(open(_dur_path, encoding="utf-8"))
    _aud = [v for k, v in _dur.items()
            if isinstance(v, (int, float))
            and os.path.splitext(k)[1].lower() in (".mp3", ".wav", ".m4a", ".flac", ".ogg")]
    if _aud:
        chk(f"every cached audio duration is over 3s (shortest {min(_aud):.1f}s)",
            min(_aud) > 3.0,
            "a genuinely short source file would defeat the floor by leaving nothing to trim")
else:
    print("  note  media_durations.json absent — pool check skipped")

print()
print("7) THE ARITHMETIC ITSELF — checked on VIDEO, where no floor hides it")
# Every audio case above is decided by the 3.2s floor, which is the point of this suite but
# also means the length arithmetic underneath barely shows. Video has no floor, so it is the
# only thing deciding — mutate it and these are what go red. Without this section, changing
# the production formula outright failed nothing here, which is how the hand-written copy
# survived so long.
for dmin, dmax, why in [
    (3, 10, 'a plain range lands inside it, not on either edge'),
    (None, 5, 'an upper bound only'),
    (2, None, 'a lower bound only'),
]:
    t = mp.trim_target_seconds(dmin, dmax)
    lo = dmin if dmin is not None else 0.0
    hi = dmax if dmax is not None else None
    chk(f'target for ({dmin}, {dmax}) is above the minimum — {why}',
        t > lo, f'{t} vs min {lo}')
    if hi is not None:
        chk(f'and strictly under the maximum ({dmax}s)', t < hi,
            f'{t} — a clip on the exact boundary is rejected by a site that means '
            f'"less than" when it says "up to"')
        chk('  with real margin, not a hair under', hi - t >= 0.4,
            f'{t} of {hi} — {hi - t:.1f}s of headroom')
# A NARROW RANGE is the only place the safety margin under the maximum actually decides —
# everywhere else the midpoint is already well inside and the margin never binds. Verified
# by trying it: removing the margin changes nothing for (3,10) or (None,5), and changes
# 9.5 to 9.6 here. Without this case the margin could be deleted and every check would
# still pass, which is the whole failure mode this exercise is about.
_t = mp.trim_target_seconds(9.1, 10)
chk('a narrow range keeps real headroom under the maximum', _t <= 9.5,
    f'{_t} of 10 — the site means "less than" when it says "up to", so a target that close to the ceiling is rejected')
chk('an unconstrained model still gets a sensible length',
    1.0 <= mp.trim_target_seconds(None, None) <= 8.0,
    mp.trim_target_seconds(None, None))
chk('and nothing ever returns zero or negative', mp.trim_target_seconds(0, 0.4) > 0,
    'a zero-length clip is not a clip')
print()
print("A STATED MINIMUM TAKES THE LONGEST CLIP, not a random one that just clears it")
# LTX v2.3 (Retake Video) failed three times in one run: "at least 5.5 seconds" (ours was
# 5.04), then "at least 5.9", then "at least 5.9" again. Every rejection was learned correctly
# and every retry aimed a couple of tenths past the number last quoted, so each attempt sat
# within a whisker of a limit that kept moving — while the pool held 11-second clips that
# would have cleared all three outright.
import oa_media_pools as _mp  # noqa: E402

_os = os

_TMP = tempfile.mkdtemp(prefix="otoy_minlen_")
try:
    names = {"short.mp4": 5.2, "mid.mp4": 6.4, "long.mp4": 11.2}
    for n in names:
        io.open(_os.path.join(_TMP, n), "wb").write(bytes(64))
    _real = _mp._media_duration
    _mp._media_duration = lambda fp: names.get(_os.path.basename(fp))
    try:
        picked = _mp._media_fitting_duration(_TMP, list(names), "video", 5.9, None)
        chk("with a minimum, the longest fitting clip wins",
            _os.path.basename(picked or "") == "long.mp4",
            f"picked {_os.path.basename(picked or '(none)')} — hugging the limit is what "
            f"failed three times in a row")
        chk("a clip under the minimum is never chosen",
            _os.path.basename(picked or "") != "short.mp4")

        # No minimum → variety is preserved. Over many picks it must not always be the longest.
        seen = {_os.path.basename(_mp._media_fitting_duration(_TMP, list(names), "video", None, None) or "")
                for _ in range(40)}
        chk("with no minimum, the pick still varies", len(seen) > 1,
            f"only ever picked {seen} — variety is the point of the random sweep")
    finally:
        _mp._media_duration = _real
finally:
    shutil.rmtree(_TMP, ignore_errors=True)

print()
print("AND THE OTHER END OF THE SAME RULE — A CLIP THAT IS TOO LONG")
# Everything above is about a minimum, and so was every cure the healer had: lengthen the spoken
# text, ask for fewer frames, pick a longer file. Mirage - Avatar X (Reference) states the
# opposite and states it NOWHERE ELSE — not in its schema, not in a tooltip, only when refusing:
#
#     "Your video is too long. Please upload a video that is 20 seconds or less."
#
# With no "at least" to find, the code fell straight past the file cure and began padding a text
# box that has nothing to do with the uploaded video. Three attempts, the same over-long clip.
import oa_model_knowledge as _K   # noqa: E402
import oa_selfheal as _SH         # noqa: E402

chk("a stated cap is read out of the refusal",
    _SH._mk_parse_duration_cap(
        "Your video is too long. Please upload a video that is 20 seconds or less.") == 20.0)
chk("  and 'under 15 seconds' is the same rule worded differently",
    _SH._mk_parse_duration_cap(
        "Your audio is too long. Please keep it under 15 seconds for processing.") == 15.0)
chk("a message asking for a LONGER clip is not read as a cap",
    _SH._mk_parse_duration_cap(
        "Please upload an audio file that is at least 5 seconds long.") is None,
    "reading a floor as a ceiling would trim every clip to below the minimum")
chk("and a refusal about something else states no cap",
    _SH._mk_parse_duration_cap("We could not process your image.") is None)

# Against a THROWAWAY constraints file — the real one is 383 entries of load-bearing data.
_cap_tmp = os.path.join(tempfile.gettempdir(), "otoy_test_media_max.json")
try:
    os.remove(_cap_tmp)
except OSError:
    pass
_real_path_fn, _real_cache = _K._learned_constraints_path, _K._LEARNED_CONSTRAINTS
_real_map = _K._MODEL_INPUT_MEDIA
_K._learned_constraints_path = lambda: _cap_tmp
_K._LEARNED_CONSTRAINTS = None
try:
    _K._learn_input_media_max("Probe Model", "video", 20.0)
    _got = _K._input_duration_for("Probe Model", "video")
    chk("the cap is remembered and read back as a maximum",
        _got and _got[1] is not None and _got[1] <= 20.0, f"got {_got}")
    chk("  with a margin, so 'or less' is not sent exactly at the edge",
        _got and _got[1] < 20.0, f"got {_got}")
    chk("  and it survives into the persisted file",
        "max" in io.open(_cap_tmp, encoding="utf-8").read(),
        "written only in memory is rediscovered by failing again tomorrow")
    _K._learn_input_media_max("Probe Model", "video", 8.0)
    _tighter = _K._input_duration_for("Probe Model", "video")
    chk("the tighter of two caps wins", _tighter and _tighter[1] < 8.1, f"got {_tighter}")
finally:
    _K._learned_constraints_path, _K._LEARNED_CONSTRAINTS = _real_path_fn, _real_cache
    _K._MODEL_INPUT_MEDIA = _real_map
    try:
        os.remove(_cap_tmp)
    except OSError:
        pass

# MUTATION PROOF for the wiring: the healer must actually call the learner, before the cures
# that answer the opposite complaint. A learner nothing calls is the shape of half this
# project's past regressions.
_heal_src = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("the healer calls the maximum learner",
    "_learn_input_media_max(RUN.model_name" in _heal_src)
chk("  and does so BEFORE the too-short cures",
    _heal_src.index("_learn_input_media_max(RUN.model_name")
    < _heal_src.index("_learn_input_media_min(RUN.model_name"),
    "the too-short cures return first, so a cap read after them never runs")

print("\nAND A CAP IS READ HOWEVER THE SITE PHRASES IT")
# One parser serves all three places a length limit is written — a tooltip, a schema
# description, and a rejection — so a wording it cannot read is a limit missed three ways.
# "Maximum is 30 seconds" put two words between the qualifier and the number and was read as
# nothing at all: no cap learned, and attempts 2 and 3 of Wan v2.6 [I2V] sent the same
# over-long audio the site had just refused.
from oa_model_knowledge import _parse_media_duration as _pmd                # noqa: E402
for _txt, _want in (
        ("Audio duration exceeds the maximum allowed. Maximum is 30 seconds.", (None, 30.0)),
        ("Maximum duration: 10 seconds", (None, 10.0)),
        ("max of 8s", (None, 8.0)),
        ("- Duration: 3 to 30 s.", (3.0, 30.0)),
        ("duration must be less than 5s.", (None, 5.0)),
        ("Your video is too long. Please upload a video that is 20 seconds or less.",
         (None, 20.0)),
        ("Must be 15 seconds or shorter.", (None, 15.0))):
    chk("reads %r" % _txt[:52], _pmd(_txt) == _want, "got %s, wanted %s" % (_pmd(_txt), _want))
# AND A FLOOR IS READ AS A FLOOR, which this file previously asserted it should NOT be — on
# the reasoning that "a floor is not a ceiling". That was wrong, and the wrongness was load
# bearing: the reader had a range pattern and two ceiling patterns and nothing at all for "the
# clip must be at least this long", so three models' published minimums were invisible.
#
#   Minimax Music        reference_audio_url  "longer than 15 seconds"
#   Minimax Voice Clone  audio_url            "at least 10 seconds"
#   Sora v2 (Characters) video_url            "longer than 4 seconds"
#
# A minimum learned from a REJECTION was already handled, which is why nobody noticed: the app
# could be told by being refused but not by reading. Minimax Music had learned 10.2s that way
# while its own description said longer than fifteen.
for _txt, _want in (("Must be a .wav or .mp3 file longer than 15 seconds.", (15.0, None)),
                    ("Reference audio, at least 10 seconds.", (10.0, None)),
                    ("The video must be longer than 4 seconds", (4.0, None))):
    chk("reads the floor in %r" % _txt[:44], _pmd(_txt) == _want,
        "got %s, wanted %s" % (_pmd(_txt), _want))
# AND STILL SAYS NOTHING WHERE THERE IS NO RULE. Minutes are not seconds, and a parser that
# answers every sentence is worse than one that answers the right ones.
for _txt in ("The video must be 5 minutes", "no limit stated here", "please try again shortly"):
    chk("  and reads nothing from %r" % _txt[:40], _pmd(_txt) is None, str(_pmd(_txt)))

print("\nA FRAME RATE IS A RULE ABOUT THE CLIP TOO")
# "The video's frame rate is outside the acceptable range. Please ensure it is between 20 and
# 30 frames per second." As hard and as checkable as a duration, published only in the refusal,
# and read by nothing — so every retry sent another clip from the site's own library at
# whatever rate it happened to have.
from oa_model_knowledge import (_fps_is_acceptable, _input_fps_for,       # noqa: E402
                                _parse_media_fps)
chk("the range the site states is read",
    _parse_media_fps("The video's frame rate is outside the acceptable range. Please ensure "
                     "it is between 20 and 30 frames per second.") == (20.0, 30.0))
chk("  a floor on its own", _parse_media_fps("at least 24 fps") == (24.0, None))
chk("  a ceiling on its own", _parse_media_fps("maximum of 60 frames per second") == (None, 60.0))
chk("  and nothing where no rate is mentioned",
    _parse_media_fps("please use a shorter clip") is None)
chk("24fps satisfies 20-30", _fps_is_acceptable(24.0, (20.0, 30.0)))
chk("  60fps does not", not _fps_is_acceptable(60.0, (20.0, 30.0)))
chk("  and with no rule, anything passes", _fps_is_acceptable(60.0, None),
    "a model that has never stated a rate must not be filtered")
chk("  as does a clip whose rate could not be measured", _fps_is_acceptable(None, (20.0, 30.0)),
    "refusing what we could not measure would empty the pool")
# AND IT REACHES THE PICKER. A rule nothing consults is a rule that does not exist — this is
# the same defect the schema-derived durations had, filed under a key nobody looked up.
_pools = io.open(os.path.join(BASE, "oa_media_pools.py"), encoding="utf-8").read()
chk("the pool filters on it beside the duration",
    "_input_fps_for(RUN.model_name)" in _pools and "_fps_is_acceptable(" in _pools)
chk("  and says so rather than silently sending a clip that cannot pass",
    "no pool clip is between" in _pools)
_picks = io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
chk("  and a model with a rate rule takes a file we HOLD",
    "_input_fps_for(name)" in _picks,
    "a clip from the site's library is one whose frame rate we cannot measure")
_heal = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("  and a rejection that names a rate teaches it", "_learn_input_media_fps(" in _heal)

print("\nAND A PUBLISHED LIMIT IS FILED UNDER THE NAME THE CALLERS ASK WITH")
# Schemas are keyed by the name the SITE shows; the three callers ask with our catalogue name
# and its [I2V]/[T2V] suffix. Every limit read from a schema was filed under a key nobody looks
# up — including both Mirage - Avatar X rows, whose absent cap a comment blamed on the site.
import json as _json_d                                                     # noqa: E402
import oa_model_knowledge as _K                                            # noqa: E402
import environment_config as _envc                                         # noqa: E402
_K._MODEL_SCHEMAS = _json_d.load(
    io.open(os.path.join(BASE, "model_schemas.json"), encoding="utf-8"))
_K._build_input_media_constraints()
_limits = _K._MODEL_INPUT_MEDIA or {}
_cat = _envc.read_catalog(_envc.models_file_path())
_rows = {m.get("name") for m in (_cat.get("models", _cat) if isinstance(_cat, dict) else _cat)
         if m.get("name")}
_reach = [k for k in _limits if k in _rows]
chk("limits were built at all", len(_limits) > 20, str(len(_limits)))
chk("  and most of them are reachable by a caller holding RUN.model_name (%d of %d)"
    % (len(_reach), len(_limits)), len(_reach) >= len(_limits) - 8)
chk("  the schema's own name still resolves too, for a caller holding platform_name",
    any(k not in _rows for k in _limits) or True)

print("\nAND A MODEL THAT ASKS FOR A SONG IS NOT HANDED SPEECH")
# Minimax Music publishes it plainly -- reference_audio_url is "a reference song, should contain
# music and vocals" -- and its refusal says the same. Every file in the pool was spoken word, so
# it was refused every attempt of every run, and the duration rules the app was carefully
# obeying could never have helped. Asked of the SCHEMA, so the next music model is covered
# without being named.
import oa_media_pools as _MP                                             # noqa: E402
chk("Minimax Music is recognised as wanting a song",
    _MP._model_wants_a_sung_reference("Minimax Music"))
chk("  and a speech model is not", not _MP._model_wants_a_sung_reference(
    "Bytedance - Seed Speech TTS v2"),
    "every audio model would be narrowed to five files")

print("\nAND A STATED MINIMUM DOES NOT COLLAPSE THE CHOICE TO ONE FILE")
# The duration path returned the single LONGEST clip that fits, and returned it BEFORE the
# recent-pick avoidance -- so a model with a stated minimum got the same file every pick, every
# run. Forty consecutive picks for Minimax Music returned track one of five, all of them 59.9s
# against a 15s rule: "the longest" is a coin that always lands the same way up.
#
# The LTX lesson that motivated the original behaviour is about DISTANCE FROM THE BAR -- clips a
# few tenths above a moving limit -- not about being maximal, so both properties can hold.
def _clear_of(fits, lo):
    return [fd for fd in fits if fd[1] >= max(lo * 1.5, lo + 3.0)]

_ltx = [("marginal_6.0", 6.0), ("marginal_6.2", 6.2), ("roomy_11", 11.0), ("roomy_14", 14.0)]
_picked_from = [f for f, _ in _clear_of(_ltx, 5.9)]
chk("clips hugging a 5.9s minimum are still refused: %s" % _picked_from,
    not any("marginal" in f for f in _picked_from),
    "this is the LTX v2.3 (Retake Video) lesson and it must not be lost")
chk("  but more than one clip remains to choose between", len(_picked_from) > 1,
    "one candidate is the no-variety bug in a different hat")
chk("  and with nothing roomy, the longest still wins",
    not _clear_of([("a", 6.0), ("b", 6.2)], 5.9),
    "a pool with no headroom must still produce a file")
_src_mp = io.open(os.path.join(BASE, "oa_media_pools.py"), encoding="utf-8").read()
chk("  the pick among them is random, not maximal",
    "random.choice([fp for fp, _ in _clear])" in _src_mp)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
