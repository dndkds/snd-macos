"""Preset storage and validation."""

import os
import re

from . import util

NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

LIMITS = {
    "freq": (10.0, 22000.0),
    "gain": (-30.0, 30.0),
    "q": (0.1, 10.0),
    "slope": (1.0, 24.0),
}


def _check(value, key):
    low, high = LIMITS[key]
    if not low <= value <= high:
        raise ValueError("%s %.2f out of range %.2f..%.2f" % (key, value, low, high))
    return value


def normalize(preset):
    if not isinstance(preset, dict):
        raise ValueError("preset must be a mapping")
    name = str(preset.get("name") or "").strip()
    if not NAME_RE.match(name):
        raise ValueError("invalid preset name: %r" % name)
    out = {
        "name": name,
        "description": str(preset.get("description") or ""),
        "preamp": _check(float(preset.get("preamp") or 0.0), "gain"),
        "bands": [],
    }
    for raw in preset.get("bands") or []:
        if not isinstance(raw, dict):
            raise ValueError("band must be a mapping")
        kind = str(raw.get("type") or "peaking").lower()
        if kind not in ("peaking", "lowshelf", "highshelf", "highpass", "lowpass",
                        "notch", "bandpass", "allpass"):
            raise ValueError("unknown band type: %s" % kind)
        band = {"type": kind, "freq": _check(float(raw["freq"]), "freq")}
        if kind in ("peaking", "lowshelf", "highshelf"):
            band["gain"] = _check(float(raw.get("gain") or 0.0), "gain")
        if kind in ("lowshelf", "highshelf"):
            if raw.get("slope") is not None:
                band["slope"] = _check(float(raw["slope"]), "slope")
            elif raw.get("q") is not None:
                band["q"] = _check(float(raw["q"]), "q")
            else:
                band["slope"] = 12.0
        else:
            band["q"] = _check(float(raw.get("q", 0.707)), "q")
        out["bands"].append(band)
    loudness = preset.get("loudness")
    if loudness:
        out["loudness"] = {
            "ref": float(loudness.get("ref", -20.0)),
            "high": float(loudness.get("high", 7.0)),
            "low": float(loudness.get("low", 7.0)),
        }
    limiter = preset.get("limiter")
    if limiter:
        clip_limit = float(limiter.get("clip_limit", -0.5))
        if not -20.0 <= clip_limit <= 0.0:
            raise ValueError("limiter clip_limit out of range")
        out["limiter"] = {
            "clip_limit": clip_limit,
            "soft_clip": bool(limiter.get("soft_clip", True)),
        }
    return out


def path_for(name):
    if not NAME_RE.match(name):
        raise ValueError("invalid preset name: %r" % name)
    return os.path.join(util.PRESETS_DIR, name + ".yaml")


def list_names():
    try:
        files = os.listdir(util.PRESETS_DIR)
    except OSError:
        return []
    return sorted(f[:-5] for f in files if f.endswith(".yaml"))


def load(name):
    data = util.read_yaml(path_for(name))
    if data is None:
        raise ValueError("preset not found: %s" % name)
    data.setdefault("name", name)
    return normalize(data)


def save(preset):
    preset = normalize(preset)
    util.write_yaml(path_for(preset["name"]), preset)
    return preset


def delete(name):
    path = path_for(name)
    if not os.path.exists(path):
        raise ValueError("preset not found: %s" % name)
    os.unlink(path)


def ensure_defaults():
    util.ensure_dirs()
    existing = set(list_names())
    for name, preset in util.DEFAULT_PRESETS.items():
        if name not in existing:
            save(preset)


def current_or_default(state, cfg):
    name = state.get("preset") or cfg.get("default_preset") or "flat"
    try:
        return load(name)
    except ValueError:
        return load(cfg.get("default_preset") or "flat")
