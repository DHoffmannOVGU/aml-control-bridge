"""Minimal client for the 4diac FORTE management interface (FBDK/ASN.1 framing).

Each message is a sequence of ASN.1-style STRING items: tag 0x50, two-byte
big-endian length, UTF-8 bytes. A request is two items, the destination
(resource name, or empty for the device) and the request XML. FORTE answers
with one item holding the response XML. Used by the headless runtime test.
"""

from __future__ import annotations

import re
import socket
import struct
import time
from xml.sax.saxutils import quoteattr

_TAG = 0x50


class ForteError(RuntimeError):
    pass


class ForteClient:
    def __init__(self, host: str = "localhost", port: int = 61499, timeout: float = 5.0):
        self.host, self.port, self.timeout = host, port, timeout
        self._id = 0

    @staticmethod
    def _item(text: str) -> bytes:
        data = text.encode("utf-8")
        return bytes([_TAG]) + struct.pack(">H", len(data)) + data

    def request(self, destination: str, body: str) -> str:
        self._id += 1
        xml = body.replace("@ID@", str(self._id))
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
            s.sendall(self._item(destination) + self._item(xml))
            head = self._recv(s, 3)
            if head[0] != _TAG:
                raise ForteError(f"unexpected response tag {head[0]:#x}")
            (n,) = struct.unpack(">H", head[1:3])
            resp = self._recv(s, n).decode("utf-8")
        if 'Reason="' in resp:
            raise ForteError(f"FORTE rejected request {xml!r}: {resp}")
        return resp

    @staticmethod
    def _recv(s: socket.socket, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = s.recv(n - len(buf))
            if not chunk:
                raise ForteError("connection closed by FORTE")
            buf += chunk
        return buf

    def write(self, resource: str, destination: str, value: str) -> None:
        self.request(resource, f'<Request ID="@ID@" Action="WRITE"><Connection Source={quoteattr(value)} '
                               f'Destination={quoteattr(destination)} /></Request>')

    def read(self, resource: str, source: str) -> str:
        resp = self.request(resource, f'<Request ID="@ID@" Action="READ"><Connection Source={quoteattr(source)} '
                                      f'Destination="*" /></Request>')
        # FORTE 3.x answers <Connection Source="FB.PORT" Destination="<value>" />
        m = re.search(r'Destination="([^"]*)"', resp)
        if not m:
            raise ForteError(f"no value in response {resp!r}")
        return m.group(1)

    def wait_until_up(self, deadline_s: float = 10.0) -> None:
        end = time.monotonic() + deadline_s
        while True:
            try:
                with socket.create_connection((self.host, self.port), timeout=0.5):
                    return
            except OSError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.1)
