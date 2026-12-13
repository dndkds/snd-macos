# Third-party components

snd-macos is a thin controller around existing audio software. None of the
projects below are bundled in this repository; CamillaDSP is downloaded by the
installer, BlackHole is installed separately by the user.

## CamillaDSP

- Project: https://github.com/HEnquist/camilladsp
- License: GPL-3.0 / MPL-2.0 (dual)
- Used as: audio processing engine, invoked as a separate process.

## BlackHole

- Project: https://github.com/ExistentialAudio/BlackHole
- License: GPL-3.0
- Used as: virtual loopback audio driver (installed by the user).

## AutoEQ

- Project: https://github.com/jaakkopasanen/AutoEq
- License: MIT
- Used as: source of the parametric EQ profile for the Audio-Technica ATH-M20x
  preset (`presets/ath-m20x.yaml`).

## Oratory1990 measurements

- Source: https://www.reddit.com/user/oratory1990
- Used as: measurement data behind the AutoEQ ATH-M20x profile.
- Attribution: the ATH-M20x preset is derived from AutoEQ's
  `results/oratory1990/over-ear/Audio-Technica ATH-M20x` parametric EQ.

## Apple frameworks

CoreAudio and Foundation are used through the macOS SDK. No Apple code is
redistributed.
