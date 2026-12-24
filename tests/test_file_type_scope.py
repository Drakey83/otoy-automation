"""The file-type checker must not cry wolf on single-file-input forms.

In a real run it announced three times that an image slot held a video and "fixed" it, then gave
up with "no clear handle — logging only" — on a form where a manual Create succeeded, so the form
was fine.

Cause: every one of these checks finds "this slot's own container" by climbing up from the file
input, stopping when it reaches a container holding more than one file input. On a form with only
ONE file input that stop condition can never fire, so the climb ran its full 8 levels and could
swallow the whole form — picking up an example or result video elsewhere on the page and reporting
it as the contents of the image slot. Same family as the sibling-bleed bug, from the opposite
direction: too WIDE a scope rather than a bled-in sibling.

Both directions matter, so both are checked here: a video that is genuinely in the slot must still
be reported. That second case also proves the shared boundary's JS actually parses — the checker
swallows exceptions, so a broken predicate would turn it into a silent no-op that passes any
false-positive test.
"""
import asyncio, io, os, sys, contextlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
import otoy_automation as auto  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False

# A real form's shape: a small upload widget for one image, and — further up, inside a container
# big enough that the old climb reached it — an unrelated example video.
FALSE_POSITIVE = """
<div id="form" style="width:1200px;height:700px">
  <div style="width:300px;height:200px">
    <label>Input Image</label>
    <input type="file" accept="image/jpeg,image/png">
  </div>
  <div style="width:600px;height:400px">
    <p>Example result</p>
    <video src="x.mp4" width="600" height="400"></video>
  </div>
</div>
"""

# The genuine mismatch: the video is inside the image slot's own widget.
TRUE_POSITIVE = """
<div id="form" style="width:1200px;height:700px">
  <div style="width:300px;height:200px">
    <label>Input Image</label>
    <input type="file" accept="image/jpeg,image/png">
    <video src="x.mp4" width="300" height="200"></video>
  </div>
</div>
"""


async def run():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1200, "height": 800})

        for label, html, should_flag in (("an unrelated example video", FALSE_POSITIVE, False),
                                         ("a video really in the slot", TRUE_POSITIVE, True)):
            await pg.set_content(f"<body style='margin:0'>{html}</body>")
            await pg.wait_for_timeout(150)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                await auto._verify_and_fix_file_types(pg)
            said = "FILE-TYPE MISMATCH" in out.getvalue()
            if should_flag:
                chk(f"{label} IS still reported", said,
                    "a real mismatch went unnoticed — the checker may be a silent no-op")
            else:
                chk(f"{label} is NOT reported", not said,
                    out.getvalue().strip().replace("\n", " | ")[:160])

        # The boundary itself: it must refuse to treat a page-sized container as one slot's scope,
        # while still accepting the widget the input actually lives in.
        await pg.set_content(f"<body style='margin:0'>{FALSE_POSITIVE}</body>")
        await pg.wait_for_timeout(120)
        verdict = await pg.evaluate("""() => {
            const stop = (e) => !e
                || e.querySelectorAll('input[type="file"]').length > 1
                || /^(BODY|HTML|FORM|MAIN|SECTION|ARTICLE)$/.test(e.tagName)
                || e.getBoundingClientRect().width * e.getBoundingClientRect().height
                   > innerWidth * innerHeight * 0.6
            const inp = document.querySelector('input[type=file]')
            return {widget: stop(inp.parentElement), form: stop(document.getElementById('form')),
                    body: stop(document.body)}
        }""")
        chk("the boundary allows the slot's own widget", verdict["widget"] is False, verdict)
        chk("the boundary stops at the form container", verdict["form"] is True, verdict)
        chk("the boundary stops at the body", verdict["body"] is True, verdict)
        await b.close()


asyncio.run(run())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
