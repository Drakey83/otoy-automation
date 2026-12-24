"""A retry is never given less time than the attempt that already failed.

MESHY V6 (MULTI IMAGE): "Timed out on retry after 150s — model may be unavailable."

That is our message, our clock, and our bug. The timeout policy allows a 3D model 210 seconds
— it uploads several images and fills a long form before it can even press Create — but the
delayed-failure retry path capped every model at 150. So the moment a model was slow enough to
need retrying, it was handed LESS time than the attempt that had just failed, and could only
fail again the same way, until its attempts ran out. The card then reads "model may be
unavailable", which points the finger at the site for something we did.

Every model whose policy budget is above the old cap was affected, not just this one: 3D at
210s, and video and LoRA at 180s.

The other retry path — the pending-retries drain — already escalated by half again. The two
disagreed. They now agree.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)
sys.argv.append("--no-browser")

import otoy_automation as auto  # noqa: E402

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


print("1) THE POLICY ITSELF — what each kind of model is allowed")
budgets = {kind: auto._get_model_timeout({"name": "X", "type": kind})
           for kind in ("T2I", "I2V", "I23D", "T2A")}
print(f"   {budgets}")
chk("a 3D model is allowed more than the old 150s cap", budgets["I23D"] > 150, budgets)
chk("so is a video model", budgets["I2V"] > 150, budgets)
lora = auto._get_model_timeout({"name": "Something LoRA", "type": "T2I"})
chk("and a LoRA model", lora > 150, lora)

print("\n2) THE RETRY PATH no longer shortens the clock")
src = io.open(os.path.join(BASE, "otoy_automation.py"), encoding="utf-8").read()
chk("the 150s cap is gone", "min(_get_model_timeout(model, hints), 150)" not in src,
    "this is the line that made a retry shorter than the attempt before it")
m = re.search(r"_to = int\(_get_model_timeout\(model, hints\) \* ([\d.]+)\)", src)
chk("a retry gets at least the full budget", bool(m) and float(m.group(1)) >= 1.0,
    "found: " + (m.group(0) if m else "no _to assignment matched"))

print("\n3) THE TWO RETRY PATHS AGREE")
# One path drains pending retries, the other retries delayed failures. They were escalating in
# opposite directions, which is why this was invisible: whichever one you read looked fine.
drain = re.search(r"retry_timeout = int\(original_timeout \* ([\d.]+)\)", src)
chk("the drain path escalates", bool(drain), drain.group(0) if drain else "not found")
chk("and both use the same factor",
    bool(m) and bool(drain) and m.group(1) == drain.group(1),
    f"delayed-failure ×{m.group(1) if m else '?'} vs drain ×{drain.group(1) if drain else '?'}")

print("\n4) THE NUMBERS, for the model that actually failed")
# Meshy v6 (Multi Image) is I23D. Its first attempt got 210s; its retry got 150s.
first = auto._get_model_timeout({"name": "Meshy v6 (Multi Image)", "type": "I23D"})
retry = int(first * float(m.group(1))) if m else 0
print(f"   first attempt {first}s → retry {retry}s (was 150s)")
chk("the retry now exceeds the first attempt", retry > first, f"{retry} vs {first}")
chk("and comfortably exceeds the 150s that failed", retry > 150, retry)

print("\n5) A LEARNED OVERRIDE still wins")
# A model that timed out before gets an escalated budget recorded against it; that must keep
# taking priority over the type default, or the learning is silently discarded.
hinted = auto._get_model_timeout({"name": "Slow One", "type": "T2I"},
                                 {"Slow One": {"timeout_override": 400}})
chk("the learned value is used", hinted == 400, hinted)

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
