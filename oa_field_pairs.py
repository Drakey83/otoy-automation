"""One field's legal values, when a DIFFERENT field is what decides them.

A published enum can be only half a rule. Hi3D's `resolution` enumerates six values and its
`model` decides which of them are legal — v2.1 accepts two of the six — so picking uniformly
from the published list is wrong two times in three. The site says as much when it refuses:
"please select a valid image size: 512, 1024, 1536, 1536pro, 1536fast, or 1536profast", listing
the whole enum back while rejecting the member of it we sent.

WHY THIS IS ITS OWN MODULE. It was written inside oa_model_knowledge, which is where reading a
model's published schema belongs and where it would have gone on living quite happily. That
module grew by three hundred code lines in a single session, all of it individually reasonable,
which is exactly the shape of the decay this project has already paid for twice — twenty-three
font sizes, seventeen corner radii, nobody noticing any single addition. This group is the part
that comes out cleanly: nothing in oa_model_knowledge calls it, so the edge runs one way and the
graph stays a DAG.

It reads schemas and returns findings. It never touches a page.
"""
import re

from oa_model_knowledge import (_the_field_this_names, _the_label_this_model_really_uses,
                                refused_options_for,
                                accepted_options_for,
                                schema_for,
                                the_label_the_site_shows_for,
                                the_enum_a_field_publishes)


# "Supported values depend on the model: v1.5/v2.0 accept 512, 1024, 1536 and 1536pro; v2.1
# accepts 1536fast and 1536pro; scene-portraitv1.5 accepts 1536" — a published enum that is only
# HALF the rule. Every one of those six values is legal for the field and illegal for most of the
# model versions, and which one applies is decided by a DIFFERENT field.
_DEPENDS_ON_FIELD = re.compile(
    r"depend(?:s|ing)?\s+on\s+the\s+([a-z][a-z _-]{1,28}?)\s*[:.,]", re.I)
# "v1.5/v2.0 accept 512, 1024, 1536 and 1536pro" — subject, then the values that go with it.
_CLAUSE_ACCEPTS = re.compile(
    r"([\w.-]+(?:\s*/\s*[\w.-]+)*)\s+accepts?\s+([^;.]+)", re.I)


def _partner_rule(model_name, field_name):
    """(partner_field, {partner_value: [values legal with it]}) — or None. Shared by both readers.

    HI3D PUBLISHES SIX RESOLUTIONS AND ACCEPTS TWO. `resolution` enumerates 512, 1024, 1536,
    1536pro, 1536fast and 1536profast; `model` defaults to hitem3dv2.1; and v2.1 takes only
    1536fast and 1536pro. Picking any published value at random is therefore wrong two times in
    three, which is exactly what the run did — "please select a valid image size: 512, 1024,
    1536, 1536pro, 1536fast, or 1536profast", the site listing the whole enum back at us while
    rejecting the member of it we sent.

    The mapping is written out in the field's own description, one clause per model version. What
    makes it readable is that the clause subjects are SUFFIXES of the partner's enum members —
    'v2.1' of 'hitem3dv2.1' — so the longest subject that is a substring of a partner value is
    the clause that governs it. That resolution matters: 'v1.5' is inside 'scene-portraitv1.5'
    too, and the shorter match is the wrong one.

    THE PARTNER IS FOUND BY MATCHING, NOT BY BEING NAMED. Hi3D and Hi3D (Multi-view) introduce
    the rule with "Supported values depend on the model:", and reading that phrase is enough for
    them — but Hi3D (Texture) carries the identical mapping and never says "depend": it opens
    straight into "hitem3dv1.5 accepts 512, 1024, 1536 and 1536pro; scene-portraitv1.5 accepts
    1536". Requiring the phrase would have fixed two of the three siblings and left the third
    failing the same way, so the phrase is a hint that breaks ties and the clause subjects
    themselves are what identify the partner. Two distinct partner values must be governed
    before a field counts as dependent, which is what keeps ordinary prose from qualifying.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    spec = props.get(field_name) if isinstance(props, dict) else None
    if not isinstance(spec, dict):
        return None
    desc = spec.get('description') or ''
    mine = [str(v) for v in the_enum_a_field_publishes(spec) if v is not None]
    if not mine:
        return None
    # Each clause: the values it names, once per subject it names them for.
    clauses = []
    for subjects, listed in _CLAUSE_ACCEPTS.findall(desc):
        allowed = [v for v in mine if re.search(r"(?<![\w.])%s(?![\w.])" % re.escape(v), listed)]
        if not allowed:
            continue
        for subject in re.split(r"\s*/\s*", subjects.strip()):
            if subject:
                clauses.append((subject.lower(), allowed))
    if not clauses:
        return None
    named = _DEPENDS_ON_FIELD.search(desc)
    hinted = _the_field_this_names(named.group(1), props) if named else None
    best = None
    for other, other_spec in props.items():
        if other == field_name or not isinstance(other_spec, dict):
            continue
        mapped = {}
        for value in (str(v) for v in the_enum_a_field_publishes(other_spec) if v is not None):
            low = value.lower()
            hit = max((c for c in clauses if c[0] in low), key=lambda c: len(c[0]), default=None)
            if hit:
                mapped[value] = list(hit[1])
        if len(mapped) < 2:
            continue
        rank = (other == hinted, len(mapped))
        if best is None or rank > best[0]:
            best = (rank, other, mapped)
    return (best[1], best[2]) if best else None


def a_pair_that_agrees(model_name, field_name):
    """(partner_field, partner_value, [values]) for a partner-dependent field — or None.

    PIN BOTH HALVES OR NEITHER. Narrowing this field alone still loses whenever the partner is
    left at a value that disagrees with what we picked, and the two controls are filled
    independently, in page order, by a sweep that has no idea they are related. So the caller is
    handed one partner value AND the values that go with it, and pins the pair together.

    The partner's own default is preferred, because it is what the site uses when the control
    isn't on the page at all — pinning to anything else would be a guess that only holds while
    the form happens to render both. Failing that, the partner value with the most room.
    """
    rule = _partner_rule(model_name, field_name)
    if not rule:
        return None
    partner, allowed = rule
    props = (schema_for(model_name) or {}).get('properties') or {}
    fallback = (props.get(partner) or {}).get('default')
    chosen = str(fallback) if fallback is not None and str(fallback) in allowed else None
    if chosen is None:
        chosen = max(allowed, key=lambda v: len(allowed[v]))
    return partner, chosen, _the_least_exotic(allowed, allowed[chosen])


def _the_least_exotic(mapping, candidates):
    """Of the values legal for the chosen partner, keep those the WHOLE mapping leans on most.

    THE SCHEMA CAN BE WRONG ABOUT ITS OWN VALUES, and Hi3D (Multi-view) is where that showed.
    Its description says v2.1 accepts 1536fast and 1536pro; the site accepts 1536pro and answers
    "Please select '1536pro' for your image" for the other. The picker chooses at random from
    what it is given, so offering both is a coin flip between a value that works and one the
    site documents and refuses.

    Counting across the whole mapping breaks the tie without inventing anything: 1536pro is
    listed for five of the six model versions and 1536fast for exactly one. A value the site
    repeats everywhere is the least likely to be the entry its own documentation got wrong.

    THE COST, stated plainly: where this narrows, the run stops exercising the values it drops,
    and one of them might work. That is the right trade only because the alternative measured
    worse — a documented-but-refused value fails half the runs and is reported as a site bug it
    is not. Anything the site has actually accepted is protected upstream: the enum pass
    intersects with the learned list BEFORE this is reached, so a value proven to work is never
    dropped for being rare.
    """
    counts = {}
    for values in mapping.values():
        for value in values:
            counts[value] = counts.get(value, 0) + 1
    if not candidates:
        return list(candidates)
    best = max(counts.get(v, 0) for v in candidates)
    return [v for v in candidates if counts.get(v, 0) == best]


# "Apply an animation preset to the rigged model. Requires enable_rigging to be true." — a
# prerequisite stated as plainly as a sentence can state one, naming the field and the value.
_REQUIRES_FIELD_SET = re.compile(
    r"requires?\s+[`'\"]?([a-z][a-z0-9_]{2,40})[`'\"]?\s+to\s+be\s+(true|false)\b", re.I)


def the_switch_a_field_requires(model_name):
    """[(field, partner, must_be_on)] — switches that only work when another switch is set.

    MESHY v7 SAID IT AND WE DID NOT READ IT. `enable_animation` is described "Apply an animation
    preset to the rigged model. Requires enable_rigging to be true." The sweep flips switches
    independently, so roughly half the time it turned animation on and left rigging off, and the
    site refused: "To animate your model, please ensure rigging is also enabled."

    That is why it looked like a regression when it appeared in the sweep of 29 August and was
    not one: the model had passed the run before on a lucky roll of the same coin. An
    intermittent failure with a published cure is the worst kind to leave — it is blamed on the
    site, and it comes back.

    Sixteen fields across five Meshy variants publish this, and neither existing reader saw any
    of them: conditional_requirements_for is built for "required when X is set" and
    values_a_switch_requires for a switch wanting a VALUE, while this names a partner switch and
    the state it must be in. Only pairs where the partner is a real field of the same model are
    returned, so a sentence mentioning something that is not on this form is ignored.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return []
    out = []
    for field, spec in props.items():
        if not isinstance(spec, dict):
            continue
        found = _REQUIRES_FIELD_SET.search(spec.get('description') or '')
        if not found:
            continue
        partner, want = found.group(1), found.group(2).lower() == 'true'
        if partner in props and partner != field:
            out.append((field, partner, want))
    return out


def the_values_to_offer(model_name, field_name):
    """The values this field should be offered when a partner rule governs it — or None.

    TWO PASSES CHOOSE THE VALUE FOR ONE CONTROL, and only one of them knew about the partner
    rule. The sweep pins the pair (see a_pair_that_agrees); the schema-driven enum pass picks
    independently from what the site has previously accepted. Whichever ran last won, and on
    Hi3D (Multi-view) that was the enum pass:

        enum [Resolution]: the site has refused ['1536fast', '1536profast'] here before
                           — choosing from ['512', '1024', '1536', '1536pro']

    Every one of those four is legal for v1.5/v2.0 and refused for v2.1, which is the version
    the model defaults to and the sweep had pinned. So the app narrowed correctly, from a list
    the site really did give it, straight onto a value that could not work.

    Answers for BOTH SIDES of a rule, because pinning one half is what failed: a dependent field
    gets the values its partner allows, and a partner gets the single value the pair agreed on.
    """
    pair = a_pair_that_agrees(model_name, field_name)
    if pair:
        return list(pair[2])
    props = (schema_for(model_name) or {}).get('properties') or {}
    for other in (props if isinstance(props, dict) else {}):
        if other == field_name:
            continue
        rule = a_pair_that_agrees(model_name, other)
        if rule and rule[0] == field_name:
            return [rule[1]]
    return None


def values_a_partner_allows(model_name, label, options=None):
    """the_values_to_offer, addressed by whatever the caller was able to call the control.

    The repair layer works in labels — it is handed whatever the refusal called the field, or
    what the form shows above it — while the schema is keyed by field. Matching on both the page
    heading and the raw key covers the two easy cases.

    AND THE THIRD, WHICH IS THE ONE THAT ACTUALLY BIT. A refusal calls a field whatever its
    sentence needed: Hi3D's says "please select a valid image size", while the page heads that
    control "Resolution" and the schema calls it `resolution`. Neither of the two matches above
    fires on "image size", so the filter silently did nothing and the repair set 1536fast — a
    value the site documents for this model version and refuses. The model still passed, because
    a later attempt named the field differently and was filtered; a fix that only works when the
    site happens to phrase it one way is not a fix.

    The VALUES identify the field where the words do not, which is the same reasoning
    remember_accepted_options already uses to file a lesson under a heading that exists: a list
    the site says is acceptable is a subset of exactly one field's published options.
    """
    props = (schema_for(model_name) or {}).get('properties') or {}
    if not isinstance(props, dict):
        return None
    flat = lambda s: re.sub(r'[^a-z0-9]', '', str(s or '').lower())   # noqa: E731
    want = flat(label)
    for field in props:
        if want and (flat(field) == want
                     or flat(the_label_the_site_shows_for(model_name, field)) == want):
            return the_values_to_offer(model_name, field)
    resolved = _the_label_this_model_really_uses(model_name, label, options or [])
    if resolved and flat(resolved) != want:
        for field in props:
            if flat(the_label_the_site_shows_for(model_name, field)) == flat(resolved):
                return the_values_to_offer(model_name, field)
    return None


def the_values_worth_offering(model_name, platform_name, key, title, published):
    """The published options for one field, minus everything already known to fail.

    THE ONE PLACE THAT DECIDES. Two passes fill enums and only one of them narrowed. The other,
    _enforce_schema_enum_selection, is a failsafe that runs LAST — after the careful pass has
    chosen — and it re-picked from the raw published list, longest token first. On Hi3D that
    orders 1536profast ahead of every other value, so the failsafe overwrote a correct 1536pro
    with the one value the site names when it refuses:

        "The resolution you selected, '1536profast', is not supported.
         Please choose from '1536fast' or '1536pro' for image generation."

    Both Hi3D models spent all three attempts that way, and the run reported them as the site
    refusing its own documented values. The narrowing was never wrong; it just wasn't reached
    from here. That is the third time this shape has cost a model a whole run — a reader that
    works, and a later pass that does not route through it — so the answer is one function both
    callers ask rather than a second copy of the logic.

    Returns (values, notes): the notes are what the caller should print, because a narrowing
    nobody can see in the log is indistinguishable from one that never happened.
    """
    values, notes = list(published), []
    # WHAT THIS SERVER HAS ALREADY REFUSED, subtracted first. The accept-list below only exists
    # when the rejection LISTED its alternatives; plenty name a field, refuse a value and offer
    # nothing ("The voice you selected is no longer available"), and without this the sweep can
    # hand back the very value that was just turned down.
    try:
        no = refused_options_for(model_name, platform_name, title)
    except Exception:
        no = None
    if no:
        _kept = [o for o in values if str(o) not in {str(x) for x in no}]
        # NEVER TO NOTHING. A field whose every published value has been refused at some point
        # is telling us something about the site, not about which value to send — and emptying
        # it here would leave the control unset, which fails differently and less usefully.
        if _kept and len(_kept) < len(values):
            notes.append("dropping %s, which this model has refused before" % (sorted(
                set(map(str, values)) - set(map(str, _kept))),))
            values = _kept
    try:
        ok = accepted_options_for(model_name, platform_name, title)
    except Exception:
        ok = None
    if ok:
        narrowed = [o for o in values if str(o) in {str(x) for x in ok}]
        if narrowed and len(narrowed) < len(values):
            notes.append("the site has refused %s here before — choosing from %s"
                         % (sorted(set(map(str, values)) - set(map(str, narrowed))), narrowed))
            values = narrowed
    try:
        pair_vals = the_values_to_offer(platform_name or model_name, key)
    except Exception:
        pair_vals = None
    if pair_vals:
        both = [o for o in values if str(o) in {str(v) for v in pair_vals}]
        # WHEN THE TWO DISAGREE COMPLETELY THE PUBLISHED RULE WINS, which is what the comment
        # at the original call site always said and what the code there could not do: it fell
        # back to the same intersection it had just found empty, so the fallback never fired.
        # Measured against `published` instead, a refusal recorded under a DIFFERENT setting of
        # the partner is correctly treated as the weaker evidence.
        use = both or [o for o in pair_vals if str(o) in {str(e) for e in published}]
        if use and len(use) < len(values):
            notes.append("another field on this form decides what is legal here — "
                         "choosing from %s" % (use,))
            values = use
    return values, notes
