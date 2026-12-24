"""Two ways the app acted on something that had not happened.

1. A REFUSED ENVIRONMENT SWITCH WIPED THE RUN LOG. The confirm handler called
   switchEnvironment and then onSwitched unconditionally — and onSwitched is
   `onReset(); onReloadModels()`, where onReset CLEARS run_log.json. That is correct after a
   real switch, since results from one environment must not be shown under another. After a
   REFUSED one it is pure loss: the environment stays exactly where it was and your results
   are gone. Nothing said no; the log just emptied.

   The endpoint answers HTTP 200 with {started:false, reason} when it declines, and it declines
   more often now that it also refuses during a run's confirmation drain and while a scheduled
   run holds the machine — so this got easier to hit, not harder.

2. THE COMPLETION POPUP FIRED ON APP OPEN for a run that had finished hours ago. Both phase
   refs were seeded with the CURRENT phase, and useRunProgress defaults that to 'main' when
   there is no log yet. So the first observed transition looked like a live 'main' ->
   'complete' edge. The comment above the guard says a cold load is safe because "prevPhase is
   the initial undefined" — it never was.
"""
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

ok = True
def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c: ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


def code_only(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith("//"))


env_raw = read("frontend/src/components/EnvironmentSelector.tsx")
env = code_only(env_raw)

print("1) the run log is only cleared when the switch really happened")
chk("the switch result is captured", "const res = await switchEnvironment(target)" in env,
    "awaiting it and discarding the answer is how a refusal became a wipe")
chk("onSwitched is gated on it", re.search(r"if \(!res\?\.started\)[\s\S]{0,220}?return", env)
    is not None)
i_guard = env.index("if (!res?.started)")
i_call = env.index("onSwitched?.()", i_guard)
chk("and the guard returns BEFORE onSwitched", i_guard < i_call)
chk("the refusal is shown rather than swallowed", "setSwitchRefused(" in env,
    "silently doing nothing after a confirmed action reads as a broken button")
chk("the message says the results were left alone",
    "left alone" in env_raw, "the whole point is that the log survived")

print("\n2) the hooks are still legal")
# A useState after the component's early `return null` runs conditionally — React's one hard
# rule, and it shows up as scrambled state rather than as an error.
i_ret = env.index("if (!environments) return null")
for hook in ("const [pendingSwitch", "const [editingKey", "const [switchRefused"):
    chk(f"{hook.split('[')[1]}… is declared before the early return",
        env.index(hook) < i_ret)

print("\n3) a cold app open cannot look like a live completion")
app_raw = read("frontend/src/App.tsx")
app = code_only(app_raw)
refs = re.findall(r"const (wasPhase\w*) = useRef([^\n]*)", app)
chk("the phase ref was found (one effect serves both kinds of run since C28)", len(refs) == 1, refs)
for name, init in refs:
    chk(f"{name} is seeded undefined, not with the current phase",
        "undefined" in init and "progress.phase)" not in init,
        f"{init.strip()} — useRunProgress defaults phase to 'main' with no log, so seeding "
        f"from it makes the FIRST transition look like a live edge")

print("\n4) the live-edge test itself is unchanged")
chk("it still requires an ACTIVE prior phase",
    "prevPhase === 'main' || prevPhase === 'draining'" in app,
    "this is the real guard; the seeding is what defeated it")
chk("and the edit-round edge still requires its own prior phases",
    "prevPhase === 'edit_running' || prevPhase === 'edit_draining'" in app)

print("\n5) the reason is recorded next to both")
chk("App explains the seeding trap", "never was" in app_raw or "initial undefined" in app_raw)
chk("EnvironmentSelector explains the wipe", "run log" in env_raw.lower())

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
