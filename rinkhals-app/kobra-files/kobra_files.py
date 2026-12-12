#!/usr/bin/env python
# Kobra Files - G-code/STL files on the printer and USB (port 7133)
import json, os, re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs, quote, unquote

PORT = int(os.environ.get("KOBRA_FILES_PORT", "7133"))
CANDIDATES = ["/useremain/gcodes", "/userdata/app/gk/printer_data/gcodes",
              os.path.expanduser("~/printer_data/gcodes"), "/root/printer_data/gcodes"]
USB = "/mnt/udisk"
EXTS = (".gcode", ".stl", ".3mf")

def gcodes_dir():
    d = os.environ.get("GCODES_DIR")
    if d:
        return d
    for c in CANDIDATES:
        if os.path.isdir(c):
            return c
    return CANDIDATES[0]

def roots():
    return {"drukarka": gcodes_dir(), "usb": USB}

def safe_path(root_name, name):
    root = roots().get(root_name)
    if not root:
        return None
    name = os.path.basename(unquote(name or ""))
    if not name or not name.lower().endswith(EXTS):
        return None
    return os.path.join(root, name)

def list_files():
    out = []
    for root_name, root in roots().items():
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for n in names:
            p = os.path.join(root, n)
            if os.path.isfile(p) and n.lower().endswith(EXTS):
                out.append({"root": root_name, "name": n,
                            "size": os.path.getsize(p)})
    return out

PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kobra Files</title>
<style>body{font-family:sans-serif;background:#111;color:#eee;max-width:640px;margin:20px auto;padding:0 16px}
.card{background:#1d1d1d;border-radius:12px;padding:16px;margin:12px 0}button{padding:8px 14px;border:0;border-radius:8px;cursor:pointer}
a{color:#6cf}table{width:100%}td{padding:5px 0}.muted{color:#999}</style></head><body>
<h1>Kobra Files</h1><div class="card" id="list">Loading…</div>
<div class="card"><h3>Upload a file to the printer</h3>
<input type="file" id="f" accept=".gcode,.stl,.3mf">
<button onclick="up()">Upload</button> <span class="muted" id="msg"></span></div>
<script>
function fmt(s){return s>1048576?(s/1048576).toFixed(1)+' MB':Math.round(s/1024)+' KB';}
function refresh(){fetch('/files').then(r=>r.json()).then(d=>{
 var h='<table>';
 d.files.forEach(function(f){h+='<tr><td>'+f.name+'<br><span class="muted">'+(f.root=='drukarka'?'printer':f.root)+', '+fmt(f.size)+'</span></td>'+
 '<td><a href="/download?root='+f.root+'&name='+encodeURIComponent(f.name)+'">Download</a></td>'+
 '<td><button onclick="del(\\''+f.root+'\\',\\''+f.name.replace(/'/g,"")+'\\')">Delete</button></td></tr>';});
 document.getElementById('list').innerHTML=h+'</table>'+(d.files.length?'':'<p class="muted">No files.</p>');
});}
function del(root,name){if(!confirm('Delete '+name+'?'))return;
 fetch('/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({root:root,name:name})})
 .then(r=>r.json()).then(d=>{document.getElementById('msg').textContent=d.ok?'Deleted':'Error: '+d.error;refresh();});}
function up(){var f=document.getElementById('f').files[0];if(!f)return;
 fetch('/upload?name='+encodeURIComponent(f.name),{method:'POST',body:f})
 .then(r=>r.json()).then(d=>{document.getElementById('msg').textContent=d.ok?'Uploaded '+d.name:'Error: '+d.error;refresh();});}
refresh();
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
        u = urlparse(self.path)
        if u.path == "/status":
            self.send_json({"ok": True, "app": "kobra-files",
                            "gcodes_dir": gcodes_dir()})
        elif u.path == "/files":
            self.send_json({"ok": True, "files": list_files(),
                            "gcodes_dir": gcodes_dir()})
        elif u.path == "/download":
            q = parse_qs(u.query)
            p = safe_path(q.get("root", [""])[0], q.get("name", [""])[0])
            if not p or not os.path.isfile(p):
                self.send_json({"ok": False, "error": "not found"}, 404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition",
                             'attachment; filename="%s"' % os.path.basename(p))
            self.send_header("Content-Length", str(os.path.getsize(p)))
            self.end_headers()
            with open(p, "rb") as fh:
                while True:
                    chunk = fh.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        elif u.path in ("/", "/index.html"):
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        u = urlparse(self.path)
        try:
            if u.path == "/delete":
                n = int(self.headers.get("Content-Length", 0))
                d = json.loads(self.rfile.read(n).decode())
                p = safe_path(d.get("root"), d.get("name"))
                if not p or not os.path.isfile(p):
                    self.send_json({"ok": False, "error": "not found"}, 404)
                    return
                os.remove(p)
                self.send_json({"ok": True})
            elif u.path == "/upload":
                q = parse_qs(u.query)
                p = safe_path("drukarka", q.get("name", [""])[0])
                if not p:
                    self.send_json({"ok": False, "error": "bad name/extension"}, 400)
                    return
                os.makedirs(os.path.dirname(p), exist_ok=True)
                n = int(self.headers.get("Content-Length", 0))
                with open(p + ".tmp", "wb") as fh:
                    while n > 0:
                        chunk = self.rfile.read(min(65536, n))
                        if not chunk:
                            break
                        fh.write(chunk)
                        n -= len(chunk)
                os.rename(p + ".tmp", p)
                self.send_json({"ok": True, "name": os.path.basename(p)})
            else:
                self.send_json({"ok": False, "error": "not found"}, 404)
        except Exception as e:
            self.send_json({"ok": False, "error": str(e)}, 500)

if __name__ == "__main__":
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
