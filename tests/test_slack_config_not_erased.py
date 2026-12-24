"""Changing the Slack channel must not erase the token.

THE BUG, live in the shipped v1.10.0 and found by an adversarial review rather than by use:

  * the setup panel opens with the token field BLANK on purpose — the server never returns
    the saved token, so it cannot be pre-filled (SlackSetupModal.tsx's reset effect)
  * Save is enabled when only the CHANNEL has changed:
        canSave = hasTypedPair || (slack.configured && channel.trim() !== slack.channel_id)
  * handleSave posts whatever is in the token field — nothing
  * save_slack_config wrote {"bot_token": "", ...} over a working token, atomically and
    permanently

Slack then stopped posting, with nothing on screen connecting cause to effect. In an app
where the whole point of the token is unattended reporting, the failure would surface days
later as "why didn't the scheduled run post".

This suite is BEHAVIOURAL: it calls the real save/load against a temporary file. A source-text
assertion could not have caught the original bug, and would not catch a future regression that
reintroduced it by a different route.
"""
import json
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


import slack_notify as sn

tmp = tempfile.mkdtemp(prefix="otoy_slackcfg_")
_real = sn.SLACK_CONFIG_FILE
sn.SLACK_CONFIG_FILE = os.path.join(tmp, "slack_config.json")
try:
    print("1) the reported failure: change only the channel")
    sn.save_slack_config("xoxb-111-abc", "C_ONE")
    cfg = sn.save_slack_config("", "C_TWO")
    chk("the token survives a channel-only save", cfg["bot_token"] == "xoxb-111-abc",
        f"got {cfg!r} — this is the bug: Slack silently stops posting")
    chk("and the channel actually changes", cfg["channel_id"] == "C_TWO", f"got {cfg!r}")
    chk("what is on disk matches what was returned",
        json.load(open(sn.SLACK_CONFIG_FILE, encoding="utf-8")) == cfg)
    chk("and it still reads as configured", sn.is_configured() is True)

    print("\n2) a real token still replaces the old one")
    cfg = sn.save_slack_config("xoxb-222-def", "C_TWO")
    chk("a newly typed token wins", cfg["bot_token"] == "xoxb-222-def", f"got {cfg!r}")

    print("\n3) messy input is still cleaned, not treated as absent")
    # clean_token pulls the token out of "NAME=xoxb-…" and "Bearer xoxb-…" pastes — a
    # cleaned value must count as a real token, not fall through to "keep the old one".
    cfg = sn.save_slack_config("SLACK_BOT_TOKEN=xoxb-333-ghi", "C_TWO")
    chk("a NAME=value paste replaces the token", cfg["bot_token"] == "xoxb-333-ghi",
        f"got {cfg!r}")
    cfg = sn.save_slack_config("   ", "C_TWO")
    chk("whitespace counts as blank, so the token is kept",
        cfg["bot_token"] == "xoxb-333-ghi", f"got {cfg!r}")

    print("\n4) a machine with nothing saved is unaffected")
    os.remove(sn.SLACK_CONFIG_FILE)
    cfg = sn.save_slack_config("", "C_THREE")
    chk("a blank token with nothing stored stays blank", cfg["bot_token"] == "",
        f"got {cfg!r} — inventing a token would be worse than none")
    chk("and that is not 'configured'", sn.is_configured() is False)

    print("\n5) a corrupt config file cannot block a fresh save")
    with open(sn.SLACK_CONFIG_FILE, "w", encoding="utf-8") as f:
        f.write("{ this is not json")
    cfg = sn.save_slack_config("xoxb-444-jkl", "C_FOUR")
    chk("saving over a corrupt file works", cfg["bot_token"] == "xoxb-444-jkl", f"got {cfg!r}")
    with open(sn.SLACK_CONFIG_FILE, "w", encoding="utf-8") as f:
        f.write("{ this is not json")
    cfg = sn.save_slack_config("", "C_FIVE")
    chk("a blank token against a corrupt file does not crash", isinstance(cfg, dict),
        f"got {cfg!r}")
finally:
    sn.SLACK_CONFIG_FILE = _real
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
