"""The interface is measured the same way the engine is.

WHY THIS EXISTS. Python has had a size ratchet for months — `tests/test_structural_budget.py`
enforces a per-module ceiling and a count of long functions, and the history log in that file is
a record of the engine being cut down. The interface had nothing at all. Nine thousand lines
across a hundred files, with two render bodies near a thousand lines apiece, and no number
anywhere that could stop the next one growing.

That asymmetry was nobody's decision. The engine got a ratchet because "it has been split up"
was declared done twice and was wrong both times; the interface simply never had the same
argument, so it never got the same instrument.

MEASURED IN CODE LINES, matching what the Python budget was changed to on 2026-08-17 and for
the same reason: this project's convention is that every fix carries the incident that caused
it, and a ceiling that charges for the explanation is a ceiling that argues against writing one.
QueueCard is 605 code lines inside 1,205 raw — half of that file is why, and that half should
be free.

RECORDED AT TODAY'S REALITY, not at an aspiration. These numbers are what the interface measures
right now. They are a ratchet, so they come DOWN as work lands and never up without the reason
being written beside them — exactly like the engine's.
"""
import io
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
SRC = os.path.join(BASE, "frontend", "src")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


# THE BUDGET. Lower these as cuts land; never raise them without saying why, here.
#   2026-08-17  measured for the first time. Dashboard 710, ScheduleFormModal 678, QueueCard 605.
MAX_FILE_LINES = 751          # pages/Dashboard.tsx, in code lines
# 752 -> 751 (-1, C25 2026-09-11): the card prop nobody read is no longer passed.
# 751 -> 752 (+1, C17 2026-09-11): the queue passes warm={windowing} to each card, so a drag - the
# one time the grid is unwindowed - holds back the pre-warmed decoders instead of mounting ~80 at once.
# 752 -> 751 (-1): the on-screen prop came back OUT. It gated card media to cut memory after a
# finished run's renderer died, and what it actually cost was the instant hover on every card
# past the twelfth — the exact lag reported three times and fixed three times. Taken without
# asking, and reverted whole on the owner's word. The memory it was chasing is bounded where it
# belongs instead: the cached still is now sized for the card it is drawn in.
# 760 -> 751 (-9): the spacer came back out — the owner's spec is equal spacing
# everywhere, and the even-spread owns the surplus again.
# 751 -> 760 (+9): the sidebar spacer — sections keep natural spacing, ONE deliberate
# empty stretch absorbs all surplus, tray button flush at the bottom at every size.
# 753 -> 751 (-2): the sticky footer REVERTED to plain flow — it floated with a void
# below and let a divider show through the button ('a line running through it').
# The spacing distributor owns bottom-reaching again.
# 749 -> 753 (+4): the sticky footer's own bottom clearance (a pinned element ignores
# the container's dynamic padding — the button read as clipped).
# 742 -> 749 (+7): the tray button is a sticky footer — pinned to the visible bottom
# edge when the sidebar overflows and scrolls (1080p, run in progress, Edit
# Verification on: 'i cant even see a minimize to tray button').
# 736 -> 742 (+6): the tray-button block now documents WHY it must not use mt-auto (the
# even-spread owns reaching the sidebar's foot; the 4K void was the mid-run spacing freeze,
# unfrozen on genuine resize in useSidebarDensity, 2026-08-22).
# 733 -> 736 (+3): the Slack dialog gained the report-hosting field, and Dashboard passes it
#   the status and the save — the destructure and the two props.
# 737 -> 733: the second Claude switch and its plumbing left when the two switches became one.
# 732 -> 733 (+1): and the schedule form is told whether a scheduled run will ask
#   Claude, from the same owner rather than fetching it for itself.
# 727 -> 732 (+5): the Claude switches reach the sidebar row from here. App owns them so the tab
#   bar and the row cannot disagree about whether Claude is on, which means they arrive as a prop
#   and are handed on — the two lines of type and the three of passing them.
# 724 -> 727 (+3): the Claude row and the Slack row were touching. Asked for twice — "put some
#   padding between "claude" and "Send to Slack" bars", then "I asked for padding betwwen these
#   two" — because the first attempt put the gap around the pair instead of between them. The
#   two rows share a wrapper of their own now, which is what a gap can live on.
# 718 -> 724 (+6): the sidebar gained a Claude row — an indicator saying whether it is
#   connected and where a teammate puts their own key. Asked for directly: "where will my
#   teammates put in their key? also where is an indicator that lets us know that Claude is
#   connected?" Neither existed; the server had been accepting a key that nothing on screen
#   offered a field for.
# 721 -> 718: the arrival-sweep ref, its effect and the memo that fed the effect's
#   dependency key all left for a shared latch — see MAX_HOOKS in test_interface_budget.
#   720 -> 721: the sidebar is told whether a run is on, so it can hold its spacing
#   still. One argument, wrapped onto its own line because the call no longer fits.
#   The reasoning lives in the hook, where the parameter is documented at length.
#   713 -> 720: the bottom spacer of the windowed grid is rendered even at zero height. It is a
#   full-width grid row, so dropping it took a 10px ROW GAP with it and the grid shrank by
#   exactly that at the moment the scroll reached the end — which is what clamped the position
#   back up. Measured 3291px throughout and 3281px at the end; 3291 both ways now. Seven lines,
#   six of them the note, because the one-line version reads as a pointless conditional.
#   710 -> 713: the viewer is warmed before the first card is clicked (6.8s to 2.4s, measured).
#   The work itself is a hook of its own precisely because this file is the one on the ratchet —
#   what lands here is the import and the call, and this is what those two lines cost.
MAX_OVER_400 = 4              # how many files may exceed 400
TOTAL_LINES = 10945  # 10944 -> 10945 (2026-10-02: the tip placement helper reads which edge a bubble is pinned to, so a left-anchored tip is pulled back inside the sidebar instead of being nudged out of it — the two environment-editor tips were cut off at the sidebar's edge. One line: the direction became a sign on the same arithmetic)  # 10918 -> 10944 (G9 + G10, owner decisions 2026-09-11: the three searches score the DISPLAY name so they answer a query the same way, and the Add-models chip grid windows its rows like the other three lists instead of mounting about 1,080 chips into a box that shows two and a half. Twenty-six lines, most of them the note on why windowing was held back here and what makes it safe: the arrival latch, without which a chip scrolled into view animates in on its own long after the sweep)  # 10909 -> 10918 (A30, 2026-09-11: the environment panel opens during a run so a refused login can be replaced without stopping one, and the ADDRESS inside it is frozen instead, which is the thing that was actually worth refusing. Nine lines, and the reason they are worth it is that the old rule disabled the whole row together — so the one panel holding the site login was unreachable at the exact moment a run needed it)  # 10825 -> 10909 (A28, 2026-09-11: the dialog that asks for a new login when the environment's gate refused the saved one, and the status field that raises it. Eighty-four lines, and most of them are the component's own note explaining why it has no cancel — a run parked on a refused password cannot be helped by hiding the only thing on screen that says so. The alternative was pointing at the Environments panel, which is the version that leaves a person hunting while a run sits stopped)  # 10821 -> 10825 (C22-C28, 2026-09-11: the header renders its own extra row, one copy of the type list, the Unpublished gate and the ranking step, twenty-one literals onto the ladder, dead surface gone, one completion effect)  # 10789 -> 10821 (C16-C21, 2026-09-11: per-source thumbnail retries, the drag gate on pre-warmed decoders, the server's Claude status on its page, a failed save that says so, the scan bar and a refusal announced)  # +15 (B46, 2026-09-11): the schedule form's model picker windows its rows  # +9 (B38, 2026-09-10): three memos made true - the run-log rows get a
                     # memoised window slice, the progress hook keeps a result's identity while
                     # its fields are unchanged and stops handing its memo a fresh {} each
                     # render, and the two catalogue callbacks read the ref the file already
                     # kept instead of depending on `models`. Nine code lines, all of them the
                     # stabiliser; the rest is the reasoning beside each site.
                     # 10742 -> 10765 (+23): a finished 165-model run killed the renderer with "Out of Memory" —
                     # the run had completed and its results could not be looked at. The grid now
                     # tells a card whether it is genuinely on screen rather than merely built by
                     # the overscan, caps how many cards pre-warm a hover decoder, and keeps a
                     # full-size REMOTE still off any card that is not in view. Measured: 85
                     # video decoders on arrival became 37, and one result was decoding a
                     # 5120x3072 picture into a card 171 pixels wide.
                     # A single ask that ran out of time left the sidebar telling somebody to
                     # sign in — for days, wrongly — with nothing on screen able to re-check.
                     # Two buttons (Test connection, Sign in), the state they report, and the
                     # placement rule that stops a bubble being cut off by the sidebar that
                     # clips it. Most of it is the reasoning, as with the engine's own budget.
                     # -103: 48 hand-written fetch() calls collapsed into api.ts's three helpers
# (apiGet/apiPost/apiPostOk); the 9 that remain raw each say why on the line above them.
# 10761 was -7: the spacer removed (above).
# 10720 was +12: the sidebar spacer + the legend wrap (above).
# 10708 was +4: the compact STATUS legend wraps instead of clipping when
# Edit Verification's swatches grow the row past the sidebar edge (owner's 1080p dot).
# 10704 was -2: the sticky footer reverted (above).
# 10706 was +4: the sticky footer clearance (above).
# 10702 was +9: the sticky tray footer (above).
# 10693 was +19: the 1080p/4K fit batch (2026-08-22) — CreditBalance's compact
# numeral for narrow windows, the header pill's never-off-the-window clamp, and the sidebar
# spacing unfreeze on a genuine resize.
# 10674 was: +55: conversations can be renamed — "I think I should be able to
                     # rename the conversation." The pencil on each sidebar row, the
                     # in-place edit box (Enter keeps, Escape lets go), and the hook's
                     # call to the server; the name itself is kept server-side, where a
                     # typed name is never overwritten by the automatic titling. The list
                     # also became its own component (ConversationList) when the page
                     # crossed the large-file line — the component's header is the extra
                     # eleven lines.
# 10619 -> 10674 is the entry above.
# 10471 -> 10619 (+148): the report download links, and the look-and-feel pass.
                     # The links: every Slack report now uploads its LOG and FAILURES files to
                     # the team's own GitHub and carries real download hyperlinks — asked for
                     # repeatedly, finally as "i want to auto upload it somewhere that can be
                     # downloaded from a hyperlink that is placed in the Slack message". That is
                     # the hosting field (its own component, per the large-file ratchet), the
                     # write-only token plumbing, and the status type.
                     # The pass: AnswerText was REWRITTEN — every regex in it had doubled
                     # backslashes (the heredoc trap this project's notes warn about), so
                     # bullets and paragraph structure had never once engaged — and it now also
                     # shows ### headings and numbered lists instead of their marks; the answer
                     # panel follows a streaming answer only while the reader is at the bottom
                     # instead of yanking them down mid-scroll; and the shared StatusDot owns
                     # the 7px dot geometry four call sites used to retype.
# 10479 -> 10471 (-8): the second Claude switch left. One switch worn in four places now —
#   sidebar row, Claude page, schedule dialog, tab bar — because two produced "Claude is not
#   connected" at somebody who had just turned the visible one ON: "these should both toggle on
#   and off together!"
# 10476 -> 10479 (+3): a mesh render is lifted on the card. The site draws its 3D previews on a
#   near-black ground, so a tile that was a real render read as an empty square next to a photo
#   — asked for as "Brighter for 3D only".
# 10212 -> 10476 (+264): the Claude page became a page. It had the app's own header block
#   missing, no conversation list and no way to start a new one — reported as "why does it look
#   so plain and have no theme or styling, it doesnt even have this or a sidebar that looks like
#   claude". That is a header, a sidebar with saved conversations, a markdown renderer for the
#   answers, and the hook that keeps which one is open. Also the schedule dialog's Claude line
#   became a real switch.
# 10112 -> 10212 (+100): the answer arrives as it is written rather than all at the
#   end — reported as "it took a very long time to answer, thats why i thought
#   that", where the wait was taken as the app being unusable meanwhile. Measured
#   before choosing a remedy: the tool starts in 2.4s and the rest is the answer
#   being written, so nothing could be shortened — only shown sooner. First words
#   now appear at about four seconds instead of eleven to thirty-five. Plus the
#   schedule form saying what Claude will do when it fires, and the sidebar dot
#   finally having a hover tip.
# 9824 -> 10112 (+288): the Claude page, its two switches, and the spacing pass.
#   ASKED FOR: "like a chat bar that shows up that you can have claude directly interact with the
#   app … maybe make it a 3rd page that we can go to (thats hidden if claude isnt connected)", and
#   "i also want there to be an on and off button for clause because some people might not want to
#   spend their credits on every automated run".
#   The page is most of it: a chat that carries what the app is looking at, the starters, and the
#   plain account of what the run switch does — reworded once, because "a much bigger ask" read as
#   though a run asks per model. It asks once. The switches are a hook and a pair of buttons in
#   the sidebar row, and both default to OFF: until they existed, a machine with Claude Code
#   installed had every run ask it, which nobody had opted into.
#   The spacing pass is the smaller half: the dialog body spaces its own children now, which is
#   what fixed headings sitting on the control above them across every dialog at once.
# 9786 -> 9824 (+38): the arrival latch needed a third state, and the time wheel needed a guard.
#   The latch went straight from "never" to "done" during the render that STARTED the sweep, so
#   on a Dashboard that opens with a queue already in it the answer was "already revealed" before
#   a single card had animated — the queue's cascade stopped happening at all while the
#   catalogue's carried on. It runs none -> running (during render, so this render's cards keep
#   their stagger) -> done (on a timer the length of the cascade, read from the CSS that defines
#   the pace rather than repeated here). Caught by test_cascade and test_cascade_parity, which
#   are DEFERRED browser suites — it shipped and sat for a day because the app was open and only
#   the fast set ran.
#   The wheel's share is a guard and a long note saying exactly what is proven about it and what
#   is not: a sweep saw 19:42 come back as 6:42 AM, and the ordering behind it could not be
#   reproduced on an idle machine.
# 9781 -> 9786 (+5): the labels the bigger type had started cutting off. Measured in the running
#   app rather than eyeballed: "Unpublished" needed 67px and had 49, "My Favorites" needed 68 and
#   had 62, "Send to Slack" needed 94 and had 84 — so it wrapped onto two lines and stood taller
#   than the Claude row beside it. Reported twice: "the spacing and UI flow" and then "it still
#   looks awful after you made the text larger". The five lines are the note explaining where the
#   26 reclaimed pixels came from, which is the part that stops somebody putting them back.
# 9756 -> 9781 (+25): the spacing pass. "the UI spacing of all of this looks weird, its like you
#   made the font larger but never came back and made the spacing and UI flow with it" — the type
#   scale had been raised and nothing around it moved. One shared row height for the sidebar's
#   rows, one shared save button instead of three near-copies, and the dialogs' scrolling body no
#   longer draws a horizontal scrollbar it has no use for.
# 9749 -> 9756 (+7): the Claude row grew a fourth state. "Connected" used to mean only
#   that the `claude` command line EXISTS on the machine, so somebody who installed Claude
#   Code and never signed in got a green light from something that cannot answer a single
#   question. It now says "Found" until a run has proved it, "Connected" once one has, and
#   "Check sign-in" if the last real ask failed. A status that is wrong in the reassuring
#   direction is worse than no status.
# 9598 -> 9749 (+151): the Claude row and its setup dialog. Most of it is the dialog's own
#   words, which are doing real work — a teammate has to be told that the machine's own
#   Claude Code sign-in costs nothing extra, that an Anthropic key is a separate paid
#   thing, that the key never leaves the machine, and that saving with the box empty
#   changes nothing (the Slack panel lost a working token exactly that way). The row shell
#   itself came OUT into ui.ts as SIDEBAR_ROW, shared with the Slack row above it.
# 9593 -> 9598 (+5): the two grids' arrival-sweep flags became one shared latch that
#   outlives a remount. Both pages got SMALLER; the five lines are the hook itself, which
#   is the smallest place the rule can live and still survive App.tsx remounting the page.
# 9538 -> 9593 (+55): the run-log footer can now save the failure write-up as well as the
#   log — the text file that sorts a run's failures by whose problem they are, which is the
#   thing a person hands to the web team. Two buttons, but not two copies: the second one
#   crossing a file's own size budget is what turned the duplicated twenty lines of markup
#   into one SaveButton, which is what that ratchet is for.
# 9525 -> 9538 (+13): a card claimed the SITE produced no thumbnail when the truth was
# that OUR lookup never found the record — reported with the generation open on screen
# beside it. The two are distinguishable from what we hold, so the card now says which
# it was and points at the right person. Sending somebody to the web team for our own
# bug is worth thirteen lines to avoid.
# 9519 -> 9525 (+6): the sidebar shifting was reported a SECOND time, and the cause
# was not the one the first fix addressed. Spare space is shared across seventeen
# boundaries, so any section changing height moves everything; measured at 111px. The
# spacing now settles once per run and the density ladder measures the gap actually
# applied rather than the default, which is what stopped it compacting a beat late
# and jumping 155px. Comments, on a thing that came back once already.
# 9506 -> 9519 (+13): the sidebar stopped moving during a run. The estimate row was rendered
#   only when there was an estimate, so it took its line back whenever there wasn't — on the
#   first render of a run, and again once every queued model had finished — and everything below
#   it jumped. Mostly the note explaining why the row now holds its place with a space rather
#   than inventing wording or guessing a height.
# 9498 -> 9506 (+8): both windowed grids keep their bottom spacer at zero height, so the grid
#   stops losing a row gap — and 10px of height — at the moment a scroll reaches the end. That
#   shrink is what clamped the position back up, which is the pop-back reported twice.
# 9483 -> 9498 (+15): the result viewer is warmed before the first card is clicked — its own
#   hook, mostly the note explaining the measurements that justify it (first click 6.8s -> 2.4s,
#   of which 5.8s was the site booting its own history page). Also the fix for cards blanking
#   while the grid is scrolled, which cost a prop and its explanation.
# 9471 -> 9483 (+12): every dialog in the app was cutting the top off its own first line. Twelve
#   `-mt-2` pull-ups across ten files, each closing the gap under the title — which on the first
#   child of a SCROLLING box moves it above the scroll origin, where it cannot be scrolled back.
#   The twelve are gone and the tightening moved onto the box itself, so this is thirteen lines
#   of explanation against twelve deletions.
# 9464 -> 9471 (+7): two things that looked right and did nothing. The search field's icon
#   clearance was a utility class the base input rule outscores, so the magnifier sat on the
#   text in both search boxes; and the rule that reveals a hover bubble matched :focus-within,
#   which fires on a mouse click, so a bubble stayed up after the pointer left. Both fixes are
#   mostly the note explaining why the obvious version does not work.
# 9459 -> 9464 (+5): the catalogue write waits for a burst of keypresses to STOP rather than for
#   the previous write to land. It chained straight into the next write the moment one finished,
#   so the number of writes a held arrow key cost was decided by how fast the disk is — six on
#   the machine it was measured on, seventeen on an idle one, each a 5.9 MB read and fsync. A
#   faster machine doing more work is backwards. Five now, whatever the hardware.
# 9455 -> 9459 (+4): the hover-placement helper only nudges bubbles whose CSS centres them.
# The sidebar's tips are pinned to their right edge on purpose - the column is 228px wide and
# clips both sides - and shifting those by half their width sent every one of them out through
# the left edge of the sidebar.
# 9453 -> 9455 (+2): the run's Cancel button stops turning back into Start Run while the last
# generation is still going. The interface now trusts the engine's live draining flag as well
# as the run log's timestamp, because the timestamp stops moving during a long drain and the
# header was offering to start a second run over the top of the first.
# 9397 -> 9453 (+56): tooltip placement stopped being guessed from the markup. utils/
# tipPlacement.ts measures at hover — centred on the trigger, nudged only far enough to stay on
# screen, flipped below when there is no room above — from one listener for the whole app. It
# replaces two per-variant guesses that were each right about one case and wrong about the rest:
# a row modifier that pinned every pill's bubble to the row's left edge, and a --below class
# that had to be remembered by hand. Three controls that explained nothing at all (both nav
# tabs and the collapsed credits button) gained their text in the same pass.
# 9356 -> 9397 (+41): the queue card's hover clip is mounted before the pointer arrives rather
# than created by it. "The video isn't playing instantly on hover" had been reported three
# times and fixed twice, each time by making the FILE arrive sooner - both real, neither
# sufficient, because the remaining delay was that the <video> element did not exist until the
# mouse moved. Most of these lines are the note explaining that, so the next person does not
# spend a fourth round shrinking the file again.
# 9355 -> 9356 (+1): data-dialog-overlay on the dialog, so no test locates it by a styling
# class again. Five test sites had pinned themselves to the z-index utility and every one
# broke the moment the stacking order became a named scale.
# 9300 -> 9355 (+55), the rest of Section C. What it bought, in the order the lines went in:
# a shared Switch that both header toggles now use rather than declaring six pixels each;
# the day grid becoming an actual grid (arrow keys and one tab stop instead of forty-two);
# dialogs putting the page behind them out of service, which needed a counter because two
# dialogs can be open at once; gridState, so the two card grids stop answering the same
# question in opposite orders; and a Stop button that can admit the ask never landed.
# Every one of those is fewer decisions in the app, not more - the line count went the other
# way because the reasoning is written down where the next person will find it.
# 9281 -> 9300 (+19), and the growth bought a REDUCTION everywhere else. Section C's first
# pass added Switch.tsx - one component holding the six pixels and three aria attributes that
# both header toggles used to declare separately - and rewrote SplitButton to announce itself,
# return focus and disable its destructive half during a run. Nineteen net lines for one fewer
# duplicated shape, twelve fewer raw dimension literals and a menu a keyboard can operate.


def code_lines(path):
    """Lines that are neither blank nor comment-only — the same metric the engine uses."""
    n = 0
    for ln in io.open(path, encoding="utf-8", errors="replace"):
        s = ln.strip()
        if s and not s.startswith(("//", "*", "/*")):
            n += 1
    return n


rows = []
for here, dirs, files in os.walk(SRC):
    dirs[:] = [d for d in dirs if d != "node_modules"]
    for f in files:
        if f.endswith((".ts", ".tsx")):
            p = os.path.join(here, f)
            rows.append((code_lines(p), os.path.relpath(p, SRC).replace("\\", "/")))
rows.sort(reverse=True)

print(f"1) THE INTERFACE, MEASURED ({len(rows)} files)")
for n, p in rows[:6]:
    print(f"    {n:5}  {p}")

chk(f"there are files to measure ({len(rows)})", len(rows) > 20,
    "a discovery bug that finds nothing would otherwise report a clean budget")

biggest, where = rows[0]
chk(f"no interface file is longer than {MAX_FILE_LINES} code lines ({biggest} — {where})",
    biggest <= MAX_FILE_LINES,
    "a ratchet only means anything if it fails when a file grows")
chk("the file budget matches reality", biggest == MAX_FILE_LINES,
    f"budget says {MAX_FILE_LINES}, reality is {biggest} — lower it in this file, which IS the "
    f"record that a cut landed")

over = [p for n, p in rows if n > 400]
chk(f"no more than {MAX_OVER_400} files over 400 lines ({len(over)})", len(over) <= MAX_OVER_400,
    f"{over}")
chk("the count budget matches reality", len(over) == MAX_OVER_400,
    f"budget says {MAX_OVER_400}, reality is {len(over)} — lower it here")

total = sum(n for n, _ in rows)
chk(f"the interface as a whole has not grown ({total} lines)", total <= TOTAL_LINES,
    f"budget {TOTAL_LINES}, now {total}. Growth is allowed when it is worth it — change the "
    f"number here and say what for, the same way the engine's budget records its own history")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
