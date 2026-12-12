#!/usr/bin/env python
# Kobra Notify - M300 melody after a print finishes (port 7136)
import json, os, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import Request, urlopen

PORT = int(os.environ.get("KOBRA_NOTIFY_PORT", "7136"))
MOONRAKER = os.environ.get("MOONRAKER_URL", "http://127.0.0.1:7125")
APP_ROOT = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(APP_ROOT, "settings.json")
DEFAULT_MELODY = '; Melodia M300 na koniec wydruku (od Oskara, 2026-12-12)\nM300 S196 P125\nM300 S220 P125\nM300 S262 P125\nM300 S220 P125\nM300 S330 P375\nM300 S330 P250\nG4 P125\nM300 S294 P500\nG4 P250\nM300 S196 P125\nM300 S220 P125\nM300 S262 P125\nM300 S220 P125\nM300 S294 P375\nM300 S294 P250\nG4 P125\nM300 S262 P375\nM300 S247 P125\nM300 S220 P125\nG4 P125\nM300 S196 P125\nM300 S220 P125\nM300 S262 P125\nM300 S220 P125\nM300 S262 P250\nG4 P250\nM300 S294 P250\nM300 S247 P375\nM300 S220 P125\nM300 S196 P250\nG4 P250\nM300 S196 P250\nM300 S294 P375\nG4 P125\nM300 S262 P750\n'
state = {"last": None, "error": None}

def load():
    try:
        with open(SETTINGS) as f:
            d = json.load(f)
    except Exception:
        d = {}
    return {"enabled": d.get("enabled", True),
            "melody": d.get("melody") or DEFAULT_MELODY}

def save(d):
    with open(SETTINGS, "w") as f:
        json.dump(d, f)

def moonraker(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(MOONRAKER + path, data=data,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())

def watcher():
    prev = None
    while True:
        try:
            res = moonraker("/printer/objects/query?print_stats")["result"]["status"]
            cur = (res.get("print_stats", {}) or {}).get("state")
            state["last"], state["error"] = cur, None
            if prev == "printing" and cur == "complete":
                cfg = load()
                if cfg["enabled"]:
                    moonraker("/printer/gcode/script",
                              {"script": cfg["melody"]})
            prev = cur
        except Exception as e:
            state["error"] = str(e)
        time.sleep(3)

PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kobra Notify</title>
<style>body{font-family:sans-serif;background:#111;color:#eee;max-width:560px;margin:20px auto;padding:0 16px}
.card{background:#1d1d1d;border-radius:12px;padding:16px;margin:12px 0}
textarea{width:100%;height:220px;background:#161616;color:#eee;border:1px solid #444;border-radius:8px}
button{font-size:16px;padding:12px 18px;margin:4px;border:0;border-radius:10px;cursor:pointer;background:#2ecc71}
.test{background:#f5a623}.muted{color:#999}</style></head><body>
<h1>Kobra Notify</h1>
<div class="card"><p>M300 melody after a print finishes.</p>
<label><input type="checkbox" id="enabled"> Enabled</label>
<p class="muted" id="st"></p>
<textarea id="melody"></textarea><br>
<button onclick="save()">Save</button>
<button class="test" onclick="test()">Test melody</button>
<p class="muted" id="msg"></p></div>
<script>
function load(){fetch('/settings').then(r=>r.json()).then(d=>{
 document.getElementById('enabled').checked=d.enabled;
 document.getElementById('melody').value=d.melody;
 document.getElementById('st').textContent='Print state: '+(d.state||'?')+(d.error?' · '+d.error:'');});}
function save(){fetch('/settings',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({enabled:document.getElementById('enabled').checked,
 melody:document.getElementById('melody').value})})
 .then(r=>r.json()).then(d=>document.getElementById('msg').textContent=d.ok?'Saved':'Error');}
function test(){fetch('/test',{method:'POST'}).then(r=>r.json())
 .then(d=>document.getElementById('msg').textContent=d.ok?'Playing…':'Error: '+d.error);}
load();
</script></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/settings":
            d = load()
            d.update({"ok": True, "state": state["last"],
                      "error": state["error"]})
            self.send_json(d)
        elif self.path == "/status":
            self.send_json({"ok": state["error"] is None,
                            "state": state["last"], "error": state["error"],
                            "enabled": load()["enabled"]})
        elif self.path in ("/", "/index.html"):
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        try:
            if self.path == "/settings":
                n = int(self.headers.get("Content-Length", 0))
                d = json.loads(self.rfile.read(n).decode())
                save({"enabled": bool(d.get("enabled", True)),
                      "melody": d.get("melody") or DEFAULT_MELODY})
                self.send_json({"ok": True})
            elif self.path == "/test":
                moonraker("/printer/gcode/script",
                          {"script": load()["melody"]})
                self.send_json({"ok": True})
            else:
                self.send_json({"ok": False, "error": "not found"}, 404)
        except Exception as e:
            self.send_json({"ok": False, "error": str(e)}, 502)

if __name__ == "__main__":
    threading.Thread(target=watcher, daemon=True).start()
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
