"""When the site names the valid answers, the self-heal must read ALL of them.

REPORTED LIVE: "GPT Image 1 (Edit) · To use transparent backgrounds, please choose WebP or PNG
as your output format." — three identical attempts, with the site naming both valid answers
every single time.

The heal did fire. It just came away with one option instead of two, and set the field to a
value that particular model does not offer. Two separate defects in the extractor, both of
which produce a plausible-looking result rather than an error:

1. THE FIRST ANCHOR WON, AND IT WAS THE WRONG ONE. The keyword and the value list were matched
   as ONE expression whose capture runs to the end of the sentence — so finditer resumed past
   it and every later anchor sat inside text already consumed. In that message the first
   anchor is the "use" in "To use transparent backgrounds", eight words before the real list.
   The only tail ever considered started there, and yielded ['PNG'].

2. THE LAST OPTION WAS GLUED TO THE PROSE. The site names the values and keeps talking, so
   splitting the whole tail gives ['WebP', 'PNG as your output format'] — and the filter that
   drops anything containing a space then discarded the second answer silently.

A third, found while fixing those: `allowed[^:]*` was greedy, so "Allowed values are mp4, mov
or webm when uploading a clip" had its entire list eaten by the anchor and produced nothing.

This drives the REAL extractor, lifted out of the engine's source rather than copied, over
every message shape actually seen from this site — including the ones that must extract
NOTHING, since a wrong value set into a field is worse than no heal at all.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


SRC = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()


# THE REAL FUNCTION, CALLED DIRECTLY. This used to slice the parser out of the middle of
# _reactive_self_heal and exec it with a hard-coded eight-space dedent — the only way to reach
# code buried inside a 367-line function, and a shim that broke the instant the indentation
# changed. Now that the parser is a function of its own, the suite calls it, which is the whole
# point of having cut it out. Re-implementing it here would drift, and this suite exists
# precisely because two rules that were supposed to agree did not.
sys.argv.append("--no-browser")
import otoy_automation as _auto  # noqa: E402
import oa_selfheal as _selfheal  # noqa: E402


def options(text):
    """What the engine takes from this message.

    The first argument is the lowercased form it matches on; the original goes alongside
    because some of the patterns are case-sensitive and must read the text as written.
    """
    # REACHED WHERE IT LIVES. The self-healing cluster moved out of the engine into
    # oa_selfheal; going through otoy_automation would only work if the engine happened
    # to re-export it, which is a surface this project deliberately keeps small.
    return _selfheal._enum_options_from_error(text.lower(), text)


print("1) the reported message, and the shapes around it")
CASES = [
    ("the reported one — anchor is the SECOND verb",
     "To use transparent backgrounds, please choose WebP or PNG as your output format.",
     ["WebP", "PNG"]),
    ("quoted pair (the shape that already worked)",
     "We can't generate the image in the requested format. Please choose 'jpeg' or 'png'.",
     ["jpeg", "png"]),
    ("plain comma list",
     "Please choose from: Aaron, Abigail, Adam",
     ["Aaron", "Abigail", "Adam"]),
    ("options followed by a trailing clause",
     "Please select 512x512 or 1024x1024 for your image size.",
     ["512x512", "1024x1024"]),
    ("greedy 'allowed values are' no longer eats the list",
     "Allowed values are mp4, mov or webm when uploading a clip.",
     ["mp4", "mov", "webm"]),
]
for name, msg, want in CASES:
    got = options(msg)
    chk(name, got == want, f"got {got}, want {want}")

print("\n2) it extracts NOTHING when there is no list to extract")
# A wrong value typed into a field is worse than no heal: it replaces a knowable failure with
# an unknowable one, and burns an attempt doing it.
NONE_CASES = [
    # "one example, not a list" USED TO BE HERE, asserting the F5-TTS message extracted
    # nothing. That was an artefact of what this suite could REACH, not of what the engine
    # does: it only ever ran the comma-list extractor, sliced out of the middle of a 367-line
    # function. The engine has a deliberate single-example branch too, with that exact message
    # named in its own comment. One named value IS a usable heal — see 2b.
    ("a statement of fact with no options",
     "Unsupported file type. Supported formats: MP4, MOV."),
    ("prose that merely contains the word 'use'",
     "We couldn't access the file at that URL. Please check the link for typos."),
    ("an instruction with no values at all",
     "Please upload at least one image, video, or audio file to continue."),
]
for name, msg in NONE_CASES:
    got = options(msg)
    chk(name, got == [], f"extracted {got} — setting a field to one of these would be worse "
                         f"than not healing")
print()
print("2b) BUT ONE NAMED VALUE IS TAKEN, deliberately")
# Several models reject with a single suggestion rather than a list, and that suggestion is a
# perfectly good heal. The token must look like an identifier — the pattern starts at an
# alphanumeric — so an ordinary word following "use" is not mistaken for a value.
#
# NOT ASSERTED, BUT WORTH RECORDING: "such as en-US" currently comes back as ['such'] — an
# earlier anchor claims the phrase before the single-example branch sees it. It is a real (if
# small) defect, it predates this suite, and it is left alone deliberately: this pass is
# structural, and quietly changing what the healer extracts is a behaviour change wearing a
# refactor's clothes. Written down here so it is not lost.
ONE_VALUE = [
    ("the F5 TTS case, named in the engine's own comment",
     "This voice is no longer supported. Please choose a different voice, like F5-TTS, "
     "to continue.", ["F5-TTS"]),
]
for _name, _msg, _want in ONE_VALUE:
    _got = options(_msg)
    chk(_name, _got == _want, f"got {_got}, want {_want}")


print("\n3) every anchor gets a turn, which is the actual fix")
chk("the keyword and the tail are separate patterns",
    "_ANCHOR_WORD" in SRC and "_ANCHOR_TAIL" in SRC,
    "as one expression the first match consumes the rest of the sentence")
chk("the tail is matched FROM the keyword's end position",
    "_ANCHOR_TAIL.match(error_text, _w.end())" in SRC)
chk("and the richest result wins rather than the first",
    "if len(_got) > len(_best):" in SRC,
    "'first anchor wins' is precisely what picked 'use' over 'choose'")

print("\n4) the trailing-clause cut is bounded to connective words")
_cut = re.search(r"re\.split\(r'\\s\+\(\?:([a-z|]+)\)\\s\+'", SRC)
chk("the cut word list was found", _cut is not None)
if _cut:
    words = set(_cut.group(1).split("|"))
    chk("it is only connectives, never anything value-shaped",
        words <= {"as", "for", "to", "in", "when", "instead", "rather"}, sorted(words))

print()
print("AND THE NAME OF A CONTROL IS NEVER AN ANSWER")
# The option extractor reads quoted and listed tokens out of a refusal, and a message that
# merely MENTIONS a control lends it words. "it mentions useurl" yielded the option 'url',
# which was typed into a URL box, and the site replied "Failed to construct 'URL': Invalid
# URL" — FFmpeg API (Extract frame), 2026-08-26. Asked of the filter itself, by value.
_src_heal = io.open(os.path.join(BASE, "oa_selfheal.py"), encoding="utf-8").read()
chk("the heal refuses control names and bare type words as values",
    "_NOT_A_VALUE = {" in _src_heal and "'useurl'" in _src_heal and "'url'," in _src_heal,
    "setting a field to the name of a control is worse than leaving it alone")
chk("  and the filter runs before the value is set",
    _src_heal.index("_NOT_A_VALUE") < _src_heal.index("did = await _set_enum_field(page, subj, opts)"),
    "a filter applied after the write is not a filter")

print()
print("AND THE LIST THE SITE WRITES WITHOUT QUOTES, AFTER A COLON")
# the_values_the_message_offers is the other half of this job: it returns the values AND the
# field they belong to, so a refusal can be acted on rather than only understood. Both of its
# patterns wanted quotes somewhere, and Hi3D's refusal has none:
#
#     "To ensure your request is processed correctly, please select a valid image size:
#      512, 1024, 1536, 1536pro, 1536fast, or 1536profast."
#
# It yielded no field and no values, so all three attempts resent the value the sentence was
# refusing — while naming, in that same sentence, every value that would have worked.
import oa_model_knowledge as _mk  # noqa: E402

_f, _v = _mk.the_values_the_message_offers(
    "To ensure your request is processed correctly, please select a valid image size: "
    "512, 1024, 1536, 1536pro, 1536fast, or 1536profast.")
chk("the unquoted list is read in full",
    _v == ["512", "1024", "1536", "1536pro", "1536fast", "1536profast"], f"got {_v}")
chk("  and the field it belongs to is named", _f == "image size", f"got {_f!r}")

_f2, _v2 = _mk.the_values_the_message_offers(
    "The color scheme you entered isn't valid. Please choose from the available options, "
    'like "warm", "cool", or "monochromatic".')
chk("the quoted shape still reads the same as before",
    _v2 == ["warm", "cool", "monochromatic"], f"got {_v2}")

_f3, _v3 = _mk.the_values_the_message_offers(
    "Please choose webm_vp9, mov_proresks, or mkv_vp9 as your output format to enable "
    "transparency.")
chk("and the values-then-field shape is untouched",
    _v3 == ["webm_vp9", "mov_proresks", "mkv_vp9"] and _f3 == "output format",
    f"got {_f3!r} {_v3}")

for _quiet in ("Your video is too long. Please upload a video that is 20 seconds or less.",
               "We couldn't process your image.",
               "Please upload at least one image, video, or audio file to continue."):
    chk(f"nothing is invented from {_quiet[:34]!r}...",
        _mk.the_values_the_message_offers(_quiet)[1] == [],
        f"extracted {_mk.the_values_the_message_offers(_quiet)[1]}")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)

print()
print("A BARE LIST BEHIND A LABEL, WITH NO VERB ANYWHERE NEAR IT")
# Hi3D (Multi-view), live on 2026-08-31 — the site naming the field, the value it refused, the
# model that decided it, and the two values that would have worked, all in one line:
#
#   "resolution '1536fast' is not supported by model 'scene-portraitv2.1';
#    supported values: 1536profast, 1536pro"
#
# Every pattern here wanted a "choose"/"select"/"use" first, so the whole cure was unreadable.
_m = ("There was an error during file processing: Value error, resolution '1536fast' is not "
      "supported by model 'scene-portraitv2.1'; supported values: 1536profast, 1536pro")
_f, _v = _mk.the_values_the_message_offers(_m)
chk("the values are read", _v == ["1536profast", "1536pro"], f"got {_v}")
chk("  and the field is read off the front of the same sentence", _f == "resolution",
    f"got {_f!r} — without it there is nothing to set")
