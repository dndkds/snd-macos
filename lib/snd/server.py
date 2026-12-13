"""sndd: background audio service for macOS.

Owns the CamillaDSP process, keeps the system output on BlackHole,
switches presets per physical device and serves the `snd` CLI over a unix socket.
"""

import contextlib
import fcntl
import json
import logging
import logging.handlers
import os
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time

from . import dsp, presets, util
from .ws import WSClient, WSError

log = logging.getLogger("sndd")

_MISSING = object()


def setup_logging():
    util.ensure_dirs()
    log.setLevel(logging.INFO)
    log.handlers.clear()
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(
        os.path.join(util.LOG_DIR, "sndd.log"),
        maxBytes=1024 * 1024, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    log.addHandler(file_handler)
    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(fmt)
    log.addHandler(stream)


class Engine:
    def __init__(self):
        self.cfg = util.load_config()
        self.state = util.load_state()
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self.proc = None
        self.server = None
        self.started_at = time.time()
        self._applying = False

    # ---------------------------------------------------------------- devices

    def devices(self):
        try:
            out = subprocess.run([util.SNDWATCH_BIN, "list"], capture_output=True,
                                 text=True, timeout=5, check=True, close_fds=False).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("cannot list devices: %s", exc)
            return []
        result = []
        for line in out.splitlines():
            parts = line.split("\t", 5)
            if len(parts) != 6:
                continue
            dev_id, channels, is_default, transport, uid, raw_name = parts
            result.append({
                "id": int(dev_id),
                "channels": int(channels),
                "default": is_default == "1",
                "transport": transport,
                "uid": uid,
                "name": raw_name.strip(),
                "raw_name": raw_name,
            })
        return result

    def virtual_uid(self):
        return self.cfg["virtual_uid"]

    def physical_devices(self):
        return [d for d in self.devices() if d["uid"] != self.virtual_uid()]

    def find_device(self, query):
        query = (query or "").strip()
        devices = self.physical_devices()
        exact = [d for d in devices if d["uid"] == query or d["name"] == query]
        if exact:
            return exact[0]
        lower = query.lower()
        partial = [d for d in devices if lower in d["name"].lower()]
        if partial:
            return partial[0]
        return None

    def current_device(self):
        uid = self.state.get("device_uid")
        for dev in self.devices():
            if dev["uid"] == uid:
                return dev
        return None

    def pick_target(self):
        devices = self.physical_devices()
        if not devices:
            return None
        by_uid = {d["uid"]: d for d in devices}
        saved = self.state.get("preferred_uid") or self.state.get("device_uid")
        if saved and saved in by_uid:
            return by_uid[saved]
        for transport in ("usb", "builtin", "bluetooth", "hdmi", "displayport"):
            for dev in devices:
                if dev["transport"] == transport:
                    return dev
        return devices[0]

    def set_default_output(self, query):
        try:
            subprocess.run([util.SNDWATCH_BIN, "set", query], capture_output=True,
                           text=True, timeout=5, check=True, close_fds=False)
            return True
        except (OSError, subprocess.SubprocessError) as exc:
            log.error("cannot set default output to %r: %s", query, exc)
            return False

    def mapped_preset(self, device):
        name = (device or {}).get("name", "").lower()
        for rule in self.cfg.get("devices") or []:
            match = str(rule.get("match") or "")
            if match == "*" or match.lower() in name:
                return rule.get("preset")
        return self.cfg.get("default_preset")

    # ---------------------------------------------------------------- engine

    def _ws(self, timeout=3.0):
        return WSClient("127.0.0.1", int(self.cfg["port"]), timeout=timeout)

    @contextlib.contextmanager
    def ws(self, timeout=3.0):
        client = self._ws(timeout)
        try:
            yield client
        finally:
            client.close()

    def ws_value(self, name, arg=_MISSING, timeout=3.0):
        with self.ws(timeout) as client:
            if arg is _MISSING:
                return client.value(name)
            return client.value(name, arg)

    def engine_state(self):
        try:
            return self.ws_value("GetState")
        except Exception:
            return "down"

    def process_alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start_process(self):
        self.stop_process()
        if not os.path.exists(util.CURRENT_CONFIG_PATH):
            self.render()
        log_path = os.path.join(util.LOG_DIR, "camilladsp.log")
        try:
            if os.path.getsize(log_path) > 5 * 1024 * 1024:
                os.replace(log_path, log_path + ".1")
        except OSError:
            pass
        args = [
            util.CAMILLA_BIN,
            "-p", str(self.cfg["port"]),
            "-a", "127.0.0.1",
            "-l", "info",
            "-o", log_path,
            "--gain=%.2f" % float(self.state.get("volume") or 0.0),
        ]
        if self.state.get("mute"):
            args.append("-m")
        args.append(util.CURRENT_CONFIG_PATH)
        log.info("starting camilladsp: %s", " ".join(args))
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, close_fds=False)

    def stop_process(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None

    def wait_running(self, timeout=10.0):
        deadline = time.time() + timeout
        last_error = None
        while time.time() < deadline:
            try:
                if self.ws_value("GetState", timeout=0.8) in ("Running", "Paused"):
                    return True
            except Exception as exc:
                last_error = exc
            time.sleep(0.2)
        if last_error is not None:
            log.warning("wait_running: %s", last_error)
        return False

    def render(self):
        device = self.current_device() or self.pick_target()
        if device is None:
            raise RuntimeError("no physical output device found")
        self.state["device_uid"] = device["uid"]
        preset = presets.current_or_default(self.state, self.cfg)
        config = dsp.render(preset, self.cfg, device["raw_name"],
                            bypass=bool(self.state.get("bypass")))
        util.write_yaml(util.CURRENT_CONFIG_PATH, config)
        return config

    def apply_config(self, render_only=False):
        with self.lock:
            if self._applying:
                return
            self._applying = True
            try:
                config = self.render()
                util.save_state(self.state)
                if render_only:
                    return
                if not self.process_alive():
                    self.start_process()
                    return
                try:
                    with self.ws() as client:
                        client.command("SetConfigJson", json.dumps(config))
                    log.info("config applied: preset=%s device=%s bypass=%s",
                             self.state.get("preset"), self.state.get("device_uid"),
                             self.state.get("bypass"))
                except Exception as exc:
                    log.warning("hot reload failed (%s), restarting engine", exc)
                    self.start_process()
            finally:
                self._applying = False

    # ---------------------------------------------------------------- volume

    def set_volume(self, db):
        db = max(-150.0, min(50.0, float(db)))
        with self.lock:
            try:
                self.ws_value("SetVolume", db)
            except Exception as exc:
                log.warning("SetVolume failed: %s", exc)
            self.state["volume"] = db
            util.save_state(self.state)
        return db

    def adjust_volume(self, delta):
        with self.lock:
            try:
                self.ws_value("AdjustVolume", float(delta))
                self.state["volume"] = float(self.ws_value("GetVolume"))
            except Exception as exc:
                log.warning("AdjustVolume failed: %s", exc)
                self.state["volume"] = float(self.state.get("volume") or 0.0) + float(delta)
            util.save_state(self.state)
        return self.state["volume"]

    def set_mute(self, mute):
        mute = bool(mute)
        with self.lock:
            try:
                self.ws_value("SetMute", mute)
            except Exception as exc:
                log.warning("SetMute failed: %s", exc)
            self.state["mute"] = mute
            util.save_state(self.state)
        return mute

    # ---------------------------------------------------------------- startup

    def wait_virtual(self, timeout=30.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if any(d["uid"] == self.virtual_uid() for d in self.devices()):
                return True
            time.sleep(0.5)
        return False

    def startup(self):
        if self._stop.is_set():
            return
        presets.ensure_defaults()
        if not self.wait_virtual(30):
            log.error("BlackHole device %r not found", self.cfg["capture_device"])
            raise SystemExit(1)
        device = self.pick_target()
        if device is None:
            log.error("no physical output device found")
            raise SystemExit(1)
        self.state["device_uid"] = device["uid"]
        self.state.setdefault("preferred_uid", device["uid"])
        mapped = self.mapped_preset(device)
        available = set(presets.list_names())
        if not self.state.get("preset") or self.state["preset"] not in available:
            self.state["preset"] = mapped if mapped in available else "flat"
        util.save_state(self.state)
        log.info("target device: %s (%s), preset: %s",
                 device["name"], device["uid"], self.state.get("preset"))
        self.render()
        self.start_process()
        self.set_default_output(self.virtual_uid())
        if self.wait_running(20):
            try:
                self.ws_value("SetVolume", float(self.state.get("volume") or 0.0))
                self.ws_value("SetMute", bool(self.state.get("mute")))
            except Exception as exc:
                log.warning("cannot restore volume: %s", exc)
            log.info("ready")
        else:
            log.warning("camilladsp is not running yet, supervisor will retry")

    # ---------------------------------------------------------------- threads

    def supervise(self):
        failures = 0
        while not self._stop.is_set():
            try:
                if not self.process_alive():
                    failures += 1
                    delay = min(2 ** min(failures, 4), 10)
                    log.warning("engine is down, restarting in %ss", delay)
                    time.sleep(delay)
                    if self._stop.is_set():
                        break
                    self.start_process()
                    if self.wait_running(10):
                        failures = 0
                        try:
                            self.ws_value("SetVolume", float(self.state.get("volume") or 0.0))
                            self.ws_value("SetMute", bool(self.state.get("mute")))
                        except Exception:
                            pass
                    continue
                failures = 0
                try:
                    state = self.ws_value("GetState")
                    reason = self.ws_value("GetStopReason")
                except Exception:
                    state, reason = None, None
                if state == "Inactive" and reason and reason != "None":
                    log.warning("engine stopped (%s), re-applying config", reason)
                    time.sleep(0.5)
                    self.apply_config()
            except Exception as exc:
                log.exception("supervisor error: %s", exc)
            self._stop.wait(2.0)

    def watch_devices(self):
        while not self._stop.is_set():
            try:
                proc = subprocess.Popen([util.SNDWATCH_BIN, "watch"],
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        text=True, bufsize=1, close_fds=False)
            except OSError as exc:
                log.error("cannot start device watcher: %s", exc)
                self._stop.wait(5)
                continue
            try:
                for line in proc.stdout:
                    if self._stop.is_set():
                        break
                    self._handle_device_event(line.rstrip("\n"))
            finally:
                try:
                    proc.terminate()
                except Exception:
                    pass
            self._stop.wait(2)

    def _handle_device_event(self, line):
        parts = line.split("\t")
        if not parts:
            return
        kind = parts[0]
        fields = {}
        for part in parts[1:]:
            if "=" in part:
                key, value = part.split("=", 1)
                fields[key] = value
        uid = fields.get("uid")
        if not uid:
            return
        if kind == "DEFAULT":
            if uid == self.virtual_uid():
                return
            self._on_default_changed(uid, fields.get("name", ""))
        elif kind == "DEVICES":
            devices = self.physical_devices()
            available = {d["uid"]: d for d in devices}
            preferred = self.state.get("preferred_uid")
            if preferred and preferred in available and preferred != self.state.get("device_uid"):
                log.info("preferred device is back: %s", available[preferred]["name"])
                self.state["device_uid"] = preferred
                mapped = self.mapped_preset(available[preferred])
                if mapped in set(presets.list_names()):
                    self.state["preset"] = mapped
                self.apply_config()
                self.set_default_output(self.virtual_uid())
            elif self.state.get("device_uid") not in available:
                replacement = self.pick_target()
                if replacement and replacement["uid"] != self.state.get("device_uid"):
                    log.info("target device disappeared, switching to %s", replacement["name"])
                    self.state["device_uid"] = replacement["uid"]
                    mapped = self.mapped_preset(replacement)
                    if mapped in set(presets.list_names()):
                        self.state["preset"] = mapped
                    self.apply_config()
                    self.set_default_output(self.virtual_uid())

    def _on_default_changed(self, uid, name):
        if uid == self.state.get("device_uid"):
            self.set_default_output(self.virtual_uid())
            return
        device = next((d for d in self.physical_devices() if d["uid"] == uid), None)
        if device is None:
            return
        log.info("default output changed to %s, taking over", device["name"])
        time.sleep(0.2)
        with self.lock:
            self.state["device_uid"] = uid
            self.state["preferred_uid"] = uid
            mapped = self.mapped_preset(device)
            if mapped in set(presets.list_names()):
                self.state["preset"] = mapped
            self.apply_config()
        self.set_default_output(self.virtual_uid())

    # ---------------------------------------------------------------- status

    def engine_metrics(self):
        metrics = {}
        try:
            with self.ws() as client:
                metrics["state"] = client.value("GetState")
                metrics["stop_reason"] = client.value("GetStopReason")
                metrics["buffer_level"] = client.value("GetBufferLevel")
                metrics["capture_rate"] = client.value("GetCaptureRate")
                metrics["clipped"] = client.value("GetClippedSamples")
                metrics["load"] = client.value("GetProcessingLoad")
                metrics["engine_volume"] = client.value("GetVolume")
                metrics["engine_mute"] = client.value("GetMute")
                metrics["capture_rms"] = client.value("GetCaptureSignalRms")
                metrics["playback_rms"] = client.value("GetPlaybackSignalRms")
                metrics["version"] = client.value("GetVersion")
        except Exception as exc:
            metrics["state"] = "down"
            metrics["error"] = str(exc)
        return metrics

    def status(self):
        device = self.current_device() or self.pick_target() or {}
        metrics = self.engine_metrics()
        rate = metrics.get("capture_rate") or self.cfg["samplerate"]
        buffer_level = metrics.get("buffer_level") or 0
        latency = None
        if rate:
            latency = (int(self.cfg["chunksize"]) + int(buffer_level)) * 1000.0 / float(rate)
        return {
            "daemon": {
                "pid": os.getpid(),
                "uptime": int(time.time() - self.started_at),
                "socket": util.SOCKET_PATH,
            },
            "device": {
                "uid": device.get("uid"),
                "name": device.get("name"),
                "transport": device.get("transport"),
            },
            "preset": self.state.get("preset"),
            "bypass": bool(self.state.get("bypass")),
            "volume": self.state.get("volume"),
            "mute": bool(self.state.get("mute")),
            "latency_ms": round(latency, 1) if latency is not None else None,
            "engine": metrics,
        }

    def doctor(self):
        checks = []
        devices = self.devices()
        virtual = next((d for d in devices if d["uid"] == self.virtual_uid()), None)
        checks.append(("BlackHole driver", virtual is not None,
                       virtual["name"] if virtual else "not found"))
        default_dev = next((d for d in devices if d["default"]), None)
        checks.append(("system output", bool(default_dev and default_dev["uid"] == self.virtual_uid()),
                       (default_dev or {}).get("name", "unknown")))
        checks.append(("engine process", self.process_alive(),
                       "pid %s" % (self.proc.pid if self.proc else "-")))
        metrics = self.engine_metrics()
        state = metrics.get("state")
        checks.append(("engine state", state in ("Running", "Paused"), str(state)))
        if state == "down":
            checks.append(("websocket", False, metrics.get("error", "")))
        else:
            checks.append(("websocket", True, "port %s" % self.cfg["port"]))
            clipped = metrics.get("clipped") or 0
            checks.append(("clipping", clipped == 0, "%s clipped samples" % clipped))
            level = metrics.get("buffer_level") or 0
            checks.append(("buffer", 0 <= level < 10 * int(self.cfg["chunksize"]),
                           "%s samples" % level))
            checks.append(("sample rate", abs((metrics.get("capture_rate") or 0) - self.cfg["samplerate"])
                           <= self.cfg["samplerate"] * 0.01,
                           "%s Hz" % metrics.get("capture_rate")))
        checks.append(("preset", self.state.get("preset") in set(presets.list_names()),
                       str(self.state.get("preset"))))
        checks.append(("target device", self.current_device() is not None,
                       (self.current_device() or {}).get("name", "missing")))
        return checks

    # ---------------------------------------------------------------- commands

    def dispatch(self, request):
        command = (request.get("cmd") or "").replace(".", "_")
        params = request.get("params") or {}
        handler = getattr(self, "cmd_" + command, None)
        if handler is None:
            return {"ok": False, "error": "unknown command: %s" % request.get("cmd")}
        try:
            data = handler(**params)
            return {"ok": True, "data": data}
        except TypeError as exc:
            return {"ok": False, "error": "bad arguments: %s" % exc}
        except Exception as exc:
            log.exception("command %s failed", command)
            return {"ok": False, "error": str(exc)}

    def cmd_status(self):
        return self.status()

    def cmd_doctor(self):
        return [{"check": c, "ok": ok, "detail": detail} for c, ok, detail in self.doctor()]

    def cmd_preset_list(self):
        names = presets.list_names()
        return {"presets": names, "current": self.state.get("preset")}

    def cmd_preset_show(self, name=None):
        name = name or self.state.get("preset")
        return presets.load(name)

    def cmd_preset_path(self, name=None):
        name = name or self.state.get("preset")
        return presets.path_for(name)

    def cmd_preset_use(self, name):
        preset = presets.load(name)
        with self.lock:
            self.state["preset"] = preset["name"]
            self.apply_config()
        return preset["name"]

    def cmd_preset_new(self, name):
        current = presets.load(self.state.get("preset"))
        current["name"] = name
        presets.save(current)
        with self.lock:
            self.state["preset"] = name
            self.apply_config()
        return name

    def cmd_preset_rm(self, name):
        if name == self.state.get("preset"):
            raise ValueError("cannot remove the active preset")
        presets.delete(name)
        return True

    def cmd_preset_reload(self):
        presets.load(self.state.get("preset"))
        self.apply_config()
        return self.state.get("preset")

    def _edit_preset(self, mutate):
        with self.lock:
            preset = presets.load(self.state.get("preset"))
            mutate(preset)
            presets.save(preset)
            self.apply_config()
            return preset

    def cmd_band_add(self, type="peaking", freq=None, gain=0.0, q=None, slope=None):
        def mutate(preset):
            band = {"type": type, "freq": freq}
            if type in ("peaking", "lowshelf", "highshelf"):
                band["gain"] = gain
            if type in ("lowshelf", "highshelf"):
                band["slope"] = slope if slope is not None else 12.0
            else:
                band["q"] = q if q is not None else 0.707
            preset["bands"].append(band)

        return self._edit_preset(mutate)["bands"]

    def cmd_band_set(self, index, type=None, freq=None, gain=None, q=None, slope=None):
        def mutate(preset):
            bands = preset["bands"]
            if not 0 <= index < len(bands):
                raise ValueError("band index out of range")
            band = bands[index]
            if type is not None:
                band["type"] = type
            for key, value in (("freq", freq), ("gain", gain), ("q", q), ("slope", slope)):
                if value is not None:
                    band[key] = value
            if band["type"] in ("lowshelf", "highshelf") and slope is not None:
                band.pop("q", None)

        return self._edit_preset(mutate)["bands"]

    def cmd_band_rm(self, index):
        def mutate(preset):
            if not 0 <= index < len(preset["bands"]):
                raise ValueError("band index out of range")
            preset["bands"].pop(index)

        return self._edit_preset(mutate)["bands"]

    def cmd_band_list(self):
        return presets.load(self.state.get("preset"))["bands"]

    def cmd_band_clear(self):
        def mutate(preset):
            preset["bands"] = []

        return self._edit_preset(mutate)["bands"]

    def cmd_preamp_set(self, gain):
        def mutate(preset):
            preset["preamp"] = gain

        return self._edit_preset(mutate)["preamp"]

    def cmd_volume_set(self, db):
        return self.set_volume(db)

    def cmd_volume_adjust(self, delta):
        return self.adjust_volume(delta)

    def cmd_mute_set(self, mute):
        return self.set_mute(mute)

    def cmd_mute_toggle(self):
        return self.set_mute(not self.state.get("mute"))

    def cmd_bypass_set(self, on):
        with self.lock:
            self.state["bypass"] = bool(on)
            self.apply_config()
        return bool(on)

    def cmd_device_list(self):
        current = self.state.get("device_uid")
        return [{"uid": d["uid"], "name": d["name"], "transport": d["transport"],
                 "default": d["default"], "current": d["uid"] == current}
                for d in self.physical_devices()]

    def cmd_device_current(self):
        return self.current_device()

    def cmd_device_set(self, query):
        device = self.find_device(query)
        if device is None:
            raise ValueError("device not found: %s" % query)
        with self.lock:
            self.state["device_uid"] = device["uid"]
            self.state["preferred_uid"] = device["uid"]
            mapped = self.mapped_preset(device)
            if mapped in set(presets.list_names()):
                self.state["preset"] = mapped
            self.apply_config()
        self.set_default_output(self.virtual_uid())
        return device

    def cmd_reload(self):
        self.apply_config()
        return True

    def cmd_shutdown(self, restore=True):
        threading.Thread(target=self.shutdown, args=(restore,), daemon=True).start()
        return True

    # ---------------------------------------------------------------- shutdown

    def shutdown(self, restore=True):
        if self._stop.is_set():
            return
        log.info("shutting down (restore=%s)", restore)
        self._stop.set()
        self.stop_process()
        if restore:
            device = self.current_device() or self.pick_target()
            if device:
                self.set_default_output(device["uid"])
        if self.server is not None:
            threading.Thread(target=self.server.shutdown, daemon=True).start()


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            line = self.rfile.readline(1 << 20)
            if not line:
                return
            request = json.loads(line.decode("utf-8"))
            response = self.server.engine.dispatch(request)
        except Exception as exc:
            response = {"ok": False, "error": str(exc)}
        self.wfile.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    util.ensure_dirs()
    setup_logging()
    lock_fh = open(util.LOCK_PATH, "w")
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log.info("another sndd instance is already running")
        return 0

    engine = Engine()

    if os.path.exists(util.SOCKET_PATH):
        os.unlink(util.SOCKET_PATH)
    server = Server(util.SOCKET_PATH, Handler)
    os.chmod(util.SOCKET_PATH, 0o600)
    server.engine = engine
    engine.server = server

    def boot():
        try:
            engine.startup()
        except BaseException:
            log.exception("startup failed")
            engine.stop_process()
            os._exit(1)
        threading.Thread(target=engine.supervise, daemon=True).start()
        threading.Thread(target=engine.watch_devices, daemon=True).start()

    def on_signal(signum, frame):
        engine.shutdown(restore=True)

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    log.info("socket ready at %s", util.SOCKET_PATH)
    threading.Thread(target=boot, daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        try:
            os.unlink(util.SOCKET_PATH)
        except OSError:
            pass
    log.info("stopped")
    return 0
