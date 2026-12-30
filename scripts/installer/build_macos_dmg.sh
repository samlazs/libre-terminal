#!/usr/bin/env bash
# Build an unsigned/ad-hoc-signed macOS .dmg containing Libre Terminal.app.
# Runs on macOS (CI: macos-latest).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT_DIR="${1:-$ROOT/dist}"
VERSION="$(python3 -c "import sys; sys.path.insert(0, '$ROOT/terminal'); from version import VERSION; print(VERSION)")"
DMG_NAME="Libre-Terminal-macOS.dmg"
APP_NAME="Libre Terminal.app"

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

APP_DIR="$WORK_DIR/dmg/$APP_NAME"
RES_APP="$APP_DIR/Contents/Resources/app"
MACOS_DIR="$APP_DIR/Contents/MacOS"

mkdir -p "$RES_APP" "$MACOS_DIR" "$OUT_DIR"

# Stage tracked repo files (excluding Windows-only launchers, tests, docs, CI, installer scripts)
python3 - "$ROOT" "$RES_APP" <<'PY'
import os, shutil, subprocess, sys
from pathlib import Path

root = Path(sys.argv[1])
dest = Path(sys.argv[2])

exclude_files = {
    "Install.cmd", "Start.cmd", "Stop.cmd", "Setup-Keys.cmd",
    ".gitignore", ".gitattributes", "ruff.toml", "README.md",
}
exclude_prefixes = ("docs/", "scripts/tests/", ".github/", "scripts/installer/", "local/")

files = subprocess.check_output(["git", "-C", str(root), "ls-files"], text=True).splitlines()
copied = 0
for rel in files:
    if rel in exclude_files or any(rel.startswith(p) for p in exclude_prefixes):
        continue
    src = root / rel
    if not src.is_file():
        continue
    dst = dest / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    copied += 1

print(f"Staged {copied} files into {dest}")
PY

chmod +x "$RES_APP/install.sh" "$RES_APP/start.sh" "$RES_APP/stop.sh" "$RES_APP/setup-keys.sh"

# Write Info.plist
cat > "$APP_DIR/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleExecutable</key>
    <string>libre-terminal-launcher</string>
    <key>CFBundleIdentifier</key>
    <string>com.samlazs.libre-terminal</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>Libre Terminal</string>
    <key>CFBundleDisplayName</key>
    <string>Libre Terminal</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>${VERSION}</string>
    <key>CFBundleVersion</key>
    <string>${VERSION}</string>
    <key>LSMinimumSystemVersion</key>
    <string>12.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
EOF

# Write macOS app launcher executable
cat > "$MACOS_DIR/libre-terminal-launcher" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

BUNDLE_RES="$(cd "$(dirname "$0")/../Resources/app" && pwd)"
APP_HOME="$HOME/Library/Application Support/Libre Terminal"
APP_DIR="$APP_HOME/app"
RUNNER="$APP_HOME/run-terminal.command"

mkdir -p "$APP_DIR"

# Sync bundled app files into user-writable Application Support while preserving local/ and .venv-*
rsync -a --exclude 'local' --exclude '.venv-v5' --exclude '.venv-v4' "$BUNDLE_RES/" "$APP_DIR/"
chmod +x "$APP_DIR/install.sh" "$APP_DIR/start.sh" "$APP_DIR/stop.sh" "$APP_DIR/setup-keys.sh"

cat > "$RUNNER" <<'RUNEOF'
#!/usr/bin/env bash
set -euo pipefail
cd "$HOME/Library/Application Support/Libre Terminal/app"
if [ ! -x ".venv-v5/bin/python" ]; then
  echo "First-time setup: installing Libre Terminal Python environment (2 to 5 minutes)..."
  sh install.sh
fi
echo "Starting Libre Terminal..."
sh start.sh
echo ""
echo "Libre Terminal is running at http://127.0.0.1:6950"
echo "You can close this window; the terminal keeps running in the background."
echo "To stop it later, run: sh \"$HOME/Library/Application Support/Libre Terminal/app/stop.sh\""
RUNEOF
chmod +x "$RUNNER"

# Open in Terminal.app so the user sees install/startup progress
open -a Terminal "$RUNNER"
EOF
chmod +x "$MACOS_DIR/libre-terminal-launcher"

# Ad-hoc code sign the bundle
codesign --force --deep --sign - "$APP_DIR"
codesign --verify --deep --strict "$APP_DIR"

# Populate DMG staging folder
ln -s /Applications "$WORK_DIR/dmg/Applications"
cat > "$WORK_DIR/dmg/README-macOS.txt" <<EOF
Libre Terminal ${VERSION} (macOS Pre-release)
=============================================

1. Drag "Libre Terminal.app" into the "Applications" folder.
2. First launch (unsigned pre-release):
   Right-click (or Control-click) "Libre Terminal.app" in Applications
   and choose "Open", then click "Open" in the dialog.
   (If macOS still blocks it, go to System Settings -> Privacy & Security
   and click "Open Anyway".)
3. On first run, Terminal opens and installs the Python environment
   into ~/Library/Application Support/Libre Terminal/app (2 to 5 minutes,
   ~1 GB free space). Then your browser opens http://127.0.0.1:6950.
4. To stop the background server later, run:
   sh "\$HOME/Library/Application Support/Libre Terminal/app/stop.sh"
EOF

# Build compressed DMG
rm -f "$OUT_DIR/$DMG_NAME"
hdiutil create \
  -volname "Libre Terminal ${VERSION}" \
  -srcfolder "$WORK_DIR/dmg" \
  -ov \
  -format UDZO \
  "$OUT_DIR/$DMG_NAME"

# The release bundle verifies this partial against the final DMG bytes.
python3 "$ROOT/scripts/installer/release_assets.py" partial macos "$OUT_DIR"
