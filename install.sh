#!/bin/bash
set -euo pipefail

CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
BIN_DIR="$CODEX_HOME/bin"
LAUNCH_AGENTS="$HOME/Library/LaunchAgents"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "Installing Codex Model Router..."

# Create directories
mkdir -p "$BIN_DIR"
mkdir -p "$LAUNCH_AGENTS"

# Copy core files
install -m 755 "$SCRIPT_DIR/codex-model-router.py" "$BIN_DIR/codex-model-router.py"
install -m 700 "$SCRIPT_DIR/codex-mode-toggle"     "$BIN_DIR/codex-mode-toggle"
install -m 700 "$SCRIPT_DIR/sync-router-models.py" "$BIN_DIR/sync-router-models.py"

# Patch LaunchAgent paths to use the actual CODEX_HOME
for plist in com.nar.codex-model-router.plist com.nar.codex-model-sync.plist; do
  sed "s|__CODEX_HOME__|$CODEX_HOME|g" "$SCRIPT_DIR/$plist" > "$LAUNCH_AGENTS/$plist"
  plutil -lint "$LAUNCH_AGENTS/$plist"
done

# Load LaunchAgents (unload first if already loaded)
launchctl unload "$LAUNCH_AGENTS/com.nar.codex-model-router.plist" 2>/dev/null || true
launchctl unload "$LAUNCH_AGENTS/com.nar.codex-model-sync.plist"  2>/dev/null || true
launchctl load   "$LAUNCH_AGENTS/com.nar.codex-model-router.plist"
launchctl load   "$LAUNCH_AGENTS/com.nar.codex-model-sync.plist"

# Optional: copy Raycast script
RAYCAST_SCRIPTS="$HOME/Documents/Raycast Scripts"
if [[ -d "$RAYCAST_SCRIPTS" ]]; then
  install -m 755 "$SCRIPT_DIR/toggle-codex-mode.sh" "$RAYCAST_SCRIPTS/toggle-codex-mode.sh"
  echo "Raycast script installed to $RAYCAST_SCRIPTS/toggle-codex-mode.sh"
  echo "Enable it in Raycast settings under Extensions > Script Commands."
else
  echo "Raycast Scripts directory not found at $RAYCAST_SCRIPTS"
  echo "If you use Raycast, create the directory and copy toggle-codex-mode.sh there."
fi

echo ""
echo "Done. Next steps:"
echo "  1. Set your custom provider base URL and API key:"
echo "     export CODEX_MODEL_ROUTER_CUSTOM_BASE='https://your-api.example.com/v1'"
echo "     export CODEX_MODEL_ROUTER_CUSTOM_KEY='your-api-key'"
echo "     (or set CODEX_MODEL_ROUTER_CUSTOM_KEY_COMMAND to a shell command that prints the key)"
echo "  2. Add custom models to ~/.codex/codex-router-models.json (use 'custom-' prefix in slugs)"
echo "  3. Reload the router: launchctl kickstart -k gui/\$(id -u)/com.nar.codex-model-router"
echo "  4. Switch to mixed mode: ~/.codex/bin/codex-mode-toggle mixed"
