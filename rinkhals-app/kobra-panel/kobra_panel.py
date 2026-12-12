#!/usr/bin/env python
# Kobra Panel - status i sterowanie drukarka przez Moonrakera (port 7132)
import json, os
try:
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.request import Request, urlopen
    from urllib.error import URLError
except ImportError:  # python2 na starszych obrazach
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer
    from urllib2 import Request, urlopen, URLError

PORT = int(os.environ.get("KOBRA_PANEL_PORT", "7132"))
MOONRAKER = os.environ.get("MOONRAKER_URL", "http://127.0.0.1:7125")

PAGE = """<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kobra Panel</title>
<style>body{font-family:sans-serif;background:#111;color:#eee;max-width:560px;margin:20px auto;padding:0 16px}
.card{background:#1d1d1d;border-radius:12px;padding:16px;margin:12px 0}
button{font-size:16px;padding:12px 18px;margin:4px;border:0;border-radius:10px;cursor:pointer}
.pause{background:#f5a623}.resume{background:#2ecc71}.cancel{background:#e74c3c;color:#fff}.heat{background:#555;color:#fff}
.big{font-size:28px}.muted{color:#999}table{width:100%}td{padding:3px 0}</style></head><body>
<h1>Kobra Panel</h1>
<div class="card" id="status">Ładowanie…</div>
<div class="card">
<button class="pause" onclick="act('pause','Zapauzować druk?')">Pauza</button>
<button class="resume" onclick="act('resume','Wznowić druk?')">Wznów</button>
<button class="cancel" onclick="act('cancel','Na pewno anulować druk?')">Anuluj druk</button>
<button class="heat" onclick="act('heaters_off','Wyłączyć grzałki?')">Wyłącz grzałki</button>
<p class="muted" id="msg"></p></div>
<script>
function act(a,q){if(!confirm(q))return;fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:a})})
.then(r=>r.json()).then(d=>{document.getElementById('msg').textContent=d.ok?'OK: '+a:'Błąd: '+(d.error||'');refresh();})
.catch(e=>document.getElementById('msg').textContent='Błąd: '+e);}
function refresh(){fetch('/status').then(r=>r.json()).then(d=>{
 var el=document.getElementById('status');
 if(!d.ok){el.innerHTML='<b>Brak połączenia z Moonrakerem</b><br><span class="muted">'+(d.error||'')+'</span>';return;}
 var ace=(d.ace||[]).map(function(s,i){return 'Slot '+(i+1)+': '+(s||'pusty');}).join('<br>');
 el.innerHTML='<div class="big">'+d.state+'</div><table>'+
 '<tr><td>Dysza</td><td>'+d.nozzle+' °C / '+d.nozzle_target+' °C</td></tr>'+
 '<tr><td>Stół</td><td>'+d.bed+' °C / '+d.bed_target+' °C</td></tr>'+
 '<tr><td>Plik</td><td>'+(d.filename||'-')+'</td></tr>'+
 '<tr><td>Postęp</td><td>'+d.progress+'%</td></tr>'+
 '<tr><td>Warstwa</td><td>'+(d.layer||'-')+' / '+(d.total_layers||'-')+'</td></tr></table>'+
 '<h3>ACE Pro</h3>'+ace;
}).catch(e=>document.getElementById('status').textContent='Błąd: '+e);}
refresh();setInterval(refresh,3000);
</script></body></html>"""

def moonraker(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(MOONRAKER + path, data=data,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())

def get_status():
    try:
        q = ("extruder&heater_bed&print_stats&display_status&virtual_sdcard"
             "&mmu")
        res = moonraker("/printer/objects/query?" + q)["result"]["status"]
    except Exception as e:
        return {"ok": False, "error": str(e)}
    ps = res.get("print_stats", {}) or {}
    info = ps.get("info", {}) or {}
    ace = []
    mmu = res.get("mmu", {}) or {}
    for g in (mmu.get("gates") or []):
        if isinstance(g, dict):
            mat = g.get("material") or ""
            ace.append(mat if mat else None)
    prog = (res.get("display_status", {}) or {}).get("progress") or 0
    return {
        "ok": True,
        "state": ps.get("state", "?"),
        "filename": ps.get("filename"),
        "progress": round(prog * 100, 1),
        "layer": info.get("current_layer"),
        "total_layers": info.get("total_layer"),
        "nozzle": round((res.get("extruder", {}) or {}).get("temperature", 0), 1),
        "nozzle_target": (res.get("extruder", {}) or {}).get("target", 0),
        "bed": round((res.get("heater_bed", {}) or {}).get("temperature", 0), 1),
        "bed_target": (res.get("heater_bed", {}) or {}).get("target", 0),
        "ace": ace,
    }

ACTIONS = {
    "pause": ("/printer/print/pause", {}),
    "resume": ("/printer/print/resume", {}),
    "cancel": ("/printer/print/cancel", {}),
    "heaters_off": ("/printer/gcode/script",
                    {"script": "M104 S0\nM140 S0"}),
}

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
            self.send_json(get_status())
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
        if self.path != "/action":
            self.send_json({"ok": False, "error": "not found"}, 404)
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            action = json.loads(self.rfile.read(n).decode()).get("action")
            if action not in ACTIONS:
                self.send_json({"ok": False, "error": "unknown action"}, 400)
                return
            path, payload = ACTIONS[action]
            moonraker(path, payload)
            self.send_json({"ok": True, "action": action})
        except Exception as e:
            self.send_json({"ok": False, "error": str(e)}, 502)

if __name__ == "__main__":
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
