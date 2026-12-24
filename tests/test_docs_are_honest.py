"""Numbers written in the documentation are the numbers that are true.

WHY THIS EXISTS. A reviewer reading this project's docs found three counts wrong, and every one
of them had been right when it was written:

  * the README promised "500+ prompts" against a bank of 425
  * the packaging notes described "the regression net is now 17 suites" — it is well
    past a hundred, and the check below reads the real figure rather than repeating one
  * requirements.txt was wrong in BOTH directions at once, listing pandas, which nothing
    imports, and omitting Pillow, which a suite that runs in every sweep needs

None of these break anything, which is exactly the problem: a doc that is confidently wrong is
worse than one that says nothing, because it is quoted instead of checked. And they rot silently
— nobody edits the README when they add a prompt.

WHAT IS AND IS NOT CHECKED. Only counts that can be derived from the code, and only where the
doc states a specific figure. Prose is left alone; "roughly 1,100 models" is a fair description
of 1,147 and this file has no opinion about it. What it refuses to allow is a precise number that
is precisely wrong.

The dependency check is the one with teeth beyond tidiness: a missing package fails on a machine
that is not this one, which is the hardest kind of failure to notice from here.
"""
import ast
import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE)

ok = True


def chk(n, c, x=""):
    global ok
    print(("  PASS  " if c else "  FAIL  ") + n + ("" if c else f"   {x}"))
    if not c:
        ok = False


def read(p):
    return io.open(os.path.join(BASE, p), encoding="utf-8", errors="replace").read()


print("1) THE COUNTS IN THE DOCS ARE THE REAL COUNTS")

# ── how many prompts are there, really ──────────────────────────────────────────────────────
banks = ast.parse(read("oa_text_banks.py"))
prompts = 0
for node in banks.body:
    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) \
            and isinstance(node.value, ast.List):
        name = node.targets[0].id
        # The generation prompts only. NEGATIVE_PROMPTS are the opposite of a prompt — they say
        # what to keep OUT — so counting them would inflate the figure the README quotes.
        if name.startswith("PROMPTS_"):
            prompts += len(node.value.elts)

readme = read("README.md")
claimed = re.search(r"\*\*Prompt\*\*\s*—\s*([\d,]+)\+?\s+type-specific prompts", readme)
chk("the README states a prompt count", claimed is not None,
    "the sentence changed shape — update this check with it, do not delete it")
if claimed:
    said = int(claimed.group(1).replace(",", ""))
    chk(f"the README's prompt count is right ({said} claimed, {prompts} real)", said == prompts,
        f"nobody edits the README when they add a prompt, which is how it came to promise "
        f"500 against a bank of {prompts}")

# ── how many styles ─────────────────────────────────────────────────────────────────────────
styles = next((len(n.value.elts) for n in banks.body
               if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
               and n.targets[0].id == "STYLES" and isinstance(n.value, ast.List)), None)
# EITHER WORDING, because the sentence changed when the site did: the styles are now read
# from the picker and the bank is the fallback, so the README says how many names the
# FALLBACK holds rather than how many styles exist. The number still has to be true.
said_styles = (re.search(r"one of (\d+) styles", readme)
               or re.search(r"(\d+) names in `oa_text_banks\.STYLES`", readme))
chk("the README's style count is right "
    f"({said_styles.group(1) if said_styles else '?'} claimed, {styles} real)",
    bool(said_styles) and styles is not None and int(said_styles.group(1)) == styles)

# ── how many suites ─────────────────────────────────────────────────────────────────────────
suites = len([f for f in os.listdir(os.path.join(BASE, "tests"))
              if f.endswith(".py") and (f.startswith("test_") or f.startswith("verify_"))])
packaging = read("PACKAGING_PROMPT.md")
said_suites = re.search(r"regression net is (?:now )?(\d+) suites", packaging)
# A PRECISE COUNT HERE IS OPTIONAL, AND THAT IS THE POINT. The first version of this check
# demanded one, and then failed the moment the very next suite was added — turning "keep the docs
# honest" into "edit a doc every time you write a test", which is how a check earns its way onto
# the ignore list. So: no number is fine, a RIGHT number is fine, a WRONG number is not.
chk("the packaging notes do not claim a suite count that is wrong "
    f"({said_suites.group(1) if said_suites else 'no figure given'}, {suites} real)",
    said_suites is None or int(said_suites.group(1)) == suites,
    "this one had been stale since it was 17")


print("\n2) THE DEPENDENCY LIST MATCHES WHAT IS ACTUALLY IMPORTED")
# THIS IS THE ONE THAT FAILS ON SOMEBODY ELSE'S MACHINE. Every other count here is a matter of
# accuracy; a missing package is a fresh install that does not work, and it cannot be noticed
# from a machine that already has it.
#
# PACKAGE NAMES ARE NOT MODULE NAMES, which is most of why a check like this is usually wrong:
# you install Pillow and import PIL.
INSTALL_NAME = {"PIL": "pillow", "cv2": "opencv-python", "yaml": "pyyaml",
                "dateutil": "python-dateutil", "bs4": "beautifulsoup4"}

# Deliberately not installed — several gigabytes between them, and they exist only to BUILD the
# reference media that is already built and committed. Listed here so the check knows they are a
# decision rather than an omission; requirements.txt says the same in prose.
HEAVY_OPTIONAL = {"torch", "torchvision", "diffusers", "transformers", "numpy", "mcp"}

stdlib = set(sys.stdlib_module_names)
local = {f[:-3] for f in os.listdir(BASE) if f.endswith(".py")}
local |= {d for d in os.listdir(BASE) if os.path.isdir(os.path.join(BASE, d))}
# The suites' own shared helpers — _editround_harness, _server_source — are modules in this
# folder, not packages anybody installs. Without this they read as two missing dependencies,
# which is the shape of false alarm that gets a check switched off rather than fixed.
local |= {f[:-3] for f in os.listdir(os.path.join(BASE, "tests")) if f.endswith(".py")}

imported = {}
for folder in (BASE, os.path.join(BASE, "tests")):
    for f in sorted(os.listdir(folder)):
        if not f.endswith(".py"):
            continue
        try:
            tree = ast.parse(io.open(os.path.join(folder, f), encoding="utf-8").read())
        except (SyntaxError, OSError):
            continue
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            for m in names:
                if m not in stdlib and m not in local:
                    imported.setdefault(m, set()).add(f)

reqs = read("requirements.txt")
listed = {re.split(r"[<>=!\s#]", ln.strip())[0].lower()
          for ln in reqs.splitlines()
          if ln.strip() and not ln.strip().startswith("#")}

missing = sorted(m for m in imported
                 if m not in HEAVY_OPTIONAL
                 and INSTALL_NAME.get(m, m).lower() not in listed)
chk(f"nothing imported is missing from requirements.txt ({len(missing)})", not missing,
    ", ".join(f"{m} (used by {', '.join(sorted(imported[m])[:2])})" for m in missing))

# ...and nothing listed is unused, which is how pandas sat there being installed by everyone.
used_install_names = {INSTALL_NAME.get(m, m).lower() for m in imported}
TOOLS_NOT_IMPORTED = {"ruff"}          # a command, not a module — never appears in an import
unused = sorted(listed - used_install_names - TOOLS_NOT_IMPORTED)
chk(f"nothing in requirements.txt is unused ({len(unused)})", not unused,
    ", ".join(unused) + " — imported by nothing, so every install pays for it")

# The heavy ones must stay OUT, and stay explained. Silently adding torch here would turn a
# two-minute install into a multi-gigabyte one on a laptop with no graphics card.
smuggled = sorted(h for h in HEAVY_OPTIONAL if h in listed)
chk(f"the multi-gigabyte optional packages are still not installed by default ({len(smuggled)})",
    not smuggled,
    ", ".join(smuggled) + " — this app drives a website and generates nothing locally")
chk("...and requirements.txt still says why", "pip install torch" in reqs,
    "without the note, the next person to hit an ImportError just adds it")


print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
