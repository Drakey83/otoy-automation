"""No label in the app is cut off or wrapped by the size of the type.

REPORTED TWICE, in these words: "the UI spacing of all of this looks weird, its like you made the
font larger but never came back and made the spacing and UI flow with it", and then "it still
looks aweful after you made the text larger".

Both were right, and the damage was measurable. In the running app:

    'Unpublished'     needed 67px, had 49  ->  "Unpubl…"
    'My Favorites'    needed 68px, had 62  ->  "My Favor…"
    'Send to Slack'   needed 94px, had 84  ->  wrapped onto two lines, so that row stood taller
                                               than the Claude row beside it and the pair read
                                               as broken

The room went two ways. The type scale went up and the paddings around it did not follow, and the
quick-group COUNT is variable width — so the row with 127 in it had thirteen pixels less for its
label than the row with 9. A row punished for the size of its own number is the complaint exactly.

WHY A SUITE AND NOT A LOOK. This is the third time type size and spacing have gone out of step,
and each time it was found by somebody looking at the screen rather than by anything failing. The
question "does this text fit in the box it was given" is arithmetic — the string's own width in
its own font, against its box — so it can be asked of every label in the app at once, on every
commit, instead of being noticed.

MEASURED IN A REAL BROWSER at the app's real widths. A stylesheet cannot answer it: whether a
label fits depends on the font that actually loaded, the width its flex siblings left it, and the
digits in the number beside it.
"""

import asyncio
import os
import socket
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# EVERY LEAF OF TEXT, against the box it was given.
#
#   clipped   the string is wider than its box and the box hides the overflow, so the reader
#             gets "Unpubl…" where the app means "Unpublished"
#   wrapped   the string is wider than its box and the box grew a second line for it, so that
#             row is taller than its neighbours and the rhythm breaks
#
# A button is taller than its line height because of its own padding, which is not a wrap — so a
# wrap needs BOTH a box at least two line-heights tall AND a string too wide to fit on one.
PROBE = """() => {
    const out = []
    const probe = document.createElement('span')
    probe.style.cssText = 'position:fixed;left:-9999px;top:0;white-space:pre;visibility:hidden'
    document.body.appendChild(probe)
    for (const el of document.querySelectorAll('span,div,button,label,h1,h2,h3,h4,p,td,th,a')) {
        if (el.children.length) continue                     // leaves only
        const t = (el.textContent || '').trim()
        if (!t || t.length > 40) continue                    // a paragraph is meant to wrap
        const r = el.getBoundingClientRect()
        if (r.width < 8 || r.height < 4) continue            // not on screen
        const cs = getComputedStyle(el)
        if (cs.whiteSpace === 'pre-wrap' || cs.whiteSpace === 'pre-line') continue
        probe.style.font = cs.font
        probe.style.fontWeight = cs.fontWeight
        probe.style.fontSize = cs.fontSize
        probe.style.fontFamily = cs.fontFamily
        probe.style.letterSpacing = cs.letterSpacing
        probe.style.textTransform = cs.textTransform
        probe.textContent = t
        const natural = probe.getBoundingClientRect().width
        const tooWide = natural > r.width + 1.5              // a pixel of rounding is not a bug
        if (!tooWide) continue
        const lh = parseFloat(cs.lineHeight || '0')
        const clipped = cs.textOverflow === 'ellipsis' || cs.overflow === 'hidden'
        const wrapped = lh > 0 && r.height >= lh * 1.9
        if (!clipped && !wrapped) continue
        out.push({text: t, box: Math.round(r.width), needs: Math.round(natural),
                  short: Math.round(natural - r.width), font: cs.fontSize,
                  why: clipped ? 'clipped' : 'wrapped',
                  cls: (typeof el.className === 'string' ? el.className : '').slice(0, 40)})
    }
    probe.remove()
    return out
}"""

# A LABEL ALLOWED TO SHORTEN. Model names are the app's data, not its wording — a catalogue of
# 1,147 of them contains names no sidebar could hold, and cutting one short with an ellipsis is
# the right answer. The app's OWN words are what must fit.
DATA_TEXT = ("Bytedance", "Kling", "Seedance", "Wan ", "LTX", "Luma", "Pixverse", "HeyGen",
             "Framepack", "Moonvalley", "Hunyuan", "Veo", "FLUX", "Sora", "Grok", "Marey",
             "InfiniTalk", "OmniHuman", "Avatar", "Meshy", "Rodin", "Decart", "Pika", "Veed",
             "Sync-", "Chatterbox", "Nemotron", "Kandinsky", "Alibaba", "Hyper3D")


async def main():
    from playwright.async_api import async_playwright
    port = free_port()
    env = dict(os.environ, OTOY_PORT=str(port))
    srv = subprocess.Popen([sys.executable, "-X", "utf8", os.path.join(BASE, "server.py"),
                            "--no-browser", "--port", str(port)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    try:
        for _ in range(60):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                    break
            except OSError:
                time.sleep(0.25)
        async with async_playwright() as p:
            b = await p.chromium.launch()
            # TWO WINDOW SHAPES, because the sidebar swaps in a compact form when the window is
            # too short — a different set of labels in different boxes, which the tall shape
            # never renders at all. 1500x1000 is what the shell asks for; 1500x680 is short
            # enough to bring out the compact rows.
            pg = await b.new_page(viewport={"width": 1500, "height": 1000})
            await pg.goto("http://127.0.0.1:%d/_ui/index.html" % port,
                          wait_until="domcontentloaded")
            await pg.wait_for_timeout(4000)
            for label, size in (("the window the app opens at", {"width": 1500, "height": 1000}),
                                ("a short window, where the compact rows appear",
                                 {"width": 1500, "height": 680})):
                await pg.set_viewport_size(size)
                await pg.wait_for_timeout(900)
                rows = await pg.evaluate(PROBE)
                ours = [r for r in rows
                        if not any(d.lower() in r["text"].lower() for d in DATA_TEXT)]
                for r in ours:
                    print("      %-9s %-20r box=%-5s needs=%-5s short=%-4s %s"
                          % (r["why"], r["text"], r["box"], r["needs"], r["short"], r["font"]))
                chk("nothing the app says is cut off in %s (%d)" % (label, len(ours)),
                    not ours,
                    "each line above is a label that no longer fits the box it was given — the "
                    "spacing did not follow the type size")
            await pg.set_viewport_size({"width": 1500, "height": 1000})
            # AND THE MEASUREMENT WORKS. A probe that finds nothing because it is broken passes
            # this suite silently, which is the fifth way a check goes blind. So it is shown a
            # label that cannot possibly fit and must report it.
            await pg.evaluate("""() => {
                const d = document.createElement('div')
                d.style.cssText = 'position:fixed;left:0;top:0;width:20px;overflow:hidden;'
                                + 'text-overflow:ellipsis;white-space:nowrap;font-size:13px'
                d.textContent = 'A label far too long for twenty pixels'
                d.id = 'otoy-canary'
                document.body.appendChild(d)
            }""")
            again = await pg.evaluate(PROBE)
            chk("  and the measurement can see one when it is there",
                any(r["text"].startswith("A label far too long") for r in again),
                "the probe found nothing because it is broken, not because nothing is wrong")
            await b.close()
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except Exception:
            srv.kill()


asyncio.run(main())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
