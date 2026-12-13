"""`snd` command line interface."""

import argparse
import json
import os
import subprocess
import sys
import time

from . import client, presets, util

LABEL = util.LABEL
PLIST = util.PLIST_PATH


def daemon_call(command, **params):
    return client.call(command, **params)


def print_status(data):
    engine = data["engine"]
    device = data["device"]
    print("snd daemon   pid %s, up %s" % (data["daemon"]["pid"], fmt_uptime(data["daemon"]["uptime"])))
    print("engine       %-10s %s" % (engine.get("state", "?"),
                                     ("stop: %s" % engine["stop_reason"])
                                     if engine.get("stop_reason") not in (None, "None") else ""))
    print("device       %s (%s)" % (device.get("name") or "?", device.get("transport") or "?"))
    print("preset       %-12s bypass: %s" % (data.get("preset"), "on" if data.get("bypass") else "off"))
    print("volume       %+.1f dB      mute: %s" % (data.get("volume") or 0.0,
                                                    "on" if data.get("mute") else "off"))
    print("buffer       %-10s rate %s Hz   latency ~%s ms" % (
        engine.get("buffer_level", "-"), engine.get("capture_rate", "-"),
        data.get("latency_ms", "-")))
    print("clipped      %-10s load %s%%" % (engine.get("clipped", "-"), engine.get("load", "-")))


def fmt_uptime(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return "%ds" % seconds
    if seconds < 3600:
        return "%dm" % (seconds // 60)
    return "%dh%02dm" % (seconds // 3600, (seconds % 3600) // 60)


def print_bands(bands):
    if not bands:
        print("(no bands)")
        return
    print("  #  type        freq        gain      q/slope")
    for index, band in enumerate(bands):
        extra = band.get("q")
        if extra is None:
            extra = band.get("slope")
        print("  %-2d %-11s %-11s %-9s %s" % (
            index, band["type"], "%g Hz" % band["freq"],
            ("%+.1f dB" % band["gain"]) if "gain" in band else "-",
            ("%g" % extra) if extra is not None else "-"))


def parse_band_tokens(tokens, default_type="peaking"):
    band_type = default_type
    q = None
    slope = None
    positional = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token == "--type" and i + 1 < len(tokens):
            band_type = tokens[i + 1]
            i += 2
            continue
        if token.startswith("--type="):
            band_type = token.split("=", 1)[1]
            i += 1
            continue
        if token in ("--q", "-q") and i + 1 < len(tokens):
            q = float(tokens[i + 1].replace(",", "."))
            i += 2
            continue
        if token.startswith("--q=") or token.startswith("-q="):
            q = float(token.split("=", 1)[1].replace(",", "."))
            i += 1
            continue
        if token == "--slope" and i + 1 < len(tokens):
            slope = float(tokens[i + 1].replace(",", "."))
            i += 2
            continue
        if token.startswith("--slope="):
            slope = float(token.split("=", 1)[1].replace(",", "."))
            i += 1
            continue
        if token.startswith("q") and len(token) > 1 and token[1].isdigit():
            q = float(token[1:].replace(",", "."))
            i += 1
            continue
        if token.startswith("s") and len(token) > 1 and token[1].isdigit():
            slope = float(token[1:].replace(",", "."))
            i += 1
            continue
        positional.append(token)
        i += 1
    return band_type, positional, q, slope


def cmd_band_add(tokens):
    band_type, positional, q, slope = parse_band_tokens(tokens)
    if len(positional) < 2:
        raise SystemExit("usage: snd band add <freq> <gain> [q] [--type TYPE] [--slope N]")
    freq = util.parse_freq(positional[0])
    gain = util.parse_db(positional[1])
    if band_type not in ("peaking", "lowshelf", "highshelf", "highpass", "lowpass",
                         "notch", "bandpass", "allpass"):
        raise SystemExit("unknown band type: %s" % band_type)
    params = {"type": band_type, "freq": freq}
    if band_type in ("peaking", "lowshelf", "highshelf"):
        params["gain"] = gain
    if band_type in ("lowshelf", "highshelf"):
        params["slope"] = slope if slope is not None else 12.0
    else:
        params["q"] = q if q is not None else 0.707
    return daemon_call("band.add", **params)


def cmd_band_set(tokens):
    if not tokens:
        raise SystemExit("usage: snd band set <index> [freq=..] [gain=..] [q=..] [type=..]")
    index = int(tokens[0])
    fields = {}
    for token in tokens[1:]:
        if "=" not in token:
            raise SystemExit("expected key=value, got %r" % token)
        key, value = token.split("=", 1)
        if key not in ("type", "freq", "gain", "q", "slope"):
            raise SystemExit("unknown field: %s" % key)
        if key == "freq":
            fields[key] = util.parse_freq(value)
        elif key in ("gain", "q", "slope"):
            fields[key] = float(value.replace(",", "."))
        else:
            fields[key] = value
    return daemon_call("band.set", index=index, **fields)


def cmd_band_rm(tokens):
    if not tokens:
        raise SystemExit("usage: snd band rm <index>")
    return daemon_call("band.rm", index=int(tokens[0]))


def cmd_band_list(_tokens):
    return daemon_call("band.list")


def parse_volume(tokens):
    if not tokens:
        raise SystemExit("usage: snd vol <percent|dB|+N|-N>")
    token = tokens[0].strip().lower().replace(",", ".")
    if token.endswith("%"):
        return ("percent", float(token[:-1]))
    if token.endswith("db"):
        return ("db", float(token[:-2]))
    if token.startswith(("+", "-")):
        return ("delta", float(token))
    value = float(token)
    if 0.0 <= value <= 100.0:
        return ("percent", value)
    return ("db", value)


def percent_to_db(percent):
    percent = max(0.0, min(100.0, percent))
    return -60.0 + percent * 0.6


def cmd_vol(tokens):
    kind, value = parse_volume(tokens)
    if kind == "percent":
        return daemon_call("volume.set", db=percent_to_db(value))
    if kind == "delta":
        return daemon_call("volume.adjust", delta=value)
    return daemon_call("volume.set", db=value)


def cmd_mute(tokens):
    if not tokens or tokens[0] == "toggle":
        return daemon_call("mute.toggle")
    return daemon_call("mute.set", mute=tokens[0] in ("on", "1", "true", "yes"))


def cmd_bypass(tokens):
    if not tokens or tokens[0] == "toggle":
        current = daemon_call("status")["bypass"]
        return daemon_call("bypass.set", on=not current)
    return daemon_call("bypass.set", on=tokens[0] in ("on", "1", "true", "yes"))


def launchctl(*args):
    return subprocess.run(["launchctl"] + list(args), capture_output=True, text=True)


def cmd_up(_args):
    target = "gui/%d" % os.getuid()
    result = launchctl("bootstrap", target, PLIST)
    if result.returncode != 0:
        launchctl("kickstart", "-k", "%s/%s" % (target, LABEL))
    print("sndd started")
    return 0


def cmd_down(_args):
    try:
        daemon_call("shutdown", restore=True)
    except client.DaemonError:
        pass
    target = "gui/%d" % os.getuid()
    launchctl("bootout", "%s/%s" % (target, LABEL))
    print("sndd stopped, output restored")
    return 0


def cmd_restart(_args):
    try:
        daemon_call("shutdown", restore=False)
    except client.DaemonError:
        pass
    target = "gui/%d" % os.getuid()
    launchctl("bootout", "%s/%s" % (target, LABEL))
    time.sleep(0.5)
    if launchctl("bootstrap", target, PLIST).returncode != 0:
        launchctl("kickstart", "-k", "%s/%s" % (target, LABEL))
    print("sndd restarted")
    return 0


def cmd_log(tokens):
    paths = [os.path.join(util.LOG_DIR, "sndd.log"), os.path.join(util.LOG_DIR, "camilladsp.log")]
    paths = [p for p in paths if os.path.exists(p)]
    if not paths:
        print("no logs yet")
        return 0
    tail = ["tail", "-n", "30"] + paths
    if "-f" in tokens or "--follow" in tokens:
        tail = ["tail", "-f", "-n", "30"] + paths
    try:
        return subprocess.call(tail)
    except KeyboardInterrupt:
        return 0


def cmd_doctor(_args):
    checks = daemon_call("doctor")
    width = max(len(c["check"]) for c in checks)
    failed = 0
    for item in checks:
        mark = "ok" if item["ok"] else "!!"
        if not item["ok"]:
            failed += 1
        print("%s  %-*s  %s" % (mark, width, item["check"], item["detail"]))
    return 0 if failed == 0 else 1


def build_parser():
    parser = argparse.ArgumentParser(prog="snd", description="System audio EQ for macOS")
    parser.add_argument("--json", action="store_true", help="raw JSON output")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status", help="show daemon and engine status")
    sub.add_parser("doctor", help="run health checks")

    preset = sub.add_parser("preset", help="manage presets")
    psub = preset.add_subparsers(dest="sub")
    psub.add_parser("list", help="list presets")
    psub.add_parser("ls")
    for name in ("show", "use", "rm", "new", "path"):
        item = psub.add_parser(name)
        item.add_argument("name", nargs="?")
    psub.add_parser("reload")
    psub.add_parser("edit")

    band = sub.add_parser("band", help="edit EQ bands of the current preset")
    bsub = band.add_subparsers(dest="sub")
    adder = bsub.add_parser("add")
    adder.add_argument("args", nargs=argparse.REMAINDER)
    setter = bsub.add_parser("set")
    setter.add_argument("args", nargs=argparse.REMAINDER)
    remover = bsub.add_parser("rm")
    remover.add_argument("args", nargs=argparse.REMAINDER)
    bsub.add_parser("clear")
    bsub.add_parser("list")

    for name, help_text in (("preamp", "set preamp gain in dB"),
                            ("vol", "set volume: 40, 40%%, -6db or +2 (relative)"),
                            ("mute", "toggle or set mute"),
                            ("bypass", "toggle or set bypass")):
        item = sub.add_parser(name, help=help_text)
        item.add_argument("args", nargs=argparse.REMAINDER)

    shelf = sub.add_parser("shelf", help="add low/high shelf")
    shelf.add_argument("which", choices=["low", "high"])
    shelf.add_argument("args", nargs=argparse.REMAINDER)

    for name in ("hp", "lp"):
        item = sub.add_parser(name, help="add high/low pass")
        item.add_argument("args", nargs=argparse.REMAINDER)

    device = sub.add_parser("device", help="list or switch output device")
    dsub = device.add_subparsers(dest="sub")
    dsub.add_parser("list")
    dsub.add_parser("current")
    dset = dsub.add_parser("set")
    dset.add_argument("query", nargs=argparse.REMAINDER)

    sub.add_parser("reload", help="re-apply the current preset")
    for name in ("up", "down", "restart", "panic"):
        sub.add_parser(name)
    log_parser = sub.add_parser("log", help="show daemon logs")
    log_parser.add_argument("args", nargs=argparse.REMAINDER)
    return parser


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    if as_json:
        argv.remove("--json")

    # argparse treats negative values ("-6db") as options; shield them.
    raw_paths = (["preamp"], ["vol"], ["mute"], ["bypass"], ["hp"], ["lp"],
                 ["shelf"], ["band", "add"], ["band", "set"], ["band", "rm"],
                 ["device", "set"])
    for path in raw_paths:
        if argv[:len(path)] == path:
            for index in range(len(path), len(argv)):
                token = argv[index]
                if len(token) > 1 and token[0] == "-" and token[1].isdigit():
                    if argv[index - 1] != "--":
                        argv.insert(index, "--")
                    break

    parser = build_parser()
    args = parser.parse_args(argv)
    for attr in ("args", "query"):
        value = getattr(args, attr, None)
        if isinstance(value, list):
            setattr(args, attr, [token for token in value if token != "--"])
    if not args.command:
        parser.print_help()
        return 2

    try:
        if args.command == "status":
            data = daemon_call("status")
            if as_json:
                print(json.dumps(data, ensure_ascii=False, indent=2))
            else:
                print_status(data)
            return 0

        if args.command == "doctor":
            return cmd_doctor(args)

        if args.command == "up":
            return cmd_up(args)
        if args.command in ("down", "panic"):
            return cmd_down(args)
        if args.command == "restart":
            return cmd_restart(args)
        if args.command == "log":
            return cmd_log(args.args)

        if args.command == "preset":
            if args.sub in ("list", "ls"):
                data = daemon_call("preset.list")
                if as_json:
                    print(json.dumps(data, ensure_ascii=False, indent=2))
                else:
                    for name in data["presets"]:
                        print("%s %s" % ("*" if name == data["current"] else " ", name))
                return 0
            if args.sub == "show":
                data = daemon_call("preset.show", name=args.name)
                if as_json:
                    print(json.dumps(data, ensure_ascii=False, indent=2))
                else:
                    print("name: %s" % data["name"])
                    print("description: %s" % (data.get("description") or "-"))
                    print("preamp: %+.1f dB" % data.get("preamp", 0.0))
                    print_bands(data.get("bands") or [])
                return 0
            if args.sub == "use":
                if not args.name:
                    raise SystemExit("usage: snd preset use <name>")
                name = daemon_call("preset.use", name=args.name)
                print("preset: %s" % name)
                return 0
            if args.sub == "new":
                if not args.name:
                    raise SystemExit("usage: snd preset new <name>")
                name = daemon_call("preset.new", name=args.name)
                print("created and activated: %s" % name)
                return 0
            if args.sub == "rm":
                if not args.name:
                    raise SystemExit("usage: snd preset rm <name>")
                daemon_call("preset.rm", name=args.name)
                print("removed: %s" % args.name)
                return 0
            if args.sub == "path":
                print(daemon_call("preset.path", name=args.name))
                return 0
            if args.sub == "reload":
                print("reloaded: %s" % daemon_call("preset.reload"))
                return 0
            if args.sub == "edit":
                path = daemon_call("preset.path", name=getattr(args, "name", None))
                editor = os.environ.get("EDITOR") or os.environ.get("VISUAL") or "nano"
                subprocess.call([editor, path])
                print("reloaded: %s" % daemon_call("preset.reload"))
                return 0
            parser.parse_args(["preset", "--help"])
            return 2

        if args.command == "band":
            if args.sub == "add":
                bands = cmd_band_add(args.args)
                print_bands(bands)
                return 0
            if args.sub == "set":
                bands = cmd_band_set(args.args)
                print_bands(bands)
                return 0
            if args.sub == "rm":
                bands = cmd_band_rm(args.args)
                print_bands(bands)
                return 0
            if args.sub == "clear":
                bands = daemon_call("band.clear")
                print_bands(bands)
                return 0
            if args.sub == "list":
                bands = cmd_band_list(args.args)
                if as_json:
                    print(json.dumps(bands, ensure_ascii=False, indent=2))
                else:
                    print_bands(bands)
                return 0

        if args.command == "preamp":
            if not args.args:
                raise SystemExit("usage: snd preamp <dB>")
            value = util.parse_db(args.args[0])
            db = daemon_call("preamp.set", gain=value)
            print("preamp: %+.1f dB" % db)
            return 0

        if args.command == "vol":
            db = cmd_vol(args.args)
            print("volume: %+.1f dB" % db)
            return 0

        if args.command == "mute":
            mute = cmd_mute(args.args)
            print("mute: %s" % ("on" if mute else "off"))
            return 0

        if args.command == "bypass":
            state = cmd_bypass(args.args)
            print("bypass: %s" % ("on" if state else "off"))
            return 0

        if args.command == "shelf":
            if len(args.args) < 2:
                raise SystemExit("usage: snd shelf low|high <freq> <gain> [slope]")
            band_type = "lowshelf" if args.which == "low" else "highshelf"
            freq = util.parse_freq(args.args[0])
            gain = util.parse_db(args.args[1])
            slope = float(args.args[2].replace(",", ".")) if len(args.args) > 2 else 12.0
            bands = daemon_call("band.add", type=band_type, freq=freq, gain=gain, slope=slope)
            print_bands(bands)
            return 0

        if args.command in ("hp", "lp"):
            if not args.args:
                raise SystemExit("usage: snd %s <freq> [q]" % args.command)
            freq = util.parse_freq(args.args[0])
            q = float(args.args[1].replace(",", ".")) if len(args.args) > 1 else 0.707
            band_type = "highpass" if args.command == "hp" else "lowpass"
            bands = daemon_call("band.add", type=band_type, freq=freq, q=q)
            print_bands(bands)
            return 0

        if args.command == "device":
            if args.sub == "list":
                devices = daemon_call("device.list")
                for dev in devices:
                    print("%s %-24s %-10s %s" % ("*" if dev["current"] else " ",
                                                 dev["name"], dev["transport"], dev["uid"]))
                return 0
            if args.sub == "current":
                print(json.dumps(daemon_call("device.current"), ensure_ascii=False))
                return 0
            if args.sub == "set":
                query = " ".join(args.query)
                if not query:
                    raise SystemExit("usage: snd device set <name|uid>")
                dev = daemon_call("device.set", query=query)
                print("output: %s" % dev["name"])
                return 0

        if args.command == "reload":
            daemon_call("reload")
            print("reloaded")
            return 0
    except client.DaemonError as exc:
        print("snd: %s" % exc, file=sys.stderr)
        return 1
    except ValueError as exc:
        print("snd: %s" % exc, file=sys.stderr)
        return 1

    parser.print_help()
    return 2
