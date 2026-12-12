#!/usr/bin/env python
# Kobra ACE - status slotow ACE Pro (port 7135)
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import Request, urlopen

PORT = int(os.environ.get("KOBRA_ACE_PORT", "7135"))
MOONRAKER = os.environ.get("MOONRAKER_URL", "http://127.0.0.1:7125")

def moonraker(path):
    req = Request(MOONRAKER + path, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())

def get_status():
    try:
        res = moonraker("/printer/objects/query?mmu")["result"]["status"]
    except Exception as e:
        return {"ok": False, "error": str(e)}
    mmu = res.get("mmu", {}) or {}
    slots = []
    for i, g in enumerate(mmu.get("gates") or []):
        if not isinstance(g, dict):
            g = {}
        color = (g.get("color") or "").lstrip("#")
        slots.append({
            "slot": i + 1,
            "material": g.get("material") or None,
            "color": ("#" + color[:6]) if len(color) >= 6 else None,
            "active": mmu.get("gate") == i,
        })
    return {"ok": True, "tool": mmu.get("tool"), "gate": mmu.get("gate"),
            "slots": slots}

PAGE = """<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kobra ACE</title>
<style>body{font-family:sans-serif;background:#111;color:#eee;max-width:560px;margin:20px auto;padding:0 16px}
.slot{background:#1d1d1d;border-radius:12px;padding:16px;margin:12px 0;display:flex;align-items:center;gap:14px}
.dot{width:44px;height:44px;border-radius:50%;border:2px solid #444;flex:none}
.active{outline:3px solid #2ecc71}.muted{color:#999}.big{font-size:20px}</style></head><body>
<h1>Kobra ACE Pro</h1><div id="list">Ładowanie…</div>
<script>
function refresh(){fetch('/status').then(r=>r.json()).then(d=>{
 var el=document.getElementById('list');
 if(!d.ok){el.innerHTML='<p>Brak połączenia z Moonrakerem<br><span class="muted">'+d.error+'</span></p>';return;}
 el.innerHTML=d.slots.map(function(s){
  return '<div class="slot'+(s.active?' active':'')+'"><div class="dot" style="background:'+(s.color||'#333')+'"></div>'+
  '<div><div class="big">Slot '+s.slot+(s.active?' · aktywny':'')+'</div>'+
  '<div class="muted">'+(s.material||'nieustawiony / pusty')+(s.color?' · '+s.color:'')+'</div></div></div>';
 }).join('')||'<p class="muted">Brak danych ACE.</p>';
});}
refresh();setInterval(refresh,5000);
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

if __name__ == "__main__":
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
