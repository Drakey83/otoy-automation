"""A leftover picture from the previous model does not count as a filled slot.

SIX OF THE ELEVEN FAILURES in the run of 20 August, and every one of them a model whose schema
requires image_url:

    Framepack                        Missing value for field "Image Url"
    Kling Video v1 - AI Avatar [Pro] Missing value for field "Image Url"
    Bytedance - Lynx                 Could not click Create — every required field is filled
    Kling Video v2.1 [Pro]           Could not click Create — every required field is filled
    Kling Video v2.5 [Pro] Turbo     Could not click Create — every required field is filled
    Kling Video v2.5 [Standard] Turbo  Could not click Create — every required field is filled

Every one of them passed when run on its own — proven live, twice, before this was found — for
the reason that turned out to BE the bug: on its own there is no previous model's picture to
inherit. These models share one route and the site does not reset its React state on a model
switch, so the form opens still showing the last model's image.

AND AN UPLOADED THUMBNAIL REPLACES THE "Browse" BUTTON. That is what the emptiness check
counts, so a leftover thumbnail reads as "nothing left to fill" exactly like a real upload
does. The safety net returned without acting, Create was pressed on a form whose real value
was empty, and the site either said so plainly or refused to submit and said nothing at all.

THE ANSWER WAS ALREADY WRITTEN DOWN, beside _SLOT_LOADED: "we KNOW what we uploaded — so we ask
ourselves instead of asking the page". This applies it to the required-file net. The DOM is
still trusted to say "filled" once our own record agrees the required types are covered; it is
no longer trusted to say so on its own.

TWO PLACES, because closing one leaves the other: the early return, and the per-type guard
inside the loop that exists to stop audio being dumped into a filled image slot. Both asked the
page the same question and got the same wrong answer one step apart.

AND THE FAILURE MESSAGE WAS WORSE THAN VAGUE — it was false. The chain that explains a dead
Create asks the schema about text and URL boxes, asks the form which controls IT marks Required,
and asks the page for an error message. Nothing in it asked about a FILE slot, so all four of
those models reported "every required field is filled" about a form with an empty image slot.
"""

import ast
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")
ok = True


def chk(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else "   " + extra))
    ok = ok and bool(cond)


import oa_upload as up                                                 # noqa: E402

UP_SRC = io.open(os.path.join(BASE, "oa_upload.py"), encoding="utf-8").read()
# the schema net moved to oa_platform_picks at the E5 cut; the describer stayed in oa_upload
PICKS_SRC = io.open(os.path.join(BASE, "oa_platform_picks.py"), encoding="utf-8").read()
import oa_platform_picks as picks                                      # noqa: E402


def body_of(src, name):
    """The source of one function, bounded by the next top-level declaration.

    Bounded by the AST rather than by a fixed slice or a search for "\\ndef " — a neighbour
    declared `async def` broke the second of those in this project once, and a function growing
    past a hand-picked character count broke the first.
    """
    tree = ast.parse(src)
    for node in tree.body:
        if getattr(node, "name", None) == name:
            return "\n".join(src.splitlines()[node.lineno - 1:node.end_lineno])
    return ""


print("1. THE REQUIRED-FILE NET ASKS OUR OWN RECORD, NOT ONLY THE PAGE")
net = body_of(PICKS_SRC, "_ensure_schema_file_inputs")
chk("the net was found in the source", bool(net), "the function was renamed or removed")

# ASKED OF THE CODE WITH THE COMMENTS STRIPPED, and it matters here more than usual.
#
# The first version of this check searched the raw source, and the comment explaining the fix
# names _has_unfilled_required_media_slot in its opening line — so the check found the prose
# describing the bug, decided the call site was earlier in the function than it is, and failed
# a fix that was correctly in place. A source check that matches its own documentation is a
# recurring failure in this project; ast.unparse gives back the same code with every comment
# gone, which removes the possibility rather than working around it.
CODE = ast.unparse(ast.parse(net))

# THE GATING ITSELF IS PROVEN IN SECTION 5, BY BEHAVIOUR, and that is not tidiness.
#
# There was a check here asking whether our record is consulted before the DOM check. It
# passed a deliberately broken fix — the gating condition replaced by `if False:` — because
# the record was still MENTIONED earlier in the function, as dead code. Presence is not
# dependence, and reading the source cannot tell the two apart. Rather than build fragile
# taint analysis to try, section 5 runs the net against a form in the exact broken state and
# watches what it does; that catches this mutation and both of the others.
#
# What remains here is worth asking of the source and only of the source: that the record is
# read at all, so a rename or removal is caught with a clear name rather than as a confusing
# behavioural failure three sections down.
chk("the net reads our own upload record", "_SLOT_LOADED" in CODE,
    "the net has no access to what we uploaded, so it can only ask the page — and a leftover "
    "thumbnail from the previous model answers 'filled' exactly like a real upload does")

print()
print("2. AND SO DOES THE PER-TYPE GUARD INSIDE THE LOOP")
# Closing only the early return leaves this one, and the net then fails one step later with
# "'image_url' (image) already satisfied — no empty image slot" over a leftover picture.
# Read off the comment-free code for the same reason as section 1: the comment beside this
# guard describes the very condition it is being checked for.
skip_line = [ln for ln in CODE.splitlines()
             if "already satisfied" in ln or "empties.get" in ln]
chk("the 'already satisfied' skip requires that WE filled that type",
    "_we_filled_this_type" in CODE and bool(skip_line),
    "the loop still skips on the page's word, so the fix stops one line short of working and "
    "the net reports \"'image_url' (image) already satisfied\" over a leftover picture")

# ...and it must be recomputed, not read from a snapshot taken before the loop.
assign = [ln for ln in CODE.splitlines() if "_we_filled_this_type =" in ln]
chk("  and recomputed per iteration, not read off a pre-loop snapshot",
    bool(assign) and "_SLOT_LOADED" in assign[0],
    "reading a snapshot taken before the loop means an upload made one iteration ago is "
    "invisible, the guard stays switched off for the rest of the pass, and a model with two "
    "required slots of one type uploads twice into the first")

print()
print("3. THE FAILURE MESSAGE NAMES THE EMPTY SLOT INSTEAD OF DENYING IT")
MAIN = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chain = MAIN[MAIN.index("async def _explain_why_create_would_not_press"):]
chain = chain[:chain.index("\nasync def _confirm_generation_started")]
lie = "every required field is filled and"
chk("the chain asks about required file slots", "_describe_required_media_we_never_filled" in chain,
    "nothing in the chain asks about a picture slot, so a model whose only unmet requirement is "
    "an image reports that every required field is filled — false, and worse than vague")
chk("  and asks BEFORE claiming everything is filled",
    "_describe_required_media_we_never_filled" in chain
    and chain.index("_describe_required_media_we_never_filled") < chain.index(lie),
    "the question is asked after the wrong answer has already been raised, so it changes nothing")

print()
print("4. AND THE DESCRIBER ONLY NAMES WHAT IT IS SURE ABOUT")
# It must not invent a missing field: a slot the SITE filled from a default has no record of
# ours either, and reporting that as missing would send somebody hunting a phantom.
desc = body_of(UP_SRC, "_describe_required_media_we_never_filled")
chk("the describer was found", bool(desc), "renamed or removed")
chk("it reports only schema-required fields", "required" in desc and "properties" in desc,
    "it is guessing at fields the model never asked for")
chk("  and only file-shaped ones", "_schema_file_media_type" in desc,
    "a required TEXT field would be reported as a missing picture")
chk("  and returns nothing rather than raising", "except Exception:" in desc
    and 'return ""' in desc,
    "a diagnostic that throws replaces the real failure with its own")


async def _live():
    """AND THE REAL THING, against a real page — the checks above are about shape.

    Two forms, identical to the DOM: one where a picture is there because we put it there, one
    where a picture is there because the previous model left it. The net must act on the second
    and leave the first alone. This cannot be established by reading the source, because the
    whole bug was that the two are indistinguishable on screen.
    """
    global ok
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch()
        try:
            pg = await b.new_page()
            # A form showing a picture and NO Browse button — exactly what a leftover looks
            # like, and exactly what a real upload looks like.
            await pg.set_content(
                '<body><div><h3>Image Url</h3>'
                '<img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==">'
                '</div></body>')

            up._MODEL_SCHEMAS_FOR_TEST = None
            schema = {"Leftover Model": {"required": ["image_url"],
                                         "properties": {"image_url": {"type": "string",
                                                                      "title": "Image Url"}}}}

            async def fake_load(_page):
                return schema

            real_load = up._load_model_schemas
            up._load_model_schemas = fake_load
            # the net reads its OWN binding in oa_platform_picks since the E5 cut — stub both
            picks._load_model_schemas = fake_load
            try:
                # WITH NO RECORD OF OURS: the required picture must be reported as missing.
                up.reset_slot_record()
                said = await up._describe_required_media_we_never_filled(pg, "Leftover Model")
                chk("a leftover picture is reported as a slot we never filled",
                    "Image Url" in said,
                    "the page shows a picture and no Browse button, so the DOM cannot tell the "
                    "difference — this is the case the whole fix exists for, and it came back "
                    "with %r" % (said,))

                # WITH OUR OWN UPLOAD RECORDED: it must go quiet, or every model that filled
                # its slot correctly would be reported as broken.
                up.record_slot_upload(0, "image")
                said2 = await up._describe_required_media_we_never_filled(pg, "Leftover Model")
                chk("  and a picture WE uploaded is not", said2 == "",
                    "it reported %r about a slot we filled ourselves, which would turn every "
                    "healthy model into a false failure" % (said2,))
                up.reset_slot_record()

                # AND THE NET ITSELF, BY BEHAVIOUR — which is the only way to ask this.
                #
                # The source checks above were written first and one of them passed a
                # deliberately broken fix: asked whether our record is CONSULTED before the
                # DOM check, it answered yes about a record that had been reduced to dead
                # code. Presence is not dependence, and no amount of reading the source
                # settles it. So: run the net against a form that shows a picture and no
                # Browse button — indistinguishable from a real upload, which is the entire
                # bug — and watch whether it tries to upload.
                tried = []

                async def spy_label(_p, path, _words, mtype):
                    tried.append(("by_label", mtype)); return True

                async def spy_plain(_p, path, mtype):
                    tried.append(("plain", mtype)); return True

                # stubbed on oa_platform_picks — the module that READS these names since
                # the E5 cut (structural rule 7: stub where it is read, not where it lives)
                real = (picks._upload_local_file_by_label, picks._upload_local_file,
                        picks._pick_local_media)
                picks._upload_local_file_by_label = spy_label
                picks._upload_local_file = spy_plain
                picks._pick_local_media = lambda *a, **k: "fake.png"
                try:
                    # THE LEFTOVER CASE: nothing of ours in the record, a picture on screen.
                    up.reset_slot_record()
                    tried.clear()
                    await picks._ensure_schema_file_inputs(pg, "Leftover Model")
                    chk("the net uploads over a leftover picture", bool(tried),
                        "it did nothing at all. The form shows a picture with no Browse "
                        "button, so every DOM question answers 'filled' — this is the exact "
                        "state those six models were in when Create was pressed on an empty "
                        "required slot")

                    # THE HEALTHY CASE: we filled it, so the net must keep its hands off.
                    up.reset_slot_record()
                    up.record_slot_upload(0, "image")
                    tried.clear()
                    await picks._ensure_schema_file_inputs(pg, "Leftover Model")
                    chk("  and leaves a picture WE uploaded alone", not tried,
                        "it re-uploaded over our own file (%r). Every model in the queue would "
                        "pay for a second upload, and a model with one required slot would "
                        "have its correct file replaced" % (tried,))
                    up.reset_slot_record()
                finally:
                    (picks._upload_local_file_by_label, picks._upload_local_file,
                     picks._pick_local_media) = real
            finally:
                up._load_model_schemas = real_load
                picks._load_model_schemas = real_load
            await pg.close()
        finally:
            await b.close()


print()
print("5. AGAINST A REAL PAGE")
import asyncio                                                         # noqa: E402
asyncio.run(_live())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
