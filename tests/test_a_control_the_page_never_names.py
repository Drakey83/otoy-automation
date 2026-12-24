"""A control the page names nothing is still found, by the value it is showing.

READ OFF TWO CONSECUTIVE LIVE RUNS. Hi3D and Hi3D (Multi-view) failed every attempt of both,
with the site listing its whole enum back:

    "To ensure your request is processed correctly, please select a valid image size:
     512, 1024, 1536, 1536pro, 1536fast, or 1536profast."

The first diagnosis was wrong, and it is worth writing down why. The enum WAS being narrowed
correctly — `resolution` is legal only as the `model` field allows, v2.1 accepts two of the six,
and both filling passes had been taught to agree on 1536pro. None of that was ever reaching the
page. Discovery shows why:

    settings: [{"type": "button_group", "label": "Model Selection",
                "options": ["Hitem3dv2.1", "512"]}, ...]

Two dropdown triggers side by side, each showing its current value, under one heading that says
"Model Selection". There is no label anywhere on either form matching "Resolution" or
"resolution", so the setter returned 'no-label' and did nothing at all — leaving model=v2.1 with
resolution=512, which is exactly the pair the site refuses. The value listed FIRST in the
refusal was the one sitting in the box.

WHAT MAKES FINDING IT BY VALUE SAFE. All seventeen of Hi3D's published enum values belong to
exactly one field each — "512" can only be `resolution`, "hitem3dv2.1" can only be `model`. So
the control is not ambiguous; it just has to be found by what it SHOWS rather than by a name the
page never wrote. Requiring exactly one such element on the whole page is what keeps a value two
fields share from picking the wrong control, and most of this suite is about that guard.

AND IT MUST BE THE PUBLISHED LIST, NOT THE NARROWED ONE. By the time the setter runs, `allowed`
is down to ['1536pro'] and the trigger is showing one of the other five. A fallback that matched
on the narrowed list would recognise nothing — which is the shape of the original bug, one layer
further in.
"""
import asyncio
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


from oa_widgets import _ensure_enum_field                                # noqa: E402

PUBLISHED = ["512", "1024", "1536", "1536pro", "1536fast", "1536profast"]
ALLOWED = ["1536pro"]                       # what the partner rule leaves legal for v2.1


def hi3d_form(second_trigger="512"):
    """Hi3D's own shape: two triggers under one heading, and no 'Resolution' anywhere."""
    return """<!doctype html><body>
    <div class="row"><div class="generation-field-label">Model Selection</div>
      <div id="grp" style="display:flex">
        <button id="model" style="width:200px;height:30px">Hitem3dv2.1</button>
        <button id="res" style="width:200px;height:30px">%s</button>
      </div></div>
    <div id="pop" style="display:none"></div>
    <script>
      document.getElementById('res').addEventListener('click', () => {
        const p = document.getElementById('pop');
        p.style.display = 'block';
        p.innerHTML = %s.map(v =>
          `<div role="option" style="height:20px">${v}</div>`).join('');
        p.querySelectorAll('[role=option]').forEach(o =>
          o.addEventListener('click', () => {
            document.getElementById('res').textContent = o.textContent;
            p.style.display = 'none';
          }));
      });
      document.getElementById('model').addEventListener('click',
        () => document.body.setAttribute('data-model-opened', '1'));
    </script></body>""" % (second_trigger, str(PUBLISHED).replace("'", '"'))


async def main():
    from playwright.async_api import async_playwright
    global ok
    async with async_playwright() as pw:
        b = await pw.chromium.launch()
        try:
            print("\nHI3D'S OWN FORM: two triggers, one heading, no 'Resolution' on the page")
            pg = await b.new_page()
            await pg.set_content(hi3d_form())
            await _ensure_enum_field(pg, "Resolution", ALLOWED, key="resolution",
                                     published=PUBLISHED)
            await pg.wait_for_timeout(250)
            res = await pg.eval_on_selector("#res", "e => e.textContent.trim()")
            model = await pg.eval_on_selector("#model", "e => e.textContent.trim()")
            drift = await pg.evaluate("() => document.body.getAttribute('data-model-opened')")
            chk("the resolution trigger was set to a legal value", res == "1536pro",
                f"it still reads {res!r} — the site refuses v2.1 with anything but "
                f"1536fast/1536pro, and lists all six back")
            chk("  and the neighbouring MODEL trigger was not touched", model == "Hitem3dv2.1",
                f"it reads {model!r}")
            chk("  and the model picker was never even opened", not drift,
                "opening the trigger beside it and choosing from that list is the model drift "
                "this whole branch exists to prevent")
            await pg.close()

            print("\n...and the NARROWED list alone could not have found it")
            # The trigger shows 512; allowed is ['1536pro']. If the fallback matched on the
            # narrowed list it would see nothing, which is the original bug one layer in.
            pg = await b.new_page()
            await pg.set_content(hi3d_form())
            await _ensure_enum_field(pg, "Resolution", ALLOWED, key="resolution",
                                     published=ALLOWED)
            await pg.wait_for_timeout(200)
            chk("with only the narrowed list, nothing is found",
                await pg.eval_on_selector("#res", "e => e.textContent.trim()") == "512",
                "this documents WHY the published list is passed — if this ever starts "
                "passing, the distinction has been lost and Hi3D will regress silently")
            await pg.close()

            print("\n...and a value TWO controls could be showing is left alone")
            # The whole safety of this rests on the value naming exactly one control.
            pg = await b.new_page()
            await pg.set_content("""<!doctype html><body>
              <div class="generation-field-label">Settings</div>
              <button id="a" style="width:200px;height:30px">512</button>
              <button id="b" style="width:200px;height:30px">512</button>
              </body>""")
            await _ensure_enum_field(pg, "Resolution", ALLOWED, key="resolution",
                                     published=PUBLISHED)
            await pg.wait_for_timeout(200)
            both = await pg.eval_on_selector_all(
                "#a,#b", "els => els.map(e => e.textContent.trim())")
            chk("two candidates means the page really is ambiguous — nothing is set",
                both == ["512", "512"],
                f"got {both}; guessing between them can set the wrong field, which is worse "
                f"than the honest failure the site would have reported")
            await pg.close()

            print("\n...and a form that DOES name the control still works as before")
            pg = await b.new_page()
            await pg.set_content("""<!doctype html><body>
              <div class="row"><div class="generation-field-label">Resolution</div>
                <div><button id="r" style="width:200px;height:30px">512</button></div></div>
              <div id="pop" style="display:none"></div>
              <script>
                document.getElementById('r').addEventListener('click', () => {
                  const p = document.getElementById('pop');
                  p.style.display = 'block';
                  p.innerHTML = '<div role="option" style="height:20px">1536pro</div>';
                  p.querySelector('[role=option]').addEventListener('click', e => {
                    document.getElementById('r').textContent = e.target.textContent;
                    p.style.display = 'none'; });
                });
              </script></body>""")
            await _ensure_enum_field(pg, "Resolution", ALLOWED, key="resolution",
                                     published=PUBLISHED)
            await pg.wait_for_timeout(250)
            chk("the labelled path is unchanged",
                await pg.eval_on_selector("#r", "e => e.textContent.trim()") == "1536pro",
                "the fallback must run only when the label finds nothing, never instead of it")
            await pg.close()
        finally:
            await b.close()


asyncio.run(main())
print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
