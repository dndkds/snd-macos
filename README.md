# snd-macos

System-wide parametric EQ for macOS, controlled from the terminal.

`snd` routes all system audio through [BlackHole](https://github.com/ExistentialAudio/BlackHole),
processes it with [CamillaDSP](https://github.com/HEnquist/camilladsp) and plays
the result on your real output device. Presets, EQ bands, gain and device
routing are managed by a small CLI and a per-user background service.

```
apps ──▶ BlackHole 2ch (system output)
              │
         CamillaDSP  (parametric EQ, shelves, HP/LP, preamp, loudness)
              │
         USB DAC / speakers / headphones
              │
         sndd  ◀──▶  snd   (unix socket, JSON)
```

## Features

- System-wide EQ: music, video, browser, calls — everything that uses the
  default output.
- Parametric bands (peaking, shelves, HP/LP, notch, bandpass, allpass),
  preamp, per-preset loudness compensation.
- Instant preset switching and live band editing from the terminal.
- Per-device presets: plug in headphones and the matching preset is applied
  automatically; the system output is silently returned to BlackHole.
- Crash-safe: the service and the engine are restarted automatically.
- No kernel extension, no root daemon, no kext. Runs entirely as your user.

## Requirements

- macOS 12 or newer (tested on macOS 13 Ventura, Intel; Apple Silicon is
  supported by the arm64 engine build).
- Python 3.9+ with PyYAML (the installer can install PyYAML into the user
  site-packages).
- Xcode Command Line Tools (`xcode-select --install`) for `swiftc`.
- BlackHole 2ch.
- CamillaDSP 4.1.3 — downloaded by the installer, checksum verified.

## Install

### 1. BlackHole

The only step that needs `sudo`:

```bash
curl -fL -o /tmp/BlackHole2ch-0.7.1.pkg \
  https://existential.audio/downloads/BlackHole2ch-0.7.1.pkg
echo "57b540f27a3e29c37e310e01bee0fdfab76733087e47f997ef9dccf851400dcf  /tmp/BlackHole2ch-0.7.1.pkg" \
  | shasum -a 256 -c -
sudo installer -pkg /tmp/BlackHole2ch-0.7.1.pkg -target /
sudo killall coreaudiod
```

### 2. snd

```bash
git clone https://github.com/dndkds/snd-macos.git
cd snd-macos
./install.sh
```

The installer copies files into `~/.local`, builds the CoreAudio helper,
downloads CamillaDSP (SHA256 pinned), creates a small `snd.app` bundle for the
microphone permission identity, installs a LaunchAgent and starts the service.

### 3. Microphone permission

Capturing audio from BlackHole counts as microphone access. macOS should ask
to allow **snd** on first start — allow it. Without this permission the engine
runs but receives silence.

If there was no prompt: System Settings → Privacy & Security → Microphone →
enable **snd**. If it is not listed, run the daemon once from Terminal:

```bash
snd down
"$HOME/Library/Application Support/snd/snd.app/Contents/MacOS/SndDaemon"
# approve the prompt, then press Ctrl-C
snd up
```

### 4. Check

```bash
snd doctor
snd status
```

`doctor` verifies the driver, the routing, the engine, the websocket, the
buffer and clipping.

## Quick start

```bash
snd preset list
snd preset use bass
snd band add 3.2k -4.5 q1.2
snd shelf low 80 +2 12
snd hp 30
snd preamp -4
snd vol 40
```

## Commands

| Command | Description |
|---|---|
| `snd status` | service, device, preset, buffer, latency, clipping |
| `snd doctor` | health checks |
| `snd preset list` | presets (`*` marks the active one) |
| `snd preset use <name>` | switch preset |
| `snd preset new <name>` | copy the current preset and activate it |
| `snd preset show [name]` | show bands |
| `snd preset edit` | edit the current preset in `$EDITOR` and reload |
| `snd preset rm <name>` | remove a preset |
| `snd band add <freq> <gain> [q]` | add a peaking band (`3.2k`, `-4.5`, `q1.2`) |
| `snd band add <freq> <gain> --type lowshelf --slope 12` | add a shelf |
| `snd band set <index> gain=-6 q=1.4` | edit a band |
| `snd band rm <index>` / `snd band clear` | remove bands |
| `snd shelf low|high <freq> <gain> [slope]` | add a shelf |
| `snd hp <freq> [q]` / `snd lp <freq> [q]` | high/low pass |
| `snd preamp <dB>` | preamp gain |
| `snd vol <percent|dB|+N|-N>` | `40`, `40%`, `-6db`, `+2` |
| `snd mute [on|off|toggle]` | mute |
| `snd bypass [on|off|toggle]` | bypass EQ, keep routing |
| `snd device list` / `snd device set <name>` | output device |
| `snd reload` | re-apply the current preset |
| `snd log [-f]` | service and engine logs |
| `snd up` / `snd down` / `snd restart` | service control |
| `snd panic` | stop the service and restore direct output |

`--json` before a command prints machine-readable output:
`snd --json status`.

## Presets

Built-in presets live in `~/.config/snd/presets/*.yaml`:

| Preset | Purpose |
|---|---|
| `flat` | neutral, no EQ |
| `bass` | gentle bass shelf |
| `warm` | +2.5 dB lows, −2 dB highs |
| `bright` | +3.5 dB above 8 kHz |
| `voice` | speech/podcasts |
| `night` | loudness compensation for quiet listening |
| `sub` | fat sub-bass |
| `ath-m20x` | Audio-Technica ATH-M20x, Harman target (AutoEQ / Oratory1990) |
| `ath-m20x-sub` | ATH-M20x plus a sub-bass shelf |

Custom preset:

```yaml
name: mycurve
description: "My headphones"
preamp: -3.0
bands:
  - {type: peaking,  freq: 105,  gain: 3.5,  q: 0.7}
  - {type: peaking,  freq: 3200, gain: -4.5, q: 1.2}
  - {type: lowshelf, freq: 80,   gain: 2.0,  slope: 12}
  - {type: highpass, freq: 20,   q: 0.707}
loudness:            # optional
  ref: -20
  high: 7
  low: 7
limiter:             # optional safety net
  clip_limit: -0.5
  soft_clip: true
```

Use a negative `preamp` whenever the preset boosts anything; `snd status`
shows the clipped-sample counter.

## Per-device presets

`~/.config/snd/config.yaml`:

```yaml
devices:
  - {match: "Headphones", preset: ath-m20x}
  - {match: "Наушники", preset: ath-m20x}
  - {match: "USB Audio CODEC", preset: flat}
  - {match: "*", preset: flat}
```

`match` is a case-insensitive substring of the output device name; `*` is the
fallback. The first matching rule wins. After editing, run `snd restart`.

When the output device changes (headphones plugged in, speakers selected), the
service switches the playback device, applies the mapped preset and returns
the system output to BlackHole.

## Volume

There are two independent levels:

- **System volume keys / menu bar slider** — input level of BlackHole, before
  EQ. They keep working as usual.
- **`snd vol`** — CamillaDSP output fader, after EQ, with a smooth ramp.

`flat` at 0 dB with the system volume at 100% is unity gain.

## How it works

- `sndd` is a LaunchAgent (`local.snd`) that owns the CamillaDSP process,
  watches CoreAudio devices (`sndwatch`), and serves a unix socket at
  `~/.config/snd/snd.sock` (mode 0600).
- `snd` is a thin CLI client. It never talks to the engine directly.
- Presets are rendered into a CamillaDSP configuration and hot-reloaded over
  the engine's websocket; volume changes use the fader, without restarting
  devices.
- BlackHole 0.5+ can adjust the virtual clock rate, so CamillaDSP compensates
  for clock drift without extra resampling.

## Troubleshooting

```bash
snd doctor
snd log -f
```

- **No sound** — `snd down` stops the service and restores the previous output
  device. If sound returns, the problem is in the chain; check the logs.
- **Engine running but silence** — microphone permission (see above).
- **`engine down`** — make sure BlackHole is visible: `sndwatch list`. Then
  `snd restart`.
- **Clipping** — lower `snd preamp` or reduce boosted bands.
- **A player uses hog/exclusive mode** — it bypasses BlackHole and therefore
  the EQ. Disable exclusive mode in that player.
- **Sample-rate changes** — the service re-applies the config automatically.
  If a device is stuck, `snd restart`.

## Security

- Runs as the logged-in user; no root daemon, no kernel extension.
- The command socket is `0600` and lives in your home directory.
- Presets are inert data: frequencies, gains and Q values. No code execution.
- CamillaDSP is downloaded over HTTPS and verified against a pinned SHA256.
- The only `sudo` step is the BlackHole driver installation, performed by you.
- The installer refuses to run as root and does not modify shell startup files
  (it only prints the optional `fpath` line for completion).

## Uninstall

```bash
./uninstall.sh          # keeps presets and config
./uninstall.sh --purge  # removes them too
```

BlackHole is not removed automatically; the script prints the command.

## Credits

- [CamillaDSP](https://github.com/HEnquist/camilladsp) — DSP engine.
- [BlackHole](https://github.com/ExistentialAudio/BlackHole) — virtual audio driver.
- [AutoEQ](https://github.com/jaakkopasanen/AutoEq) and
  [Oratory1990](https://www.reddit.com/user/oratory1990) — ATH-M20x measurements
  and the parametric profile.

## License

MIT. See [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md).
