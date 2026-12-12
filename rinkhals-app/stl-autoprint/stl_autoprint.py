#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""STL AutoPrint: watcher STL + prosty slicer + strona ustawien (port 7131).

Skanuje katalog gcodes Moonrakera i dysk USB (/mnt/udisk). Dla kazdego
nowego/zmienionego pliku .stl generuje .gcode o tej samej nazwie bazowej
w katalogu gcodes, wiec model pojawia sie na liscie plikow do druku.
Ustawienia (m.in. end g-code) na stronie http://IP-DRUKARKI:7131/
"""
import json
import os
import threading
import time

try:
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs
except ImportError:  # python2 na starszych obrazach
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer
    from urlparse import parse_qs

from slicer import slice_stl

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(APP_ROOT, 'settings.json')
PORT = int(os.environ.get('STL_AUTOPRINT_PORT', '7131'))

GCODES_CANDIDATES = [
    '/useremain/gcodes',
    '/userdata/app/gk/printer_data/gcodes',
    os.path.expanduser('~/printer_data/gcodes'),
    '/root/printer_data/gcodes',
]
USB_DIR = '/mnt/udisk'

DEFAULT_END_GCODE = """; Melodia M300 na koniec wydruku (od Oskara, 2026-12-12)
M300 S196 P125
M300 S220 P125
M300 S262 P125
M300 S220 P125
M300 S330 P375
M300 S330 P250
G4 P125
M300 S294 P500
G4 P250
M300 S196 P125
M300 S220 P125
M300 S262 P125
M300 S220 P125
M300 S294 P375
M300 S294 P250
G4 P125
M300 S262 P375
M300 S247 P125
M300 S220 P125
G4 P125
M300 S196 P125
M300 S220 P125
M300 S262 P125
M300 S220 P125
M300 S262 P250
G4 P250
M300 S294 P250
M300 S247 P375
M300 S220 P125
M300 S196 P250
G4 P250
M300 S196 P250
M300 S294 P375
G4 P125
M300 S262 P750"""

DEFAULTS = {
    'end_gcode': DEFAULT_END_GCODE,
    'ace_slot': 3,
    'bed_temp': 60,
    'nozzle_temp': 210,
    'layer_height': 0.2,
    'line_width': 0.45,
    'infill_spacing': 2.5,
    'gcodes_dir': '',
}

STATE = {'converted': [], 'errors': [], 'last_scan': None}
SEEN = {}  # sciezka stl -> (mtime, rozmiar)


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH) as f:
            s.update(json.load(f))
    except Exception:
        pass
    return s


def save_settings(s):
    with open(SETTINGS_PATH, 'w') as f:
        json.dump(s, f, indent=2)


def gcodes_dir(settings):
    if settings.get('gcodes_dir'):
        return settings['gcodes_dir']
    for c in GCODES_CANDIDATES:
        if os.path.isdir(c):
            return c
    return GCODES_CANDIDATES[0]


def scan_once(settings):
    out_dir = gcodes_dir(settings)
    found = []
    for base in [out_dir, USB_DIR]:
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if name.lower().endswith('.stl'):
                found.append(os.path.join(base, name))
    for stl in found:
        try:
            st = os.stat(stl)
        except OSError:
            continue
        sig = (st.st_mtime, st.st_size)
        gcode_name = os.path.splitext(os.path.basename(stl))[0] + '.gcode'
        gcode_path = os.path.join(out_dir, gcode_name)
        if SEEN.get(stl) == sig and os.path.exists(gcode_path):
            continue
        if (os.path.exists(gcode_path)
                and os.path.getmtime(gcode_path) >= st.st_mtime
                and SEEN.get(stl) == sig):
            continue
        try:
            gcode, layers, total_e = slice_stl(stl, settings)
            if not os.path.isdir(out_dir):
                os.makedirs(out_dir)
            tmp = gcode_path + '.tmp'
            with open(tmp, 'w') as f:
                f.write(gcode)
            os.rename(tmp, gcode_path)
            SEEN[stl] = sig
            STATE['converted'].append({
                'stl': stl, 'gcode': gcode_path,
                'layers': layers, 'filament_mm': round(total_e, 1),
                'time': time.strftime('%H:%M:%S')})
            print('STL AutoPrint: %s -> %s (%d warstw)' %
                  (stl, gcode_path, layers))
        except Exception as e:
            SEEN[stl] = sig
            STATE['errors'].append({'stl': stl, 'error': str(e)})
            print('STL AutoPrint blad %s: %s' % (stl, e))
    STATE['last_scan'] = time.strftime('%H:%M:%S')
    return found


def watcher():
    while True:
        try:
            scan_once(load_settings())
        except Exception as e:
            print('STL AutoPrint watcher: %s' % e)
        time.sleep(5)


PAGE = """<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>STL AutoPrint</title>
<style>body{font-family:sans-serif;margin:20px;max-width:640px}
textarea{width:100%%;height:220px;font-family:monospace}
label{display:block;margin:12px 0 4px}input{width:90px}
button{font-size:18px;padding:10px 22px;margin-top:16px}</style></head>
<body><h1>STL AutoPrint</h1>
<p>Wrzuc plik .stl na drukarke (gcodes) albo pendrive USB, a .gcode
pojawi sie sam na liscie plikow do druku.</p>
<form method="post" action="/settings">
<label>Slot ACE Pro (1-4): <input name="ace_slot" type="number" min="1" max="4" value="%(ace_slot)s"></label>
<label>Temperatura stolu: <input name="bed_temp" type="number" value="%(bed_temp)s"></label>
<label>Temperatura dyszy: <input name="nozzle_temp" type="number" value="%(nozzle_temp)s"></label>
<label>Wysokosc warstwy (mm): <input name="layer_height" step="0.04" type="number" value="%(layer_height)s"></label>
<label>end g-code (doklejany na koncu kazdego wygenerowanego pliku):</label>
<textarea name="end_gcode">%(end_gcode)s</textarea>
<button type="submit">Zapisz ustawienia</button></form>
<h2>Przetworzone pliki</h2><pre id="status">ladowanie...</pre>
<script>fetch('/status').then(r=>r.json()).then(d=>{
document.getElementById('status').textContent=JSON.stringify(d,null,2)});</script>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype='text/html; charset=utf-8'):
        data = body.encode('utf-8') if isinstance(body, str) else body
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/':
            s = load_settings()
            import html as html_mod
            page = PAGE % {
                'ace_slot': s['ace_slot'], 'bed_temp': s['bed_temp'],
                'nozzle_temp': s['nozzle_temp'],
                'layer_height': s['layer_height'],
                'end_gcode': html_mod.escape(s['end_gcode'])}
            self._send(200, page)
        elif self.path == '/settings':
            self._send(200, json.dumps(load_settings()),
                       'application/json')
        elif self.path == '/status':
            s = load_settings()
            self._send(200, json.dumps({
                'app': 'stl-autoprint', 'gcodes_dir': gcodes_dir(s),
                'usb_dir': USB_DIR, 'converted': STATE['converted'],
                'errors': STATE['errors'],
                'last_scan': STATE['last_scan']}), 'application/json')
        else:
            self._send(404, 'not found')

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length).decode('utf-8')
        if self.path != '/settings':
            self._send(404, 'not found')
            return
        s = load_settings()
        if 'application/json' in (self.headers.get('Content-Type') or ''):
            s.update(json.loads(body))
        else:
            form = parse_qs(body)
            for k in ('ace_slot', 'bed_temp', 'nozzle_temp'):
                if k in form:
                    s[k] = int(form[k][0])
            if 'layer_height' in form:
                s['layer_height'] = float(form['layer_height'][0])
            if 'end_gcode' in form:
                s['end_gcode'] = form['end_gcode'][0]
        save_settings(s)
        SEEN.clear()  # przelicz pliki z nowymi ustawieniami
        self._send(200, json.dumps({'ok': True, 'settings': s}),
                   'application/json')

    def log_message(self, *args):
        pass


def main():
    if not os.path.exists(SETTINGS_PATH):
        save_settings(load_settings())
    t = threading.Thread(target=watcher)
    t.daemon = True
    t.start()
    print('STL AutoPrint: http://0.0.0.0:%d/' % PORT)
    HTTPServer(('0.0.0.0', PORT), Handler).serve_forever()


if __name__ == '__main__':
    main()
