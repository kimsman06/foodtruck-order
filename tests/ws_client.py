"""검증 스크립트용 최소 WebSocket 클라이언트(표준 라이브러리만). 텍스트 메시지 수신만 한다."""
import base64
import json
import os
import socket
import ssl
import struct
import threading
import time
from urllib.parse import urlparse


class WsClient:
    def __init__(self, url, timeout=10):
        u = urlparse(url)
        port = u.port or (443 if u.scheme == "wss" else 80)
        raw = socket.create_connection((u.hostname, port), timeout=timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname) if u.scheme == "wss" else raw
        key = base64.b64encode(os.urandom(16)).decode()
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {u.hostname}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                break
            head += chunk
        self.status = int(head.split(b" ", 2)[1]) if head.startswith(b"HTTP/") else 0
        self.messages = []
        self._closed = False
        if self.status == 101:
            self.sock.settimeout(1)
            threading.Thread(target=self._reader, daemon=True).start()

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            try:
                chunk = self.sock.recv(n - len(buf))
            except socket.timeout:
                if self._closed:
                    raise EOFError
                continue
            if not chunk:
                raise EOFError
            buf += chunk
        return buf

    def _send(self, opcode, payload=b""):
        mask = os.urandom(4)
        header = bytes([0x80 | opcode])
        n = len(payload)
        header += bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
        self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _reader(self):
        try:
            while not self._closed:
                b1, b2 = self._recv_exact(2)
                opcode, n = b1 & 0x0F, b2 & 0x7F
                if n == 126:
                    n = struct.unpack(">H", self._recv_exact(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", self._recv_exact(8))[0]
                payload = self._recv_exact(n) if n else b""
                if opcode == 1:
                    try:
                        self.messages.append(json.loads(payload))
                    except json.JSONDecodeError:
                        self.messages.append({"raw": payload.decode(errors="replace")})
                elif opcode == 9:
                    self._send(10, payload)
                elif opcode == 8:
                    break
        except (EOFError, OSError):
            pass

    def wait_for(self, pred, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            hit = next((m for m in self.messages if pred(m)), None)
            if hit:
                return hit
            time.sleep(0.5)
        return None

    def close(self):
        self._closed = True
        try:
            self._send(8)
            self.sock.close()
        except OSError:
            pass
