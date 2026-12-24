"""The version number lives in five files, and they have already drifted apart once.

The installer said 1.3.0 while the app said 1.4.0 — so a build handed out a file named after
a version nobody was running, and "which build is this?" stopped being answerable from the
installed folder. That is not a cosmetic problem on a tool three people share: the only way
to tell whether a teammate has a fix is to ask them the version.

Nothing checked it, because each file is edited by a different tool (npm, cargo, tauri,
NSIS) and no one of them can see the others. This suite is the thing that can.
"""
import io
import json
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


found = {}

# The installer — this is the one that names the file teammates download.
m = re.search(r'!define\s+APP_VER\s+"([^"]+)"', read("installer.nsi"))
found["installer.nsi"] = m.group(1) if m else None

# The UI package, which is also what `npm run build` stamps into the build banner.
found["frontend/package.json"] = json.loads(read("frontend/package.json")).get("version")

# The native shell — Cargo.toml is the source, Cargo.lock has to follow it.
m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', read("frontend/src-tauri/Cargo.toml"))
found["Cargo.toml"] = m.group(1) if m else None

# What Windows shows in Apps & Features and in the exe's properties.
found["tauri.conf.json"] = json.loads(read("frontend/src-tauri/tauri.conf.json")).get("version")

print("1) every file that carries a version was found")
for path, ver in found.items():
    chk(f"{path} states a version", bool(ver), "could not parse one out")

print("\n2) they all agree")
distinct = sorted({v for v in found.values() if v})
chk("there is exactly one version number in the project", len(distinct) == 1,
    f"found {distinct} — " + ", ".join(f"{k}={v}" for k, v in found.items()))

print("\n3) and it looks like a version")
for path, ver in found.items():
    if ver:
        chk(f"{path} is major.minor.patch", bool(re.fullmatch(r"\d+\.\d+\.\d+", ver)), ver)

print("\n4) the lock file was regenerated for the shell's own package")
# Cargo.lock is generated, but a bump that forgets to run cargo leaves the lock naming the
# OLD version — and the lock is what the release build actually resolves.
lock = read("frontend/src-tauri/Cargo.lock")
m = re.search(r'(?s)name = "otoy-automation-shell"\s*\nversion = "([^"]+)"', lock)
chk("Cargo.lock names the shell package", m is not None)
if m and found["Cargo.toml"]:
    chk("and at the same version as Cargo.toml", m.group(1) == found["Cargo.toml"],
        f"lock={m.group(1)} toml={found['Cargo.toml']}")

print()
print("ALL PASS" if ok else "FAILURES ABOVE")
sys.exit(0 if ok else 1)
