"""Кадр улицы и кадр сверху с живой страницы. В игру не входит.

Пишет street.png и top.png в папку --out.
Высота глаз по умолчанию — placement z из карты плюс 1.7 м.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from place import load as load_placements  # noqa: E402
from place import nearest  # noqa: E402

CHROME = (
    Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
)
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _browser() -> Path:
    for path in CHROME:
        if path.is_file():
            return path
    raise SystemExit("no Chrome or Edge")


def _pair(text: str, what: str) -> list[float]:
    parts = [item.strip() for item in text.split(",")]
    if len(parts) not in (2, 3):
        raise SystemExit(f"{what} needs x,y or x,y,z")
    try:
        values = [float(item) for item in parts]
    except ValueError as exc:
        raise SystemExit(f"{what} is not a number") from exc
    return values


def _camera(args) -> tuple[list[float], list[float], float]:
    tiles = [item.strip() for item in args.tiles.split(",") if item.strip()]
    if not tiles:
        raise SystemExit("tiles is empty")
    eye = _pair(args.eye, "eye")
    look = _pair(args.look, "look")
    table = load_placements(ROOT)
    place = nearest(tiles, table, look[0], look[1])
    if args.placement_z is not None:
        ground = float(args.placement_z)
        source = "--placement-z"
    elif place is not None:
        ground = float(place["z"])
        source = place["file"]
    else:
        raise SystemExit("no placement z for these tiles; pass --placement-z")
    if len(eye) == 2:
        eye.append(ground + args.eye_height)
    if len(look) == 2:
        look.append(ground + 1.0)
    print(f"placement z {ground:.2f} from {source}", flush=True)
    print(
        "camera "
        f"eye {eye[0]:.2f},{eye[1]:.2f},{eye[2]:.2f} "
        f"look {look[0]:.2f},{look[1]:.2f},{look[2]:.2f}",
        flush=True,
    )
    return eye, look, ground


def _url(base: str, tiles: str, eye, look, fov: float, span: float, view: str) -> str:
    root = base if base.endswith("/") else base + "/"
    query = "&".join(
        (
            "tiles=" + tiles,
            "cam={:.2f},{:.2f},{:.2f}".format(*eye),
            "look={:.2f},{:.2f},{:.2f}".format(*look),
            f"fov={fov:g}",
            f"span={span:g}",
            f"view={view}",
        )
    )
    return root + "?" + query


class SocketCDP:
    def __init__(self, ws_url: str):
        host, port, path = _split_ws(ws_url)
        self.sock = socket.create_connection((host, port), 20)
        self.sock.settimeout(30)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            f"Origin: http://{host}:{port}\r\n"
            "\r\n"
        )
        self.sock.sendall(request.encode())
        raw = b""
        while b"\r\n\r\n" not in raw:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise SystemExit("browser closed the debugger handshake")
            raw += chunk
        head, rest = raw.split(b"\r\n\r\n", 1)
        accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if accept.encode() not in head:
            raise SystemExit("browser rejected the debugger socket")
        self.buf = bytearray(rest)
        self.next_id = 1

    def call(self, method: str, params: dict | None = None, session: str | None = None, timeout: float = 30):
        mid = self.next_id
        self.next_id += 1
        message = {"id": mid, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        self._send(json.dumps(message))
        deadline = time.time() + timeout
        while time.time() < deadline:
            payload = self._recv(max(0.1, deadline - time.time()))
            if payload.get("id") != mid:
                continue
            if "error" in payload:
                raise RuntimeError(f"{method}: {payload['error']}")
            return payload.get("result") or {}
        raise TimeoutError(method)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def _send(self, text: str) -> None:
        payload = text.encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack(">H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack(">Q", length))
        header.extend(mask)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.sock.sendall(header + masked)

    def _read(self, size: int) -> bytes:
        while len(self.buf) < size:
            chunk = self.sock.recv(max(4096, size - len(self.buf)))
            if not chunk:
                raise ConnectionError("debugger closed")
            self.buf.extend(chunk)
        out = bytes(self.buf[:size])
        del self.buf[:size]
        return out

    def _recv(self, timeout: float) -> dict:
        self.sock.settimeout(timeout)
        pieces = []
        opcode = None
        while True:
            first = self._read(2)
            op = first[0] & 0x0F
            masked = first[1] & 0x80
            length = first[1] & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if masked else b""
            data = self._read(length)
            if mask:
                data = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
            if op == 0x8:
                raise ConnectionError("debugger closed the frame")
            if op == 0x9:
                self._pong(data)
                continue
            if op == 0xA:
                continue
            if opcode is None:
                opcode = op
            pieces.append(data)
            if first[0] & 0x80:
                break
        body = b"".join(pieces)
        return json.loads(body.decode())

    def _pong(self, data: bytes) -> None:
        header = bytearray([0x8A])
        mask = os.urandom(4)
        length = len(data)
        header.append(0x80 | length)
        header.extend(mask)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        self.sock.sendall(header + masked)


def _split_ws(url: str) -> tuple[str, int, str]:
    rest = url.split("://", 1)[1]
    host_port, path = rest.split("/", 1)
    if ":" in host_port:
        host, port = host_port.rsplit(":", 1)
        return host, int(port), "/" + path
    return host_port, 80, "/" + path


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as response:
        return json.loads(response.read().decode())


def _launch() -> tuple[subprocess.Popen, int, str]:
    port = _free_port()
    profile = tempfile.mkdtemp(prefix="morozovka-preview-")
    command = [
        str(_browser()),
        "--headless=new",
        "--hide-scrollbars",
        "--mute-audio",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--enable-webgl",
        "--ignore-gpu-blocklist",
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={port}",
        "--remote-allow-origins=*",
        "--window-size=1440,900",
        "about:blank",
    ]
    proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 20
    version = None
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"browser exited {proc.returncode}")
        try:
            version = _get_json(f"http://127.0.0.1:{port}/json/version")
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            time.sleep(0.2)
    if not version or not version.get("webSocketDebuggerUrl"):
        raise SystemExit("browser debugger did not start")
    return proc, port, version["webSocketDebuggerUrl"]


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], check=False, capture_output=True)


def _wait_ready(cdp: SocketCDP, session: str, view: str) -> dict:
    expression = (
        "(function(){"
        f"if(window.previewMark!=={json.dumps(view)}||window.ready!==true) return {{ready:false}};"
        "return {ready:true, skipped: window.previewSkipped||[], error: window.previewError||'', ground: window.previewGroundZ};"
        "})()"
    )
    deadline = time.time() + 40
    last = ""
    while time.time() < deadline:
        try:
            result = cdp.call(
                "Runtime.evaluate",
                {"expression": expression, "returnByValue": True},
                session=session,
                timeout=10,
            )
        except (TimeoutError, RuntimeError, ConnectionError) as exc:
            last = str(exc)
            time.sleep(0.25)
            continue
        value = (result.get("result") or {}).get("value") or {}
        if value.get("ready"):
            return value
        time.sleep(0.2)
    raise SystemExit(f"{view} did not become ready ({last})")


def _shoot(cdp: SocketCDP, session: str, url: str, view: str, dest: Path) -> dict:
    cdp.call("Page.navigate", {"url": url}, session=session, timeout=20)
    info = _wait_ready(cdp, session, view)
    time.sleep(0.15)
    shot = cdp.call(
        "Page.captureScreenshot",
        {"format": "png", "fromSurface": True},
        session=session,
        timeout=20,
    )
    dest.write_bytes(base64.b64decode(shot["data"]))
    return info


def main() -> int:
    parser = argparse.ArgumentParser(description="Street and top preview PNGs from the live map page.")
    parser.add_argument("--tiles", required=True, help="comma-separated g#### and b####, or model paths")
    parser.add_argument("--eye", required=True, help="x,y or x,y,z. Missing z is placement z + eye height")
    parser.add_argument("--look", required=True, help="x,y or x,y,z. Missing z is placement z + 1")
    parser.add_argument("--out", required=True, help="folder for street.png and top.png")
    parser.add_argument("--placement-z", type=float, default=None, help="override the ground z read from the map")
    parser.add_argument("--eye-height", type=float, default=1.7, help="metres above placement z when eye z is omitted")
    parser.add_argument("--fov", type=float, default=60)
    parser.add_argument("--span", type=float, default=32, help="top view width in metres")
    parser.add_argument("--base", default="http://127.0.0.1:8766/")
    args = parser.parse_args()
    eye, look, _ground = _camera(args)
    out = Path(args.out)
    if not out.is_absolute():
        out = Path.cwd() / out
    out.mkdir(parents=True, exist_ok=True)
    street_url = _url(args.base, args.tiles, eye, look, args.fov, args.span, "street")
    top_url = _url(args.base, args.tiles, eye, look, args.fov, args.span, "top")
    print(street_url, flush=True)
    print(top_url, flush=True)
    proc, _port, ws_url = _launch()
    cdp = None
    try:
        cdp = SocketCDP(ws_url)
        created = cdp.call("Target.createTarget", {"url": "about:blank"})
        attached = cdp.call("Target.attachToTarget", {"targetId": created["targetId"], "flatten": True})
        session = attached["sessionId"]
        cdp.call("Page.enable", session=session)
        cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False},
            session=session,
        )
        for view, url, name in (("street", street_url, "street.png"), ("top", top_url, "top.png")):
            info = _shoot(cdp, session, url, view, out / name)
            for line in info.get("skipped") or []:
                print(f"skip {line}", flush=True)
            if info.get("error"):
                print(f"{view} error: {info['error']}", flush=True)
            print(f"wrote {(out / name)}", flush=True)
    finally:
        if cdp is not None:
            cdp.close()
        _stop(proc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
