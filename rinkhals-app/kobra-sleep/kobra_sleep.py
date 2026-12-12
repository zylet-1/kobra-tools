#!/usr/bin/env python3
"""Kobra Sleep - tiny HTTP server for Rinkhals on Anycubic Kobra 3 V2.

Endpoints:
  GET  /status     -> {"state": "awake"|"sleep", ...}
  POST /sleep_off  -> heaters off, motors off, fan off, screen backlight off
  POST /wake_on    -> screen backlight on, beep, state awake
  GET  /           -> simple control page (phone/computer)

It talks to Moonraker on localhost:7125 for G-code.
NOTE: this is sleep, not power-off. A printer switched off at the power
switch has no network and cannot be woken over IP.
"""
import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(os.environ.get("KOBRA_SLEEP_PORT", "7130"))
MOONRAKER = os.environ.get("MOONRAKER_URL", "http://127.0.0.1:7125")
STATE_FILE = os.environ.get("KOBRA_SLEEP_STATE", "/tmp/kobra-sleep.state")
TOKEN = os.environ.get("KOBRA_SLEEP_TOKEN", "")  # optional shared secret

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kobra Sleep</title>
<style>body{font-family:system-ui;background:#0b1220;color:#fff;text-align:center;padding:24px}
button{font-size:22px;padding:18px 28px;margin:10px;border:0;border-radius:16px;cursor:pointer}
#wake{background:#22c55e;color:#06280f}#sleep{background:#334155;color:#fff}
#state{font-size:20px;margin:18px}</style></head><body>
<h1>🖨️ Kobra Sleep</h1><div id="state">…</div>
<button id="wake" onclick="cmd('wake_on')">☀️ Wake up (wake_on)</button>
<button id="sleep" onclick="cmd('sleep_off')">🌙 Sleep (sleep_off)</button>
<script>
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


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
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
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/status":
            self._send(200, json.dumps({"state": get_state(), "printer": "kobra-3-v2"}))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        if not self._authorized():
            self._send(401, json.dumps({"error": "bad token"}))
            return
        if self.path == "/sleep_off":
            self._send(200, json.dumps(do_sleep()))
        elif self.path == "/wake_on":
            self._send(200, json.dumps(do_wake()))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Kobra Sleep listening on :{PORT}", flush=True)
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
