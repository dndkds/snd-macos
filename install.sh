#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LABEL="local.snd"
HOME_DIR="${HOME:?HOME is not set}"
BIN_DIR="$HOME_DIR/.local/bin"
LIB_DIR="$HOME_DIR/.local/lib"
SHARE_DIR="$HOME_DIR/.local/share/snd"
CONFIG_DIR="${SND_CONFIG_DIR:-$HOME_DIR/.config/snd}"
LOG_DIR="$HOME_DIR/Library/Logs/snd"
APP_DIR="$HOME_DIR/Library/Application Support/snd"
APP="$APP_DIR/snd.app"
PLIST="$HOME_DIR/Library/LaunchAgents/$LABEL.plist"

CAMILLA_VERSION="4.1.3"
SHA_AMD64="b66ff5fd036344340e10e46060eaf07a1fb45b5c092fba46f116457550085564"
SHA_ARM64="70628ac7b66f67da04522e9040d484c2cbd61e9379d227c595f46dc61355bef8"

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

[[ "$(uname -s)" == "Darwin" ]] || die "macOS is required"
[[ "$(id -u)" -ne 0 ]] || die "do not run this as root"
command -v python3 >/dev/null || die "python3 not found (install Xcode Command Line Tools)"
command -v swiftc >/dev/null || die "swiftc not found: run 'xcode-select --install'"
command -v curl >/dev/null || die "curl not found"
command -v tar >/dev/null || die "tar not found"

python3 - <<'PY' || die "Python 3.9 or newer is required"
import sys
raise SystemExit(0 if sys.version_info >= (3, 9) else 1)
PY

if ! python3 -c 'import yaml' >/dev/null 2>&1; then
    say "Installing PyYAML into the user site-packages..."
    python3 -m pip install --user --quiet pyyaml \
        || python3 -m pip install --user --quiet --break-system-packages pyyaml \
        || die "run: python3 -m pip install --user pyyaml"
fi

case "$(uname -m)" in
    x86_64)  ARCH="amd64";  SHA="$SHA_AMD64" ;;
    arm64)   ARCH="aarch64"; SHA="$SHA_ARM64" ;;
    *) die "unsupported architecture: $(uname -m)" ;;
esac

say "Installing snd into $HOME_DIR/.local"
install -d "$BIN_DIR" "$LIB_DIR" "$SHARE_DIR" "$CONFIG_DIR/presets" "$LOG_DIR" "$APP_DIR"
rm -rf "$LIB_DIR/snd"
cp -R "$REPO/lib/snd" "$LIB_DIR/snd"
install -m 755 "$REPO/bin/snd" "$REPO/bin/sndd" "$BIN_DIR/"
install -m 644 "$REPO/native/sndwatch.swift" "$SHARE_DIR/sndwatch.swift"

say "Building sndwatch"
swiftc -O -o "$BIN_DIR/sndwatch" "$REPO/native/sndwatch.swift"

if [[ ! -x "$BIN_DIR/camilladsp" ]]; then
    say "Downloading CamillaDSP $CAMILLA_VERSION ($ARCH)"
    tmp="$(mktemp -d)"
    trap 'rm -rf "${tmp:-}"' EXIT
    url="https://github.com/HEnquist/camilladsp/releases/download/v$CAMILLA_VERSION/camilladsp-macos-$ARCH.tar.gz"
    curl -fL --retry 3 -o "$tmp/camilladsp.tar.gz" "$url"
    printf '%s  %s\n' "$SHA" "$tmp/camilladsp.tar.gz" | shasum -a 256 -c - >/dev/null \
        || die "CamillaDSP checksum mismatch"
    tar -xzf "$tmp/camilladsp.tar.gz" -C "$tmp"
    install -m 755 "$tmp/camilladsp" "$BIN_DIR/camilladsp"
else
    say "CamillaDSP already installed, keeping it"
fi

say "Building snd.app (microphone permission identity)"
if [[ ! -x "$APP/Contents/MacOS/SndDaemon" || "${1:-}" == "--force-app" ]]; then
    rm -rf "$APP"
    install -d "$APP/Contents/MacOS"
    install -m 644 "$REPO/launchd/AppInfo.plist" "$APP/Contents/Info.plist"
    printf 'APPL????' > "$APP/Contents/PkgInfo"
    swiftc -O -o "$APP/Contents/MacOS/SndDaemon" "$REPO/native/SndDaemon.swift"
    if ! codesign --force --sign - "$APP" >/dev/null 2>&1; then
        say "warning: ad-hoc codesign failed; microphone permission may be less reliable"
    fi
else
    say "Keeping existing snd.app (use --force-app to rebuild; macOS may ask for microphone access again)"
fi

for preset in "$REPO"/presets/*.yaml; do
    name="$(basename "$preset")"
    [[ -e "$CONFIG_DIR/presets/$name" ]] || install -m 644 "$preset" "$CONFIG_DIR/presets/$name"
done
install -m 644 "$REPO/README.md" "$SHARE_DIR/README.md"

install -d "$HOME_DIR/.zfunc"
install -m 644 "$REPO/completions/_snd" "$HOME_DIR/.zfunc/_snd"
if [[ ! -f "$HOME_DIR/.zshrc" ]] || ! grep -q '\.zfunc' "$HOME_DIR/.zshrc"; then
    say ""
    say "Shell completion: add this to ~/.zshrc before compinit:"
    say "  fpath=(~/.zfunc \$fpath)"
fi

tmp_plist="$(mktemp)"
sed -e "s|__LABEL__|$LABEL|g" \
    -e "s|__HOME__|$HOME_DIR|g" \
    -e "s|__APP__|$APP|g" \
    "$REPO/launchd/local.snd.plist.template" > "$tmp_plist"
install -m 644 "$tmp_plist" "$PLIST"
rm -f "$tmp_plist"

if [[ ! -d /Library/Audio/Plug-Ins/HAL/BlackHole2ch.driver ]]; then
    say ""
    say "BlackHole is not installed. Install it first:"
    say "  curl -fL -o /tmp/BlackHole2ch-0.7.1.pkg https://existential.audio/downloads/BlackHole2ch-0.7.1.pkg"
    say "  echo \"57b540f27a3e29c37e310e01bee0fdfab76733087e47f997ef9dccf851400dcf  /tmp/BlackHole2ch-0.7.1.pkg\" | shasum -a 256 -c -"
    say "  sudo installer -pkg /tmp/BlackHole2ch-0.7.1.pkg -target /"
    say "  sudo killall coreaudiod"
    say ""
    say "Then start the service with: $BIN_DIR/snd up"
    exit 0
fi

say "Starting service"
launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl kickstart -k "gui/$(id -u)/$LABEL"

for _ in $(seq 1 30); do
    [[ -S "$CONFIG_DIR/snd.sock" ]] && break
    sleep 0.5
done

say ""
"$BIN_DIR/snd" status || true
say ""
say "macOS may ask for Microphone access for 'snd'. Allow it:"
say "without that permission the engine receives silence."
say ""
say "If 'snd' is not on PATH in your interactive shell, add:"
say "  export PATH=\"\$HOME/.local/bin:\$PATH\""
