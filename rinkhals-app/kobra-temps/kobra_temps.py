#!/usr/bin/env python
# Kobra Temps - temperatury na zywo + wykres (port 7134)
import json, os, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import Request, urlopen

PORT = int(os.environ.get("KOBRA_TEMPS_PORT", "7134"))
MOONRAKER = os.environ.get("MOONRAKER_URL", "http://127.0.0.1:7125")
HISTORY = []  # [ts, nozzle, bed]
LOCK = threading.Lock()

def moonraker(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(MOONRAKER + path, data=data,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())

def sample():
    try:
        res = moonraker("/printer/objects/query?extruder&heater_bed")["result"]["status"]
        n = (res.get("extruder", {}) or {}).get("temperature", 0)
        b = (res.get("heater_bed", {}) or {}).get("temperature", 0)
        nt = (res.get("extruder", {}) or {}).get("target", 0)
        bt = (res.get("heater_bed", {}) or {}).get("target", 0)
        return n, b, nt, bt, None
    except Exception as e:
        return None, None, None, None, str(e)

def watcher():
    while True:
        n, b, nt, bt, err = sample()
        if err is None:
            with LOCK:
                HISTORY.append([int(time.time()), round(n, 1), round(b, 1)])
                del HISTORY[:-600]
        time.sleep(3)

PAGE = """<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kobra Temps</title>
<style>body{font-family:sans-serif;background:#111;color:#eee;max-width:640px;margin:20px auto;padding:0 16px}
.card{background:#1d1d1d;border-radius:12px;padding:16px;margin:12px 0}
button{font-size:16px;padding:12px 18px;margin:4px;border:0;border-radius:10px;cursor:pointer;background:#f5a623}
.cool{background:#555;color:#fff}.big{font-size:26px}.muted{color:#999}</style></head><body>
<h1>Kobra Temps</h1>
<div class="card"><div class="big" id="now">Ładowanie…</div>
<canvas id="chart" width="600" height="220" style="width:100%;background:#161616;border-radius:8px"></canvas>
<p class="muted">Pomarańczowy: dysza, niebieski: stół (ostatnie ~30 min)</p></div>
<div class="card">
<button onclick="heat('pla')">PLA 210/60</button>
<button onclick="heat('petg')">PETG 240/80</button>
<button class="cool" onclick="heat('cool')">Chłodzenie</button>
<p class="muted" id="msg"></p></div>
<script>
function heat(p){fetch('/heat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({preset:p})})
.then(r=>r.json()).then(d=>document.getElementById('msg').textContent=d.ok?'OK: '+p:'Błąd: '+d.error);}
function draw(h){var c=document.getElementById('chart'),x=c.getContext('2d');
 x.clearRect(0,0,c.width,c.height);if(h.length<2)return;
 var max=260;function line(idx,color){x.strokeStyle=color;x.beginPath();
  h.forEach(function(p,i){var px=i/(h.length-1)*c.width,py=c.height-p[idx]/max*c.height;
   i?x.lineTo(px,py):x.moveTo(px,py);});x.stroke();}
 line(1,'#f5a623');line(2,'#6cf');}
function refresh(){fetch('/status').then(r=>r.json()).then(d=>{
 document.getElementById('now').textContent=d.ok?
  'Dysza '+d.nozzle+' / '+d.nozzle_target+' °C · Stół '+d.bed+' / '+d.bed_target+' °C':
  'Brak Moonrakera: '+d.error;
 draw(d.history||[]);});}
refresh();setInterval(refresh,3000);
</script></body></html>"""

PRESETS = {"pla": "M104 S210\nM140 S60", "petg": "M104 S240\nM140 S80",
           "cool": "M104 S0\nM140 S0"}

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
        if self.path == "/status":
            n, b, nt, bt, err = sample()
            with LOCK:
                hist = list(HISTORY)
            if err:
                self.send_json({"ok": False, "error": err, "history": hist})
            else:
                self.send_json({"ok": True, "nozzle": round(n, 1),
                                "bed": round(b, 1), "nozzle_target": nt,
                                "bed_target": bt, "history": hist})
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
        if self.path != "/heat":
            self.send_json({"ok": False, "error": "not found"}, 404)
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            preset = json.loads(self.rfile.read(n).decode()).get("preset")
            if preset not in PRESETS:
                self.send_json({"ok": False, "error": "unknown preset"}, 400)
                return
            moonraker("/printer/gcode/script", {"script": PRESETS[preset]})
            self.send_json({"ok": True, "preset": preset})
        except Exception as e:
            self.send_json({"ok": False, "error": str(e)}, 502)

if __name__ == "__main__":
    threading.Thread(target=watcher, daemon=True).start()
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
