#!/usr/bin/env python3
"""Expose a port from the webterm container on a local TCP port.

Standard library only — no pip install needed.

    python3 tunnel.py --url https://work-1-xxxx.prod-runtime.all-hands.dev \\
                      --port 4321 --listen 4321 --password 'secret'

Then point the client (AdaptixClient, psql, ssh, ...) at 127.0.0.1:4321.
Traffic is byte-transparent, so TLS stays end-to-end.
"""

from __future__ import annotations

import argparse
import base64
import os
import socket
import ssl
import struct
import sys
import threading
from urllib.parse import urlparse

BUFSIZE = 65536


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    buf = bytearray()
    while len(buf) < size:
        chunk = sock.recv(size - len(buf))
        if not chunk:
            raise ConnectionError("socket closed")
        buf += chunk
    return bytes(buf)


def _mask(data: bytes, key: bytes) -> bytes:
    if not data:
        return data
    n = len(data)
    stream = (key * (n // len(key) + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(stream, "big")).to_bytes(n, "big")


def _send_frame(sock: socket.socket, data: bytes, opcode: int = 2) -> None:
    header = bytearray([0x80 | opcode])
    n = len(data)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header += struct.pack("!H", n)
    else:
        header.append(0x80 | 127)
        header += struct.pack("!Q", n)
    key = os.urandom(4)
    sock.sendall(bytes(header) + key + _mask(data, key))


def _recv_frame(sock: socket.socket) -> tuple[int, bytes]:
    first, second = _recv_exact(sock, 2)
    opcode = first & 0x0F
    n = second & 0x7F
    if n == 126:
        n = struct.unpack("!H", _recv_exact(sock, 2))[0]
    elif n == 127:
        n = struct.unpack("!Q", _recv_exact(sock, 8))[0]
    key = _recv_exact(sock, 4) if second & 0x80 else b""
    payload = _recv_exact(sock, n) if n else b""
    return opcode, _mask(payload, key) if key else payload


def open_tunnel(url: str, port: int, password: str, timeout: float = 15.0) -> socket.socket:
    parsed = urlparse(url)
    secure = parsed.scheme in ("https", "wss")
    host = parsed.hostname or "127.0.0.1"
    target_port = parsed.port or (443 if secure else 80)
    path = parsed.path if parsed.path not in ("", "/") else "/ws/tunnel"

    sock = socket.create_connection((host, target_port), timeout=timeout)
    if secure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        sock = ctx.wrap_socket(sock, server_hostname=host)

    key = base64.b64encode(os.urandom(16)).decode()
    headers = [
        f"GET {path}?port={port} HTTP/1.1",
        f"Host: {host}",
        "Upgrade: websocket",
        "Connection: Upgrade",
        f"Sec-WebSocket-Key: {key}",
        "Sec-WebSocket-Version: 13",
        "User-Agent: webterm-tunnel/1",
    ]
    if password:
        headers.append(f"Authorization: Bearer {password}")
    sock.sendall(("\r\n".join(headers) + "\r\n\r\n").encode())

    reply = bytearray()
    while b"\r\n\r\n" not in reply:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("handshake failed: connection closed")
        reply += chunk
    status_line = bytes(reply).split(b"\r\n", 1)[0].decode(errors="replace")
    if " 101 " not in status_line:
        raise ConnectionError(f"handshake refused: {status_line}")
    sock.settimeout(None)
    return sock


def _pump_ws_to_tcp(ws: socket.socket, tcp: socket.socket) -> None:
    try:
        while True:
            opcode, payload = _recv_frame(ws)
            if opcode == 0x8:
                break
            if opcode == 0x9:
                _send_frame(ws, payload, 0xA)
                continue
            if opcode in (0x0, 0x1, 0x2):
                tcp.sendall(payload)
    except (OSError, ConnectionError):
        pass
    finally:
        try:
            tcp.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def _pump_tcp_to_ws(tcp: socket.socket, ws: socket.socket) -> None:
    try:
        while True:
            data = tcp.recv(BUFSIZE)
            if not data:
                break
            _send_frame(ws, data, 0x2)
        _send_frame(ws, b"", 0x8)
    except (OSError, ConnectionError):
        pass
    finally:
        try:
            ws.close()
        except OSError:
            pass


def handle(client: socket.socket, args: argparse.Namespace) -> None:
    peer = client.getpeername()
    try:
        ws = open_tunnel(args.url, args.port, args.password)
    except Exception as exc:  # noqa: BLE001
        print(f"[!] {peer}: tunnel failed: {exc}", flush=True)
        client.close()
        return
    print(f"[+] {peer} -> {args.url} port {args.port}", flush=True)
    up = threading.Thread(target=_pump_ws_to_tcp, args=(ws, client), daemon=True)
    up.start()
    _pump_tcp_to_ws(client, ws)
    up.join(timeout=5)
    client.close()
    print(f"[-] {peer} closed", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="forward a local port into the webterm container")
    parser.add_argument("--url", required=True, help="webterm base URL, e.g. https://host")
    parser.add_argument("--port", type=int, required=True, help="port inside the container")
    parser.add_argument("--listen", type=int, default=None, help="local port (default: same)")
    parser.add_argument("--bind", default="127.0.0.1", help="local bind address")
    parser.add_argument("--password", default=os.environ.get("WEBTERM_PASSWORD", ""))
    args = parser.parse_args()

    listen_port = args.listen if args.listen is not None else args.port
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.bind, listen_port))
    srv.listen(8)
    print(f"[*] {args.bind}:{listen_port} -> {args.url} 127.0.0.1:{args.port}", flush=True)
    try:
        while True:
            client, _ = srv.accept()
            threading.Thread(target=handle, args=(client, args), daemon=True).start()
    except KeyboardInterrupt:
        print("\n[*] bye", flush=True)
    finally:
        srv.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
