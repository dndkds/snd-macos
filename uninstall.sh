#!/usr/bin/env bash
set -euo pipefail

LABEL="local.snd"
HOME_DIR="${HOME:?HOME is not set}"
BIN_DIR="$HOME_DIR/.local/bin"
LIB_DIR="$HOME_DIR/.local/lib"
SHARE_DIR="$HOME_DIR/.local/share/snd"
CONFIG_DIR="${SND_CONFIG_DIR:-$HOME_DIR/.config/snd}"
APP_DIR="$HOME_DIR/Library/Application Support/snd"
PLIST="$HOME_DIR/Library/LaunchAgents/$LABEL.plist"

launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true

rm -f "$PLIST"
rm -rf "$APP_DIR"
rm -f "$BIN_DIR/snd" "$BIN_DIR/sndd" "$BIN_DIR/sndwatch"
rm -rf "$LIB_DIR/snd" "$SHARE_DIR"

if [[ "${1:-}" == "--purge" ]]; then
    rm -rf "$CONFIG_DIR"
    echo "Removed configuration and presets."
else
    echo "Kept $CONFIG_DIR (use --purge to remove)."
fi

rm -f "$HOME_DIR/.zfunc/_snd"

cat <<'EOF'

BlackHole was not removed. To remove the audio driver:
  sudo rm -rf /Library/Audio/Plug-Ins/HAL/BlackHole2ch.driver
  sudo killall coreaudiod
EOF
