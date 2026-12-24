"""Setting one control on the form.

The small, sharp-edged operations every model needs: clicking a button by its visible text,
typing into the prompt box, choosing a style, moving a slider, picking an option out of a
dropdown or a button group.

They look trivial and are not. This site builds its controls out of divs rather than real form
elements, so a slider is not an <input> and a dropdown is not a <select> — each of these had to
learn how the real widget behaves, and each carries the specific workaround that made it stick.

A leaf: it needs nothing from the engine, which is what lets the per-model handlers above it
move next.
"""
import json as _json
import os as _os
import random
import re
import re as _re_btn

import claude_help as _chp
from oa_slot_boundary import with_slot_stop
from oa_current_model import RUN
from oa_learning import remember_for_this_session
from oa_model_knowledge import (_load_model_schemas,
    fields_that_must_reference_something_real, the_image_and_prompt_must_be_one_pair,
    the_pair_the_site_publishes)
from oa_text_banks import (
    PROMPTS_A2A, PROMPTS_I23D, PROMPTS_I2I, PROMPTS_I2V, PROMPTS_T2A,
    PROMPTS_T2I, PROMPTS_T2V, PROMPTS_V2V, STYLES,
)
import environment_config as _env_cfg


def _remember_choice(field, value):
    """Record which option we picked for one choice field on the current model.

    Diagnostics only, so it can never change what a run does — the same standing as RUN.step.
    Its worth is entirely in what a FAILURE can then say: "the feature you're trying to use
    isn't supported yet" is unactionable, and "Effect Scene = squish was refused" is a bug
    report. Kling Video v1 [Standard] Effects and v1.5 [Pro] Effects each spent three attempts
    on the first sentence.
    """
    try:
        if field and value:
            RUN.enum_choices[str(field)] = str(value)
    except Exception:
        pass


def _step(name):
    """Mark the step now in progress (see _install_submit_recorder's 'our_step')."""
    RUN.step = name


# ─────────────────────────────────────────────
# RANDOMIZATION HELPERS
# ─────────────────────────────────────────────
def rand_style():
    return random.choice(STYLES)


_BANKS_BY_TYPE = {
    'T2I':  PROMPTS_T2I,
    'I2I':  PROMPTS_I2I,
    'T2V':  PROMPTS_T2V,
    'I2V':  PROMPTS_I2V,
    'V2V':  PROMPTS_V2V,
    'I23D': PROMPTS_I23D,
    'T2A':  PROMPTS_T2A,
    'A2A':  PROMPTS_A2A,
}

# CLAUDE'S PROMPT POOL — fresh prompts per category, generated post-run when connected
# ("I want it to be as capable and as intelligent as it can be", 2026-08-23). The built-in
# banks are the FLOOR, never removed: a machine with no Claude runs on them exactly as
# before, and a machine with Claude mixes fifty-fifty, so a bad batch can never starve the
# prompts entirely. Written by refresh_prompt_pool (called by the engine with its own asker,
# so this module stays Claude-free); read here.
_PROMPT_POOL_FILE = _os.path.join(
    _os.environ.get("OTOY_BASE_DIR") or _os.path.dirname(_os.path.abspath(__file__)),
    "claude_prompt_pool.json")
_PROMPT_POOL_STALE_S = 7 * 24 * 3600
# See refresh_prompt_pool: this runs behind every finished run, so it must never be the reason
# a report is late. claude_help's own default is 180s, which is right for a self-heal the run is
# waiting on and wrong for prompts the NEXT run will use.
_PROMPT_POOL_TIMEOUT_S = 40
_PROMPT_POOL_CACHE = None
_POOL_USED_THIS_RUN = set()


def _prompt_pool():
    global _PROMPT_POOL_CACHE
    if _PROMPT_POOL_CACHE is None:
        try:
            with open(_PROMPT_POOL_FILE, encoding="utf-8") as f:
                v = _json.load(f)
            _PROMPT_POOL_CACHE = v if isinstance(v, dict) else {}
        except Exception:
            _PROMPT_POOL_CACHE = {}
    return _PROMPT_POOL_CACHE


def rand_prompt(max_chars=1000):
    bank = _BANKS_BY_TYPE.get(RUN.model_type, PROMPTS_T2I)
    extra = (_prompt_pool().get(RUN.model_type) or {}).get("prompts") or []
    fresh = [p for p in extra if isinstance(p, str) and 20 <= len(p) <= 600
             and p not in _POOL_USED_THIS_RUN]
    if fresh and random.random() < 0.5:
        pick = random.choice(fresh)
        _POOL_USED_THIS_RUN.add(pick)     # variety within the run too, not just across banks
        return pick[:max_chars]
    return random.choice(bank)[:max_chars]


def refresh_prompt_pool(ask):
    """Ask Claude for fresh prompts for the stalest categories. Post-run only; never raises.

    One ask covers up to three categories; a category is refreshed when its batch is older
    than a week or thinner than 15 prompts. A machine that cannot ask simply keeps the
    current pool (or none) — the banks carry it either way.

    AND IT WAITS A LOT LESS THAN THE DEFAULT. This is called from
    _end_the_run_even_if_it_crashed, the path that runs after EVERY run, and it inherited
    claude_help's 180-second timeout — so a machine where the command does not answer held the
    run's own report for three minutes to prepare prompts for a FUTURE run. Measured at 195s in
    exactly that state, which is also why the suite covering crash reporting kept overrunning.
    A nicety that delays the finding it is standing behind has its priorities backwards; 40
    seconds is plenty when the command is healthy, and the pool simply keeps what it has when
    it is not."""
    if not callable(ask):
        return
    try:
        import time as _t
        pool = dict(_prompt_pool())
        stale = [k for k in _BANKS_BY_TYPE
                 if _t.time() - ((pool.get(k) or {}).get("made_at") or 0) > _PROMPT_POOL_STALE_S
                 or len((pool.get(k) or {}).get("prompts") or []) < 15][:3]
        if not stale:
            return
        want = {"T2I": "text-to-image", "I2I": "image editing", "T2V": "text-to-video",
                "I2V": "animating a still image", "V2V": "video-to-video",
                "I23D": "a single object for 3D reconstruction", "T2A": "text-to-audio/music",
                "A2A": "audio-to-audio"}
        question = (
            "Write fresh generation prompts for an automated QA tool that exercises AI media "
            "models like a customer. For EACH category below give 15 varied, vivid, "
            "self-contained prompts (one sentence each, 15-40 words, no numbering):\n"
            + "\n".join(f"- {k}: {want.get(k, k)}" for k in stale)
            + '\n\nAnswer with ONLY JSON: {"<category key>": ["prompt", ...], ...} '
              "using exactly the category keys given.")
        # A SHORT LEASH — see the docstring. Asked WITH a timeout where the caller accepts one,
        # and the ordinary way where it does not: the suites hand this a plain lambda, and a
        # keyword it cannot take must not stop the pool refreshing at all.
        try:
            answer = ask(question, timeout=_PROMPT_POOL_TIMEOUT_S)
        except TypeError:
            answer = ask(question)
        if not answer:
            return
        got = _chp.parse_one_json_object(answer) or {}
        import time as _t2
        wrote = []
        for k in stale:
            ps = [str(p).strip() for p in (got.get(k) or []) if isinstance(p, str)]
            ps = [p for p in ps if 20 <= len(p) <= 600][:30]
            if len(ps) >= 8:
                pool[k] = {"prompts": ps, "made_at": _t2.time()}
                wrote.append(f"{k} x{len(ps)}")
        if wrote:
            _env_cfg.atomic_write_json(_PROMPT_POOL_FILE, pool, indent=1)
            global _PROMPT_POOL_CACHE
            _PROMPT_POOL_CACHE = pool
            print("  prompt pool refreshed by Claude: " + ", ".join(wrote))
    except Exception:
        pass


def rand_choice(options):
    return random.choice(options)


# The whole of the enum setter's first DOM pass — steps 1 and 2, plus locating the
# combobox or text target for the caller to finish. Named rather than inline, per the
# rule that a function should not carry a program of this size in its body.
_ENUM_FIRST_PASS_JS = """(args) => {
    const {opts, subj} = args;
    VIS_DECL
    // Normalize separators so "F5-TTS" (as written in the error) matches the
    // control's "F5 TTS" (as rendered) — hyphen/underscore/space differences
    // are cosmetic. This was the F5 TTS "Model Type" radio-group miss.
    const norm = s => String(s).toLowerCase().replace(/[-_\\s]+/g, '');
    const allow = new Set(opts.map(norm));
    // NEVER AS FAR AS <body>. This climbed five ancestors unconditionally, and on any form
    // short enough for five levels to reach the body it collected the text of EVERY field —
    // so "does this control sit near the word 'tile stride'" was true of every control on
    // the page, including SEED, the one numeric input that always carries a value. A message
    // naming one field could therefore rewrite another. Same mistake, and the same fix, as
    // the settings sweep's own label lookup.
    const near = el => { let p=el, t=''; for(let i=0;i<5&&p&&p!==document.body;i++){t+=' '+(p.textContent||''); if(p.getAttribute) t+=' '+(p.getAttribute('aria-label')||''); p=p.parentElement;} return t.toLowerCase(); };
    // BOTH SIDES LOWERCASED. `near` lowercases the page's text and `subj` arrives exactly as
    // the site wrote it — "Resolution", capital R — so this could never match a capitalised
    // field name, and the heal reported "the setter found no control" for a control sitting
    // right there. Measured on Hi3D: asked to set 'Resolution' to '1024', found nothing.
    const subjL = String(subj || '').toLowerCase();
    const matchesSubj = el => !subjL || near(el).includes(subjL);
    // 1) native <select>
    const selects = Array.from(document.querySelectorAll('select')).filter(s => vis(s) && matchesSubj(s));
    for (const s of selects) {
        const opt = Array.from(s.options).find(o => allow.has(norm(o.textContent)) || allow.has(norm(o.value)));
        if (opt) { s.value = opt.value; s.dispatchEvent(new Event('change',{bubbles:true})); return 'select:'+opt.textContent.trim(); }
    }
    // 2) button / pill / radio group — a clickable element whose OWN text IS
    //    an allowed value and which sits near the subject. Skip if its text
    //    is long (a paragraph that merely contains the token).
    const clickables = Array.from(document.querySelectorAll('button,[role=radio],[role=option],[role=tab],label'))
        .filter(b => vis(b) && matchesSubj(b));
    let btn = clickables.find(b => (b.textContent||'').trim().length <= 24
                                   && allow.has(norm(b.textContent)));
    // AND WHERE THE WORDS FIND NOTHING, THE VALUES DO. `subj` is whatever the refusal called
    // the field, and the site does not promise that matches the heading above the control.
    // Sync Lipsync v2 and v3 are refused "The sync mode you selected isn't valid. Please
    // choose from 'cut_off', 'loop', 'bounce', 'silence', or 'remap'" — five values that are
    // on the page as a pill group, under a heading discovery reads as "Model Selection". So
    // matchesSubj excluded every button and the heal reported nothing to set, three times.
    //
    // A GROUP OF SIBLINGS, NEVER A LONE BUTTON, which is what keeps this from firing on the
    // wrong control: two or more of the named values sitting side by side under one parent is
    // a choice group and essentially cannot be anything else, whereas a single button whose
    // text happens to be "loop" could be almost anything. That is the same evidence
    // values_a_partner_allows already uses to name a field the words could not.
    if (!btn) {
        const byParent = new Map();
        for (const b of document.querySelectorAll('button,[role=radio],[role=option],[role=tab],label')) {
            if (!vis(b) || (b.textContent||'').trim().length > 24) continue;
            if (!allow.has(norm(b.textContent))) continue;
            const p = b.parentElement;
            if (!p) continue;
            if (!byParent.has(p)) byParent.set(p, []);
            byParent.get(p).push(b);
        }
        for (const group of byParent.values()) {
            if (new Set(group.map(g => norm(g.textContent))).size >= 2) { btn = group[0]; break; }
        }
    }
    // A REAL POINTER, NOT A SYNTHETIC CLICK. This project has already paid for this
    // lesson twice — click_create and the "Add another" opener both drive the mouse by
    // coordinate, both with a comment saying React swallows `el.click()` on this site's
    // buttons — and the pill groups are the same kind of control. Sync Lipsync v2 and v3
    // are what it cost here: the run log reads
    //
    //     self-heal: invalid choice → set an allowed value (button:Cut off), retrying
    //
    // so the RIGHT button was found and "clicked" every time, and the site went on
    // saying "The sync mode you entered isn't valid" because the selection never moved.
    // The coordinates go back to Python, which presses them for real.
    if (btn) {
        btn.scrollIntoView({block: 'center'});
        const r = btn.getBoundingClientRect();
        if (r.width && r.height) {
            return 'button-xy:' + Math.round(r.left + r.width / 2) + ','
                   + Math.round(r.top + r.height / 2) + ':' + btn.textContent.trim();
        }
        (btn.tagName === 'BUTTON' && btn.type === 'submit' && (btn.type = 'button'), btn.click());
        return 'button:' + btn.textContent.trim();
    }
    // 3) custom combobox → mark for open+click (done from Python).
    //    ONLY real listbox comboboxes — NOT generic button[aria-expanded],
    //    which on this site matches dozens of "Show help" (aria-haspopup=
    //    "dialog") buttons scattered next to every field and would open the
    //    wrong popup.
    const combos = Array.from(document.querySelectorAll('[role="combobox"],[aria-haspopup="listbox"]'))
        .filter(c => vis(c) && matchesSubj(c)
                     && !/selected model|filter:|search|all generations|all statuses/i.test(((c.getAttribute('aria-label')||'')+' '+(c.textContent||''))));
    // OPENED THE SAME WAY THE BUTTONS ARE, and for both of the reasons written above.
    //
    // This did `combos[0].click()` — twelve lines under a comment saying React swallows
    // exactly that on this site — and never scrolled. Mirage - Avatar X (Reference) is what
    // it cost: its Avatar combobox sits at y=1313 in a 1108-pixel viewport, so it was off
    // the bottom of the screen, the scripted click did nothing, no popup opened, and the run
    // reported "could not set 'Avatar' — the setter found no control". The site then refused
    // the generation over the avatar we had never managed to choose.
    //
    // Scroll it into view first, hand the coordinates back, and let Python press them for
    // real — which is what the pill-group branch above already learned to do.
    if (combos.length) {
        combos[0].scrollIntoView({block: 'center'});
        const cr = combos[0].getBoundingClientRect();
        if (cr.width && cr.height) {
            return 'combo-xy:' + Math.round(cr.left + cr.width / 2) + ','
                   + Math.round(cr.top + cr.height / 2);
        }
        combos[0].click();
        return 'combo-open';
    }
    // 4) plain text input near subject → type the value.
    // NUMBER INPUTS COUNT, and leaving them out is why a message that named its field in
    // quotes — "The 'Tile Stride' value needs to be an even number (like 2, 4, or 6)" —
    // found the prompt box instead and typed the number into it. A field the site describes
    // by name is usually a number box precisely when the message is about a value.
    //
    // The prompt is excluded by NAME as well as by placeholder now: a textarea with no
    // placeholder is still the prompt, and typing "2" into it is a far worse outcome than
    // failing to repair anything.
    const inputs = Array.from(document.querySelectorAll(
            'input[type=text],input[type=number],input:not([type]),textarea'))
        .filter(i => vis(i) && matchesSubj(i)
                     && !/prompt/i.test((i.placeholder||'') + ' ' + (i.name||'')
                                        + ' ' + (i.id||'')))
        // A REAL FIELD BEFORE A TEXTAREA. The textarea is still allowed — some models keep a
        // secondary one that genuinely holds a value — but it is the LAST resort, because on
        // most forms the only textarea is the prompt and it is not always named as one.
        .sort((a, b) => (a.tagName === 'TEXTAREA') - (b.tagName === 'TEXTAREA'));
    if (inputs.length) {
        const ti = inputs[0];
        const proto = ti.tagName==='TEXTAREA'?window.HTMLTextAreaElement.prototype:window.HTMLInputElement.prototype;
        const setter = Object.getOwnPropertyDescriptor(proto,'value').set;
        ti.focus(); setter.call(ti, opts[0]);
        ti.dispatchEvent(new Event('input',{bubbles:true})); ti.dispatchEvent(new Event('change',{bubbles:true}));
        return 'text-open:'+opts[0];
    }
    return false;
}"""


async def _set_enum_field(page, subj, opts):
    """Set a single-choice field (identified by the subject noun `subj`, e.g.
    'voice' / 'frames') to one of the allowed values in `opts`, whatever UI
    shape the site used for it. Tries, in order:
      1. native <select>            → set .value + change
      2. button/pill group          → click the button whose text IS an allowed
                                       value (e.g. an "81" / "85" toggle pair)
      3. custom [role=combobox]      → click to open, then click the matching
                                       [role=option] / li
      4. plain text input           → type the value (and click a matching
                                       option if a dropdown opens to filter)
    Returns a short marker string on success (for logging), or False. Matching a
    control to `subj` uses the field's own + ancestor text, so an unrelated
    dropdown is never touched when we know the subject."""
    allow = [o for o in opts if o]
    if not allow:
        return False
    # Step 1-2 + locating the combobox/text target: one DOM pass.
    outcome = await page.evaluate(with_slot_stop(_ENUM_FIRST_PASS_JS),
                                  {"opts": allow, "subj": subj})
    if not outcome:
        return False
    # THE PILL GROUP'S BUTTON, PRESSED FOR REAL. The JS found it and handed back where it
    # is; a synthetic click on one of these does nothing that React notices.
    if isinstance(outcome, str) and outcome.startswith('button-xy:'):
        try:
            _xy, _text = outcome[len('button-xy:'):].split(':', 1)
            _x, _y = (float(v) for v in _xy.split(','))
            await page.mouse.click(_x, _y)
            await page.wait_for_timeout(200)
            return 'button:' + _text
        except Exception as _e:
            print(f"    enum: could not press the '{subj}' button ({str(_e)[:60]})")
            return False
    # THE COMBOBOX, PRESSED FOR REAL — see the note beside 'combo-xy' in the JS. The pass
    # above scrolled it into view and handed back where it landed; a scripted click on one of
    # these opens nothing, and a control below the fold cannot be clicked at all.
    if isinstance(outcome, str) and outcome.startswith('combo-xy:'):
        try:
            _cx, _cy = (float(v) for v in outcome[len('combo-xy:'):].split(','))
            await page.mouse.click(_cx, _cy)
            await page.wait_for_timeout(250)
            outcome = 'combo-open'
        except Exception as _e:
            print(f"    enum: could not open the '{subj}' dropdown ({str(_e)[:60]})")
            return False
    # For the combobox / text-filter paths, an options popup should now be open —
    # click the matching option.
    if isinstance(outcome, str) and (outcome == 'combo-open' or outcome.startswith('text-open')):
        await page.wait_for_timeout(300)
        clicked = await page.evaluate(with_slot_stop("""(opts) => {
            const norm = s => String(s).toLowerCase().replace(/[-_\\s]+/g, '');
            const allow = new Set(opts.map(norm));
            const opt = Array.from(document.querySelectorAll('[role="option"],li,[role="menuitem"],button'))
                .find(o => VISIBLE(o) && (o.textContent||'').trim().length <= 40
                           && allow.has(norm(o.textContent)));
            if (opt) { (opt.tagName === 'BUTTON' && opt.type === 'submit' && (opt.type = 'button'), opt.click()); return (opt.textContent||'').trim(); }
            return false;
        }"""), allow)
        await page.wait_for_timeout(150)
        if clicked:
            return f"{outcome.split(':')[0]}:{clicked}"
        # combo-open with no clickable option = we couldn't commit a value; the
        # text-open path at least left the typed value in place.
        return outcome if outcome.startswith('text-open') else False
    return outcome


_BTN_GROUPS = [
    _re_btn.compile(r"^(Auto|Landscape\d+:\d+|Portrait\d+:\d+|Square\d+:\d+|Widescreen|Vertical)$"),
    _re_btn.compile(r"^\d{3,4}p$"),                         # resolutions: 480p 720p 1080p
    _re_btn.compile(r"^\d+s$"),                             # durations: 5s 10s 15s
    _re_btn.compile(r"^(Jpeg|Png|Webp|Mp4|Mov|Jpg)$", _re_btn.I),  # file formats
    _re_btn.compile(r"^(Low|Medium|High)$", _re_btn.I),     # quality
    _re_btn.compile(r"^V\d+$"),                             # version: V1 V2 V3
    _re_btn.compile(r"^(Glb|Usdz|Fbx|Obj|Stl)$", _re_btn.I),  # 3D formats
    _re_btn.compile(r"^(PBR|Shaded|All)$"),                 # 3D render modes
    _re_btn.compile(r"^[1-4]$"),                            # image count buttons
    _re_btn.compile(r"^(On|Off)$", _re_btn.I),             # toggle pairs
    _re_btn.compile(r"^(Customize|Intelligent)$", _re_btn.I),  # Kling mode group
]


# Account / credits / notifications / nav UI — the tool must NEVER click or hover
# these. The scan sometimes mis-captures the credits pill + account avatar as a
# "button group" (label 'ImageVideo3DAudio', aria 'Signed in as …', '…credits
# available. Click to purchase more.'), and clicking it opens the account menu
# that overlaps and blocks the Create button (user-reported: menu constantly
# popping up over Create). Matched against a control's label/options/aria/text.
_ACCOUNT_UI_RE = re.compile(
    r'signed in|sign\s*out|credits?\s*(?:available|remaining|left)|click to purchase|purchase more|'
    r'notifications?|account settings|open account|@[\w.+-]+\.\w{2,}',
    re.I)


def _is_account_ui(*parts) -> bool:
    """True if any provided label/aria/text fragment looks like account/credits/
    notifications/nav UI that must never be interacted with."""
    blob = ' '.join(str(p) for p in parts if p)
    return bool(_ACCOUNT_UI_RE.search(blob))


# ─────────────────────────────────────────────
# SHARED HELPERS
# ─────────────────────────────────────────────
def _style_must_name_a_saved_one():
    """True when this model's style field has to name a style already on the account.

    Read through platform_name first — the schema is keyed by the name the SITE shows, and our
    catalogue name carries a [V2V]/[I2V] suffix it never displays."""
    try:
        name = RUN.platform_name or RUN.model_name
        return any('style' in f.lower()
                   for f in fields_that_must_reference_something_real(name))
    except Exception:
        return False


async def _forget_any_remembered_style(page):
    """Delete any stored style this browser is carrying. Returns what it removed, or [].

    The site remembers picker selections in localStorage — established for the model selector,
    whose stuck choice survives a same-URL reload and made twenty-four models run as the model
    before them. A style remembered the same way is submitted as `style_id` while the form's
    own box reads empty, which is exactly the state a census found and could not explain.

    BY NAME, AND NOTHING THAT COULD BE A SIGN-IN, the same rule the model selector's clear
    follows: clearing storage wholesale would log the browser out mid-run.
    """
    try:
        return await page.evaluate("""() => {
            const gone = [];
            for (const store of [localStorage, sessionStorage]) {
                const keys = [];
                for (let i = 0; i < store.length; i++) keys.push(store.key(i));
                for (const k of keys) {
                    if (!k || !/style/i.test(k)) continue;
                    if (/auth|token|session|cred|user|account|sign|login/i.test(k)) continue;
                    gone.push(k + '=' + String(store.getItem(k) || '').slice(0, 40));
                    try { store.removeItem(k); } catch (e) {}
                }
            }
            return gone;
        }""")
    except Exception:
        return []


# WHAT THE SITE CALLS "NO STYLE" IS THE SITE'S TO DECIDE, and on 2026-09-09 it changed its mind.
#
# Dev renamed the first entry from "Auto" to "None" when the picker became a dropdown, and
# beta-prod and prod have not had that change yet. So the word is environment-dependent, three
# places hard-coded it, and every one of them fails SILENTLY when it is wrong: _set_the_style_to
# matches on the option's text, finds nothing called "Auto", and returns False. The request then
# carries the site's own default — styleId "auto" — which looks in the API exactly like a
# successful choice. That is what makes it worth a named rule rather than a string.
_MEANS_NO_STYLE = re.compile(r"^\s*(none|auto)\s*$", re.I)

# ASK FOR "no style" BY MEANING, NOT BY NAME. A caller that says select_style(page, 'Auto') is
# asserting what the site calls it, which is the mistake this exists to remove — the avatar
# repair did exactly that and went quiet the day dev renamed the option.
NO_STYLE = "\x00otoy-no-style"


def the_option_that_means_no_style(offered):
    """The site's OWN spelling of the no-style option, from a list it just showed us.

    Returns None when the list holds no such entry, which is a real answer: a picker with no
    "none" cannot be reset by choosing one, and the caller has to say so rather than press
    something arbitrary."""
    for name in (offered or []):
        leaf = (str(name).strip().splitlines() or [""])[-1].strip()
        if _MEANS_NO_STYLE.match(leaf):
            return name
    return None


async def _open_the_style_picker(page):
    """Open the style control and wait for its rows. False when there is no picker.

    THE ONLY PLACE THAT OPENS IT. There were three — choose a style, list what the account has,
    and read what the site offers — six identical steps written out each time, and the risk is
    always the same one: a popup left open covers the page and the next thing clicked is Create.
    Closing is the caller's job through _close_the_style_picker, in a finally.

    BOTH SHAPES, because the site has one of each: dev turned the lightbox into a dropdown on
    2026-09-09 and the other two environments still show the lightbox. A radio and a listbox
    option are the same thing here — a row with a name on it.
    """
    try:
        if not await page.evaluate(
                """() => !!document.querySelector('button[aria-label*="Select style"]')"""):
            return False
        await page.evaluate("""() => {
            const b = document.querySelector('button[aria-label*="Select style"]');
            if (b) { if (b.tagName === 'BUTTON' && b.type === 'submit') b.type = 'button';
                     b.click(); }
        }""")
        await page.wait_for_selector(
            '[role="radio"]:visible, [role="option"]:visible', timeout=2000)
        return True
    except Exception:
        return False


async def _close_the_style_picker(page):
    """Escape, always, and never raise — see _open_the_style_picker."""
    try:
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(100)
    except Exception:
        pass


async def the_styles_this_site_offers(page):
    """Every style the picker is showing, verbatim, or [] when there is no picker.

    THE SITE KEEPS ITS OWN LIST AND WE KEPT TWO COPIES OF IT — oa_text_banks.STYLES to choose
    from, and oa_profiles._BTN_STYLE to keep style names out of the generic button pass. They
    had already drifted: the second still listed Photorealism and Watercolor and had never
    heard of Classic Anime, Anime Figure, Ultra Realism V2 or Landscape.

    VERBATIM for the same reason _saved_styles_on_the_account reads verbatim: the names come
    back here and go straight into _set_the_style_to, which matches on exact text. Normalising
    them once made the picker refuse every one.

    BOTH SHAPES OF PICKER, because the site has one of each right now. Dev turned the lightbox
    into a dropdown on 2026-09-09; beta-prod and prod still show the lightbox. A radio and a
    listbox option are the same thing to us — a row with a name on it — so both are read and
    neither environment needs its own code path.
    """
    try:
        if not await _open_the_style_picker(page):
            return []
        names = await page.evaluate("""() => {
            const out = [];
            for (const el of document.querySelectorAll('[role="radio"],[role="option"]')) {
                const t = (el.innerText || '').trim();
                if (t) out.push(t);
            }
            return out;
        }""")
        return list(names or [])
    except Exception:
        return []
    finally:
        await _close_the_style_picker(page)


async def _saved_styles_on_the_account(page):
    """The CUSTOM styles this account has saved, or None if there is no picker / it won't open.

    The site's built-in presets are not what these models want — they ask for "the ID of an
    existing V4 custom style", which is something a person creates and saves. Telling the two
    apart is what turns "it needs a saved style" into either a fix (pick the one we have) or a
    report (there are none, so the model cannot be exercised on this account).

    Best-effort and always closes the popup behind it, exactly as _set_the_style_to does.
    """
    try:
        # THE SAME LIST, ASKED FOR ONCE. This opened the picker and read the rows itself, which
        # was a second copy of both — and it only ever read [role="radio"], so on dev's new
        # dropdown it would have come back empty and reported "no saved style on this account"
        # about an account that has one. Verbatim names still, for the reason below.
        names = await the_styles_this_site_offers(page)
        if not names:
            return None, []
        # A preset is one of the fixed vocabulary this project already keeps; anything
        # else in the list is a style somebody saved. Compared on the LAST line, because
        # a radio's text can carry a caption above the name.
        def _leaf(t):
            return (t.strip().splitlines() or [''])[-1].strip()
        # BOTH LISTS, so "there are none" can be checked rather than believed — and returned
        # rather than parked in a module global, which the globals audit is right to refuse.
        # THE NO-STYLE ENTRY IS NOT A SAVED STYLE, and testing for the literal 'auto' stopped
        # being true on dev the day it was renamed to 'None' — at which point "None" would have
        # been offered to a Recraft model as a custom style somebody had saved.
        _no_style = the_option_that_means_no_style(names or [])
        return ([n for n in (names or [])
                 if n != _no_style and _leaf(n) not in STYLES],
                list(names or []))
    except Exception:
        return None, []
    finally:
        # Belt and braces: the reader closes behind itself, and so does this.
        await _close_the_style_picker(page)


async def _what_the_style_picker_shows(page):
    """What the style control is displaying right now, or None if there is no picker.

    Asked AFTER a reset, because a reset that reports what it attempted rather than what it
    achieved is how four models failed four runs while the log said the pass had worked.
    """
    try:
        return await page.evaluate(with_slot_stop("""() => {
            VIS_DECL
            const out = {};
            const btn = document.querySelector('button[aria-label*="Select style"]');
            if (btn) out.picker = (btn.innerText || btn.getAttribute('aria-label') || '')
                .replace(/\\s+/g, ' ').trim().slice(0, 60);
            // EVERY CONTROL THE SITE CALLS A STYLE, not just the picker. The picker was reset
            // to Auto twelve times in one run and all four models still failed on "The style
            // identifier you provided is not valid" — so the value the site received was not
            // coming from the picker at all, and nothing was looking anywhere else.
            for (const el of document.querySelectorAll('input,textarea,select,[role=combobox]')) {
                if (!vis(el) || el.type === 'file') continue;
                const name = (FIELD_NAME(el) || '').trim();
                if (!/style/i.test(name)) continue;
                out[name.slice(0, 40)] = String(el.value === undefined ? '' : el.value).slice(0, 60);
            }
            return Object.keys(out).length ? out : null;
        }"""))
    except Exception:
        return None


async def _set_the_style_to(page, style):
    """Drive the style popup to one named style. True only if that style was really clicked.

    ONE COPY, TWO CALLERS, and it exists because they must not drift: the fill pass chooses a
    style, and the pass that has to UNDO an inherited one chooses 'Auto'. Those are the same
    six steps against the same popup, and when only the choosing half existed the undoing half
    could not be written at all.
    """
    # Most models have no style picker at all; opening is what tells us, and it is the one
    # place that knows how (see _open_the_style_picker).
    if not await _open_the_style_picker(page):
        return False

    # Click the matching style option
    picked = await page.evaluate(f"""() => {{
        const style = {repr(style)};
        const items = Array.from(document.querySelectorAll(
            '[role="radio"], [role="option"], button'));
        const match = items.find(el => {{
            const txt = (el.innerText || '').trim();
            return txt === style || txt.endsWith('\\n' + style);
        }});
        if (match) {{ (match.tagName === 'BUTTON' && match.type === 'submit' && (match.type = 'button'), match.click()); return true; }}
        return false;
    }}""")
    await page.wait_for_timeout(100)

    # Always close the popup, or it covers the page and the next click is Create.
    await _close_the_style_picker(page)
    return bool(picked)


async def select_style(page, style=None):
    """Click the style picker and select a style — a random one, or a named one.

    RETURNS WHETHER IT ACTUALLY SET ONE. This returned nothing at all, which was fine while the
    only caller was the fill pass and did not care. A repair does care: the healing pass sets the
    style back to Auto when an avatar refuses one, and has to know whether that happened before
    it tells the run to press Create again. A repair that reports a success it did not achieve is
    worse than none, because the retry then fails the same way and the cause is filed as fixed.
    """
    try:
        # NOT WHERE THE STYLE IS A SAVED ONE OF YOURS. The picker writes a preset SLUG into
        # style_id — the site's own record of four Recraft v4 submissions reads
        #
        #     style_id: "classic-anime" / "movie-animation" / "cyberpunk" / "vintage"
        #
        # and those models want a 36-character UUID naming a custom style on the account:
        # "The style ID you entered isn't valid." Three fixes aimed at the form fill could
        # never have worked, because the value was never typed into the form — the picker put
        # it there, and the form does not even show a Style ID box on those models.
        #
        # Asked of the schema rather than the model name, so any future model whose style field
        # is an existing-thing reference is covered without being listed anywhere.
        # SKIPPING IS NOT THE SAME AS CLEARING, and that difference is the whole bug. Every
        # model of a kind shares one page, so the style the PREVIOUS model picked is still
        # selected when this one arrives. Declining to choose leaves that slug sitting in
        # style_id, and the site refuses it exactly as if we had typed it:
        #
        #     "The style ID you provided is not in the correct format..." (Recraft v4 (Style))
        #     "The style ID you provided is invalid..."                   (three more)
        #
        # four failures a run, four runs running. The neighbouring clearing pass cannot reach
        # it either — it empties text boxes, and these models show no Style ID box at all; the
        # picker writes the value. So the picker is what has to take it back, by choosing the
        # one preset that means "none": Auto.
        if _style_must_name_a_saved_one():
            # LEAVE THE PICKER ALONE. This used to force it to 'Auto', on the reasoning that a
            # style inherited from the previous model on the same page had to be taken back.
            # The reasoning was right and the cure was not: with the Style ID box provably
            # EMPTY and Style Match empty, the only style value in play was the Auto we had
            # just chosen, and the site kept answering "The style identifier you provided is
            # not valid". So Auto is not "no style" to this model — it is a style, and not one
            # saved on the account.
            #
            # The owner settled it from their own manual attempt: "to get these to work you
            # just need to avoid filling in the Style ID field." Avoiding it means not choosing
            # a style either. The form Reset that runs before every model is what clears an
            # inherited one, and the census below reports what the picker actually holds so a
            # leftover cannot go unnoticed the way this did.
            # WHAT THE ACCOUNT ACTUALLY OFFERS decides this, and asking was the step that had
            # been missing through four runs of failures.
            #
            # The history is worth keeping because two plausible cures were both wrong. First
            # the picker was forced to 'Auto' to shake off a style inherited from the previous
            # model on the same shared page — and Auto turned out to BE a style as far as this
            # model is concerned, so the site kept answering "The style identifier you provided
            # is not valid". Then the picker was left alone entirely, on the owner's own
            # reading of it ("to get these to work you just need to avoid filling in the Style
            # ID field") — and with the Style ID box provably empty, Style Match empty and
            # nothing chosen, the site refused exactly as before.
            #
            # Neither could have worked, because the field is not optional in practice: it
            # wants "the ID of an existing V4 custom style", and nothing had ever asked
            # whether one exists. Choosing a real saved style is the only thing that can
            # satisfy it WHEN ONE IS WANTED. But it is optional, and the owner proved that
            # by hand: four successful Recraft style generations with the Style ID box empty,
            # screenshotted. So an empty box is a correct submission, not a doomed one, and
            # the earlier claim here that these models "cannot be exercised" was wrong.
            #
            # What actually broke them was a THIRD writer nobody had told about the rule —
            # see _apply_smart_text_values, which runs last and overrode every other pass.
            # FIRST, FORGET ANY STYLE THIS BROWSER IS STILL HOLDING.
            #
            # The owner has said twice that these models pass by hand with Style ID left empty,
            # and a census proved our Style ID box IS empty — so the value the site refuses is
            # not coming from the form. It is coming from this browser: the site keeps picker
            # selections in localStorage (proved for the MODEL selector, whose stuck selection
            # "survives a same-URL reload" and cost twenty-four models a run), and our profile
            # has been accumulating for weeks while a person's has not. That is precisely the
            # difference between their manual attempt and ours, and nothing had ever cleared a
            # style key.
            #
            # By name, and never anything that could be a sign-in — the same rule the model
            # selector's clear already follows.
            _forgot = await _forget_any_remembered_style(page)
            if _forgot:
                print("  style picker: this browser was still holding %s — cleared, because a "
                      "remembered style is submitted even when the box reads empty" % (_forgot,))
            _saved, _offered = await _saved_styles_on_the_account(page)
            if _saved:
                _want = random.choice(_saved)
                if await _set_the_style_to(page, _want):
                    print("  style picker: this model needs a style saved on the account, and "
                          "there is one — chose %r" % _want)
                    return True
                print("  style picker: the account has %r but the picker would not take it"
                      % _want)
                return False
            _left = await _what_the_style_picker_shows(page)
            print("  style picker: no saved style on this account, so none is chosen and the "
                  "Style ID box is left empty — which is how these models pass. The picker "
                  "reads %r; it offered %r" % (_left, _offered[:12]))
            return False
        # THE SITE'S OWN LIST FIRST, the hard-coded bank only when the page cannot be read.
        #
        # Two copies of the site's style vocabulary existed and had already drifted apart, and a
        # name we hold that the site does not is not a smaller problem than a missing one: it
        # matches nothing, _set_the_style_to returns False, and the submission carries the
        # site's default — which reads in the API exactly like a style we chose. That is how
        # "Auto" went on being picked after dev renamed it to "None".
        _offer = await the_styles_this_site_offers(page)
        if style is NO_STYLE:
            style = the_option_that_means_no_style(_offer)
            if not style:
                print("  style picker: this picker offers nothing meaning 'no style' — it "
                      "shows %r, so there is nothing to reset it to" % (_offer[:12],))
                return False
        elif not style:
            style = random.choice(_offer) if _offer else rand_style()
        return await _set_the_style_to(page, style)
    except Exception:
        try:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(100)
        except Exception:
            pass
        return False


async def fill_prompt(page, max_chars=1000):
    """Fill the prompt textarea with a random prompt.

    AUDIO models (Text-to-Audio / Audio-to-Audio), per user rule: generate the
    MAIN prompt via the site's own "Sample" button (NOT our generic prompt
    bank), and do it UNCONDITIONALLY — the user wants Sample clicked for the
    main prompt every time, even when the field already has text. (Earlier this
    skipped when the field was pre-filled; the user corrected that: only the
    SECONDARY fields — Target/Source Lang, etc. — must be left alone, which
    fill_secondary_textareas handles by skipping audio models entirely.)
    """
    _step("fill_prompt")
    if RUN.model_type in ('T2A', 'A2A'):
        await click_button_by_text(page, "Sample")
        await page.wait_for_timeout(250)
        # If the Sample button was absent/no-op (e.g. a mis-typed model), the
        # prompt would be left EMPTY and Create disabled — fall through to a
        # normal prompt fill rather than returning with a blank box.
        try:
            _pv = (await page.locator('textarea').first.input_value()).strip()
        except Exception:
            _pv = 'x'
        if _pv:
            print("  fill_prompt: audio model — generated main prompt via Sample button")
            return
        print("  fill_prompt: audio model — Sample produced nothing, falling back to a generated prompt")

    # 'Luma Agent - Uni1 v1 [Max]', per user rule: our own generated prompt
    # text reliably fails live ("We couldn't understand your request...") —
    # only the site's own Sample button produces a prompt this model accepts.
    # Click it a random 1-10 times (not just once) for prompt variety between
    # runs, and never fall through to rand_prompt() for this model.
    if RUN.model_name == 'Luma Agent - Uni1 v1 [Max]':
        for _ in range(random.randint(1, 10)):
            await click_button_by_text(page, "Sample")
            await page.wait_for_timeout(200)
        try:
            _pv = (await page.locator('textarea').first.input_value()).strip()
        except Exception:
            _pv = 'x'
        if _pv:
            print("  fill_prompt: 'Luma Agent - Uni1 v1 [Max]' — generated main prompt via Sample button")
            return
        print("  fill_prompt: 'Luma Agent - Uni1 v1 [Max]' — Sample produced nothing, falling back to a generated prompt")

    # SEGMENTATION-prompt models (schema-driven, not per-model): when the
    # model's own API schema describes the prompt as an auto-segmentation
    # object name ("Text prompt for auto-segmentation... (e.g., 'chair',
    # 'lamp')" — Sam 3 (3d Objects), confirmed live 2026-07-13), a full
    # art-direction sentence makes the segmenter find NOTHING ("We couldn't
    # detect any objects to mask") and the whole generation fails. Random
    # object words ('building', 'car') failed too — the general image pool
    # doesn't reliably CONTAIN those objects (confirmed live 2026-07-14, 3/3
    # attempts: "couldn't find any recognizable objects in your image"). The
    # only guaranteed prompt↔image pairing we have is 'person' + a photo
    # from the person pools — so use exactly that: fixed word 'person', and
    # register the model into _NEEDS_BODY_MODELS so every later image pick
    # this run draws from the upper-body person pool.
    prompt = None
    try:
        _schemas = await _load_model_schemas(page)
        # Schema map is keyed by platform_name, not the [TYPE]-suffixed catalog
        # name — look up by platform first, fall back to name.
        _sch = (_schemas or {}).get(RUN.platform_name) or (_schemas or {}).get(RUN.model_name) or {}
        _pspec = _sch.get('properties', {}).get('prompt') or {}
        _desc = _pspec.get('description') or ''
        if re.search(r'segment', _desc, re.I):
            # WHICH KIND OF SEGMENTER? The site says, in the description of its own image
            # field. Sam 3 (3d Body) says 'URL of the image containing humans' and works
            # with 'person'. Sam 3 (3d Objects) says 'Text prompt for auto-segmentation
            # when no masks provided (e.g., chair, lamp)' — an OBJECT segmenter, and asking
            # it for a person is asking it to find an object that is not there. It failed
            # three times in one run doing exactly that: 'We couldn't find any objects in
            # your image.'
            _img_desc = ' '.join(str((_sch.get('properties', {}).get(k) or {}).get('description', ''))
                                 for k in _sch.get('properties', {})
                                 if 'image' in k.lower())
            _wants_people = bool(re.search(r'human|person|people|body|face', _img_desc, re.I))
            if _wants_people:
                prompt = 'person'
                # remember_for_this_session, not a bare .add — load_hints() runs before
                # every Create and rebuilds that set from disk, so a bare add was
                # discarded on the next model and this fact had to be rediscovered
                # every run.
                remember_for_this_session('needs_body', RUN.model_name)
                print("  fill_prompt: segmentation model asking for HUMANS — prompt 'person'"
                      " + person-photo pool (schema-driven)")
            else:
                # Use the site's OWN example words rather than one we invented. Random object
                # words were tried before and failed 3/3, because the general pool does not
                # reliably contain them — but the site naming its examples is the closest
                # thing to an authoritative answer available, and it is what a person reading
                # the form would type.
                # THE SITE'S OWN EXAMPLE VALUE outranks the words in its description.
                #
                # The description says "(e.g., 'chair', 'lamp')", which reads like it wants a
                # bare object word. But the schema for this same field ships an `examples`
                # entry, and it is a full sentence: 'Generate a fully textured 3D model of the
                # isolated chair from the input image, capturing…'. That is the author's own
                # known-good value, which beats anything inferred from prose — including the
                # single word this code produced a moment ago.
                #
                # It also matters that the prompt is OPTIONAL here: the schema requires only
                # image_url, and the field's own note says that with no prompt 'the entire
                # image will be used'. So a wrong prompt is worse than none — it narrows the
                # segmenter to something that may not be in the picture, which is exactly the
                # "we couldn't find any objects in your image" failure, three times over.
                # AND AN EXAMPLE PROMPT DESCRIBES THE EXAMPLE PICTURE, NOT OURS.
                #
                # The reasoning three paragraphs up is right and the code did the opposite of
                # it. Sam 3 (3d Objects) publishes a matched PAIR — image_url's example is
                # `…_car.jpeg` and the prompt's default is "car" — because the two are meant to
                # travel together. We send a photograph from our own pool and then name the
                # object out of their example, so the segmenter is asked for a chair in a
                # picture that has no chair:
                #
                #   fill_prompt: using the site's own example value (…the isolated chair…)
                #   self-heal:   asked 'Prompt' for 'lamp' … then 'chair'
                #   FAIL:        "We couldn't detect any distinct objects based on your prompt"
                #
                # The field is OPTIONAL — required is ['image_url'] alone — and its own note
                # says the whole image is used when nothing is given. So blank is not a
                # concession here, it is the only value that cannot contradict the picture.
                # An example is kept only where the prompt is genuinely required, in which case
                # something has to go in and theirs is the best guess available.
                _required = set(_sch.get('required') or [])
                _ex = _pspec.get('examples')
                _ex0 = _ex[0] if isinstance(_ex, list) and _ex and isinstance(_ex[0], str) else None
                # AND BLANK WAS NOT THE ANSWER EITHER — the run above was re-run with the
                # prompt left empty and answered with the identical sentence. The field's note
                # says the whole image is used "when no masks provided", but with neither a
                # mask nor a word there is nothing for the detector to find. Both halves of
                # the pair have to come from the same place, so when the schema publishes an
                # example image as well, the example PROMPT is the half that belongs with it
                # and oa_platform_picks supplies the other.
                _mn = RUN.platform_name or RUN.model_name
                _pair_img, _pair_prompt = the_pair_the_site_publishes(_mn)
                if _pair_prompt and the_image_and_prompt_must_be_one_pair(_mn):
                    prompt = _pair_prompt
                    print(f"  fill_prompt: OBJECT segmentation model — using the site's own"
                          f" published prompt ({_pair_prompt[:40]!r}), which names what is in"
                          f" the example image being sent with it"
                          + (f" ({_pair_img.rsplit('/', 1)[-1]})" if _pair_img else ""))
                elif 'prompt' not in _required:
                    prompt = ""
                    print("  fill_prompt: OBJECT segmentation model — leaving the prompt EMPTY, "
                          "so the whole image is segmented. Any object word describes the "
                          "site's example picture rather than the one we sent.")
                elif _ex0:
                    prompt = _ex0
                    print(f"  fill_prompt: OBJECT segmentation model — using the site's own"
                          f" example value for this field ({_ex0[:60]}…)")
                else:
                    # No example shipped. The description's own words are the next best thing,
                    # and a bare object word at least matches what the tooltip asks for.
                    _egs = re.findall(r"'([a-z][a-z ]{1,20})'", _desc)
                    prompt = (_egs[0] if _egs else 'object')
                    print(f"  fill_prompt: OBJECT segmentation model — prompt {prompt!r}"
                          f" from the description's examples ({_egs or 'none given'});"
                          f" NOT 'person', which failed this model three times")
    except Exception:
        prompt = None
    if prompt is None:
        prompt = rand_prompt(max_chars)
    try:
        # Wait for textarea to be visible (handles post-model-selection delay),
        # then fill directly — fill() focuses the element before typing.
        ta = page.locator('textarea').first
        await ta.wait_for(state='visible', timeout=4000)
        await ta.fill(prompt, timeout=3000)
        await page.wait_for_timeout(100)
        return
    except Exception:
        pass
    try:
        # JS fallback: nativeInputValueSetter for React controlled inputs
        await page.evaluate(f"""() => {{
            const ta = document.querySelector('textarea');
            if (!ta) return;
            ta.focus();
            const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
            setter.call(ta, {repr(prompt)});
            ta.dispatchEvent(new Event('input', {{ bubbles: true }}));
            ta.dispatchEvent(new Event('change', {{ bubbles: true }}));
        }}""")
        await page.wait_for_timeout(100)
    except Exception:
        pass


async def click_button_by_text(page, text, timeout=3000):
    """Click a button or element by its visible text or aria-label.

    v1.2 hardening: this helper is called SPECULATIVELY throughout the profile
    functions ("click 'Jpeg' if it exists"), so the miss path must stay
    instant — a single JS round-trip existence check, not a locator wait.
    On a hit, the click now goes through a Playwright role locator (trusted
    input events + actionability: auto-wait, scroll-into-view, obstruction
    detection) instead of a raw JS (el.tagName === 'BUTTON' && el.type === 'submit' && (el.type = 'button'), el.click()), with the old JS click kept as
    the fallback for elements the accessibility tree can't name.

    Match priority (first wins):
      1. Exact textContent match
      2. Exact aria-label match
      3. textContent starts with the target (handles "Auto\naspect ratio" → "Auto")
      4. Playwright get_by_text fallback
    """
    # Hard guard: never click account / credits / notifications / sign-out / nav
    # UI, no matter which path asked for it. Clicking those opens the account
    # menu that overlaps and blocks Create (and Sign Out would log the run out).
    if _is_account_ui(text):
        return False
    try:
        # Instant existence probe — also reports HOW it matched so the
        # locator path below can target precisely.
        match_kind = await page.evaluate(with_slot_stop(f"""() => {{
            const target = {repr(text)};
            const els = Array.from(document.querySelectorAll('button, [role="radio"], [role="tab"], label'))
                .filter(el => VISIBLE(el));
            const roleOf = el => el.getAttribute('role') === 'radio' ? 'radio'
                             : el.getAttribute('role') === 'tab' ? 'tab' : 'button';
            let hit = els.find(el => el.textContent.trim() === target);
            if (hit) return 'text:' + roleOf(hit);
            hit = els.find(el => (el.getAttribute('aria-label') || '').trim() === target);
            if (hit) return 'aria:' + roleOf(hit);
            if (els.some(el => {{
                const t = el.textContent.trim();
                return t.startsWith(target) && (t.length === target.length || t[target.length] === '\\n' || t[target.length] === ' ');
            }})) return 'prefix';
            return null;
        }}"""))
        # 'text:button' → kind 'text', role 'button'. Split once here so the branch below
        # reads the same as it always did.
        match_role = None
        if match_kind and ':' in match_kind:
            match_kind, match_role = match_kind.split(':', 1)

        if match_kind in ('text', 'aria'):
            # Role-first trusted click. get_by_role matches the accessible name, which covers
            # both visible text and aria-label.
            #
            # SPEED: the probe above already knows which ROLE the match has, so this asks for
            # that one instead of trying button, then radio, then tab in turn. Each of those
            # attempts was a `.count()` round trip, so a radio cost two wasted trips and a tab
            # three — on every button, on every model. The profile clicks around twenty of
            # these per fill.
            roles = [match_role] if match_role else ['button', 'radio', 'tab']
            for role in roles:
                try:
                    loc = page.get_by_role(role, name=text, exact=True).first
                    if await loc.count() > 0:
                        await loc.click(timeout=timeout)
                        # 100ms → 25ms. The click above already waits for the control to be
                        # stable and hittable; this is only a breath for React to re-render.
                        # At twenty-odd buttons a model it was two seconds of pure sleep.
                        await page.wait_for_timeout(25)
                        return
                except Exception:
                    continue

        # Fallback (prefix matches, labels, and anything the role pass
        # missed): original JS click — trusted enough for plain buttons,
        # required for elements without a clean accessible name.
        clicked = await page.evaluate(f"""() => {{
            const target = {repr(text)};
            const els = Array.from(document.querySelectorAll('button, [role="radio"], [role="tab"], label'));
            let match = els.find(el => el.textContent.trim() === target);
            if (!match) match = els.find(el => (el.getAttribute('aria-label') || '').trim() === target);
            if (!match) match = els.find(el => {{
                const t = el.textContent.trim();
                return t.startsWith(target) && (t.length === target.length || t[target.length] === '\\n' || t[target.length] === ' ');
            }});
            if (match) {{ (match.tagName === 'BUTTON' && match.type === 'submit' && (match.type = 'button'), match.click()); return true; }}
            return false;
        }}""")
        if not clicked:
            # THE MISS PATH STAYS INSTANT (B25, 2026-09-10). This fallback was a bare locator click
            # with a 3 s auto-wait: every speculative press of a button the form does not have
            # - about twenty a model - stood still for three seconds before the except below
            # swallowed the timeout. Two instant probes decide; a real match still gets the
            # trusted Playwright click with its actionability wait.
            _loc = page.get_by_text(text, exact=True).first
            if not (await _loc.count() and await _loc.is_visible()):
                return
            await _loc.click(timeout=timeout)
        await page.wait_for_timeout(100)
    except Exception:
        pass


async def set_slider(page, label_text, value, min_val, max_val):
    """Set a slider to a specific value by label.

    Tries native input[type="range"] first, then Radix [role="slider"] which
    requires simulating keyboard arrow keys to move to the target value.
    """
    set_native = f"""() => {{
        const target = {repr(label_text)}.toLowerCase();
        const sliders = Array.from(document.querySelectorAll('input[type="range"]'))
            .filter(s => VISIBLE(s));
        const match = sliders.find(s => {{
            let p = s;
            for (let i = 0; i < 8; i++) {{
                if (!p) break;
                const t = (p.getAttribute('aria-label') || p.textContent || '').toLowerCase();
                if (t.includes(target)) {{
                    const setter = Object.getOwnPropertyDescriptor(
                        window.HTMLInputElement.prototype, 'value').set;
                    setter.call(s, String({value}));
                    s.dispatchEvent(new Event('input', {{bubbles: true}}));
                    s.dispatchEvent(new Event('change', {{bubbles: true}}));
                    return true;
                }}
                p = p.parentElement;
            }}
            return false;
        }});
        return !!match;
    }}"""
    try:
        found = await page.evaluate(with_slot_stop(set_native))
        if found:
            return
    except Exception:
        pass

    # Fallback: Radix [role="slider"] — driven with REAL input (see _set_radix_slider).
    try:
        found = await page.evaluate(with_slot_stop(f"""() => {{
            const target = {repr(label_text)}.toLowerCase();
            const sliders = Array.from(document.querySelectorAll('[role="slider"]'))
                .filter(s => VISIBLE(s));
            const match = sliders.find(s => {{
                const root = s.closest('[data-orientation],[aria-orientation]') || s.parentElement;
                let p = root || s;
                for (let i = 0; i < 8; i++) {{
                    if (!p) break;
                    const t = (p.getAttribute('aria-label') || p.textContent || '').toLowerCase();
                    if (t.includes(target)) return true;
                    p = p.parentElement;
                }}
                return false;
            }});
            if (!match) return false;
            document.querySelectorAll('[data-otoy-slider]').forEach(e => e.removeAttribute('data-otoy-slider'));
            match.setAttribute('data-otoy-slider', '1');
            return true;
        }}"""))
        if found:
            await _set_radix_slider(page, value)
    except Exception:
        pass


async def _set_radix_slider(page, value, tries=2):
    """Move the marked Radix slider ([data-otoy-slider="1"]) to `value` for real.

    THE BUG this replaces, found from a live log: the frame count on AI Avatar never moved.
    It sat at the site's default of 136 — itself outside the range that model accepts — no
    matter what we picked, so every generation asked for about five and a half seconds of
    video and was refused for having less audio than that. The log gave it away by reducing
    "from 134", then "from 133", then "from 135" on consecutive attempts: the value was
    springing back each time.

    Two causes, both here:

      * Fifty-five ArrowLeft events were dispatched in ONE JavaScript turn. React batches
        that, and every handler computed its new value from the same starting value, so the
        whole burst moved the slider a single step. Real key presses are separated by turns,
        so each one is actually processed.
      * The step maths assumed one press moves 1% of the range. Radix moves one STEP, which
        for a 41-251 frame count is a single frame — so it was also asking for the wrong
        number of presses.

    Dragging the thumb gets close in one gesture (55 key presses would take half a second),
    then real arrow presses land it exactly. Returns the value it ended on, or None.
    """
    thumb = page.locator('[data-otoy-slider="1"]').first
    try:
        async def read():
            return await thumb.evaluate(
                """el => ({now: parseFloat(el.getAttribute('aria-valuenow')),
                           min: parseFloat(el.getAttribute('aria-valuemin')),
                           max: parseFloat(el.getAttribute('aria-valuemax')),
                           step: parseFloat(el.getAttribute('aria-valuestep') || '1')})""")

        info = await read()
        mn, mx = info["min"], info["max"]
        if not (mx > mn):
            return None
        target = max(mn, min(mx, value))

        # Drag along the track. The track is the slider's own container, so its width is
        # what a value maps onto — not the thumb's.
        box = await thumb.bounding_box()
        track = await thumb.evaluate_handle(
            """el => el.closest('[data-orientation]') || el.parentElement""")
        tbox = await track.as_element().bounding_box() if track.as_element() else None
        if box and tbox and tbox["width"] > 4:
            frac = (target - mn) / (mx - mn)
            x = tbox["x"] + tbox["width"] * frac
            y = tbox["y"] + tbox["height"] / 2
            await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            await page.mouse.down()
            # A couple of intermediate moves: some sliders ignore a single teleporting move.
            await page.mouse.move((box["x"] + x) / 2, y, steps=2)
            await page.mouse.move(x, y, steps=3)
            await page.mouse.up()
            await page.wait_for_timeout(60)

        # Land it exactly with real key presses — separated by turns, so each registers.
        for _ in range(tries):
            info = await read()
            gap = target - info["now"]
            if abs(gap) < 0.51:
                break
            await thumb.focus()
            key = "ArrowRight" if gap > 0 else "ArrowLeft"
            step = info["step"] if info["step"] and info["step"] > 0 else 1
            presses = min(60, int(round(abs(gap) / step)))
            for _ in range(presses):
                await page.keyboard.press(key)
        final = (await read())["now"]
        if abs(final - target) > max(1.0, (mx - mn) * 0.02):
            print(f"    slider: wanted {target:g} but it settled on {final:g}")
        return final
    except Exception as _e:
        print(f"    slider: could not set it ({str(_e)[:90]})")
        return None
    finally:
        try:
            await page.evaluate("""() => document.querySelectorAll('[data-otoy-slider]')"""
                                """.forEach(e => e.removeAttribute('data-otoy-slider'))""")
        except Exception:
            pass


# ---------------------------------------------------------------------------------------------
# SETTING A DROPDOWN OR BUTTON-GROUP TO A GIVEN VALUE — a JavaScript program, not Python.
#
# The same field appears on the site as a native select, a custom listbox or a row of buttons
# depending on the model, so the value has to be found and applied by inspecting what is really
# there rather than by assuming a control type.
# ---------------------------------------------------------------------------------------------
_SET_ENUM_FIELD_JS = """({title, allowed, keyLabel, published}) => {
            VIS_DECL
            const norm = s => (s || '').trim().toLowerCase();
            const wantTitle = norm(title);
            // Match the on-page label by the schema TITLE or the KEY (spaced) —
            // the sibling schema passes (_describe_unfilled_required,
            // _fill_required_from_schema_defaults) already try both, so this
            // enum pass shouldn't be stricter and miss a control whose rendered
            // label happens to equal the key rather than the title.
            const label = Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,label,span,p,div'))
                .find(el => vis(el) && el.children.length === 0 &&
                    (norm(el.textContent) === wantTitle ||
                     (keyLabel && norm(el.textContent) === keyLabel)));
            // A CONTROL NAMES ITSELF BY WHAT IT IS SHOWING, when nothing on the page names it.
            // Hi3D and Hi3D (Multi-view) render `model` and `resolution` as two dropdown
            // triggers side by side, and the only heading above them reads "Model Selection" —
            // there is no label anywhere on either form matching "Resolution" or "resolution".
            // So this returned 'no-label' every time, the resolution was never set, and the
            // site refused the pair v2.1 + 512 while listing all six values back at us. Both
            // models spent every attempt of two consecutive runs on it.
            //
            // WHAT MAKES IT SAFE IS THAT THE VALUE IS UNIQUE. The trigger reads "512", and 512
            // belongs to exactly one field's published enum on this form (all seventeen of
            // Hi3D's enum values belong to exactly one field each). So the control is not
            // ambiguous at all — it just has to be found by its VALUE rather than by a name
            // the page never wrote. Requiring exactly one such element on the whole page is
            // what keeps a shared value (a bare "1", an "Auto") from picking the wrong one:
            // two candidates means the page really is ambiguous, and this stays a no-op.
            let forced = null;
            let box = null;
            if (label) {
                // Climb a few levels so the control(s) next to the label are in scope.
                //
                // BUT NEVER PAST THE NEIGHBOUR. Three unconditional levels is more than one
                // field on a compact settings panel, and Hi3D proved what that costs: asked
                // to set RESOLUTION, the box grew to include the MODEL chooser sitting beside
                // it, and the pass opened THAT and picked 'Scene portraitv1.5'. The model was
                // silently changed, the resolution never was, and the site refused with
                // "Input should be '512', '1024', '1536', '1536pro'…" — a list containing the
                // value we believed we had set. Three runs were read as a site bug.
                //
                // Same rule as the file-slot boundary and the Browse-button scan: the moment
                // the scope holds a SECOND control of this kind, it is no longer this field's
                // own and the climb stops.
                const choosers = el => el.querySelectorAll(
                    'select,[role="combobox"],[aria-haspopup="listbox"]').length;
                box = label.parentElement;
                for (let i = 0; i < 3 && box && box.parentElement; i++) {
                    if (choosers(box.parentElement) > 1 && choosers(box) >= 1) break;
                    box = box.parentElement;
                }
            } else {
                const pub = new Set((published || []).map(norm));
                if (!pub.size) return {state: 'no-label'};
                const showing = Array.from(document.querySelectorAll(
                        'button,[role="combobox"],[aria-haspopup="listbox"],[role="radio"],[role="tab"],select'))
                    .filter(el => vis(el) && (el.textContent || '').trim().length <= 40
                                  && pub.has(norm(el.textContent)));
                if (showing.length !== 1) return {state: 'no-label'};
                forced = showing[0];
            }

            // (A) inline value buttons whose text equals an enum value. Skipped entirely when
            //     the control was identified by its value: the element is already known, and
            //     sweeping the page for buttons would be the greedy match this guards against.
            const btns = forced ? [] :
                Array.from(box.querySelectorAll('button,[role="radio"],[role="option"],[role="tab"]'))
                .filter(vis).filter(b => allowed.includes(norm(b.textContent)));
            const distinctVals = new Set(btns.map(b => norm(b.textContent)));
            // A genuine button/radio GROUP exposes ≥2 buttons for DIFFERENT enum
            // values (e.g. Webp | Png). A SINGLE button matching one enum value
            // is almost always a dropdown TRIGGER already displaying its current
            // value — clicking it would just reopen the dropdown and leave it
            // open, so treat that as already-set and fall through to no-op.
            if (distinctVals.size >= 2) {
                const isSel = b => b.getAttribute('aria-checked') === 'true'
                    || b.getAttribute('aria-selected') === 'true'
                    || b.getAttribute('aria-pressed') === 'true'
                    || b.getAttribute('data-state') === 'active'
                    || /(?:^|\\s)(active|selected)(?:\\s|$)/.test(b.className || '');
                if (btns.some(isSel)) return {state: 'already', kind: 'buttons'};
                // NAMING THE CHOICE, for the same reason as the dropdown path below: a
                // setting we cannot name is a rejection nobody can act on.
                const pick = btns[Math.floor(Math.random() * btns.length)];
                const chose = (pick.textContent || '').trim().slice(0, 60);
                // HANDED BACK TO BE PRESSED FOR REAL — see the note on the healer's own
                // pill branch. This site's React ignores el.click() on these controls, so a
                // synthetic press here chose a value and changed nothing.
                pick.scrollIntoView({block: 'center'});
                const pr = pick.getBoundingClientRect();
                if (pr.width && pr.height) {
                    return {state: 'press', kind: 'buttons', chose: chose,
                            x: Math.round(pr.left + pr.width / 2),
                            y: Math.round(pr.top + pr.height / 2)};
                }
                (pick.tagName === 'BUTTON' && pick.type === 'submit' && (pick.type = 'button'), pick.click());
                return {state: 'clicked', kind: 'buttons', chose: chose};
            }
            if (!forced && distinctVals.size === 1) return {state: 'already', kind: 'dropdown-set'};

            // (B) custom dropdown showing NO enum value yet (blank/placeholder):
            //     widest clickable control near the label (>60px excludes the
            //     tiny info-'i' icon).
            // CRITICAL: never treat the MODEL SELECTOR / style picker / result
            // filters as a field trigger. They're also ~341px wide, so a
            // greedy "widest button in scope" would grab the model selector,
            // open the model picker, and the option-pick below would click a
            // random MODEL — silently switching the model mid-fill (observed:
            // Nemotron ASR's 'Language' field drifted the model to Minimax).
            const isPicker = el => {
                const al = (el.getAttribute('aria-label') || '').toLowerCase();
                return al.includes('selected model') || al.includes('click to change')
                    || al.includes('select style') || al.startsWith('all models')
                    || al.includes('input type filter') || al.startsWith('filter:');
            };
            // WHEN THE VALUE IDENTIFIED THE CONTROL, that IS the trigger — no width contest.
            // The widest-in-scope rule exists to pick a field's trigger out of a box that also
            // holds other things, and here the box would hold the neighbouring `model` trigger:
            // opening THAT and picking from it is precisely the model-drift this branch already
            // guards against for the style and result pickers.
            const trigs = forced ? [forced] :
                Array.from(box.querySelectorAll('[role="combobox"],button,[aria-haspopup],select'))
                .filter(t => vis(t) && t.getBoundingClientRect().width > 60 && !isPicker(t));
            if (trigs.length) {
                trigs.sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width);
                if (allowed.includes(norm(trigs[0].textContent))) return {state: 'already', kind: 'dropdown'};
                trigs[0].click();
                return {state: 'opened', kind: 'dropdown'};
            }
            return {state: 'no-control'};
        }"""


_WHERE_IS_THE_OPTION_JS = r"""(label) => {
    VIS_DECL
    const want = String(label || '').trim().toLowerCase();
    if (!want) return null;
    const opts = Array.from(document.querySelectorAll(
        '[role="option"],[role="menuitem"],li,button')).filter(vis);
    for (const o of opts) {
        if ((o.textContent || '').trim().slice(0, 60).toLowerCase() !== want) continue;
        const r = o.getBoundingClientRect();
        if (!r.width || !r.height) return null;
        return {x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2)};
    }
    return null;
}"""


_ENUM_READBACK_JS = r"""(args) => {
    VIS_DECL
    const {title, keyLabel} = args;
    const want = [title, keyLabel].filter(Boolean).map(s => String(s).toUpperCase());
    const near = el => {
        let p = el.parentElement, best = '';
        for (let d = 0; d < 6 && p; d++) {
            const t = (p.innerText || '').replace(/\s+/g, ' ').trim();
            if (t && t.length < 100) best = t;
            p = p.parentElement;
        }
        return best.toUpperCase();
    };
    const controls = Array.from(document.querySelectorAll(
        '[role=combobox],[aria-haspopup=listbox],select')).filter(vis);
    for (const c of controls) {
        const lab = near(c);
        if (!want.some(w => lab.startsWith(w))) continue;
        if (c.tagName === 'SELECT') {
            return (c.options[c.selectedIndex] || {}).text || c.value || '';
        }
        return (c.innerText || '').replace(/\s+/g, ' ').trim();
    }
    return null;
}"""


async def _did_the_choice_actually_land(page, title, key_label, allowed_l, chose):
    """Report 'selected' only if the control now SHOWS one of the allowed values.

    EVERY 'selected' RETURN BELOW USED TO BE A GUESS. The function clicked and said it had
    succeeded, and on Hi3D that was measured false in the most direct way possible: asked to
    set Resolution to '1536pro' on the live form, it returned "selected" while the chooser
    still read 512. The site then refused the submission with

        Input should be '512', '1024', '1536', '1536pro', '1536fast' or '1536profast'

    — a list containing the very value we believed we had set. Three runs were spent reading
    that message as a site bug, because our own log said the field was fine.

    UNKNOWN IS NOT FAILURE. If the control cannot be found to read back — a field rendered as
    something this does not recognise — the original optimistic answer stands, because a
    wrong 'no' here would make every such model report a failure it does not have. Only a
    control we can read AND which disagrees with us is called out.
    """
    try:
        shows = await page.evaluate(with_slot_stop(_ENUM_READBACK_JS),
                                    {"title": title, "keyLabel": key_label or ""})
    except Exception:
        return "selected"
    if not shows:
        return "selected"
    # SEPARATORS ARE COSMETIC. The site names its values with underscores — "choose from
    # 'cut_off', 'loop', 'bounce', 'silence', or 'remap'" — and renders the control reading
    # "Cut off". Sync Lipsync v2 and v3 press exactly the right button and this called it a
    # miss, because 'cut_off' is not a substring of 'cut off'.
    #
    # The same normalisation the enum matcher itself uses (see `norm` in _ENUM_FIRST_PASS_JS,
    # written for "F5-TTS" against "F5 TTS"). Comparing the rendered label to the API's token
    # without it is comparing two spellings of one word.
    _flat = lambda v: re.sub(r'[-_\s]+', '', str(v).strip().lower())
    norm = _flat(shows)
    if any(a and (_flat(a) == norm or _flat(a) in norm) for a in allowed_l):
        return "selected"
    print(f"    enum [{title}]: pressed {chose!r} but the control still reads {shows!r} — the "
          f"click did not take, so this field is NOT set and saying otherwise is what hid it")
    return "not-selected"


async def _ensure_enum_field(page, title, allowed, key=None, published=None):
    """Ensure ONE choice field (a string `enum` from the model's inputSchema) has
    a valid value selected in the UI. Handles BOTH renderings the site uses:

      (A) inline button/radio/tab group whose buttons ARE the enum values
          (e.g. Output Format 'Webp'/'Png', Aspect Ratio '16:9'…) — clicks one
          if none is already marked selected.
      (B) custom dropdown (label + a wide button that opens a role=option
          listbox — e.g. BiRefNet 'Model': General Use Light/Heavy, Portrait) —
          opens it and clicks a random matching option, unless the trigger
          already shows a valid value.

    Matches the control by the schema `title` against the on-page label. No-op if
    the label/control isn't present (field hidden or not rendered for this
    model). Returns a short status string for logging."""
    allowed_l = [str(a).strip().lower() for a in allowed]
    key_label = (key or '').replace('_', ' ').strip().lower()
    # THE VALUES THIS FIELD PUBLISHES, which is how the control gets found when the page names
    # it nothing we can match. `allowed` has usually been narrowed by then — on Hi3D down to a
    # single value — and the trigger is showing one of the OTHER five, so the narrowed list
    # cannot recognise it. Defaults to `allowed` for the callers that have nothing wider.
    published_l = [str(p).strip().lower() for p in (published or allowed)]
    try:
        result = await page.evaluate(with_slot_stop(_SET_ENUM_FIELD_JS),
                                     {"title": title, "allowed": allowed_l,
                                      "keyLabel": key_label, "published": published_l})

        state = (result or {}).get("state")
        # THE INLINE GROUP'S BUTTON, PRESSED FOR REAL. The JS picked it and said where it
        # is; pressing it from JavaScript is what this site's React declines to notice.
        if state == "press":
            try:
                await page.mouse.click(float(result["x"]), float(result["y"]))
                await page.wait_for_timeout(350)
                _remember_choice(title, result.get("chose"))
                return await _did_the_choice_actually_land(
                    page, title, key_label, allowed_l, result.get("chose"))
            except Exception as _e:
                print(f"    enum [{title}]: could not press the choice ({str(_e)[:60]})")
                return "skipped"
        if state == "clicked":
            _remember_choice(title, (result or {}).get("chose"))
        if state != "opened":
            return state
        # Dropdown opened — wait for its options to actually render (returns the
        # instant they appear) instead of a blind 320ms, then pick a random match.
        # Same proven pattern as the combobox sweep (speed batch 1); this is a
        # client-side UI dropdown, NOT the upload path, so it's safe. Short cap as
        # fallback for any dropdown whose options use non-standard roles.
        try:
            await page.locator(
                '[role="listbox"] [role="option"], [role="menu"] [role="menuitem"], [role="option"]'
            ).first.wait_for(state="visible", timeout=800)
        except Exception:
            pass
        picked = await page.evaluate(with_slot_stop("""({allowed}) => {
            VIS_DECL
            const norm = s => (s || '').trim().toLowerCase();
            // SAFETY: if the click accidentally opened the MODEL picker (it has a
            // "Search models" box) or the style dialog, do NOT pick — that would
            // change the model/style. Escape and bail so the field is simply
            // left at its default rather than corrupting the selection.
            if (document.querySelector('input[placeholder*="Search models"], input[placeholder*="Search styles"]')) {
                document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
                return 'aborted-model-picker';
            }
            // Prefer options inside the just-opened listbox/menu; fall back to
            // any visible [role=option].
            const lb = document.querySelector('[role="listbox"],[role="menu"]');
            let opts = lb ? Array.from(lb.querySelectorAll('[role="option"],button,li,[role="menuitem"],[tabindex]')).filter(vis) : [];
            if (!opts.length) opts = Array.from(document.querySelectorAll('[role="option"]')).filter(vis);
            const match = opts.filter(o => allowed.includes(norm(o.textContent)));
            const pool = match.length ? match : opts;
            if (!pool.length) return 'no-options';
            // AND SAY WHICH ONE, which it never used to. The choice is made in here, at
            // random, and only the word 'picked' came back — so when the site rejected the
            // choice, nothing on our side knew what it had been. Kling Video v1 [Standard]
            // Effects and v1.5 [Pro] Effects each failed three times with "The feature
            // you're trying to use isn't supported yet", the site naming no feature and us
            // unable to name the setting either. Both offer the same eight effects as v1.6,
            // which succeeds — so the answer is which of the eight, and it was unknowable.
            const chosen = pool[Math.floor(Math.random() * pool.length)];
            const label = (chosen.textContent || '').trim().slice(0, 60);
            // AND THE OPTION IN AN OPEN LIST, for the same reason as the two button paths.
            chosen.scrollIntoView({block: 'center'});
            const cr = chosen.getBoundingClientRect();
            if (cr.width && cr.height) {
                return 'press:' + Math.round(cr.left + cr.width / 2) + ','
                       + Math.round(cr.top + cr.height / 2) + ':' + label;
            }
            (chosen.tagName === 'BUTTON' && chosen.type === 'submit' && (chosen.type = 'button'), chosen.click());
            return 'picked:' + label;
        }"""), {"allowed": allowed_l})
        if isinstance(picked, str) and picked.startswith("press:"):
            try:
                _xy, _label = picked[len("press:"):].split(":", 1)
                _x, _y = (float(v) for v in _xy.split(","))
                # MEASURED AGAIN, IN A NEW TASK. The pass above calls scrollIntoView and reads
                # the rectangle on the very next line — but the scroll has not happened yet,
                # because nothing this page lays out can appear between two synchronous
                # statements. So the coordinates describe where the option WAS.
                #
                # Hi3D, measured live: asked for '1536pro' (the fourth of six), the click
                # landed on '1024' (the second) — the list had moved under it. The site then
                # refused a resolution we thought we had chosen. Same root cause as the row
                # filler's Add button, and the same cure: let the page settle, then look again.
                _fresh = await page.evaluate(with_slot_stop(_WHERE_IS_THE_OPTION_JS),
                                             _label.strip())
                if _fresh:
                    _x, _y = float(_fresh["x"]), float(_fresh["y"])
                await page.mouse.click(_x, _y)
                await page.wait_for_timeout(350)
                _remember_choice(title, _label.strip())
                return await _did_the_choice_actually_land(
                    page, title, key_label, allowed_l, _label.strip())
            except Exception as _e:
                print(f"    enum [{title}]: could not press the option ({str(_e)[:60]})")
                return "skipped"
        if isinstance(picked, str) and picked.startswith("picked:"):
            _remember_choice(title, picked[len("picked:"):].strip())
            await page.wait_for_timeout(250)
            return await _did_the_choice_actually_land(
                page, title, key_label, allowed_l, picked[len("picked:"):].strip())
        return "skipped"
    except Exception:
        return "error"
