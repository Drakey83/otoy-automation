"""
OTOY Model Settings Recorder — for automation profile training
==============================================================
Opens a browser using your saved session (already logged in),
navigates to a model page, lets you interact with all settings,
then captures and prints the full page element state as JSON
that Claude can use to write an automation profile for that model.

Usage:
  python record_model.py /text-to-video/kling-v2-2-vace-fun
  python record_model.py /video-to-video/wan-v2-2-14b-animate
  python record_model.py /image-to-3d/hyper3d-rodin-v2

The URL path is everything after dev.example.com — just copy it
from your browser's address bar.

Output: prints JSON to the console and saves it to a file named
  training_<model-path>.json
Send that JSON to Claude to get a custom automation profile written.
"""
import browser_session as _bsess
import environment_config as _env_cfg
from oa_slot_boundary import with_slot_stop
import asyncio, json, sys, os

BASE_URL = "https://dev.example.com"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

CAPTURE_JS = """() => {
    const out = {
        url: location.href,
        sliders: [],
        buttons: [],
        dropdowns: [],
        uploads: [],
        textareas: [],
        picker: null,
    };

    // ── Sliders — find their label by walking up the DOM ──────────
    document.querySelectorAll('input[type="range"]').forEach(el => {
        if (!VISIBLE(el)) return;
        let label = '';
        let p = el.parentElement;
        for (let i = 0; i < 8; i++) {
            if (!p) break;
            const found = Array.from(p.querySelectorAll('label, span, div, p'))
                .filter(l => l.children.length === 0 && !l.querySelector('input, button'))
                .find(l => { const t = l.textContent.trim(); return t.length > 1 && t.length < 60; });
            if (found) { label = found.textContent.trim(); break; }
            p = p.parentElement;
        }
        out.sliders.push({
            label,
            min:     el.min     || '0',
            max:     el.max     || '1',
            step:    el.step    || 'any',
            current: el.value,
        });
    });

    // ── Visible buttons and radio groups ─────────────────────────
    const seenText = new Set();
    document.querySelectorAll('button, [role="radio"], [role="tab"], label').forEach(el => {
        if (!VISIBLE(el)) return;
        // Skip nav, header, and sidebar UI that isn't part of the model form
        if (el.closest('nav, header, [class*="navbar"], [class*="sidebar"], [class*="header"]')) return;
        const t = el.textContent.trim().replace(/\\s+/g, ' ');
        if (!t || t.length > 80 || seenText.has(t)) return;
        seenText.add(t);
        out.buttons.push({
            text:     t,
            disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
            selected: el.getAttribute('aria-checked') === 'true'
                   || el.getAttribute('aria-selected') === 'true'
                   || el.classList.contains('active')
                   || el.classList.contains('selected'),
        });
    });

    // ── Dropdowns / comboboxes ────────────────────────────────────
    document.querySelectorAll('[role="combobox"], select, [aria-haspopup="listbox"]').forEach(el => {
        if (!VISIBLE(el)) return;
        out.dropdowns.push({
            label:        el.getAttribute('aria-label') || '',
            currentValue: (el.textContent || el.value || '').trim().slice(0, 80),
        });
    });

    // ── File upload areas ─────────────────────────────────────────
    document.querySelectorAll('[class*="upload"], [class*="dropzone"], input[type="file"]').forEach(el => {
        if (!VISIBLE(el)) return;
        out.uploads.push({
            tag:    el.tagName,
            accept: el.accept || el.getAttribute('accept') || 'unspecified',
            label:  el.textContent?.trim().slice(0, 80) || '',
        });
    });

    // Explicit "Browse Uploaded Files" button — key for image/video/audio selection
    const browseBtns = Array.from(document.querySelectorAll('button'))
        .filter(b => VISIBLE(b) && b.textContent.includes('Browse'));
    out.hasBrowseButton = browseBtns.length > 0;
    out.browseButtonCount = browseBtns.length;
    out.browseButtonTexts = browseBtns.map(b => b.textContent.trim());

    // ── Inline media picker (Image/Video tabs on the page itself) ──
    const allInteractive = Array.from(document.querySelectorAll('button,[role="tab"],[role="radio"]'))
        .filter(e => VISIBLE(e));
    const hasImageTab = allInteractive.some(e => e.textContent.trim() === 'Image');
    const hasVideoTab = allInteractive.some(e => e.textContent.trim() === 'Video');
    out.hasInlinePicker = hasImageTab && hasVideoTab;
    if (out.hasInlinePicker) {
        // Capture which tab is active and what thumbnail items are visible
        out.inlinePickerTabs = allInteractive
            .filter(e => ['Image','Video','Audio'].includes(e.textContent.trim()))
            .map(e => ({
                text: e.textContent.trim(),
                selected: e.getAttribute('aria-selected') === 'true'
                       || e.getAttribute('aria-checked') === 'true'
                       || e.getAttribute('data-state') === 'active',
            }));
        // Thumbnail items show dimensions (e.g. "960 × 960 · 5.04s")
        out.inlinePickerItems = Array.from(document.querySelectorAll('button'))
            .filter(b => VISIBLE(b) && /\\d+\\s*[×x]\\s*\\d+/.test(b.textContent))
            .map(b => b.textContent.trim().replace(/\\s+/g,' '));
    }

    // ── Open dialog / modal / panel snapshot ──────────────────────
    // Captures the file picker when it is open (call this during step 1)
    const overlay = document.querySelector(
        '[role="dialog"],[data-radix-dialog-content],[class*="modal"],[class*="overlay"][class*="open"]'
    );
    if (overlay && VISIBLE(overlay)) {
        const dlgTabs = Array.from(overlay.querySelectorAll('[role="tab"]'))
            .filter(t => VISIBLE(t))
            .map(t => ({
                text:     t.textContent.trim(),
                selected: t.getAttribute('aria-selected') === 'true',
            }));
        const dlgButtons = Array.from(overlay.querySelectorAll('button,[role="radio"]'))
            .filter(b => VISIBLE(b))
            .slice(0, 30)
            .map(b => ({
                text:     b.textContent.trim().replace(/\\s+/g,' ').slice(0, 80),
                selected: b.getAttribute('aria-checked') === 'true'
                       || b.getAttribute('aria-selected') === 'true',
                role:     b.getAttribute('role') || 'button',
            }));
        const dlgUploads = Array.from(overlay.querySelectorAll('input[type="file"]'))
            .map(i => ({ accept: i.accept || 'unspecified' }));
        out.picker = {
            type:    overlay.getAttribute('role') || 'panel',
            tabs:    dlgTabs,
            buttons: dlgButtons,
            uploads: dlgUploads,
            hasUseButton: !!Array.from(overlay.querySelectorAll('button'))
                .find(b => VISIBLE(b) &&
                      /use selected/i.test(b.textContent)),
            hasUploadButton: !!Array.from(overlay.querySelectorAll('button'))
                .find(b => VISIBLE(b) &&
                      /upload/i.test(b.textContent) && !/browse/i.test(b.textContent)),
        };
    }

    // ── Textareas (prompt fields) ─────────────────────────────────
    document.querySelectorAll('textarea').forEach(el => {
        if (!VISIBLE(el)) return;
        out.textareas.push({ placeholder: el.placeholder, maxlength: el.maxLength });
    });

    return out;
}"""


async def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return

    path = sys.argv[1].strip()
    if not path.startswith('/'):
        path = '/' + path
    url = BASE_URL + path

    from playwright.async_api import async_playwright

    profile_dir = os.path.join(BASE_DIR, "browser_profile")
    creds_file  = os.path.join(BASE_DIR, "credentials.json")

    http_credentials = None
    if os.path.exists(creds_file):
        with open(creds_file, encoding="utf-8") as f:
            c = json.load(f)
        if c.get("basic_auth_username") not in (None, "", "YOUR_USERNAME_HERE"):
            http_credentials = {
                "username": c["basic_auth_username"],
                "password": c["basic_auth_password"],
            }

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=profile_dir,
            headless=False,
            no_viewport=True,
            slow_mo=50,
            args=_bsess.launch_args(),
            http_credentials=http_credentials,
        )

        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        # Close any restored extra tabs
        for pg in list(ctx.pages):
            if pg != page:
                try: await pg.close()
                except Exception: pass

        print(f"\n{'='*60}")
        print("OTOY Model Settings Recorder")
        print(f"{'='*60}")
        print(f"\nNavigating to: {url}")
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)

        print("""
The browser is now open on the model page.

╔══════════════════════════════════════════════════════════╗
║  STEP 1 — Open the file picker and LEAVE IT OPEN        ║
║                                                          ║
║  • Click "Browse Uploaded Files" (or interact with       ║
║    any inline Image/Video picker on the page)           ║
║  • Switch to whichever tab you want (Generated Media,    ║
║    Uploaded Files, Image, Video, etc.)                   ║
║  • DO NOT click any file yet — leave the picker OPEN    ║
║                                                          ║
║  Come back here and press ENTER for capture #1.         ║
╚══════════════════════════════════════════════════════════╝
""")
        input("Press ENTER with picker OPEN → ")

        print("\nCapture #1 — picker open state...")
        try:
            state_open = await page.evaluate(with_slot_stop(CAPTURE_JS))
        except Exception as e:
            print(f"Capture #1 error: {e}")
            state_open = {}

        print("""
╔══════════════════════════════════════════════════════════╗
║  STEP 2 — Now select a file                             ║
║                                                          ║
║  • Click any file thumbnail to select it                ║
║  • Click "Use selected file" if a confirm button shows  ║
║  • The picker should close / the file should be chosen  ║
║                                                          ║
║  Then explore all other settings on the page            ║
║  (sliders, dropdowns, buttons, etc.)                    ║
║                                                          ║
║  Come back here and press ENTER for capture #2.         ║
╚══════════════════════════════════════════════════════════╝
""")
        input("Press ENTER after file selected → ")

        print("\nCapture #2 — after selection...")
        try:
            state_after = await page.evaluate(with_slot_stop(CAPTURE_JS))
        except Exception as e:
            print(f"Capture #2 error: {e}")
            state_after = {}

        combined = {
            "url":          state_after.get("url", state_open.get("url")),
            "picker_open":  state_open,
            "after_select": state_after,
        }

        # Save to file next to this script
        safe_name = path.replace('/', '_').strip('_')
        out_file = os.path.join(BASE_DIR, f"training_{safe_name}.json")
        # Through the shared helper, like every other save here. A capture that is interrupted
        # mid-write should leave no file rather than half a file — a half-written recording
        # looks like a recording until something tries to read it.
        _env_cfg.atomic_write_json(out_file, combined)

        output = json.dumps(combined, indent=2, ensure_ascii=False)
        print(f"\n{'='*60}")
        print(f"CAPTURED — saved to:\n  {out_file}")
        print(f"{'='*60}")
        print(output)
        print(f"\n{'='*60}")
        print("Send the training_*.json file to Claude.")
        print(f"{'='*60}\n")

        await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
