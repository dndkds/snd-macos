"""Shared paths, config and small helpers for snd."""

import json
import os
import tempfile

HOME = os.path.expanduser("~")
CONFIG_DIR = os.environ.get("SND_CONFIG_DIR", os.path.join(HOME, ".config", "snd"))
PRESETS_DIR = os.path.join(CONFIG_DIR, "presets")
STATE_PATH = os.path.join(CONFIG_DIR, "state.json")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.yaml")
CURRENT_CONFIG_PATH = os.path.join(CONFIG_DIR, "current.yml")
SOCKET_PATH = os.path.join(CONFIG_DIR, "snd.sock")
LOCK_PATH = os.path.join(CONFIG_DIR, "sndd.lock")
LOG_DIR = os.path.join(HOME, "Library", "Logs", "snd")
BIN_DIR = os.path.join(HOME, ".local", "bin")
CAMILLA_BIN = os.path.join(BIN_DIR, "camilladsp")
SNDWATCH_BIN = os.path.join(BIN_DIR, "sndwatch")

LABEL = "local.snd"
PLIST_PATH = os.path.join(HOME, "Library", "LaunchAgents", LABEL + ".plist")

DEFAULT_CONFIG = {
    "samplerate": 48000,
    "chunksize": 512,
    "target_level": 1024,
    "adjust_period": 10,
    "port": 12345,
    "capture_device": "BlackHole 2ch",
    "virtual_uid": "BlackHole2ch_UID",
    "default_preset": "flat",
    "devices": [
        {"match": "*", "preset": "flat"},
    ],
}

DEFAULT_PRESETS = {
    "flat": {
        "name": "flat",
        "description": "No equalisation",
        "preamp": 0.0,
        "bands": [],
    },
    "bass": {
        "name": "bass",
        "description": "Gentle low shelf",
        "preamp": -3.0,
        "bands": [
            {"type": "lowshelf", "freq": 100.0, "gain": 4.0, "slope": 12.0},
        ],
    },
    "bright": {
        "name": "bright",
        "description": "Gentle high shelf",
        "preamp": -2.0,
        "bands": [
            {"type": "highshelf", "freq": 8000.0, "gain": 3.0, "slope": 12.0},
        ],
    },
    "voice": {
        "name": "voice",
        "description": "Speech clarity: cut rumble, lift presence",
        "preamp": -2.0,
        "bands": [
            {"type": "highpass", "freq": 90.0, "q": 0.707},
            {"type": "peaking", "freq": 2200.0, "gain": 2.5, "q": 1.0},
        ],
    },
}


def ensure_dirs():
    for path in (CONFIG_DIR, PRESETS_DIR, LOG_DIR):
        os.makedirs(path, exist_ok=True)


def atomic_write(path, text, mode=0o644):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".snd-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def read_yaml(path, default=None):
    import yaml

    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        return data if data is not None else default
    except (OSError, yaml.YAMLError):
        return default


def write_yaml(path, obj):
    import yaml

    text = yaml.safe_dump(obj, allow_unicode=True, sort_keys=False, default_flow_style=False)
    atomic_write(path, text)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    stored = read_yaml(CONFIG_PATH, {}) or {}
    if isinstance(stored, dict):
        cfg.update(stored)
    return cfg


def save_config(cfg):
    write_yaml(CONFIG_PATH, cfg)


def load_state():
    state = read_json(STATE_PATH, {}) or {}
    state.setdefault("preset", None)
    state.setdefault("device_uid", None)
    state.setdefault("volume", 0.0)
    state.setdefault("mute", False)
    state.setdefault("bypass", False)
    return state


def save_state(state):
    write_json(STATE_PATH, state)


def parse_freq(token):
    text = str(token).strip().lower().replace(",", ".")
    mult = 1.0
    if text.endswith("k"):
        mult, text = 1000.0, text[:-1]
    elif text.endswith("khz"):
        mult, text = 1000.0, text[:-3]
    elif text.endswith("hz"):
        text = text[:-2]
    value = float(text) * mult
    if not 10.0 <= value <= 24000.0:
        raise ValueError("frequency out of range: %s" % token)
    return value


def parse_db(token):
    text = str(token).strip().replace(",", ".").replace("db", "").replace("dB", "")
    value = float(text)
    if not -150.0 <= value <= 50.0:
        raise ValueError("gain out of range: %s" % token)
    return value


def fmt_db(value):
    return ("%+.1f dB" % value).replace("+0.0", "0.0")
