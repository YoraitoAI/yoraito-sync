#!/usr/bin/env bash
# Builds the macOS command-line Sync download. Run from the repository root.
# Output: release/yoraito-sync-macos-arm64.zip and .sha256
set -euo pipefail
cd "$(dirname "$0")/.."

uv sync --extra gui >/dev/null
uv run --no-sync --with "pyinstaller>=6" pyinstaller packaging/yoraito-sync-cli.spec --clean --noconfirm
mkdir -p release
rm -f release/yoraito-sync-macos-arm64.zip release/yoraito-sync-macos-arm64.zip.sha256
# Keep the binary and a short note together.
tmp="$(mktemp -d)/yoraito-sync-macos-arm64"
mkdir -p "$tmp"
cp -R dist/yoraito-sync "$tmp/yoraito-sync"
cat > "$tmp/README.txt" <<'TXT'
Yoraito Sync for macOS (command line)

1. Open Terminal in this folder.
2. Run: ./yoraito-sync/yoraito-sync serve
3. In another Terminal: ./yoraito-sync/yoraito-sync demo load
   then: ./yoraito-sync/yoraito-sync excel m --tenant demo
4. AI clients: ./yoraito-sync/yoraito-sync mcp config
5. The Claude Desktop extension can use the daemon once it is running.

The app is unsigned; macOS may block it. Right-click > Open, or run:
xattr -d com.apple.quarantine ./yoraito-sync/yoraito-sync
TXT
ditto -c -k --sequesterRsrc --keepParent "$tmp" release/yoraito-sync-macos-arm64.zip
rm -rf "$tmp"
shasum -a 256 release/yoraito-sync-macos-arm64.zip > release/yoraito-sync-macos-arm64.zip.sha256
echo "Built release/yoraito-sync-macos-arm64.zip"
