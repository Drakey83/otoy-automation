#!/usr/bin/env bash
# OTOY Automation - macOS Alpha Build
# Run this on a Mac. Requires: Python 3.11+, Homebrew, create-dmg
#
# IMPORTANT: server.py has Windows-only ctypes.windll calls.
# Before building for macOS, wrap those in: if sys.platform == "win32":
#
# brew install create-dmg   (for DMG creation)
# pip install pyinstaller

set -e
cd "$(dirname "$0")"

APP_NAME="OTOY-Automation"
DIST="dist/$APP_NAME"
SRC="$(pwd)"

echo "=== OTOY Automation macOS Build ==="

# Clean
rm -rf "$DIST" _build_tmp
mkdir -p "$DIST"

# Create venv with all dependencies
echo "[1/5] Setting up Python venv..."
python3 -m venv _build_tmp/venv
_build_tmp/venv/bin/pip install -q playwright pandas pyinstaller

# Download Playwright Chromium
echo "[2/5] Downloading Playwright Chromium..."
export PLAYWRIGHT_BROWSERS_PATH="$DIST/browsers"
_build_tmp/venv/bin/python -m playwright install chromium

# Copy app files
echo "[3/5] Copying application files..."
for f in server.py otoy_automation.py discover_models.py auto_trainer.py \
          scan_models.py run_scan_pipeline.py record_model.py generate_image.py \
          profile_classifier.py pipeline_zero123plus.py \
          dashboard.html storefront.html \
          models_discovered.json model_requirements.json; do
    [ -f "$f" ] && cp "$f" "$DIST/$f"
done
[ -d reference_images ] && cp -r reference_images "$DIST/reference_images"
mkdir -p "$DIST/media_upload/images" "$DIST/media_upload/videos" \
          "$DIST/media_upload/audio" "$DIST/run_videos"

# Copy venv site-packages into dist
echo "[4/5] Copying Python packages..."
mkdir -p "$DIST/python"
cp -r _build_tmp/venv/lib/python3.*/site-packages "$DIST/python/site-packages"

# Compile launcher (macOS version opens Terminal briefly — acceptable for Alpha)
echo "[5/5] Building launcher..."
cat > _build_tmp/launcher_mac.py << 'PYEOF'
import os, sys, subprocess
base = os.path.dirname(os.path.abspath(sys.executable))
env = os.environ.copy()
env["PLAYWRIGHT_BROWSERS_PATH"] = os.path.join(base, "browsers")
env["PYTHONPATH"] = os.path.join(base, "python", "site-packages")
python3 = sys.executable  # bundled Python from PyInstaller
subprocess.Popen([python3, os.path.join(base, "server.py")], cwd=base, env=env)
PYEOF

_build_tmp/venv/bin/pyinstaller \
    --onefile --windowed \
    --name "$APP_NAME" \
    --distpath "$DIST" \
    _build_tmp/launcher_mac.py

# Create DMG
if command -v create-dmg &>/dev/null; then
    echo "[Bonus] Creating DMG..."
    create-dmg \
        --volname "OTOY Automation" \
        --window-size 600 400 \
        --icon-size 128 \
        --app-drop-link 450 200 \
        "dist/${APP_NAME}.dmg" \
        "$DIST/"
    echo "       dist/${APP_NAME}.dmg ready"
else
    echo "[Skip]  create-dmg not found. Install with: brew install create-dmg"
    echo "        Or just zip dist/$APP_NAME/"
fi

echo ""
echo "=== BUILD COMPLETE ==="
echo "  App folder: dist/$APP_NAME/"
echo "  Launcher:   dist/$APP_NAME/$APP_NAME"
echo ""
echo "NOTE: macOS requires removing ctypes.windll references from server.py"
echo "      before the server will start without errors."
