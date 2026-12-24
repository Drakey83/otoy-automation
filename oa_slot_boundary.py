"""Where one upload slot stops and the next begins — the one copy of that rule.

WHAT IT DECIDES. Filling a form means walking up from a file `<input>` looking for the text that
describes it: its label, its "Supported Formats" line, whether it wants a first frame or a last
one. That walk has to stop somewhere. If it climbs too far it reaches text belonging to the whole
form, and on a model with a SINGLE file input that text looks like it describes the one slot there
is — which is how a PNG ended up in Wan v2.6's MP3-only slot. Stop too early and a slot's own
label, sitting one wrapper further out, is never found.

The rule: stop at an element that contains more than one file input (it is a container, not a
slot), at a document-level tag, or at anything covering more than 60% of the viewport.

WHY IT IS ITS OWN MODULE. This predicate was pasted inline, byte-identical, into **fifteen**
JavaScript strings across oa_create, oa_form_prefill, oa_profiles and oa_upload. Fifteen copies of
a rule is fifteen places to fix it and one place to forget, and it had a second cost that is
easier to miss: the suite that claims to check the slot boundary could not test any of them, so it
hand-wrote a SIXTEENTH copy in the test and asserted against that. Changing the tag list or the
0.6 in the engine could not turn it red. Now there is one string, the engine builds its JS from
it, and the test reads the same one.

This module imports nothing of ours (functools is the standard library). It is a leaf on purpose,
so all four callers can have it without any question about the import graph.

USING IT. Write `SLOT_STOP(el)` in the JavaScript and pass the string through `with_slot_stop`:

    await page.evaluate(with_slot_stop('''(idx) => {
        ...
        if (SLOT_STOP(el)) break;
        ...
    }'''), idx)

The substitution is textual and happens before Playwright ever sees the script, so the browser
receives exactly the same source it always did.
"""

import functools

# The predicate body, as an arrow-function expression taking the candidate element `e`.
#
# Each clause is here because of something that broke:
#   more than one file input  a wrapper holding several slots describes all of them, so its text
#                             cannot be attributed to any one
#   document-level tagName    BODY/HTML/FORM/MAIN/SECTION/ARTICLE is the whole page's text
#   over 60% of the viewport  a panel that big is furniture, whatever it is called
_STOP_BODY = (
    "!e"
    "||e.querySelectorAll('input[type=\"file\"]').length>1"
    "||/^(BODY|HTML|FORM|MAIN|SECTION|ARTICLE)$/.test(e.tagName)"
    "||e.getBoundingClientRect().width*e.getBoundingClientRect().height"
    ">innerWidth*innerHeight*0.6"
)

# Self-installing so it survives a navigation: the first use in a fresh document defines it, every
# later use reuses it. That is why it is an expression rather than an init script — an init script
# has to be re-added after every page.goto(), and forgetting once fails silently.
SLOT_STOP_JS = "(window.__otoySlotStop||(window.__otoySlotStop=(e)=>" + _STOP_BODY + "))"

# What the callers write in their JavaScript.
MARKER = "SLOT_STOP("


# --------------------------------------------------------------------------------------------
# IS THIS ELEMENT ACTUALLY ON SCREEN — the other rule that was written out by hand everywhere.
#
# `offsetParent !== null` appears, hand-typed, about a hundred and fifty times across seventeen
# files. Same reason to gather it as the slot boundary above: one rule in one place, and a suite
# that can test the thing the engine actually uses rather than a copy of it.
#
# IT IS NOT A PERFECT RULE, and that is the point of having somewhere to fix it. `offsetParent`
# is null for a `position: fixed` element as well as a hidden one, so a control inside a fixed
# panel reads as invisible. Whether that bites us is a question for a measurement, not a guess —
# and when the answer comes, this is the one line that changes instead of a hundred and fifty.
#
# Kept byte-for-byte identical to the hand-written form for now, so converting a file changes
# nothing about how it behaves. Cached on `window` exactly as the boundary predicate is, so a
# program that uses it many times defines it once.
_VIS_BODY = "(!!e && e.offsetParent !== null)"
VISIBLE_JS = "(window.__otoyVisible||(window.__otoyVisible=(e)=>" + _VIS_BODY + "))"

# What the callers write. `VISIBLE(el)` for a single test; `VIS_DECL` where a program wants the
# familiar `vis(...)` name it already uses throughout.
MARKER_VIS = "VISIBLE("
MARKER_VIS_DECL = "VIS_DECL"


# --------------------------------------------------------------------------------------------
# DOES THIS SLOT ALREADY HOLD A FILE — asked of the input, not of the words around it.
#
# THE BUG THAT PRODUCED THIS, caught in a live run on 2026-08-26 and visible in the log as
# plainly as anything this project has recorded:
#
#     frame-fill: slot#0 <- first_frame.png          the matched 2048x2048 pair, placed
#     frame-fill: slot#1 <- last_frame.png
#     image slot: the roll says LOCAL (25%) ...
#     slot#1 [image] filled through the split door   ...and immediately overwritten
#     slot#0 [image] filled through the split door   ...with two unrelated pictures
#
# The site then said "The start and end images must be the same size", correctly, and Rife had
# failed that way in every run for weeks. The split door only fills slots it believes are
# EMPTY, and it believed these were: emptiness was decided by looking for the words "click to
# upload" in the text AROUND the input, and Rife's third slot — an audio one, still empty —
# kept those words inside the scope both image slots walked up to. Sibling bleed, the same
# family as the multi-slot bug and the label reader, in the one place it silently undid
# correct work rather than merely failing.
#
# THE INPUT KNOWS. `input.files.length` is a fact about this slot and cannot bleed from a
# neighbour, so it is asked FIRST. It is only ever used as a POSITIVE signal: a slot holding a
# file is filled, full stop. When it holds none the callers fall through to the placeholder
# heuristic exactly as before — a site that reads `files` and then clears it is no worse off
# than it was, which is what makes this safe to put in front of five existing probes.
_HAS_FILE_BODY = "(!!e && !!e.files && e.files.length > 0)"
HAS_FILE_JS = "(window.__otoyHasFile||(window.__otoyHasFile=(e)=>" + _HAS_FILE_BODY + "))"

MARKER_HAS_FILE = "HAS_FILE("


# --------------------------------------------------------------------------------------------
# WHAT A BOX IS ACTUALLY CALLED, WHEN ITS OWN LABEL SAYS "ITEM #2"
#
# Smart Resize cost a day and every symptom pointed at the site. Its refusal read "The image size
# you provided is invalid. Please use the format 'WIDTHxHEIGHT', such as '1920x1080'", so the hunt
# went to the punctuation — spaced, unspaced, capped, rounded to eights. The site's own record of
# what we submitted ended it:
#
#     "target_sizes": ["920 x 920", "What would you like to do this afternoon?"]
#
# The size was never the problem. A SECOND row of the repeating group held one of our own filler
# sentences, the site validated that row as a size too, and refused the whole job.
#
# It got prose because of how the field was named. The in-page filler routes each box by the words
# around it, and it has a size rule — but a group row's own label is "Item #2", and the field name
# "Target Sizes" is a heading sitting ABOVE the group, outside the row. Nothing matched, so the box
# fell through to the speech bank, which is the correct default for a box nobody can name.
#
# Two rules, and the second is the one that was missing everywhere:
#   • a box's label is the last label ABOVE it in reading order — never a querySelector inside an
#     ancestor, which returns the first label in the subtree and is how sibling bleed happens;
#   • when that label is a row heading, the box's real name is the last non-row label above it.
#
# It lives here rather than beside either caller because both the Python-driven label reader and
# the in-page filler need the same answer, and two copies of a rule this fiddly drift the way the
# format table above drifted across five scripts.
_FIELD_NAME_BODY = r"""(el) => {
    const ITEM = /^\s*item\s*#?\s*\d+\s*$/i;
    const labs = Array.from(document.querySelectorAll(
        '.generation-field-label,h1,h2,h3,h4,label')).filter(L => VISIBLE(L));
    const above = [];
    for (const L of labs) {
        if (!(L.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
        if (L.contains(el)) continue;
        const t = (L.textContent || '').trim();
        if (t && t.length < 60) above.push(t);
    }
    if (!above.length) return '';
    for (let i = above.length - 1; i >= 0; i--) {
        if (!ITEM.test(above[i])) return above[i];
    }
    return '';
}"""
FIELD_NAME_JS = ("(window.__otoyFieldName||(window.__otoyFieldName="
                 + _FIELD_NAME_BODY.replace("VISIBLE(", "@@VIS@@(") + "))")

MARKER_FIELD_NAME = "FIELD_NAME("


# --------------------------------------------------------------------------------------------
# IS THIS THE BOX THE SITE HEADS <label>?
#
# Written three times, and the three did not agree — which is the whole reason four Recraft v4
# style variants kept failing after the rule that was meant to stop them had already been built.
#
#   the CLEAR pass  exact heading match, then an unambiguous containing one
#   the never-fill  exact match only, twice over, in two different sweeps
#
# So the pass that BLANKS the box could find it and the passes that must never WRITE to it could
# not. The box got a word, and a value React has seen is a value the site is sent, whatever a
# later clear does to it — the schema calls the field `style_id`, the form heads it "Style ID",
# and a matcher that demands the two agree exactly is one wording change away from silence.
#
# The forgiving rule is the right one and it is the one that was already proven: an exact match
# wins, and a containing match counts only when it is the only candidate — because writing into
# a field nobody asked about is worse than leaving one filled.
_NAMES_FIELD_BODY = r"""(el, label) => {
    const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
    const want = norm(label), got = norm(@@NAME@@(el));
    if (!want || !got) return false;
    if (got === want) return true;
    return want.length >= 5 && (got.includes(want) || want.includes(got));
}"""

MARKER_NAMES_FIELD = "NAMES_FIELD("


# --------------------------------------------------------------------------------------------
# IS THIS BOX HOLDING MODEL WEIGHTS RATHER THAN MEDIA?
#
# A LoRA adapter is a file, and its box takes a link, so every sweep that fixes links treats it
# as a picture box. On 2026-09-08 that cost LTX v2.3 - [Quality] Inpaint LoRA three attempts in
# a row: one heal put the right adapter in ("Path is the full URL now"), and the link sweep
# immediately overwrote it with a JPEG, then with a video, each time because the box was headed
# only "PATH" and held something starting with https. The site's reply was the same each time —
# "The LoRA URL you provided must link to a valid safetensors file".
#
# THE POINT OF PUTTING IT HERE is that three separate writers share one reader. The link healer,
# the could-not-fetch healer and the pre-Create URL sweep all ask _URL_FIELDS_ON_FORM_JS which
# boxes hold links; none of them had any idea what a LoRA is, and fixing one would have left the
# other two. A box this returns true for is not offered to any of them.
#
# Four independent signals, cheapest first, because any one of them is enough:
_HOLDS_WEIGHTS_BODY = r"""(el) => {
    if (!el) return false;
    // 1. THE MARK THE LORA OPENER LEAVES on the box it filled. Survives re-render.
    if (el.hasAttribute && el.hasAttribute('data-otoy-lora-path')) return true;
    // 2. WHAT IT IS ALREADY HOLDING settles it even when the box is headed only "PATH":
    //    a safetensors file, or a model REPOSITORY on Hugging Face — not a PICTURE hosted
    //    there. The site's own example media includes several huggingface JPGs, and
    //    "huggingface.co anywhere in the value" declared every image box that received one
    //    to be weights; the link sweeps then skipped that box forever, so a link the site
    //    had refused stayed in it (1 run in 20 of test_a_refused_link_is_not_used_again,
    //    mechanism confirmed by probe, 2026-10-02). A repository has no media extension;
    //    a picture, clip or track has one.
    const v = (el.value || '').trim();
    const isMedia = /\.(jpe?g|png|webp|gif|bmp|avif|mp4|mov|webm|m4v|mp3|wav|ogg|m4a|flac|aac)(\?|#|$)/i.test(v);
    if (/\.safetensors(\?|#|$)/i.test(v)) return true;
    if (!isMedia && /huggingface\.co|\bhf\.co\//i.test(v)) return true;
    // 3. ITS OWN WORDS.
    const own = (el.placeholder || '') + ' ' + (el.getAttribute('aria-label') || '');
    if (/lora|safetensors|adapter|weight\s*name|embedding\s*file/i.test(own)) return true;
    // 4. THE WORDS AROUND IT. The site heads this box only "PATH" and puts the word "LoRA" on
    //    the group above it — five to seven ancestors up on the real form, which is why the
    //    randomiser's own reader climbs eight and not four.
    //
    //    TWO GUARDS, and both were put here by a test that failed without them:
    //
    //    FIELD LABELS ONLY, never h1-h4. The model's own name is a heading, and this model is
    //    called "LTX v2.3 - [Quality] Inpaint LoRA" — read the heading and every box on its
    //    form is declared weights, which would stop the link sweeps working on exactly the
    //    models that need them most.
    //
    //    AND STOP ONCE THE CONTAINER IS BIGGER THAN A ROW. A LoRA row is three boxes at most
    //    (Path, Weight Name, Scale); a container holding more than that spans more than one
    //    group, so its labels describe a NEIGHBOUR as much as this box — the sibling bleed
    //    that has cost this project weeks. Without it the climb reaches the container that
    //    holds both the LoRA group and the ordinary Video Url box, and refuses to heal that
    //    box's link forever.
    let p = el.parentElement;
    for (let d = 0; d < 8 && p && p.tagName !== 'BODY' && p.tagName !== 'FORM';
         d++, p = p.parentElement) {
        if (p.querySelectorAll('textarea,input[type=text],input[type=url]').length > 3) break;
        const labs = Array.from(p.querySelectorAll(
            '.generation-field-label,label,[class*="label"]')).map(x => x.textContent || '');
        if (/lora|safetensors|adapter|weight\s*name/i.test(labs.join(' '))) return true;
    }
    return false;
}"""

MARKER_HOLDS_WEIGHTS = "HOLDS_WEIGHTS("


# --------------------------------------------------------------------------------------------
# IS THIS THE BUTTON THAT ADDS A ROW?
#
# Some forms hold a LIST rather than a field: a heading, and a button that creates a row of
# boxes under it. The LoRA group is one — a Path and a Weight Name per entry — and so is
# Bria's keypoints. The rows do not exist until the button is pressed, which is why a form like
# this reads as having no fields at all.
#
# That is not a small blind spot. Measured 2026-09-02: not one of 1,207 scanned models records
# a group like this, and several plainly have one. Bria's keypoint erasers failed every attempt
# of every run partly because nothing in our records said the field existed.
#
# ONE DEFINITION, because two places need the same answer for different reasons: the filler
# presses the button, and the scan only notes that it is there. A rule written twice is a rule
# that drifts — which is exactly what happened to "is this the box headed X" a few hours before
# this was written.
_ADD_BUTTON_BODY = r"""(b) => {
    if (!b || b.tagName !== 'BUTTON') return false;
    if (!@@VIS@@(b)) return false;
    const t = ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).toLowerCase();
    // "add" and not "remove"/"delete" — a Remove button empties the group instead of growing
    // it, and pressing one by mistake is worse than pressing nothing.
    return /\badd\b|add another|add item|\+\s*add/.test(t) && !/remove|delete|clear/.test(t);
}"""

MARKER_ADD_BUTTON = "ADD_BUTTON("


# --------------------------------------------------------------------------------------------
# IS THIS ELEMENT PART OF THE FORM, OR PART OF THE FURNITURE?
#
# The page is a form on the left and the account's own results on the right, plus nav, dialogs
# and drawers. Every pass that hunts for a control has to exclude the furniture, or it finds a
# picture from a previous generation and treats it as this slot's thumbnail, or clicks the
# gallery toggle thinking it is a Browse button — both of which happened.
#
# Written out THREE times in oa_upload alone, byte-identical: the results panel is found by
# climbing from the history search box to the first ancestor big enough to be a panel, and the
# skip list is a string of selectors. Three copies of a rule is three places to fix it and one
# to forget, which is the same argument the slot boundary and the visibility test were gathered
# on — and those two are in this file for exactly that reason.
_SKIP_SEL = ("nav,header,[class*=\"navbar\"],[role=\"navigation\"],"
             "[role=\"combobox\"],[role=\"listbox\"],[role=\"dialog\"],"
             "[class*=\"drawer\"],[class*=\"sidebar\"],aside")

_FURNITURE_BODY = r"""(el) => {
    if (!el) return true;
    if (el.closest('__SKIP__')) return true;
    // The results panel: found by climbing from the history search box to the first ancestor
    // tall enough to be a panel and narrower than most of the window.
    const rs = document.querySelector('input[placeholder*="Search prompts"]');
    if (!rs) return false;
    let p = rs.parentElement;
    for (let i = 0; i < 12 && p && p !== document.body; i++) {
        const r = p.getBoundingClientRect();
        if (r.height > 400 && r.width < window.innerWidth * 0.75) return p.contains(el);
        p = p.parentElement;
    }
    return false;
}"""

MARKER_FURNITURE = "IS_FURNITURE("


# --------------------------------------------------------------------------------------------
# WHICH WORDS MEAN WHICH KIND OF FILE
#
# The same story as the predicate above, found while proving this module's own tests: the keyword
# table was pasted into FIVE scripts and all five had DRIFTED. They disagreed about real formats:
#
#   .heic   an image to one script, unknown to three
#   .avi    a video to one, unknown to three
#   .mkv    a video to one, unknown to three
#   .aac    audio to one, unknown to four
#
# So the same slot could be classified one way by the detector and another way by the pass that
# clears wrong files out of it — which is not a tidiness problem, it is two parts of the upload
# path disagreeing about what they are looking at.
#
# FORMATS are facts about files and are shared. Everything below is a real extension plus the
# media word itself, which appears in `accept` values like "image/*".
MEDIA_FORMATS = {
    "image": ['jpg', 'jpeg', 'png', 'gif', 'webp', 'avif', 'bmp', 'heic', 'image'],
    "video": ['mp4', 'mov', 'webm', 'm4v', 'avi', 'mkv', 'quicktime', 'video'],
    "audio": ['mp3', 'wav', 'ogg', 'm4a', 'flac', 'aiff', 'aac', 'audio'],
}

# PROSE WORDS are not. These match a slot's human-readable description — "reference voice",
# "source footage" — and only the scripts that read descriptions want them. A script matching a
# machine-written `accept` attribute must not, or "a still image of the speaker" turns an audio
# slot into an image one. Keeping the two apart is the reason unifying the tables is safe.
MEDIA_WORDS = {
    "image": [],
    "video": ['clip', 'footage'],
    "audio": ['speech', 'voice'],
}

MARKER_KW = "MEDIA_KW"                # formats only
MARKER_KW_WORDS = "MEDIA_KW_WORDS"    # formats plus the prose words


# --------------------------------------------------------------------------------------------
# WHAT KIND OF FILE DOES THIS SLOT WANT — the question the whole upload path turns on.
#
# There were TWO answers to it in the same module, and they disagreed. The floor every file
# lands on read a slot's `accept` attribute against the format table above and said "slot#0
# accepts image". The pass that CHOSE that slot compared the same attribute to the bare word
# "audio" — and on this site an accept attribute is always an extension list (".mp3,.wav,.ogg")
# and never a media type, so that comparison can never match for any type at all. Its strongest
# and only machine-written signal was dead, so every choice fell through to reading prose.
#
# The cost, measured on the run of 20 August: twenty-nine uploads across fifteen models handed
# an audio file to an image slot. The floor caught each one and substituted a picture, the
# caller printed "local upload verified", and the audio the model REQUIRED was never uploaded at
# all. Four of that run's failures were this: two Kling AI Avatar models told "We're unable to
# process this audio. Please upload as an MP3 or WAV file", about a picture.
#
# So there is one rule now, and both ends of the upload use it.
#
# ORDER: video, audio, image — a generic word like "image" must not win a slot whose formats are
# clearly mp4 or mp3.
#
# TOKENS, NOT SUBSTRINGS. `.avif` is an image and contains "avi", which is a video; matching by
# substring classified an AVIF-accepting slot as video. Extensions are compared whole.
_SLOT_TYPE_BODY = (
    "(inp)=>{"
    "if(!inp)return null;"
    "const KW=" + "__KW__" + ";"
    "const T=(s)=>((s||'').toLowerCase().match(/[a-z0-9]+/g)||[]);"
    "const hit=(t,s)=>T(s).some(w=>KW[t].includes(w));"
    # 1) THE ACCEPT ATTRIBUTE, which the site writes for the machine and is never prose.
    "const acc=inp.getAttribute('accept')||'';"
    "for(const t of ['video','audio','image'])if(hit(t,acc))return t;"
    # 2) FAILING THAT, the slot's OWN words — its "Supported Formats" line or its "<type> File"
    #    heading — bounded by the slot boundary so a sibling's label cannot answer for it.
    "let el=inp.parentElement,txt='';"
    "for(let d=0;d<6&&el;d++){"
    "if(" + "__STOP__" + "(el))break;"
    "const raw=el.textContent||'';"
    "const m=raw.match(/supported formats?:\\s*([^.]*)/i)"
    "||raw.match(/\\b(image|video|audio)\\s*files?\\b/i);"
    "if(m){txt=(m[1]||'').toLowerCase();break;}"
    "el=el.parentElement;}"
    "for(const t of ['video','audio','image'])if(hit(t,txt))return t;"
    # 3) NO SIGNAL AT ALL is its own answer, and not the same as a wrong one: an untyped slot
    #    may take any file, which is what keeps a mis-typed model (Nemotron ASR) working.
    "return null;}"
)

MARKER_SLOT_TYPE = "SLOT_TYPE("


def _kw_js(with_words):
    parts = []
    for kind in ("image", "video", "audio"):
        words = MEDIA_FORMATS[kind] + (MEDIA_WORDS[kind] if with_words else [])
        parts.append(kind + ": [" + ",".join("'" + w + "'" for w in words) + "]")
    return "{" + ", ".join(parts) + "}"


def _slot_type_js():
    """The per-slot type rule, with its two dependencies filled in.

    Self-installing on `window` like the other two, so a script that asks about every slot on a
    form defines the function once.
    """
    body = (_SLOT_TYPE_BODY.replace("__KW__", _kw_js(False))
                           .replace("__STOP__", SLOT_STOP_JS))
    return "(window.__otoySlotType||(window.__otoySlotType=" + body + "))"


def _furniture_js():
    """The one "is this page furniture rather than the form" rule, with its skip list filled in."""
    return ("(window.__otoyFurniture||(window.__otoyFurniture="
            + _FURNITURE_BODY.replace("__SKIP__", _SKIP_SEL) + "))")


def _add_button_js():
    """The one "is this the button that adds a row" rule, with the visibility test filled in."""
    body = _ADD_BUTTON_BODY.replace("@@VIS@@(", VISIBLE_JS + "(")
    return "(window.__otoyAddButton||(window.__otoyAddButton=" + body + "))"


def _holds_weights_js():
    """The model-weights predicate, cached on window like the rest — see _HOLDS_WEIGHTS_BODY."""
    return ("(window.__otoyHoldsWeights||(window.__otoyHoldsWeights="
            + _HOLDS_WEIGHTS_BODY + "))")


def _names_field_js():
    """The one "is this the box headed <label>" rule, with FIELD_NAME filled in.

    Expanded FIRST in with_slot_stop, because its own body writes FIELD_NAME and would
    otherwise be eaten by that marker's replacement before it is installed.
    """
    body = _NAMES_FIELD_BODY.replace(
        "@@NAME@@", FIELD_NAME_JS.replace("@@VIS@@(", VISIBLE_JS + "("))
    return "(window.__otoyNamesField||(window.__otoyNamesField=" + body + "))"


# CACHED (B24, 2026-09-10). Every input is a module constant, so the expansion of one program is
# the same string every time - yet the 52 KB randomize program was re-expanded on every Create
# attempt and ~190 smaller programs on every fill. Bounded, not unbounded: ten call sites
# interpolate a label or a value into their program and would otherwise grow the cache all run.
# The wrapping itself stays exactly where it was (A9: wrap where the program is defined).
@functools.lru_cache(maxsize=256)
def with_slot_stop(js):
    """Expand this module's markers in a script.

    `NAMES_FIELD(` is this box the one the site heads <label>? — see _NAMES_FIELD_BODY

    `HOLDS_WEIGHTS(` is this box a model-weights path rather than a media URL
    `SLOT_STOP(`     the slot-boundary predicate
    `SLOT_TYPE(`     what kind of file one slot accepts: 'image'|'video'|'audio'|null
    `HAS_FILE(`      does this file input already hold a file (a POSITIVE signal only)
    `FIELD_NAME(`    what a box is really called — the field name, not its "Item #2" row heading
    `MEDIA_KW`       the shared format table, as a JS object literal
    `MEDIA_KW_WORDS` the same plus the prose words, for scripts reading slot descriptions

    Textual and deliberately dumb — it runs on a string literal in our own source, never on
    anything a page supplied. The longer marker is expanded first so it is not eaten by the
    shorter one."""
    return (js.replace(MARKER_FURNITURE, _furniture_js() + "(")
              .replace(MARKER_HOLDS_WEIGHTS, _holds_weights_js() + "(")
              .replace(MARKER_ADD_BUTTON, _add_button_js() + "(")
              .replace(MARKER_NAMES_FIELD, _names_field_js() + "(")
              .replace(MARKER_SLOT_TYPE, _slot_type_js() + "(")
              .replace(MARKER_KW_WORDS, _kw_js(True))
              .replace(MARKER_KW, _kw_js(False))
              .replace(MARKER_VIS_DECL, "const vis = " + VISIBLE_JS + ";")
              .replace(MARKER_HAS_FILE, HAS_FILE_JS + "(")
              .replace(MARKER_FIELD_NAME,
                       FIELD_NAME_JS.replace("@@VIS@@(", VISIBLE_JS + "(") + "(")
              .replace(MARKER_VIS, VISIBLE_JS + "(")
              .replace(MARKER, SLOT_STOP_JS + "("))


# WHICH FIELD EACH "Browse Uploaded Files" BUTTON BELONGS TO.
#
# Lives here rather than in the picker because it is the same question the slot scan asks —
# what is this slot called — and the answer has to be the same one. The sibling-bleed rule is
# the picker's own, learned live on 2026-07-10: once the box being climbed holds two file
# inputs, the first match may belong to a NEIGHBOURING button, so it claims nothing at all.
BROWSE_BUTTON_FIELD_NAMES_JS = """() => {
    VIS_DECL
    const btns = Array.from(document.querySelectorAll('button'))
        .filter(b => vis(b) && b.textContent.includes('Browse Uploaded Files'));
    return btns.map(b => {
        let box = b.parentElement;
        for (let k = 0; k < 8 && box; k++) {
            const fis = box.querySelectorAll('input[type=file]');
            if (fis.length > 1) break;
            if (fis.length === 1) return FIELD_NAME(fis[0]);
            box = box.parentElement;
        }
        return '';
    });
}"""


# TYPING A VALUE INTO A REACT-CONTROLLED BOX.
#
# React tracks the last value it set and ignores an assignment it did not make, so a plain
# `el.value = x` is discarded on the next render — the value has to go through the prototype's
# own setter and be announced with input+change. Written out three times in oa_platform_picks,
# identically but for whitespace, which is three places for the next correction to miss two of.
#
# Expects `target` (the element) and `url` (the value) to be in scope; returns what stuck.
REACT_SET_VALUE_JS = """
            const proto = target.tagName === 'TEXTAREA'
                ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
            const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
            target.focus();
            setter.call(target, url);
            target.dispatchEvent(new Event('input', {bubbles: true}));
            target.dispatchEvent(new Event('change', {bubbles: true}));
            target.blur();
            return target.value;"""

# WHETHER A FILE SLOT TAKES AN IMAGE, read from its accept attribute: no attribute means anything
# goes, an image type says yes, an audio or video type says no. This was written out identically
# in the frame-pair filler, the mask filler and the garment/person/product filler (E19); one copy,
# spliced the way the panel finder is. SLOT_TYPE above is the stronger test - it reads the slot's
# own words as well, and its comment records the 29 mis-typed uploads that earned it - and moving
# these three onto it would change which slots they consider, so that waits for a live run.
ACCEPTS_IMAGE_JS = """
            const acceptsImage = inp => {
                const acc = (inp.getAttribute('accept') || '').toLowerCase();
                if (!acc) return true;
                if (/jpg|jpeg|png|gif|webp|image|avif|bmp/.test(acc)) return true;
                if (/mp3|wav|ogg|m4a|flac|aiff|audio|mp4|mov|webm|video/.test(acc)) return false;
                return true;
            };
"""



# THE SLOT'S OWN CONTAINER, climbed from its <input> and stopping before a box shared with a
# neighbour. `SLOT_STOP` is the boundary rule itself; this is the loop every caller wrote
# around it — twice in oa_upload alone, where a preview read one slot too wide is exactly the
# sibling bleed the boundary exists to prevent. Leaves `scope` in scope.
SLOT_SCOPE_JS = """
                let el = inp.parentElement, scope = el;
                for (let d = 0; d < 8 && el; d++) {
                    if (SLOT_STOP(el)) break;
                    scope = el; el = el.parentElement;
                }"""
