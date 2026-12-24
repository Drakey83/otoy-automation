"""A model that speaks its text must never end up with one short line in its text box.

The "audio is too short" failure came back after being fixed, from a different direction. The
main fill path pads spoken text correctly. But a generic end-of-form filler swept every text box
and wrote a SINGLE random phrase from a canned list — and because it runs last, it overwrote the
padded value. The user caught it in the browser: the field held "Please repeat that last part one
more time." (42 characters) against a frame count asking for far more.

The lesson is the ordering, not the phrase: any route that can write a spoken text field has to
obey the length rule, not just the main one. This pins both directions — long for models that
speak, unchanged single phrases for models that merely read.
"""
import os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append('--no-browser')
import otoy_automation as a  # noqa: E402
# These caches live in oa_model_knowledge now, and patching them on the ENGINE would
# silently set a dead attribute — the engine no longer holds them, so the real function
# would read the real (empty) cache and quietly answer wrong. Patch the owner.
import oa_model_knowledge as _mk

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False

def as_model(name, props):
    _mk._MODEL_SCHEMAS = {name: {"properties": props}}
    a.RUN.model_name = name
    a.RUN.platform_name = name

# ── a model that SPEAKS its text ────────────────────────────────────────────────
as_model("AI Avatar (single-text)", {"voice": {}, "text": {}})
chk("a voice field means it speaks its text", a._model_speaks_its_text() is True)

shortest = min(len(a._speech_fill_text()) for _ in range(300))
chk(f"every generic fill reaches the spoken minimum ({a._SPOKEN_MIN_CHARS} chars)",
    shortest >= a._SPOKEN_MIN_CHARS, f"shortest was {shortest}")

SHORT = "Please repeat that last part one more time."
chk("the exact short line the user caught can no longer be the whole value",
    all(a._speech_fill_text() != SHORT for _ in range(300)))

chk("no single canned phrase can be the whole value",
    all(a._speech_fill_text() not in set(a._SPEECH_PHRASES) for _ in range(200)))

# ── a model that only READS its text — must be untouched ────────────────────────
as_model("Plain T2V", {"prompt": {}})
chk("no voice field means it does not speak its text", a._model_speaks_its_text() is False)
vals = {a._speech_fill_text() for _ in range(200)}
chk("it still gets ONE natural phrase from the list", vals <= set(a._SPEECH_PHRASES), sorted(vals)[:2])
chk("and still varies", len(vals) > 5, len(vals))

# ── the BANK handed to the in-page filler ───────────────────────────────────────
# This is the route that survived the first two fixes. The browser-side filler picks a value
# from this list entirely inside the page and never calls back into Python, so padding the
# Python callers did nothing for it. Every value in the bank must already be long enough.
as_model("AI Avatar (single-text)", {"voice": {}, "text": {}})
a.RUN.model_type = "I2V"
bank = a._speech_bank()
chk("every value in the speech bank is long enough",
    all(len(v) >= a._SPOKEN_MIN_CHARS for v in bank),
    f"shortest {min(len(v) for v in bank)}")
chk("the short line caught in the browser is not in the bank",
    "I really enjoy listening to music while I work." not in bank)
chk("no bare canned phrase is in the bank",
    not any(v in set(a._SPEECH_PHRASES) for v in bank))

as_model("Plain T2V", {"prompt": {}})
a.RUN.model_type = "T2V"
chk("a model that only reads text gets the plain list", a._speech_bank() is a._SPEECH_PHRASES)
a.RUN.model_type = "T2A"
chk("a singing model keeps its singable lines", a._speech_bank() is a._SINGABLE_PHRASES)

# ── no route may write a bare short phrase into a text box ──────────────────────
# The catch-all sweep — the one place that hands a phrase bank into the page — moved to
# oa_randomize.py. Both files are read, so neither can reintroduce a raw single-phrase fill.
src = ""
for _f in ("otoy_automation.py", "oa_randomize.py", "oa_profiles.py"):
    with open(os.path.join(BASE, _f), encoding="utf-8") as f:
        src += f.read()
chk("no fill site bypasses the length rule",
    "fill(random.choice(_SPEECH_PHRASES)" not in src,
    "a raw single-phrase fill is back")
chk("the in-page filler is handed the bank, not the raw list",
    "'speech': _speech_bank()" in src,
    "the raw phrase list is being passed into the page again")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
