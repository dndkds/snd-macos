"""Render a user preset into a CamillaDSP configuration."""

BIQUAD_TYPES = {
    "peaking": "Peaking",
    "lowshelf": "Lowshelf",
    "highshelf": "Highshelf",
    "highpass": "Highpass",
    "lowpass": "Lowpass",
    "notch": "Notch",
    "bandpass": "Bandpass",
    "allpass": "Allpass",
}

SHELF_TYPES = ("lowshelf", "highshelf")


def band_to_filter(band):
    kind = band["type"].lower()
    if kind not in BIQUAD_TYPES:
        raise ValueError("unknown band type: %s" % kind)
    params = {"type": BIQUAD_TYPES[kind], "freq": float(band["freq"])}
    if kind in ("peaking", "lowshelf", "highshelf"):
        params["gain"] = float(band.get("gain", 0.0))
    if kind in SHELF_TYPES:
        if band.get("slope") is not None:
            params["slope"] = float(band["slope"])
        elif band.get("q") is not None:
            params["q"] = float(band["q"])
    else:
        params["q"] = float(band.get("q", 0.707))
    return {"type": "Biquad", "parameters": params}


def render(preset, cfg, playback_device, bypass=False):
    filters = {}
    names = []

    if not bypass:
        preamp = float(preset.get("preamp") or 0.0)
        if abs(preamp) > 1e-9:
            filters["preamp"] = {"type": "Gain", "parameters": {"gain": preamp}}
            names.append("preamp")

        for index, band in enumerate(preset.get("bands") or []):
            name = "band%d" % index
            filters[name] = band_to_filter(band)
            names.append(name)

        loudness = preset.get("loudness")
        if loudness:
            filters["loudness"] = {
                "type": "Loudness",
                "parameters": {
                    "fader": "Main",
                    "reference_level": float(loudness.get("ref", -20.0)),
                    "high_boost": float(loudness.get("high", 7.0)),
                    "low_boost": float(loudness.get("low", 7.0)),
                },
            }
            names.append("loudness")

        limiter = preset.get("limiter")
        if limiter:
            filters["limiter"] = {
                "type": "Limiter",
                "parameters": {
                    "clip_limit": float(limiter.get("clip_limit", -0.5)),
                    "soft_clip": bool(limiter.get("soft_clip", True)),
                },
            }
            names.append("limiter")

    config = {
        "title": "%s%s" % (preset.get("name", "preset"), " (bypass)" if bypass else ""),
        "description": preset.get("description") or "",
        "devices": {
            "samplerate": int(cfg["samplerate"]),
            "chunksize": int(cfg["chunksize"]),
            "target_level": int(cfg["target_level"]),
            "adjust_period": int(cfg["adjust_period"]),
            "enable_rate_adjust": True,
            "capture": {
                "type": "CoreAudio",
                "channels": 2,
                "device": cfg["capture_device"],
            },
            "playback": {
                "type": "CoreAudio",
                "channels": 2,
                "device": playback_device,
            },
        },
        "filters": filters,
        "pipeline": [
            {"type": "Filter", "channels": [0, 1], "names": names},
        ] if names else [],
    }
    return config
