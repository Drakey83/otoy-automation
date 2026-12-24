# ANSWERED — kept for the reasoning, not as an open list

> **STATUS: HISTORY.** This is a record of work that was planned and has since been
> done; every question below was answered on 13 August 2026. It is kept for the reasoning.

**Every question below was answered on 13 August and the work is done.** This file is history now.
It stays because the answers are the reasoning behind several decisions that would otherwise look
arbitrary — the type scale is B, the palette went back to teal, the heart became one control with
four states — and a decision with no recorded why gets undone by the next person who finds it odd.

If you are looking for what is still outstanding, this is not that list. Nothing here is open.

---

*Originally: written overnight, 13 August. Each of these was something I stopped at because the
answer changed what I built, not because it was hard.*

---

## A. Design calls — these are taste, and taste is yours

**1. The metrics band.** Six large tiles across the top, and two of them — *Total* and *Remaining*
— say what the line above them already says. Do you want it tightened to four, or left as is?

**2. Telling *Started* from *Confirmed*.** These are the two halves of a result: submitted, then
verified against the site's own history. Right now both are a green tick and the only difference
is the shade of green, over a generated picture at half opacity. Should *Confirmed* get a second
mark — a double tick, or a filled ring — so the difference survives a glance?

**3. The two hearts on the Storefront.** One is the site's favourite, one is yours. They are two
shades of red/pink and the only thing that tells them apart is a written key. Make one an outline
and one filled, so the shape carries it instead of the colour?

**4. The 52 tooltips that use the browser's own yellow box.** They take about a second to appear,
ignore the app's theme entirely, and never show for keyboard users. The app has its own bubble,
used 17 times. Move all 52 onto it? (The only cost: they appear instantly, which some people find
busier.)

**5. The aurora glow is still teal.** When you went back to the old palette that came with it, so
this is probably right — but if the app still reads bluer than you want, the glow is the largest
remaining surface and it is a one-line change.

**6. The `GENERATION PIPELINE` eyebrow.** It used to be 6.5px and came up to the readable floor
with everything else, so it is noticeably bigger. Leave it, or shrink it back as a named
exception like the build stamp?

---

## B. Behaviour calls — these cost credits or hide failures, so they are yours

**7. Vague site errors currently get unlimited free retries.** When the site returns something
like "something went wrong", the engine treats it as weather rather than a verdict and re-queues
it without counting an attempt. It is bounded only by the run's overall time limits, not by the
three-attempt cap. That means real credits on a model that may be deterministically broken.
Should a vague error consume an attempt like any other?

**8. A generation that comes back nearly black.** The site produced it, so it is not our failure —
but a card showing a black rectangle looks like our bug. Should the card say "this result is
almost entirely black" so it reads as a site result rather than a broken picture?

**9. The empty-success bug you deferred.** A job that finishes with no output at all still reports
*Success*. I did not touch it because the fix shape needs your call: should it be a failure, a
warning, or a third state?

---

## C. Things I need your machine for

**10. The 33 browser tests have never run this session.** They drive a real Chromium and share the
app's signed-in profile, so they cannot run while you have the app open. They need about ten
minutes with the app closed. When suits?

**11. Should I build an end-to-end test?** Right now nothing runs a model from start to finish —
not even a fake one. I would build a synthetic model page (a form, a Create button, a stubbed
queue) and drive one model through fill → submit → confirm. It is the single biggest hole in the
testing, and it is what would have caught the split that shipped fourteen broken references. It is
also a day's work rather than an hour's.

**12. Grid virtualization.** All 1,147 catalogue cards stay in the page forever — roughly ten
thousand elements. Rendering only the visible ones is the biggest remaining speed win, and the
scrollbar stays exact. The risk is that scrolling behaves subtly differently and I cannot check
that without your eyes on it. Want it?

---

## Still on my list, needing nothing from you

These are next and I will keep going: the sidebar's ten container shapes collapsed to a few, the
spacing scale, the three timers that re-measure the layout every half second forever, the search
box that re-does 1,147 fuzzy matches per keystroke, and tests that actually import the
form-filling code instead of reading it as text.
