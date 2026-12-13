"""Minimal WebSocket client for the CamillaDSP control API.

Stdlib only: the handshake and RFC 6455 framing we need are simple enough.
"""

import base64
import json
import os
import socket
import struct

_MISSING = object()


class WSError(Exception):
    pass


class WSClient:
    def __init__(self, host="127.0.0.1", port=1234, timeout=5.0):
        self.host = host
        self.port = port
        self._buf = b""
        self.sock = socket.create_connection((host, port), timeout)
        self.sock.settimeout(timeout)
        try:
            self._handshake()
        except Exception:
            self.sock.close()
            raise

    # --- handshake -----------------------------------------------------

    def _handshake(self):
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            "GET / HTTP/1.1\r\n"
            "Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        ).format(host=self.host, port=self.port, key=key)
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WSError("connection closed during handshake")
            buf += chunk
        head, _, rest = buf.partition(b"\r\n\r\n")
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status:
            raise WSError("handshake failed: %r" % status)
        self._buf = rest

    # --- framing -------------------------------------------------------

    def _read_exact(self, n):
        out = bytearray()
        if self._buf:
            take = self._buf[:n]
            self._buf = self._buf[len(take):]
            out += take
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise WSError("connection closed by peer")
            out += chunk
        return bytes(out)

    def _send_frame(self, opcode, payload):
        header = bytearray([0x80 | opcode])
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _recv_message(self):
        while True:
            b1, b2 = self._read_exact(2)
            opcode = b1 & 0x0F
            masked = b2 & 0x80
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else None
            data = self._read_exact(length)
            if mask:
                data = bytes(c ^ mask[i % 4] for i, c in enumerate(data))
            if opcode == 0x9:  # ping
                self._send_frame(0xA, data)
                continue
            if opcode == 0x8:  # close
                raise WSError("server closed the connection")
            if opcode == 0xA:  # pong
                continue
            return data.decode("utf-8", "replace")

    # --- API -----------------------------------------------------------

    def send(self, payload):
        # CamillaDSP expects the JSON text itself, e.g. "\"GetVersion\""
        self._send_frame(0x1, json.dumps(payload).encode())

    def command(self, name, arg=_MISSING):
        self.send(name if arg is _MISSING else {name: arg})
        reply = json.loads(self._recv_message())
        if isinstance(reply, dict) and name in reply:
            result = reply[name]
            if isinstance(result, dict) and result.get("result") == "Error":
                raise WSError("%s: %s" % (name, result.get("value", result)))
            return result
        raise WSError("unexpected reply to %s: %r" % (name, reply))

    def value(self, name, arg=_MISSING):
        result = self.command(name, arg)
        if isinstance(result, dict):
            return result.get("value")
        return result

    def close(self):
        try:
            self._send_frame(0x8, b"")
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass
