"""Patterns that only match the site's wording when the site happens to phrase it our way.

Two defects from the run of 28 August, unrelated in subject and identical in shape: a regex that
reads one perfectly ordinary way of writing something and silently returns nothing for another.
Nothing errors, nothing is logged; a rule the site published simply stops existing.

1. A WORD BOUNDARY AFTER "url" FALLS ON THE "s". Bria - Fibo Edit v1.5 was refused every attempt
   with "A reference image is required: pass image_url, or image_urls with 1-4 images". The
   field is `image_urls` and its description reads "1-4 reference images (files or URLs)" —
   plural throughout. The healer that answers a field-wants-a-link from the pools tests
   `\\burl\\b`, which cannot match any of them, so the field was declined as not-a-URL-field and
   left empty. Four separate places in the engine carried the singular-only form.

   This is the same trap `\\bsize\\b` sprang on "Target Sizes", written up in oa_randomize. It
   has now cost this project twice, so the check below is deliberately a CLASS check over the
   engine source rather than four assertions about four call sites: the next one is caught
   before it ships instead of after a run.

2. A CAP STATED AS A RANGE CARRIES NO CUE WORD, AND BIG NUMBERS CARRY COMMAS. Mirage - Avatar X's
   required `script` reads "Use 50 to 1,500 characters." — no "maximum", no "up to", no "or
   fewer". Every pattern wanted one of those cues, and every one read the number with a bare
   \\d that a comma terminates. So a 1,500-character ceiling was never known on a field the
   avatar fill deliberately writes MANY words into (that being the cure for a different failure
   on these same models), and the site answered "Validation failed for field 'Script'".

   XAI - TTS v1 lost its 15,000-character cap to the comma alone.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_model_knowledge as mk  # noqa: E402

print("1) NO SINGULAR-ONLY 'url' WORD MATCH SURVIVES IN THE ENGINE")
# Both spellings appear: a Python regex, and the same expression inside a JS string where the
# backslashes are doubled. Look for either, and require the optional s.
_SINGULAR = re.compile(r"\\{1,2}burl\\{1,2}b")
_PLURAL_OK = re.compile(r"\\{1,2}burls\?\\{1,2}b")
offenders = []
for fname in sorted(os.listdir(BASE)):
    if not fname.endswith(".py") or fname.startswith("test_"):
        continue
    try:
        src = io.open(os.path.join(BASE, fname), encoding="utf-8").read()
    except OSError:
        continue
    for num, line in enumerate(src.splitlines(), 1):
        if line.lstrip().startswith("#") or line.lstrip().startswith("//"):
            continue        # a comment describing the trap is not the trap
        if _SINGULAR.search(line) and not _PLURAL_OK.search(line):
            offenders.append(f"{fname}:{num}")
chk(f"every 'url' word match accepts the plural ({len(offenders)} offender(s))",
    not offenders, "; ".join(offenders[:5]) + " — the site writes 'image_urls' and '(files or "
                                              "URLs)', and \\burl\\b matches neither")

print("\n1b) MUTATION PROOF — the scan above is worthless unless it fails on the old form")
# A source scan is exactly the kind of check that passes because it is looking at nothing: one
# wrong escape and it matches no line in the codebase and reports a clean sweep forever. So the
# three real lines are replayed here, before and after, and the scan must disagree about them.


def _flagged(line):
    return bool(_SINGULAR.search(line)) and not bool(_PLURAL_OK.search(line))


WAS_AND_IS = [
    ("the healer's URL-answerable test",
     r"""        if re.search(r'\burl\b|\buri\b|\blink\b', _blurb, re.I):""",
     r"""        if re.search(r'\burls?\b|\buris?\b|\blinks?\b', _blurb, re.I):"""),
    ("the non-numeric label reader",
     r"""_NONNUMERIC_LABEL_RE = re.compile(r'files?$|\burl\b', re.I)""",
     r"""_NONNUMERIC_LABEL_RE = re.compile(r'files?$|\burls?\b', re.I)"""),
    ("the in-page context sniff (JS, doubled backslashes)",
     r"""            if (t.length < 250 && /point\\s*map|\\burl\\b/i.test(t)) return true;""",
     r"""            if (t.length < 250 && /point\\s*map|\\burls?\\b/i.test(t)) return true;"""),
]
for _name, _was, _is in WAS_AND_IS:
    chk(f"{_name}: the old form is caught", _flagged(_was),
        "the scan cannot see the very bug it exists to prevent")
    chk("  and the fixed form is not", not _flagged(_is), "false positive on the fix")

print("\n2) AND THE READER THAT DECIDES IT IS NOT A NUMBER AGREES")
chk("a plural URL label is not treated as numeric",
    mk._is_non_numeric_field("Image URLs", ""), "a URLs box would be handed a number")
chk("  the singular still is too", mk._is_non_numeric_field("Image URL", ""))
chk("  and a real number field is untouched",
    not mk._is_non_numeric_field("Guidance Scale", "How closely to follow the prompt"))

print("\n3) A CHARACTER CAP, HOWEVER THE SITE CHOOSES TO SAY IT")
CAPS = [
    ("the reported one — a range, no cue word, and a comma",
     "Use 50 to 1,500 characters. The 50-character minimum typically produces about four "
     "seconds of speech.", 1500),
    ("a comma alone used to be enough to lose it",
     "The text to convert to speech. Maximum 15,000 characters.", 15000),
    ("'between X and Y'", "Between 100 and 2,000 characters", 2000),
    ("a word range converts at the same rate as a word cap", "Use 10 to 60 words", 360),
    ("the cue-word forms still read exactly as before", "Maximum of 200 characters", 200),
    ("  and the after-the-number form", "300 characters or fewer", 300),
    ("  and a word cap stays a word cap", "Please shorten your input to 32 words or less", 192),
]
for name, text, want in CAPS:
    got = mk._parse_char_limit(text)
    chk(name, got == want, f"got {got}, want {want}")

print("\n4) IT INVENTS NO CAP WHERE THE SITE STATED NONE")
for text in ("A short description of the scene",
             "The text prompt describing what you want to generate",
             "Publicly fetchable HTTPS URL of the reference video"):
    chk(f"nothing read from {text[:38]!r}...", mk._parse_char_limit(text) is None,
        f"invented {mk._parse_char_limit(text)}")

print("\n5) THE CAPS LAND ON THE REAL MODELS THAT LOST THEM")
_live = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "OTOY Automation",
                     "model_schemas.json")
_path = _live if os.path.exists(_live) else os.path.join(BASE, "model_schemas.json")
try:
    import json
    with io.open(_path, encoding="utf-8") as fh:
        real = json.load(fh)
except (OSError, ValueError):
    real = {}
if real:
    def _cap(model, field):
        sc = real.get(model) or {}
        spec = ((sc.get("inputSchema") or sc).get("properties") or {}).get(field) or {}
        return mk._parse_char_limit(spec.get("description") or "")

    chk("Mirage - Avatar X's script has its 1,500 ceiling",
        _cap("Mirage - Avatar X", "script") == 1500, f"got {_cap('Mirage - Avatar X', 'script')}")
    chk("XAI - TTS v1's text has its 15,000 one",
        _cap("XAI - TTS v1", "text") == 15000, f"got {_cap('XAI - TTS v1', 'text')}")
else:
    print("  SKIP  no model_schemas.json to read")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
