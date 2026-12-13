#!/usr/bin/env python3
"""Kobra Sleep - tiny HTTP server for Rinkhals on Anycubic Kobra 3 V2.

Endpoints:
  GET  /status     -> {"state": "awake"|"sleep", ...}
  POST /sleep_off  -> heaters off, motors off, fan off, screen backlight off
  POST /wake_on    -> screen backlight on, beep, state awake
  GET  /screen.png -> PNG screenshot of the printer touchscreen, taken from
                      the Rinkhals Remote display VNC server (127.0.0.1:5900)
  POST /touch      -> tap the printer touchscreen via VNC pointer events;
                      JSON body {"x": 0.5, "y": 0.5} with normalized 0-1
                      coordinates, or pixel coordinates (272x480 screen)
  GET  /           -> control page with a live, tappable printer screen

It talks to Moonraker on localhost:7125 for G-code.
NOTE: this is sleep, not power-off. A printer switched off at the power
switch has no network and cannot be woken over IP.
The screen preview needs the Rinkhals "Remote display" app enabled
(Manage apps on the printer); it serves the touchscreen over VNC port 5900.
"""
import json
import os
import socket
import struct
import threading
import time
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.2.0"
PORT = int(os.environ.get("KOBRA_SLEEP_PORT", "7130"))
MOONRAKER = os.environ.get("MOONRAKER_URL", "http://127.0.0.1:7125")
STATE_FILE = os.environ.get("KOBRA_SLEEP_STATE", "/tmp/kobra-sleep.state")
TOKEN = os.environ.get("KOBRA_SLEEP_TOKEN", "")  # optional shared secret
VNC_HOST = os.environ.get("KOBRA_SLEEP_VNC_HOST", "127.0.0.1")
VNC_PORT = int(os.environ.get("KOBRA_SLEEP_VNC_PORT", "5900"))

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kobra Sleep</title>
<style>body{font-family:system-ui;background:#0b1220;color:#fff;text-align:center;padding:24px}
button{font-size:22px;padding:18px 28px;margin:10px;border:0;border-radius:16px;cursor:pointer}
#wake{background:#22c55e;color:#06280f}#sleep{background:#334155;color:#fff}
#state{font-size:20px;margin:18px}
#screen{width:min(272px,80vw);border-radius:16px;border:2px solid #334155;background:#000;cursor:pointer;touch-action:manipulation}
#screenNote{color:#94a3b8;font-size:14px;margin:10px auto;max-width:340px}</style></head><body>
<h1>🖨️ Kobra Sleep</h1><div id="state">…</div>
<img id="screen" alt="Printer screen">
<div id="screenNote">Printer screen (Remote display, VNC port 5900), refreshed every 2 seconds. Tap the screen to touch the printer.</div>
<br>
<button id="wake" onclick="cmd('wake_on')">☀️ Wake up (wake_on)</button>
<button id="sleep" onclick="cmd('sleep_off')">🌙 Put to sleep (sleep_off)</button>
<script>
const img=document.getElementById('screen'),note=document.getElementById('screenNote');
function refreshScreen(){img.src='/screen.png?t='+Date.now();}
img.onload=()=>{note.textContent='Printer screen (Remote display, VNC port 5900), refreshed every 2 seconds. Tap the screen to touch the printer.';};
img.addEventListener('click',async e=>{const r=img.getBoundingClientRect();
const x=(e.clientX-r.left)/r.width,y=(e.clientY-r.top)/r.height;
note.textContent='Touching printer screen…';
try{await fetch('/touch',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({x:x,y:y})});setTimeout(refreshScreen,400);}
catch(err){note.textContent='Touch failed - is Remote display enabled?';}});
img.onerror=()=>{note.textContent='Printer screen unavailable. Enable the Remote display app in Rinkhals Manage apps on the printer.';};
refreshScreen();setInterval(refreshScreen,2000);
async function refresh(){try{let r=await fetch('/status');let j=await r.json();
document.getElementById('state').textContent='State: '+(j.state=='sleep'?'asleep 🌙':'awake ☀️');}
catch(e){document.getElementById('state').textContent='No connection to the printer';}}
async function cmd(c){await fetch('/'+c,{method:'POST'});refresh();}
refresh();setInterval(refresh,5000);
</script></body></html>"""


def get_state():
    try:
        with open(STATE_FILE) as f:
            return f.read().strip() or "awake"
    except OSError:
        return "awake"


def set_state(state):
    try:
        with open(STATE_FILE, "w") as f:
            f.write(state)
    except OSError:
        pass


def gcode(script):
    data = json.dumps({"script": script}).encode()
    req = urllib.request.Request(
        MOONRAKER + "/printer/gcode/script", data=data,
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status == 200
    except Exception:
        return False


def backlight(on):
    # Best effort: try common Linux backlight paths.
    import glob
    for path in glob.glob("/sys/class/backlight/*/brightness"):
        try:
            max_path = os.path.join(os.path.dirname(path), "max_brightness")
            level = "255"
            if on and os.path.exists(max_path):
                level = open(max_path).read().strip()
            with open(path, "w") as f:
                f.write(level if on else "0")
            return True
        except OSError:
            continue
    return False


def do_sleep():
    ok = gcode("M104 S0\nM140 S0\nM106 S0\nM84\nM117 Sleep")
    bl = backlight(False)
    set_state("sleep")
    return {"state": "sleep", "gcode_ok": ok, "backlight_ok": bl}


def do_wake():
    bl = backlight(True)
    ok = gcode("M117 Awake\nM300 S880 P150\nM300 S1175 P200")
    set_state("awake")
    return {"state": "awake", "gcode_ok": ok, "backlight_ok": bl}


# --- Printer screen screenshot via Remote display VNC (RFB, raw encoding) ---

def _recvn(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("VNC connection closed")
        buf += chunk
    return buf


def _png_rgb(width, height, rgb):
    raw = bytearray()
    stride = width * 3
    for row in range(height):
        raw.append(0)
        raw += rgb[row * stride:(row + 1) * stride]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def _vnc_connect(timeout=10):
    """Connect to the Remote display VNC server; return (sock, width, height).

    Minimal RFB client in pure Python: security type None (what Rinkhals
    Remote display offers), shared session.
    """
    sock = socket.create_connection((VNC_HOST, VNC_PORT), timeout=timeout)
    try:
        sock.settimeout(timeout)
        banner = _recvn(sock, 12)
        if not banner.startswith(b"RFB "):
            raise ValueError("not a VNC server: %r" % banner)
        sock.sendall(b"RFB 003.008\n")
        count = _recvn(sock, 1)[0]
        if count == 0:  # connection failed, reason follows
            reason_len = struct.unpack(">I", _recvn(sock, 4))[0]
            raise ConnectionError(_recvn(sock, reason_len).decode("utf-8", "replace"))
        types = list(_recvn(sock, count))
        if 1 not in types:
            raise ConnectionError("VNC security types %r, need None (1)" % types)
        sock.sendall(bytes([1]))
        result = struct.unpack(">I", _recvn(sock, 4))[0]
        if result != 0:
            raise ConnectionError("VNC security handshake failed")
        sock.sendall(bytes([1]))  # ClientInit: shared session
        init = _recvn(sock, 24)
        width, height = struct.unpack(">HH", init[:4])
        name_len = struct.unpack(">I", init[20:24])[0]
        _recvn(sock, name_len)
    except Exception:
        sock.close()
        raise
    return sock, width, height


def send_touch(x, y, timeout=10):
    """Tap the printer touchscreen at (x, y) via VNC pointer events.

    Coordinates are normalized 0-1 when both are <= 1, otherwise pixels.
    Sends pointer move, button press and release, like a finger tap.
    Returns the pixel coordinates that were tapped.
    """
    sock, width, height = _vnc_connect(timeout)
    try:
        if x <= 1 and y <= 1:
            px = int(round(x * (width - 1)))
            py = int(round(y * (height - 1)))
        else:
            px, py = int(round(x)), int(round(y))
        px = max(0, min(width - 1, px))
        py = max(0, min(height - 1, py))
        # PointerEvent: message type 5, button mask, x, y
        sock.sendall(struct.pack(">BBHH", 5, 0, px, py))  # move
        time.sleep(0.05)
        sock.sendall(struct.pack(">BBHH", 5, 1, px, py))  # press
        time.sleep(0.12)
        sock.sendall(struct.pack(">BBHH", 5, 0, px, py))  # release
        time.sleep(0.05)
    finally:
        sock.close()
    # The screen probably changed; drop the cached screenshot.
    with _screen_lock:
        _screen_cache["time"] = 0.0
    return px, py


def grab_screen_png(timeout=10):
    """One screenshot from the local Remote display VNC server as PNG bytes.

    32 bpp pixel format, raw encoding only.
    """
    sock, width, height = _vnc_connect(timeout)
    try:
        # SetPixelFormat: 32 bpp, depth 24, true colour, shifts R16 G8 B0
        # (little-endian memory order is B, G, R, unused)
        sock.sendall(struct.pack(">BxxxBBBBHHHBBBxxx",
                                 0, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0))
        # SetEncodings: raw only
        sock.sendall(struct.pack(">BxHi", 2, 1, 0))
        # FramebufferUpdateRequest: full screen, non-incremental
        sock.sendall(struct.pack(">BBHHHH", 3, 0, 0, 0, width, height))
        frame = bytearray(width * height * 4)
        while True:
            msg = _recvn(sock, 1)[0]
            if msg == 0:  # FramebufferUpdate
                _recvn(sock, 1)
                rects = struct.unpack(">H", _recvn(sock, 2))[0]
                for _ in range(rects):
                    x, y, rw, rh, enc = struct.unpack(">HHHHi", _recvn(sock, 12))
                    if enc != 0:
                        raise ValueError("unsupported VNC encoding %d" % enc)
                    data = _recvn(sock, rw * rh * 4)
                    for row in range(rh):
                        dst = ((y + row) * width + x) * 4
                        frame[dst:dst + rw * 4] = data[row * rw * 4:(row + 1) * rw * 4]
                break
            elif msg == 1:  # SetColourMapEntries
                _recvn(sock, 1)
                _first, colours = struct.unpack(">HH", _recvn(sock, 4))
                _recvn(sock, colours * 6)
            elif msg == 2:  # Bell
                pass
            elif msg == 3:  # ServerCutText
                _recvn(sock, 3)
                text_len = struct.unpack(">I", _recvn(sock, 4))[0]
                _recvn(sock, text_len)
            else:
                raise ValueError("unknown VNC server message %d" % msg)
    finally:
        sock.close()
    rgb = bytearray(width * height * 3)
    rgb[0::3] = frame[2::4]
    rgb[1::3] = frame[1::4]
    rgb[2::3] = frame[0::4]
    return _png_rgb(width, height, rgb)


_screen_lock = threading.Lock()
_screen_cache = {"png": None, "time": 0.0, "error": None}


def screen_png(max_age=1.5):
    """Cached screenshot so several viewers do not hammer the VNC server."""
    with _screen_lock:
        now = time.time()
        if _screen_cache["png"] and now - _screen_cache["time"] < max_age:
            return _screen_cache["png"]
        try:
            png = grab_screen_png()
        except Exception as exc:
            _screen_cache["error"] = str(exc)
            if _screen_cache["png"] and now - _screen_cache["time"] < 30:
                return _screen_cache["png"]  # serve the last good frame
            raise
        _screen_cache.update(png=png, time=now, error=None)
        return png


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self):
        return not TOKEN or self.headers.get("X-Token") == TOKEN

    def do_OPTIONS(self):
        self._send(204, b"")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif path == "/status":
            self._send(200, json.dumps({
                "state": get_state(), "printer": "kobra-3-v2",
                "version": VERSION, "screen": "/screen.png", "touch": "/touch",
                "screen_error": _screen_cache["error"],
            }))
        elif path == "/screen.png":
            try:
                self._send(200, screen_png(), "image/png")
            except Exception as exc:
                self._send(503, json.dumps({
                    "error": "printer screen unavailable",
                    "detail": str(exc),
                    "hint": "Enable the Remote display app in Rinkhals "
                            "Manage apps (VNC port 5900).",
                }))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        if not self._authorized():
            self._send(401, json.dumps({"error": "bad token"}))
            return
        path = self.path.split("?", 1)[0]
        if path == "/sleep_off":
            self._send(200, json.dumps(do_sleep()))
        elif path == "/wake_on":
            self._send(200, json.dumps(do_wake()))
        elif path == "/touch":
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                x, y = float(payload["x"]), float(payload["y"])
            except Exception:
                self._send(400, json.dumps({
                    "error": "expected JSON body {\"x\": 0.5, \"y\": 0.5} "
                             "(normalized 0-1 or pixels)"}))
                return
            try:
                px, py = send_touch(x, y)
            except Exception as exc:
                self._send(503, json.dumps({
                    "error": "touch failed",
                    "detail": str(exc),
                    "hint": "Enable the Remote display app in Rinkhals "
                            "Manage apps (VNC port 5900).",
                }))
                return
            self._send(200, json.dumps({"ok": True, "x": px, "y": py}))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Kobra Sleep {VERSION} listening on :{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
