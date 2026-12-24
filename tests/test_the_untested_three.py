"""The three modules no suite had ever imported: the text banks, Cancel, and the phase flags.

WHY THESE THREE. 740 lines between them, zero suites importing any of them, and each one sits
somewhere a silent fault is expensive:

  * oa_text_banks (632 lines) is EVERY TEXT VALUE this app types into the site — every prompt,
    style, negative prompt, spoken phrase, lyric and tag. One bad entry is not one bad model: a
    bank is drawn from at random across a whole run, so an empty string, a stray newline or a
    character the site rejects turns into a scatter of unrelated-looking failures that read as
    the site being flaky. This project has already paid for that lesson twice, in the comma
    constraints and the AI Avatar word-count.
  * oa_cancel is what makes the Cancel button take effect in about a second instead of after
    the current model finishes, and its whole design rests on RunCancelled being invisible to
    the `except Exception` blocks scattered through the fill and upload code. If it ever stops
    subclassing BaseException, every one of those swallows it and Cancel silently stops working
    — the button still highlights, the run just carries on.
  * oa_phase holds three flags that decide whether this process IS the edit round, which queue
    it reads, and whether the Slack report has already gone out. A typo'd assignment to any of
    them is the exact silent-no-op that __slots__ is there to prevent.

NONE OF THIS READS SOURCE. Every check below imports the real module and calls it or asserts on
the real objects, because these three were chosen precisely for having no behavioural coverage
and a suite that reads their text would repeat the problem in a new file.
"""
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)
sys.path.insert(0, BASE)
sys.argv.append("--no-browser")

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


import oa_text_banks as banks                                            # noqa: E402
import oa_cancel                                                         # noqa: E402
import oa_phase                                                          # noqa: E402


print("1) EVERY TEXT BANK IS FIT TO TYPE INTO A FORM")
BANKS = {name: getattr(banks, name) for name in dir(banks)
         if isinstance(getattr(banks, name), list) and getattr(banks, name)
         and all(isinstance(x, str) for x in getattr(banks, name))}
chk(f"the banks were found ({len(BANKS)}: {', '.join(sorted(BANKS))})", len(BANKS) >= 8,
    "this suite is asserting about nothing if the module stopped exposing lists of strings")

for name, values in sorted(BANKS.items()):
    blank = [i for i, v in enumerate(values) if not v.strip()]
    chk(f"  {name}: nothing is blank", not blank,
        f"entries {blank} are empty or whitespace — the site rejects an empty required field, "
        f"and the model it lands on fails for a reason that looks like the site's fault")

    # A NEWLINE IS THE ONE THAT BITES. Several of the site's fields are single-line inputs, and
    # a pasted value containing \n either submits the form early or is silently truncated at the
    # break, so the model runs on half a prompt and nobody can see why.
    #
    # EXCEPT WHERE THE FIELD IS A TEXTAREA AND THE CONTENT IS MEANT TO HAVE LINES. Song lyrics
    # are the obvious case and this rule flagged all eight of them on its first run — a two-line
    # verse is what a lyric IS, and stripping the break would produce one run-on line that reads
    # as a mistake. Named rather than pattern-matched, so a NEW bank with line breaks in it has
    # to be thought about instead of inheriting an exemption.
    MULTILINE_ON_PURPOSE = {"_LYRICS_PHRASES"}
    if name not in MULTILINE_ON_PURPOSE:
        breaks = [i for i, v in enumerate(values) if "\n" in v or "\r" in v]
        chk(f"  {name}: no entry contains a line break", not breaks,
            f"entries {breaks} would submit early or be truncated in a single-line field")

    # Leading/trailing space is invisible in a list literal and survives into the field.
    untrimmed = [i for i, v in enumerate(values) if v != v.strip()]
    chk(f"  {name}: nothing carries leading or trailing space", not untrimmed,
        f"entries {untrimmed} — invisible in the source, and it reaches the form")

    dupes = sorted({v for v in values if values.count(v) > 1})
    chk(f"  {name}: no duplicates ({len(values)} entries)", not dupes,
        f"{dupes[:3]} — a duplicate is a bank that is smaller than it looks, and the point of "
        f"these is variety across a run")

print("\n2) AND THE STYLES ARE WHAT THE PICKER CAN ACTUALLY BE ASKED FOR")
# STYLES is chosen from and then typed into a search box, so an entry with a character the
# search treats specially matches nothing and the pick silently falls back.
odd = [s for s in banks.STYLES if any(c in s for c in '"\\')]
chk(f"no style contains a quote or backslash ({len(banks.STYLES)} styles)", not odd, odd[:3])


print("\n3) CANCEL SURVIVES THE except-Exception BLOCKS IT HAS TO CROSS")
# THE WHOLE DESIGN RESTS ON THIS. RunCancelled is raised deep inside the fill and upload code,
# which is full of `try/except Exception` — so if it ever becomes an ordinary Exception, every
# one of those swallows it and Cancel stops working while still looking like it worked.
chk("RunCancelled is a BaseException", issubclass(oa_cancel.RunCancelled, BaseException))
chk("  and is NOT an Exception", not issubclass(oa_cancel.RunCancelled, Exception),
    "an `except Exception` in the upload path would swallow it, and Cancel would highlight the "
    "button and then carry on to the end of the run")

# Driven, not reasoned: put it through the exact shape it has to survive.
swallowed = None
try:
    try:
        raise oa_cancel.RunCancelled()
    except Exception as e:                                   # noqa: BLE001 — the real shape
        swallowed = e
except oa_cancel.RunCancelled:
    swallowed = False
chk("  and a real `except Exception` does not catch it", swallowed is False,
    f"caught by the blanket handler as {swallowed!r}")


print("\n4) THE STOP FLAG IS READ FROM DISK EVERY TIME, NOT CACHED")
# Cancel works by a file appearing. A cached answer means the run finishes the model it is on
# and then some — the thing this module exists to prevent.
_real_flag = oa_cancel._STOP_FLAG
tmp = tempfile.mkdtemp(prefix="otoy_cancel_")
try:
    probe = os.path.join(tmp, "stop_automation.flag")
    oa_cancel._STOP_FLAG = probe

    chk("no flag, no stop", oa_cancel._stop_requested() is False)
    # THE FAILING ARM IS THE POINT. `_raise_if_cancelled()` followed by `chk(..., True)` would
    # add a name and no question — reaching the next line already proves nothing was thrown, and
    # tests/test_no_assertion_is_hollow counts that shape and refuses to let it grow. Writing it
    # as a branch means there is something that can go red.
    try:
        oa_cancel._raise_if_cancelled()
        chk("  and no abort is raised when there is no flag", True)
    except oa_cancel.RunCancelled:
        chk("  and no abort is raised when there is no flag", False,
            "every model would abort the moment it looked")

    open(probe, "w").close()
    chk("the flag appearing is noticed immediately", oa_cancel._stop_requested() is True,
        "a cached answer means Cancel takes effect a whole model late, or not at all")
    raised = False
    try:
        oa_cancel._raise_if_cancelled()
    except oa_cancel.RunCancelled:
        raised = True
    chk("  and the abort is raised", raised)

    oa_cancel._clear_stop_flag()
    chk("clearing it removes the file", not os.path.exists(probe))
    chk("  and the next ask says no", oa_cancel._stop_requested() is False)
    # Called on a path where the flag may already be gone, so it must not raise — and the
    # failing arm is written out for the same reason as above.
    try:
        oa_cancel._clear_stop_flag()
        chk("  and clearing an absent flag is harmless", True)
    except Exception as e:
        chk("  and clearing an absent flag is harmless", False, repr(e))
finally:
    oa_cancel._STOP_FLAG = _real_flag
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)


print("\n5) THE PHASE FLAGS REJECT A TYPO INSTEAD OF SWALLOWING IT")
PHASE = oa_phase.PHASE
chk("the three flags exist", all(hasattr(PHASE, f) for f in
                                 ("is_edit_test", "queue_file_override", "slack_report_posted")))
try:
    PHASE.is_edit_tset = True                                # noqa: B018 — deliberate typo
    typo_ok = True
except AttributeError:
    typo_ok = False
chk("a misspelled flag raises rather than being created",
    not typo_ok,
    "the misspelling in that line is the one from the module's own comment; without __slots__ "
    "it becomes a dead attribute nothing reads, and the edit round quietly behaves as the main "
    "run")

# The defaults matter: this module is imported by processes that are NOT the edit round, and
# every one of them has to start out saying so.
fresh = type(PHASE)()
chk("a fresh phase is not the edit round", fresh.is_edit_test is False)
chk("  and has no queue override", fresh.queue_file_override is None,
    "a leftover override would make a normal run read the scheduler's frozen list instead of "
    "the user's own selection")
chk("  and has not posted a report", fresh.slack_report_posted is False)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
