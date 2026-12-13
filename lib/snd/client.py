"""Client for the snd daemon socket."""

import json
import socket

from . import util


class DaemonError(Exception):
    pass


def call(command, timeout=20.0, **params):
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(util.SOCKET_PATH)
    except OSError as exc:
        raise DaemonError("sndd is not running (%s)" % exc)
    try:
        request = json.dumps({"cmd": command, "params": params}, ensure_ascii=False) + "\n"
        sock.sendall(request.encode("utf-8"))
        chunks = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
            if b"\n" in chunk:
                break
        raw = b"".join(chunks).split(b"\n", 1)[0]
        if not raw:
            raise DaemonError("empty reply from sndd")
        reply = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise DaemonError("bad reply from sndd: %s" % exc)
    finally:
        sock.close()
    if not reply.get("ok"):
        raise DaemonError(reply.get("error") or "unknown error")
    return reply.get("data")
