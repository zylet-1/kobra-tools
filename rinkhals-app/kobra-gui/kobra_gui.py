#!/usr/bin/env python
# Kobra GUI 1.2.0 - themed printer dashboard (port 7137) + touchscreen theme
# Themes are JSON files fetched from GitHub Pages (or any URL) and cached
# locally, so the GUI keeps working without internet. Since 1.1.0 the chosen
# theme is also applied to the whole printer touchscreen, and since 1.2.0 it
# restyles it deeply (gradient backgrounds, button shape/borders, font size),
# not just the color palette: the stock Anycubic
# UI (K3SysUi, a closed Qt binary whose QSS palette is plain text inside the
# binary) and the Rinkhals touch UI (Python/LVGL, colors in lvgl_rinkhals.py).
# See apply_screen_theme() below for how that is done safely and reversibly.
import hashlib, json, os, re, shutil, signal, socket, struct, subprocess
import sys, threading, time, zlib
try:
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.request import Request, urlopen
    from urllib.error import URLError
    from urllib.parse import urlparse, parse_qs
except ImportError:  # python2 on older images
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer
    from urllib2 import Request, urlopen, URLError
    from urlparse import urlparse, parse_qs

PORT = int(os.environ.get("KOBRA_GUI_PORT", "7137"))
MOONRAKER = os.environ.get("MOONRAKER_URL", "http://127.0.0.1:7125")
APP_ROOT = os.path.dirname(os.path.abspath(__file__))
# Rinkhals writes Manage apps settings to <app>.config next to the app dir:
# /useremain/home/rinkhals/apps/kobra-gui.config . That file is the source
# of truth and is re-read on every request, so changing the theme on the
# printer screen works without restarting the app.
CONFIG_FILE = os.environ.get("KOBRA_GUI_CONFIG", APP_ROOT + ".config")
THEME_CACHE = os.path.join(APP_ROOT, "theme_cache.json")
THEMES_CACHE = os.path.join(APP_ROOT, "themes_cache.json")
DEFAULT_INDEX = "https://zylet-1.github.io/kobra-gui/themes.json"
# Touchscreen theming (1.1.0, deep styling since 1.2.0). Paths can be
# overridden for local tests.
GK_DIR = os.environ.get("KOBRA_GUI_GK_DIR", "/userdata/app/gk")
LVGL_UI_FILE = os.environ.get(
    "KOBRA_GUI_LVGL_UI",
    "/useremain/rinkhals/.current/opt/rinkhals/ui/lvgl_rinkhals.py")
RINKHALS_UI_SH = os.environ.get(
    "KOBRA_GUI_RINKHALS_UI_SH",
    "/useremain/rinkhals/.current/opt/rinkhals/ui/rinkhals-ui.sh")
SCREEN_BACKUP_DIR = os.path.join(APP_ROOT, "screen_backup")
SCREEN_STATE = os.path.join(APP_ROOT, "screen_theme.json")
VERSION = "1.2.0"
THEME_IDS = ["geometry-dash", "fortnite", "skibidi", "minecraft", "roblox",
             "neon-night", "clean-light", "custom", "default"]
_last_fetch = {"url": None, "time": 0}

# Built-in theme, used when GitHub Pages is unreachable and no cache exists.
DEFAULT_THEME = {
    "id": "geometry-dash",
    "name": "Geometry Dash",
    "description": "Neon blue-green on dark, glowing edges, square buttons",
    "colors": {
        "background": "#050a1f", "surface": "#0b1e4b", "accent": "#00ffcc",
        "accent2": "#00a2ff", "text": "#eafff8", "muted": "#7fb8d8",
    },
    "font": "Orbitron",
    "radius": 4,
    "glow": True,
    "gradient": "linear-gradient(160deg,#050a1f,#0a2a6b 60%,#003d33)",
    "background_image": None,
    "screen": {
        "background": "gradient", "background_to": "#003d33",
        "primary_to": "#00a2ff", "button_radius": 2, "border_width": 2,
        "border_color": "#00ffcc", "font_scale": 1.0, "pattern": "grid",
        "shadow": True,
    },
}

# Stock Anycubic look, used for the "default" theme: picking it restores the
# original touchscreen colors (and gives the web dashboard a matching look).
STOCK_THEME = {
    "id": "default",
    "name": "Default (stock)",
    "description": "Original Anycubic colors, no touchscreen theming",
    "colors": {
        "background": "#1e1e1e", "surface": "#4b4b4b", "accent": "#438dff",
        "accent2": "#438dff", "text": "#ffffff", "muted": "#999999",
    },
    "font": "sans-serif",
    "radius": 8,
    "glow": False,
    "gradient": None,
    "background_image": None,
    "screen": {
        "background": "flat", "background_to": "#1e1e1e",
        "primary_to": "#438dff", "button_radius": 8, "border_width": 1,
        "border_color": "#4b4b4b", "font_scale": 1.0, "pattern": "none",
        "shadow": False,
    },
}

APPS = [
    ("Kobra Sleep", 7130), ("STL AutoPrint", 7131), ("Kobra Panel", 7132),
    ("Kobra Files", 7133), ("Kobra Temps", 7134), ("Kobra ACE", 7135),
    ("Kobra Notify", 7136),
]

COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")
FONT_RE = re.compile(r"^[A-Za-z0-9 ]{1,40}$")
GRADIENT_RE = re.compile(r"^[A-Za-z0-9#(),.% \-]{1,200}$")


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    try:
        with open(path, "w") as f:
            json.dump(obj, f, indent=2)
    except Exception:
        pass


def load_settings():
    """Settings from the Rinkhals Manage apps config file (re-read live)."""
    s = load_json(CONFIG_FILE, {})
    if not isinstance(s, dict):
        s = {}
    theme = s.get("theme") or "geometry-dash"
    if theme not in THEME_IDS:
        theme = "geometry-dash"
    return {
        "theme": theme,
        # "off" keeps the theme on the web dashboard only and restores the
        # stock touchscreen colors.
        "screen_theme": "off" if s.get("screen_theme") == "off" else "on",
        "themes_url": s.get("themes_url") or DEFAULT_INDEX,
        "custom_theme_url": s.get("custom_theme_url") or "",
        # aliases used by the web settings page
        "themes_index_url": s.get("themes_url") or DEFAULT_INDEX,
        "theme_url": s.get("custom_theme_url") or "",
    }


def save_settings(updates):
    s = load_json(CONFIG_FILE, {})
    if not isinstance(s, dict):
        s = {}
    s.update(updates)
    save_json(CONFIG_FILE, s)
    return load_settings()


def desired_theme_url(settings):
    if settings["theme"] == "default":
        return None
    if settings["theme"] == "custom":
        return settings["custom_theme_url"] or None
    index = settings["themes_url"]
    if index.endswith("themes.json"):
        return index[:-len("themes.json")] + "themes/" + settings["theme"] + ".json"
    return index.rstrip("/") + "/themes/" + settings["theme"] + ".json"


def local_ip():
    """Printer's LAN address, or None when it cannot be determined.

    Tries the usual Wi-Fi/Ethernet interfaces first, then the address the
    kernel would use for outbound traffic. Tailscale (100.64.0.0/10) and
    loopback addresses are skipped: the Manage apps status is read on the
    printer screen, so it should show the address a phone on the home
    network can open.
    """
    candidates = []
    try:
        import fcntl, struct
        for iface in ("wlan0", "eth0", "wlan1", "eth1", "br0"):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    packed = fcntl.ioctl(
                        s.fileno(), 0x8915,  # SIOCGIFADDR
                        struct.pack("256s", iface[:15].encode()))
                    candidates.append(socket.inet_ntoa(packed[20:24]))
                finally:
                    s.close()
            except Exception:
                pass
    except Exception:
        pass
    if not candidates:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect(("8.8.8.8", 80))
                candidates.append(s.getsockname()[0])
            finally:
                s.close()
        except Exception:
            pass
    for ip in candidates:
        parts = ip.split(".")
        if len(parts) != 4 or parts[0] in ("127", "0", "169"):
            continue
        if parts[0] == "100" and 64 <= int(parts[1]) <= 127:
            continue  # Tailscale CGNAT range, not the LAN address
        return ip
    return None


def publish_report(theme):
    """Status shown in Manage apps (report property)."""
    try:
        d = "/tmp/rinkhals/apps"
        if not os.path.isdir(d):
            os.makedirs(d)
        ip = local_ip()
        screen = load_json(SCREEN_STATE, {}) or {}
        screen_note = ""
        if screen.get("theme_id"):
            screen_note = " - screen: %s" % screen["theme_id"]
        if ip:
            status = "Theme: %s%s - http://%s:%d/" % (
                theme["name"], screen_note, ip, PORT)
        else:
            status = "Theme: %s%s - port %d" % (theme["name"], screen_note, PORT)
        save_json(os.path.join(d, "kobra-gui.config"), {"status": status})
    except Exception:
        pass


def report_loop():
    """Keep the Manage apps status fresh without waiting for a request.

    Runs at startup and then periodically, so the status shows up right
    after boot and follows theme changes made on the printer screen.
    current_theme() re-reads the settings file and publishes the report.
    """
    while True:
        try:
            current_theme()
        except Exception:
            pass
        time.sleep(60)


def fetch_json(url, timeout=6):
    req = Request(url, headers={"User-Agent": "Kobra-GUI/1.0"})
    with urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def sanitize_theme(t):
    """Keep only safe values; fall back to the default theme per-field."""
    if not isinstance(t, dict):
        return dict(DEFAULT_THEME)
    out = dict(DEFAULT_THEME)
    out["colors"] = dict(DEFAULT_THEME["colors"])
    if isinstance(t.get("name"), str) and t["name"].strip():
        out["name"] = t["name"].strip()[:60]
    if isinstance(t.get("id"), str):
        out["id"] = re.sub(r"[^a-z0-9\-]", "", t["id"].lower())[:40]
    if isinstance(t.get("description"), str):
        out["description"] = t["description"][:200]
    colors = t.get("colors") or {}
    if isinstance(colors, dict):
        for k in out["colors"]:
            v = colors.get(k)
            if isinstance(v, str) and COLOR_RE.match(v.strip()):
                out["colors"][k] = v.strip()
    if isinstance(t.get("font"), str) and FONT_RE.match(t["font"].strip()):
        out["font"] = t["font"].strip()
    try:
        out["radius"] = max(0, min(40, int(t.get("radius", out["radius"]))))
    except Exception:
        pass
    out["glow"] = bool(t.get("glow", out["glow"]))
    g = t.get("gradient")
    out["gradient"] = g if (isinstance(g, str) and GRADIENT_RE.match(g)
                            and "url" not in g.lower()) else None
    img = t.get("background_image")
    out["background_image"] = img if (isinstance(img, str)
                                      and img.startswith(("http://", "https://"))
                                      and '"' not in img and "'" not in img
                                      and "(" not in img) else None
    out["screen"] = sanitize_screen(t.get("screen"), out)
    return out


def sanitize_screen(scr, theme):
    """Deep touchscreen style (1.2.0); every field optional.

    Old themes without a "screen" object keep working: defaults are derived
    from the theme colors/radius/glow, so they still get gradient
    backgrounds and themed button shape/borders on the touchscreen.
    """
    c = theme["colors"]
    out = {
        "background": "gradient",
        "background_to": _mix(c["background"], c["accent2"], 0.35),
        "primary_to": c["accent2"],
        "button_radius": max(0, min(28, int(theme.get("radius", 8)))),
        "border_width": 2 if theme.get("glow") else 1,
        "border_color": c["accent"],
        "font_scale": 1.0,
        "pattern": "none",
        "shadow": bool(theme.get("glow")),
    }
    if not isinstance(scr, dict):
        return out
    if scr.get("background") in ("gradient", "flat"):
        out["background"] = scr["background"]
    for key in ("background_to", "primary_to", "border_color"):
        v = scr.get(key)
        if isinstance(v, str) and COLOR_RE.match(v.strip()):
            out[key] = v.strip()
    try:
        out["button_radius"] = max(0, min(28, int(scr["button_radius"])))
    except Exception:
        pass
    try:
        out["border_width"] = max(0, min(4, int(scr["border_width"])))
    except Exception:
        pass
    try:
        out["font_scale"] = max(0.9, min(1.15, float(scr["font_scale"])))
    except Exception:
        pass
    if scr.get("pattern") in ("none", "grid", "dots", "stripes", "checker"):
        out["pattern"] = scr["pattern"]
    if "shadow" in scr:
        out["shadow"] = bool(scr["shadow"])
    return out


def current_theme():
    """Theme chosen in Manage apps; fetched from Pages and cached locally."""
    settings = load_settings()
    if settings["theme"] == "default":
        theme = dict(STOCK_THEME)
        theme["colors"] = dict(STOCK_THEME["colors"])
        publish_report(theme)
        return theme
    url = desired_theme_url(settings)
    cached = load_json(THEME_CACHE, None) or {}
    if url and cached.get("url") != url:
        # fetch at most once a minute per URL so a dead network stays fast
        now = time.time()
        if _last_fetch["url"] != url or now - _last_fetch["time"] > 60:
            _last_fetch.update({"url": url, "time": now})
            try:
                theme = sanitize_theme(fetch_json(url))
                save_json(THEME_CACHE, {"url": url, "theme": theme})
                publish_report(theme)
                return theme
            except Exception:
                pass  # fall through to cache / default
    if cached.get("theme"):
        theme = sanitize_theme(cached["theme"])
    else:
        theme = dict(DEFAULT_THEME)
    publish_report(theme)
    return theme


def get_themes_index():
    """Theme list from GitHub Pages, with local cache fallback."""
    settings = load_settings()
    url = settings.get("themes_index_url") or DEFAULT_INDEX
    try:
        data = fetch_json(url)
        themes = data.get("themes") if isinstance(data, dict) else data
        if isinstance(themes, list):
            save_json(THEMES_CACHE, {"themes": themes})
            return {"ok": True, "source": url, "themes": themes}
        raise ValueError("themes.json has no themes list")
    except Exception as e:
        cached = load_json(THEMES_CACHE, None)
        if cached and isinstance(cached.get("themes"), list):
            return {"ok": True, "source": "cache", "themes": cached["themes"],
                    "warning": str(e)}
        return {"ok": False, "source": url, "themes": [], "error": str(e)}


def apply_theme_url(url):
    theme = sanitize_theme(fetch_json(url))
    save_json(THEME_CACHE, {"url": url, "theme": theme})
    _last_fetch.update({"url": url, "time": time.time()})
    # keep Manage apps in sync: known theme id, otherwise "custom"
    theme_id = theme.get("id")
    if theme_id in THEME_IDS and url.endswith("/themes/" + theme_id + ".json"):
        save_settings({"theme": theme_id})
    else:
        save_settings({"theme": "custom", "custom_theme_url": url})
    publish_report(theme)
    return theme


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
            ace.append({"material": mat or None, "color": g.get("color")})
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
        "active_tool": mmu.get("tool"),
    }


ACTIONS = {
    "pause": ("/printer/print/pause", {}),
    "resume": ("/printer/print/resume", {}),
    "cancel": ("/printer/print/cancel", {}),
    "heaters_off": ("/printer/gcode/script", {"script": "M104 S0\nM140 S0"}),
}


def theme_css(theme):
    c = theme["colors"]
    font = theme["font"]
    font_link = ""
    if font.lower() not in ("sans-serif", "serif", "monospace", "system"):
        font_link = ('<link rel="stylesheet" href="https://fonts.googleapis.com'
                     '/css2?family=' + font.replace(" ", "+")
                     + ':wght@400;700&display=swap">')
    glow = ("box-shadow:0 0 14px " + c["accent"] + "66, inset 0 0 8px "
            + c["accent"] + "33;") if theme["glow"] else ""
    scr = theme.get("screen") or sanitize_screen(None, theme)
    primary = c["accent"] if _contrast_white(c["accent"]) >= 1.8 else c["accent2"]
    primary_to = scr["primary_to"]
    if primary_to.lower() == primary.lower():
        primary_to = c["accent"]
    btn_bg = ("linear-gradient(135deg,%s,%s)" % (primary, primary_to)
              if scr["background"] == "gradient" else primary)
    patterns = {
        "grid": ("repeating-linear-gradient(0deg,%s22 0 1px,transparent 1px 28px),"
                 "repeating-linear-gradient(90deg,%s22 0 1px,transparent 1px 28px),"
                 % (c["accent"], c["accent"])),
        "dots": ("radial-gradient(circle,%s55 2px,transparent 3px) 0 0/26px 26px,"
                 % c["accent"]),
        "stripes": ("repeating-linear-gradient(45deg,%s18 0 14px,transparent 14px 28px),"
                    % c["accent"]),
        "checker": ("repeating-conic-gradient(%s14 0%% 25%%,transparent 0%% 50%%) "
                    "0 0/36px 36px," % c["accent"]),
        "none": "",
    }
    bg = patterns.get(scr["pattern"], "") + (
        theme["gradient"] or ("linear-gradient(160deg,%s,%s)"
                              % (c["background"], scr["background_to"])
                              if scr["background"] == "gradient"
                              else c["background"]))
    if theme["background_image"]:
        bg = "url(\"" + theme["background_image"] + "\") center/cover fixed, " + bg
    css = """
:root{--bg:%(bg)s;--surface:%(surface)s;--accent:%(accent)s;--accent2:%(accent2)s;
--text:%(text)s;--muted:%(muted)s;--radius:%(radius)dpx}
*{box-sizing:border-box}body{font-family:'%(font)s',sans-serif;background:%(bgcss)s;
color:var(--text);max-width:640px;margin:20px auto;padding:0 16px;min-height:90vh}
h1{color:var(--accent);text-shadow:0 0 12px var(--accent)}
.card{background:linear-gradient(160deg,var(--surface),%(bg)s);border:%(bw)dpx solid %(bcol)s;border-radius:%(brad)dpx;
padding:16px;margin:12px 0;%(glow)s}
button,.btn{font-family:inherit;font-size:16px;font-weight:700;padding:12px 18px;margin:4px;
border:%(bw)dpx solid %(bcol)s;border-radius:%(brad)dpx;cursor:pointer;
background:%(btnbg)s;color:#fff;text-decoration:none;display:inline-block;%(glow)s}
button:hover,.btn:hover{filter:brightness(1.2)}
.pause{background:#f5a623}.resume{background:#2ecc71}.cancel{background:#e74c3c}
.heat{background:#555}.big{font-size:30px;font-weight:700;color:var(--accent)}
.muted{color:var(--muted)}table{width:100%%}td{padding:3px 0}
.bar{height:18px;background:#00000055;border:1px solid var(--accent);
border-radius:var(--radius);overflow:hidden}
.bar>div{height:100%%;background:linear-gradient(90deg,var(--accent2),var(--accent));
transition:width .5s}
.slot{display:inline-block;border:1px solid var(--accent);border-radius:var(--radius);
padding:6px 10px;margin:3px}.dot{display:inline-block;width:12px;height:12px;
border-radius:50%%;border:1px solid #fff;vertical-align:-1px;margin-right:5px}
input,select{font-family:inherit;font-size:15px;padding:10px;width:100%%;margin:6px 0;
border-radius:var(--radius);border:1px solid var(--accent);
background:#00000033;color:var(--text)}
a{color:var(--accent)}
""" % {"bg": c["background"], "surface": c["surface"], "accent": c["accent"],
       "accent2": c["accent2"], "text": c["text"], "muted": c["muted"],
       "radius": theme["radius"], "font": font, "bgcss": bg, "glow": glow,
       "bw": scr["border_width"], "bcol": scr["border_color"],
       "brad": scr["button_radius"], "btnbg": btn_bg}
    return font_link, css


def dashboard_page():
    theme = current_theme()
    font_link, css = theme_css(theme)
    apps = "".join(
        '<a class="btn" href="#" onclick="go(%d);return false">%s</a>' % (p, n)
        for n, p in APPS)
    return """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kobra GUI</title>%(font_link)s<style>%(css)s</style></head><body>
<h1>Kobra GUI</h1>
<p class="muted">Theme: <b>%(theme_name)s</b> &middot; <a href="/settings">Theme settings</a></p>
<div class="card" id="status">Loading…</div>
<div class="card">
<button class="pause" onclick="act('pause','Pause the print?')">Pause</button>
<button class="resume" onclick="act('resume','Resume the print?')">Resume</button>
<button class="cancel" onclick="act('cancel','Really cancel the print?')">Cancel print</button>
<button class="heat" onclick="act('heaters_off','Turn off the heaters?')">Heaters off</button>
<p class="muted" id="msg"></p></div>
<div class="card"><h3>Kobra Tools apps</h3>%(apps)s</div>
<script>
function go(port){location.href='http://'+location.hostname+':'+port+'/';}
function act(a,q){if(!confirm(q))return;
fetch('/action',{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({action:a})}).then(r=>r.json())
.then(d=>{document.getElementById('msg').textContent=d.ok?'OK: '+a:'Error: '+(d.error||'');refresh();})
.catch(e=>document.getElementById('msg').textContent='Error: '+e);}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){
return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function refresh(){fetch('/status').then(r=>r.json()).then(d=>{
 var el=document.getElementById('status');
 if(!d.ok){el.innerHTML='<b>No connection to Moonraker</b><br><span class="muted">'
   +esc(d.error||'')+'</span>';return;}
 var ace=(d.ace||[]).map(function(s,i){
   var col=s&&s.color?'<span class="dot" style="background:#'+esc(String(s.color).slice(0,6))+'"></span>':'';
   return '<span class="slot">'+col+'Slot '+(i+1)+': '+esc(s&&s.material?s.material:'empty')+'</span>';
 }).join('');
 el.innerHTML='<div class="big">'+esc(d.state)+'</div><table>'
 +'<tr><td>Nozzle</td><td>'+d.nozzle+' °C / '+d.nozzle_target+' °C</td></tr>'
 +'<tr><td>Bed</td><td>'+d.bed+' °C / '+d.bed_target+' °C</td></tr>'
 +'<tr><td>File</td><td>'+esc(d.filename||'-')+'</td></tr>'
 +'<tr><td>Layer</td><td>'+(d.layer||'-')+' / '+(d.total_layers||'-')+'</td></tr></table>'
 +'<p>Progress: '+d.progress+'%%</p><div class="bar"><div style="width:'+d.progress+'%%"></div></div>'
 +'<h3>ACE Pro</h3>'+ace;
}).catch(e=>document.getElementById('status').textContent='Error: '+e);}
refresh();setInterval(refresh,3000);
</script></body></html>""" % {"font_link": font_link, "css": css, "apps": apps,
                              "theme_name": theme["name"]}


def settings_page():
    theme = current_theme()
    settings = load_settings()
    font_link, css = theme_css(theme)
    return """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kobra GUI settings</title>%(font_link)s<style>%(css)s</style></head><body>
<h1>Theme settings</h1>
<p><a href="/">&larr; Back to dashboard</a></p>
<p class="muted">You can also change the theme on the printer screen:
Rinkhals <b>Manage apps</b> &rarr; <b>Kobra GUI</b> &rarr; settings icon.
Both places save to the same config file. The theme restyles the whole
printer touchscreen (home screen, menus, settings and the Rinkhals
screens): gradient backgrounds, button shape and borders, not just
colors. The screen restarts once when the theme changes,
never during a print. Pick <b>default</b> there to restore the stock
Anycubic colors.</p>
<div class="card"><h3>Pick a theme from GitHub Pages</h3>
<p class="muted">Current theme: <b>%(theme_name)s</b></p>
<select id="themes"><option>Loading themes…</option></select>
<button onclick="applySelected()">Apply theme</button>
<p class="muted" id="themesMsg"></p></div>
<div class="card"><h3>Your own theme URL</h3>
<p class="muted">Paste a link to a theme JSON file (your own GitHub Pages or anywhere).</p>
<input id="customUrl" placeholder="https://you.github.io/my-themes/theme.json"
 value="%(theme_url)s">
<button onclick="applyCustom()">Apply custom theme</button></div>
<div class="card"><h3>Themes list URL (themes.json)</h3>
<input id="indexUrl" value="%(index_url)s">
<button onclick="saveIndex()">Save and reload list</button>
<p class="muted" id="msg"></p></div>
<script>
var themeList=[];
function loadThemes(){fetch('/themes').then(r=>r.json()).then(d=>{
 themeList=d.themes||[];
 var sel=document.getElementById('themes');sel.innerHTML='';
 themeList.forEach(function(t,i){var o=document.createElement('option');
  o.value=i;o.textContent=t.name+(t.description?' - '+t.description:'');sel.appendChild(o);});
 document.getElementById('themesMsg').textContent=d.ok?
  ('Loaded '+themeList.length+' themes from '+d.source):('Error: '+(d.error||''));
}).catch(e=>document.getElementById('themesMsg').textContent='Error: '+e);}
function post(body){return fetch('/settings',{method:'POST',
 headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
 .then(r=>r.json());}
function done(d){document.getElementById('msg').textContent=
 d.ok?'Saved. Reloading…':'Error: '+(d.error||'');
 if(d.ok)setTimeout(function(){location.href='/';},600);}
function applySelected(){var t=themeList[document.getElementById('themes').value];
 if(!t||!t.url)return;post({theme_url:t.url}).then(done);}
function applyCustom(){var u=document.getElementById('customUrl').value.trim();
 if(!u)return;post({theme_url:u}).then(done);}
function saveIndex(){post({themes_index_url:document.getElementById('indexUrl').value.trim()})
 .then(function(d){done(d);loadThemes();});}
loadThemes();
</script></body></html>""" % {"font_link": font_link, "css": css,
                              "theme_name": theme["name"],
                              "theme_url": settings.get("theme_url", ""),
                              "index_url": settings.get("themes_index_url",
                                                        DEFAULT_INDEX)}


# ---------------------------------------------------------------------------
# Touchscreen theming (1.1.0 "big fix": themes apply to the whole printer)
#
# How the Kobra touchscreen works (verified on a Kobra 3 V2, Rinkhals
# 20261203_01, Anycubic firmware 1.1.2.8):
#   * Home screen, menus, settings, print screen: ./K3SysUi in
#     /userdata/app/gk - a closed-source Qt Widgets binary (linuxfb on
#     /dev/fb0, 480x272 rotated). There are no external QML/QSS/image files;
#     its stylesheets (:/CommonStyle.qss etc.) and PNG icons are embedded Qt
#     resources. Crucially the QSS palette is plain text inside the binary:
#     #000000 (home background), #292929 (bottom bar), #438DFF (Print
#     button), #1E1E1E, #4B4B4B, #424242, #999999, #FFFFFF and friends occur
#     hundreds of times as ASCII hex colors.
#   * Rinkhals screens (Manage apps, App Store, Updates, Settings):
#     opt/rinkhals/ui/rinkhals-ui.py, a Python/LVGL app whose colors are
#     constants at the top of lvgl_rinkhals.py (COLOR_PRIMARY etc.).
#   * gkapi/gklib do printer control and draw nothing.
#
# So a theme is applied by same-length hex-color replacement in a *copy* of
# K3SysUi plus rewriting the COLOR_* constants in lvgl_rinkhals.py.
#
# Safety, mirroring Rinkhals' own binary-patch dance in start.sh:
#   * The stock K3SysUi file on disk is NEVER modified permanently. Rinkhals
#     verifies its MD5 at boot and would skip its own patch (losing the
#     Rinkhals menu entry) if the file changed. Instead: the themed copy is
#     swapped in at the stock path, K3SysUi is restarted, then the stock file
#     is swapped back while the themed binary keeps running from its deleted
#     inode - exactly what Rinkhals does with K3SysUi.patch.
#   * The themed copy is built from K3SysUi.patch (the Rinkhals-patched
#     binary Rinkhals keeps next to the stock one), so the Settings >
#     Rinkhals entry keeps working. Without it, the stock binary is used.
#   * Originals are backed up in screen_backup/ next to this app (stock
#     K3SysUi, K3SysUi.patch, lvgl_rinkhals.py) before anything changes, and
#     the stock file is restored from backup if it ever differs.
#   * The UI is only restarted while Moonraker reports "standby" - never
#     during a print, pause or error screen. A theme change made mid-print
#     is applied once the printer is back to standby.
#   * Reverting: pick theme "default" (or Screen theme = off) in Manage
#     apps, stop/disable the app, or run: python kobra_gui.py --restore-screen
#     That restarts K3SysUi from the unmodified Rinkhals-patched binary and
#     restores lvgl_rinkhals.py from backup. A plain reboot also always
#     boots the stock UI first; this app re-applies the theme afterwards.
#   * Icons/logo are PNGs inside the binary and keep their stock colors.
#     Since 1.2.0 the compressed QSS stylesheets are also restyled, not
#     just recolored: gradient page/button/bar backgrounds, button corner
#     radius, border width/color and font sizes come from the theme's
#     "screen" object. That is length-changing, so it only happens inside
#     decompressed Qt resources (raw length field updated, recompressed
#     stream must fit its slot, with step-by-step fallback to plain
#     recolor); plain-text styles keep same-length palette replacement.
# ---------------------------------------------------------------------------

_screen_lock = threading.Lock()
_screen_last_error = [None]


def _rgb(hex_color):
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in rgb)


def _mix(a, b, t):
    """t=0 -> a, t=1 -> b."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex(tuple(ra[i] + (rb[i] - ra[i]) * t for i in range(3)))


def _contrast_white(hex_color):
    def lum(c):
        v = c / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(hex_color)
    return 1.05 / (0.2126 * lum(r) + 0.7152 * lum(g) + 0.0722 * lum(b) + 0.05)


def screen_palette(theme):
    """Map the stock K3SysUi palette onto a theme's colors.

    Returns {stock_hex_upper_without_hash: themed_hex}. Replacement is
    same-length (#RRGGBB -> #RRGGBB) and single-pass, so it cannot cascade.
    Status colors (pure red/green, heater orange-reds) are left alone.
    """
    c = theme["colors"]
    bg, surface = c["background"], c["surface"]
    accent, accent2 = c["accent"], c["accent2"]
    text, muted = c["text"], c["muted"]
    # Primary button (#438DFF, white label): use the theme accent unless
    # white text on it would be unreadable (neon green/yellow), then accent2.
    primary = accent if _contrast_white(accent) >= 1.8 else accent2
    return {
        "000000": _mix(bg, "#000000", 0.45),      # home background
        "1E1E1E": bg,                             # page background
        "1F1F1F": bg,
        "292929": _mix(bg, surface, 0.55),        # bottom bar / cards
        "333333": _mix(bg, surface, 0.7),
        "353535": _mix(bg, surface, 0.8),
        "424242": _mix(surface, bg, 0.2),         # panels
        "4B4B4B": surface,                        # buttons / list rows
        "4D4D4D": _mix(surface, text, 0.08),
        "6F6F6F": _mix(muted, surface, 0.45),
        "808080": muted,
        "818799": muted,
        "8C8C92": muted,                          # bottom-bar icons tint
        "8F8F8F": muted,
        "959595": muted,
        "999999": muted,                          # secondary text
        "B3B3B3": _mix(muted, text, 0.4),
        "D9D9D9": _mix(text, muted, 0.25),
        "FFFFFF": text,                           # main text
        "438DFF": primary,                        # Print / primary button
        "0092FF": primary,
        "2F97FF": _mix(primary, accent, 0.3),
        "77ADFF": _mix(primary, "#ffffff", 0.3),
        "43F8FF": _mix(accent, "#ffffff", 0.25),
        "B4F3FF": _mix(accent, "#ffffff", 0.6),
        "FF7538": accent,                         # orange accents
        "FF6A14": _mix(accent, "#000000", 0.1),
        "FF9160": _mix(accent, "#ffffff", 0.25),
        "FFC196": _mix(accent, "#ffffff", 0.5),
    }, primary


def _md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _pids_by_cmdline(needle, exact_arg=None):
    pids = []
    try:
        names = os.listdir("/proc")
    except Exception:
        return pids
    for name in names:
        if not name.isdigit() or int(name) == os.getpid():
            continue
        try:
            with open("/proc/%s/cmdline" % name, "rb") as f:
                args = [a.decode("utf-8", "replace")
                        for a in f.read().split(b"\0") if a]
        except Exception:
            continue
        if exact_arg is not None:
            if args and os.path.basename(args[0]) == exact_arg:
                pids.append(int(name))
        elif any(needle in a for a in args):
            pids.append(int(name))
    return pids


def _printer_state():
    try:
        res = moonraker("/printer/objects/query?print_stats")
        return res["result"]["status"]["print_stats"].get("state")
    except Exception:
        return None


def _backup_screen_originals(stock_path, patch_path):
    """Copy pristine originals into screen_backup/ once; return stock MD5."""
    if not os.path.isdir(SCREEN_BACKUP_DIR):
        os.makedirs(SCREEN_BACKUP_DIR)
    stock_md5 = _md5(stock_path)
    backup_stock = os.path.join(SCREEN_BACKUP_DIR, "K3SysUi.stock")
    state = load_json(SCREEN_STATE, {}) or {}
    known_stock_md5 = state.get("stock_md5")
    if os.path.exists(backup_stock):
        # The file at the stock path must be the stock binary; if a previous
        # swap was interrupted and left a themed/patched binary there,
        # restore the stock one so Rinkhals' boot MD5 check still passes.
        if known_stock_md5 and stock_md5 != known_stock_md5 \
                and _md5(backup_stock) == known_stock_md5:
            shutil.copyfile(backup_stock, stock_path + ".kobra-gui-restore")
            os.rename(stock_path + ".kobra-gui-restore", stock_path)
            stock_md5 = known_stock_md5
    else:
        shutil.copyfile(stock_path, backup_stock)
    backup_patch = os.path.join(SCREEN_BACKUP_DIR, "K3SysUi.rinkhals-patch")
    if os.path.exists(patch_path) and not os.path.exists(backup_patch):
        shutil.copyfile(patch_path, backup_patch)
    backup_lvgl = os.path.join(SCREEN_BACKUP_DIR, "lvgl_rinkhals.py.orig")
    if os.path.exists(LVGL_UI_FILE) and not os.path.exists(backup_lvgl):
        # Only back up a pristine file (no Kobra GUI marker in it yet).
        with open(LVGL_UI_FILE) as f:
            if "Kobra GUI screen theme" not in f.read():
                shutil.copyfile(LVGL_UI_FILE, backup_lvgl)
    return stock_md5


def _lv_color(hex_color):
    r, g, b = _rgb(hex_color)
    return "lv.color_make(%d, %d, %d)" % (r, g, b)


def _patch_lvgl_ui(theme, primary):
    """Deep-theme the Rinkhals touch UI; theme=None restores the original.

    1.2.0: besides the COLOR_* constants this rewrites the shared LVGL
    styles in lvgl_rinkhals.py - screen gradient (colors + direction),
    panel/button/checkbox/modal/tag shape (radius, border width/color,
    shadow), title-bar accent strip and font sizes. Patching always starts
    from the pristine backup when one exists, so switching themes is
    idempotent (the 1.1.0 radius patch only worked once).
    """
    if not os.path.exists(LVGL_UI_FILE):
        return False
    backup_lvgl = os.path.join(SCREEN_BACKUP_DIR, "lvgl_rinkhals.py.orig")
    if theme is None:
        if os.path.exists(backup_lvgl):
            shutil.copyfile(backup_lvgl, LVGL_UI_FILE)
            _clear_lvgl_cache()
            return True
        return False
    c = theme["colors"]
    scr = theme.get("screen") or sanitize_screen(None, theme)
    colors = {
        "COLOR_PRIMARY": primary,
        "COLOR_BACKGROUND": c["background"],
        "COLOR_TEXT": c["text"],
        "COLOR_SECONDARY": _mix(c["surface"], c["muted"], 0.4),
        "COLOR_SUBTITLE": c["muted"],
        "COLOR_DISABLED": c["muted"],
        "COLOR_SHADOW": c["surface"],
    }
    src_path = backup_lvgl if os.path.exists(backup_lvgl) else LVGL_UI_FILE
    with open(src_path) as f:
        src = f.read()
    if src.startswith("# Kobra GUI screen theme:"):
        src = src[src.find("\n") + 1:]
    marker = "# Kobra GUI screen theme: %s (original backed up in %s)" % (
        theme["id"], backup_lvgl)
    src = marker + "\n" + src
    for name, hex_color in colors.items():
        src, n = re.subn(r"^%s = .*$" % name,
                         "%s = %s" % (name, _lv_color(hex_color)),
                         src, count=1, flags=re.M)
        if n == 0:
            raise RuntimeError("%s not found in lvgl_rinkhals.py" % name)

    radius = scr["button_radius"]
    border_w = scr["border_width"]
    border_c = _lv_color(scr["border_color"])
    surface_c = _lv_color(c["surface"])
    primary_c = _lv_color(primary)
    bg_to_c = _lv_color(scr["background_to"]
                        if scr["background"] == "gradient"
                        else c["background"])

    def sub(pattern, repl, count=1):
        nonlocal_src[0], n = re.subn(pattern, repl, nonlocal_src[0],
                                     count=count, flags=re.M)
        return n
    nonlocal_src = [src]

    # Screen gradient: stops + direction per pattern.
    sub(r"colors = \[\n.*?\n    \]",
        "colors = [\n        COLOR_BACKGROUND,\n        %s\n    ]" % bg_to_c)
    directions = {  # (x1, y1, x2, y2) in percent
        "grid": (0, 0, 100, 100), "dots": (0, 0, 0, 100),
        "stripes": (0, 0, 100, 0), "checker": (0, 100, 100, 0),
        "none": (0, 0, 100, 50),
    }
    x1, y1, x2, y2 = directions.get(scr["pattern"], directions["none"])
    sub(r"gradient_background\.linear_init\(.*\)",
        "gradient_background.linear_init(lv.pct(%d), lv.pct(%d), "
        "lv.pct(%d), lv.pct(%d), lv.GRAD_EXTEND.PAD)" % (x1, y1, x2, y2))

    # Font sizes follow font_scale (text 19, title 22, subtitle 16).
    scale = scr["font_scale"]
    for fn, base in (("get_font_text", 19), ("get_font_title", 22),
                     ("get_font_subtitle", 16)):
        size = max(12, int(round(base * scale)))
        sub(r"(def %s\(\): return lv\.tiny_ttf_create_file\([^,]+, )"
            r"int\(lv\.dpx\(\d+\)\)" % fn,
            r"\g<1>int(lv.dpx(%d))" % size)

    src = nonlocal_src[0]

    def line_sub(anchor, pattern, repl):
        """Replace pattern on the first line after anchor containing it."""
        lines = src.split("\n")
        seen = False
        for i, line in enumerate(lines):
            if anchor in line:
                seen = True
                continue
            if seen and re.search(pattern, line):
                lines[i] = re.sub(pattern, repl, line, count=1)
                return "\n".join(lines), True
            if seen and line.startswith("def "):
                break
        return src, False

    # Panel border/radius, button fill/border/radius/shadow, pressed fill,
    # checkbox/modal/tag radius, title-bar accent strip.
    src, _ = line_sub("def get_style_panel():",
                      r"set_bg_opa\(lv\.OPA\.TRANSP\)",
                      "set_bg_opa(lv.OPA._40)\n    style_panel."
                      "set_bg_color(%s)" % surface_c)
    src, _ = line_sub("def get_style_panel():",
                      r"set_border_color\(.*\)",
                      "set_border_color(%s)" % border_c)
    src, _ = line_sub("def get_style_panel():",
                      r"set_border_width\(\d+\)",
                      "set_border_width(%d)" % border_w)
    src, _ = line_sub("def get_style_panel():",
                      r"set_radius\(0\)",
                      "set_radius(lv.dpx(%d))" % max(0, radius // 2))
    src, _ = line_sub("def get_style_button():",
                      r"set_bg_color\(.*\)",
                      "set_bg_color(%s)" % surface_c)
    src, _ = line_sub("def get_style_button():",
                      r"set_border_color\(.*\)",
                      "set_border_color(%s)" % border_c)
    src, _ = line_sub("def get_style_button():",
                      r"set_border_width\(\d+\)",
                      "set_border_width(%d)" % border_w)
    src, _ = line_sub("def get_style_button():",
                      r"set_shadow_width\(0\)",
                      "set_shadow_width(%d)\n    style_button."
                      "set_shadow_color(%s)"
                      % (14 if scr["shadow"] else 0, border_c))
    src, _ = line_sub("def get_style_button():",
                      r"set_radius\(lv\.dpx\(\d+\)\)",
                      "set_radius(lv.dpx(%d))" % radius)
    src, _ = line_sub("def get_style_button_pressed():",
                      r"set_bg_color\(.*\)",
                      "set_bg_color(%s)" % primary_c)
    src, _ = line_sub("def get_style_checkbox():",
                      r"set_radius\(lv\.dpx\(\d+\)\)",
                      "set_radius(lv.dpx(%d))" % radius)
    src, _ = line_sub("def get_style_checkbox():",
                      r"set_border_color\(.*\)",
                      "set_border_color(%s)" % border_c)
    src, _ = line_sub("def get_style_tag():",
                      r"set_radius\(lv\.dpx\(\d+\)\)",
                      "set_radius(lv.dpx(%d))" % (25 if radius >= 12 else radius))
    src, _ = line_sub("def get_style_modal():",
                      r"set_radius\(\d+\)",
                      "set_radius(lv.dpx(%d))" % radius)
    src, _ = line_sub("def get_style_title_bar():",
                      r"set_bg_opa\(lv\.OPA\.TRANSP\)",
                      "set_bg_opa(lv.OPA.COVER)\n    style_title_bar."
                      "set_bg_color(%s)\n    style_title_bar."
                      "set_border_side(lv.BORDER_SIDE.BOTTOM)\n    "
                      "style_title_bar.set_border_width(%d)\n    "
                      "style_title_bar.set_border_color(%s)"
                      % (_lv_color(_mix(c["background"], primary, 0.3)),
                         max(1, border_w), border_c))
    tmp = LVGL_UI_FILE + ".kobra-gui-tmp"
    with open(tmp, "w") as f:
        f.write(src)
    os.rename(tmp, LVGL_UI_FILE)
    _clear_lvgl_cache()
    return True


def _clear_lvgl_cache():
    cache_dir = os.path.join(os.path.dirname(LVGL_UI_FILE), "__pycache__")
    try:
        for name in os.listdir(cache_dir):
            if name.startswith("lvgl_rinkhals"):
                os.remove(os.path.join(cache_dir, name))
    except Exception:
        pass


def _recolor_bytes(data, palette):
    """Single-pass same-length palette replacement; return (data, count)."""
    count = [0]
    pattern = re.compile(rb"#([0-9a-fA-F]{6})\b")

    def repl(m):
        themed = palette.get(m.group(1).decode().upper())
        if themed:
            count[0] += 1
            return themed.encode()
        return m.group(0)
    return pattern.sub(repl, data), count[0]


def _best_compress(raw, slot):
    """Smallest zlib stream for raw, or None when it cannot fit the slot."""
    best = None
    for strategy in (zlib.Z_DEFAULT_STRATEGY, zlib.Z_FILTERED,
                     zlib.Z_RLE, zlib.Z_HUFFMAN_ONLY):
        for mem_level in (9, 8):
            try:
                comp = zlib.compressobj(9, zlib.DEFLATED, zlib.MAX_WBITS,
                                        mem_level, strategy)
                out = comp.compress(raw) + comp.flush()
            except Exception:
                continue
            if best is None or len(out) < len(best):
                best = out
    if best is not None and len(best) <= slot:
        return best
    return None


def _qss_gradient(start, end, diagonal=True):
    x2, y2 = (1, 1) if diagonal else (0, 1)
    return ("background:qlineargradient(x1:0,y1:0,x2:%d,y2:%d,"
            "stop:0 %s,stop:1 %s)" % (x2, y2, start, end)).encode()


def _deepen_qss(raw, theme, palette, primary, level):
    """Restyle a QSS stylesheet beyond palette colors (1.2.0).

    level 3: gradient backgrounds/buttons/bars + shape + borders + fonts
    level 2: page/primary gradients + shape + borders + fonts
    level 1: shape + borders + fonts only
    level 0: palette recolor only (1.1.0 behavior)
    Only ever applied to decompressed Qt resources, whose raw length may
    change as long as the recompressed stream fits its slot. Plain-text
    styles elsewhere in the binary keep same-length palette replacement,
    so no binary offsets ever move. Returns (bytes, deep_replacements).
    """
    c = theme["colors"]
    scr = theme.get("screen") or sanitize_screen(None, theme)
    mod = raw
    deep = [0]
    primary_to = scr["primary_to"]
    if primary_to.lower() == primary.lower():
        primary_to = c["accent"]
    if level >= 2 and scr["background"] == "gradient":
        targets = [
            # page / home backgrounds -> diagonal theme gradient
            (rb"background-color\s*:\s*#(?:000000|1E1E1E|1F1F1F)\b",
             _qss_gradient(c["background"], scr["background_to"])),
            # primary (Print) button -> accent gradient
            (rb"background-color\s*:\s*#(?:438DFF|0092FF)\b",
             _qss_gradient(primary, primary_to)),
        ]
        if level >= 3:
            targets += [
                # bottom bar / cards
                (rb"background-color\s*:\s*#292929\b",
                 _qss_gradient(_mix(c["background"], c["surface"], 0.55),
                               scr["background_to"])),
                # panels / list rows / secondary buttons
                (rb"background-color\s*:\s*#(?:424242|4B4B4B)\b",
                 _qss_gradient(c["surface"],
                               _mix(c["surface"], c["background"], 0.45))),
            ]
        for pattern, repl in targets:
            mod, n = re.subn(pattern, repl.replace(b"\\", b"\\\\"),
                             mod, flags=re.I)
            deep[0] += n
    elif level >= 2:
        # Flat themes still get a gradient primary button.
        mod, n = re.subn(
            rb"background-color\s*:\s*#(?:438DFF|0092FF)\b",
            _qss_gradient(primary, primary_to).replace(
                b"\\", b"\\\\"), mod, flags=re.I)
        deep[0] += n
    if level >= 1:
        radius = scr["button_radius"]

        def radius_repl(m):
            deep[0] += 1
            orig = int(m.group(2))
            value = radius if orig > 0 else 0
            return m.group(1) + str(value).encode() + b"px"
        mod = re.sub(rb"(border(?:-(?:top|bottom)-(?:left|right))?-radius"
                     rb"\s*:\s*)(\d+)px", radius_repl, mod, flags=re.I)

        def border_repl(m):
            deep[0] += 1
            return (m.group(1) + str(scr["border_width"]).encode()
                    + b"px " + m.group(3))
        mod = re.sub(rb"(border(?:-(?:top|bottom|left|right))?\s*:\s*)"
                     rb"(\d+)px\s+(solid|dashed|dotted)",
                     border_repl, mod, flags=re.I)
        mod, n = re.subn(
            rb"(border(?:-(?:top|bottom|left|right))?\s*:\s*\d+px\s+"
            rb"(?:solid|dashed|dotted)\s+)"
            rb"#(?:333333|424242|4B4B4B|6F6F6F|808080)\b",
            rb"\g<1>" + scr["border_color"].encode(), mod, flags=re.I)
        deep[0] += n
        # Border colors that were plain grays become the theme border color.
        mod, n = re.subn(
            rb"(border(?:-(?:top|bottom|left|right))?-color\s*:\s*)"
            rb"#(?:333333|424242|4B4B4B|6F6F6F|808080)\b",
            rb"\g<1>" + scr["border_color"].encode(), mod, flags=re.I)
        deep[0] += n
        if scr["font_scale"] != 1.0:
            def font_repl(m):
                deep[0] += 1
                size = max(9, int(round(int(m.group(2))
                                        * scr["font_scale"])))
                return m.group(1) + str(size).encode() + b"px"
            mod = re.sub(rb"(font-size\s*:\s*)(\d+)px", font_repl, mod,
                         flags=re.I)
    mod, count = _recolor_bytes(mod, palette)
    return mod, count + deep[0]


def _trim_qss(mod):
    """Shrink QSS without changing rules: comments + whitespace."""
    trimmed = re.sub(rb"/\*.*?\*/", b"", mod, flags=re.S)
    trimmed = re.sub(rb"[ \t]+\r?\n", b"\n", trimmed)
    trimmed = re.sub(rb"\n\s*\n+", b"\n", trimmed)
    trimmed = re.sub(rb"\s*([{}:;,])\s*", rb"\1", trimmed)
    return trimmed


def _recolor_compressed_resources(data, palette, theme=None, primary=None):
    """Recolor zlib-compressed Qt resources (the .qss stylesheets).

    The main QSS files (CommonStyle.qss etc., which style e.g. the Print
    button) are embedded as compressed Qt resources:
    [4-byte BE total length][4-byte BE raw length][zlib stream], where the
    total length covers the raw-length field plus the stream. Each stream
    is decompressed, recolored, recompressed into the same slot (padded
    with zeros; QSS comments/whitespace are trimmed only if needed to fit)
    and verified by decompressing it again. Streams that do not match this
    exact structure (PNG image data, ...) are never touched.
    Returns (data, replacements, spans) where spans are the byte ranges of
    the compressed streams, so plain-text replacement can skip them.
    """
    data = bytearray(data)
    replacements = 0
    spans = []
    i = 8
    header_re = re.compile(rb"\x78[\x01\x5e\x9c\xda]")
    while i < len(data) - 2:
        match = header_re.search(data, i)
        if not match:
            break
        i = match.start()
        total, raw_size = struct.unpack(">II", bytes(data[i - 8:i]))
        slot = total - 4
        if slot <= 0 or i + slot > len(data) or raw_size <= 0 \
                or raw_size > 1000000:
            i += 1
            continue
        stream = bytes(data[i:i + slot])
        try:
            decomp = zlib.decompressobj()
            raw = decomp.decompress(stream)
        except Exception:
            i += 1
            continue
        if len(raw) != raw_size or not decomp.eof:
            i += 1
            continue
        spans.append((i, i + slot))
        i += slot
        # Deep styling (1.2.0) with graceful fallback: if the fully
        # restyled stylesheet cannot fit its compressed slot, drop
        # gradient targets step by step down to plain palette recolor.
        mod = comp = None
        count = 0
        levels = (3, 2, 1, 0) if theme is not None else (0,)
        for level in levels:
            if theme is not None:
                cand, cand_count = _deepen_qss(raw, theme, palette,
                                               primary, level)
            else:
                cand, cand_count = _recolor_bytes(raw, palette)
            if not cand_count:
                continue
            cand_comp = _best_compress(cand, slot)
            if cand_comp is None:
                trimmed = _trim_qss(cand)
                cand_comp = _best_compress(trimmed, slot)
                if cand_comp is not None:
                    cand = trimmed
            if cand_comp is not None:
                mod, comp, count = cand, cand_comp, cand_count
                break
        if comp is None:
            continue  # leave this stylesheet stock rather than corrupt it
        # Verify round-trip before writing anything.
        if zlib.decompress(comp) != mod:
            continue
        struct.pack_into(">I", data, i - slot - 4, len(mod))
        data[i - slot:i - slot + len(comp)] = comp
        for j in range(i - slot + len(comp), i):
            data[j] = 0
        replacements += count
    return bytes(data), replacements, spans


def _build_themed_binary(base_path, theme):
    """Write GK_DIR/K3SysUi.kobra-gui-themed; return (path, replacements)."""
    with open(base_path, "rb") as f:
        data = f.read()
    replacements = 0
    if theme is not None:
        palette, primary = screen_palette(theme)
        # Compressed QSS resources first, then plain-text colors everywhere
        # else (inline stylesheets and SVG icons), skipping the compressed
        # streams so their bytes are never mangled by text replacement.
        data, qss_replacements, spans = _recolor_compressed_resources(
            data, palette, theme, primary)
        pattern = re.compile(rb"#([0-9a-fA-F]{6})\b")
        plain = [0]

        def repl(m):
            for start, end in spans:
                if start <= m.start() < end:
                    return m.group(0)
            themed = palette.get(m.group(1).decode().upper())
            if themed:
                plain[0] += 1
                return themed.encode()
            return m.group(0)
        data = pattern.sub(repl, data)
        replacements = plain[0] + qss_replacements
        if replacements < 50:
            raise RuntimeError(
                "only %d palette colors found in K3SysUi, refusing to patch "
                "an unknown UI binary" % replacements)
    themed_path = os.path.join(GK_DIR, "K3SysUi.kobra-gui-themed")
    tmp_path = themed_path + ".tmp"
    with open(tmp_path, "wb") as f:
        f.write(data)
    os.chmod(tmp_path, 0o755)
    os.rename(tmp_path, themed_path)
    return themed_path, replacements



def _restart_k3sysui(themed_path, stock_md5):
    """Swap the themed binary in, restart K3SysUi, swap the stock file back.

    Same dance as Rinkhals start.sh: the running process keeps the themed
    inode after the stock file returns to its path, so the next boot still
    sees a pristine stock binary.
    """
    stock_path = os.path.join(GK_DIR, "K3SysUi")
    original_path = stock_path + ".original"
    old_pids = _pids_by_cmdline(None, exact_arg="K3SysUi")
    if not old_pids:
        raise RuntimeError("K3SysUi is not running")
    # Reuse the old process environment (QT_QPA_PLATFORM, LD_LIBRARY_PATH,
    # tslib, ...) so the new UI talks to the framebuffer exactly like before.
    env = dict(os.environ)
    try:
        with open("/proc/%d/environ" % old_pids[0], "rb") as f:
            for item in f.read().split(b"\0"):
                if b"=" in item:
                    k, v = item.split(b"=", 1)
                    env[k.decode("utf-8", "replace")] = \
                        v.decode("utf-8", "replace")
    except Exception:
        pass
    env["USE_MUTABLE_CONFIG"] = "1"
    rinkhals_ui_was_running = bool(_pids_by_cmdline("rinkhals-ui.py"))

    # Keep the stock binary as K3SysUi.original (hardlink: path never empty),
    # then put the themed binary at the stock path.
    try:
        os.remove(original_path)
    except Exception:
        pass
    try:
        os.link(stock_path, original_path)
    except Exception:
        shutil.copyfile(stock_path, original_path)
    os.rename(themed_path, stock_path)
    try:
        os.sync()
    except Exception:
        pass
    new_pid = None
    try:
        for pid in old_pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception:
                pass
        for _ in range(30):
            if not _pids_by_cmdline(None, exact_arg="K3SysUi"):
                break
            time.sleep(0.1)
        for pid in _pids_by_cmdline(None, exact_arg="K3SysUi"):
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
        log = open("/tmp/kobra-gui-K3SysUi.log", "ab")
        proc = subprocess.Popen(["./K3SysUi"], cwd=GK_DIR, env=env,
                                stdout=log, stderr=log,
                                stdin=subprocess.DEVNULL,
                             start_new_session=True)
        new_pid = proc.pid
        time.sleep(3)
        if proc.poll() is not None:
            raise RuntimeError("themed K3SysUi exited immediately (%s)"
                               % proc.returncode)
    finally:
        # Whatever happened, the stock file goes back to its path. The
        # running process (themed, or the one that failed) is unaffected.
        try:
            os.rename(original_path, stock_path)
        except Exception:
            pass
        try:
            os.sync()
        except Exception:
            pass
    if _md5(stock_path) != stock_md5:
        raise RuntimeError("stock K3SysUi was not restored correctly")
    # Restarting K3SysUi makes the Rinkhals UI exit (it monitors K3SysUi);
    # bring it back so Manage apps reappears with the new colors.
    if rinkhals_ui_was_running and os.path.exists(RINKHALS_UI_SH):
        time.sleep(1)
        try:
            # The Rinkhals UI needs QT_QPA_PLATFORM (screen size/rotation)
            # from the K3SysUi environment; without it ScreenInfo.get()
            # returns None and rinkhals-ui.py crashes on startup. Merge in
            # our own RINKHALS_* variables for its log path etc.
            ui_env = dict(env)
            for key, value in os.environ.items():
                if key.startswith("RINKHALS_") or key.startswith("KOBRA_"):
                    ui_env.setdefault(key, value)
            log = open("/tmp/kobra-gui-rinkhals-ui.log", "ab")
            subprocess.Popen(["sh", RINKHALS_UI_SH], stdout=log, stderr=log,
                             stdin=subprocess.DEVNULL, env=ui_env,
                             start_new_session=True)
        except Exception:
            pass
    return new_pid


def _boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except Exception:
        return None


def apply_screen_theme(theme, force=False):
    """Apply a theme to the touchscreen, or restore stock when theme is None.

    Returns a status dict. Safe to call repeatedly: unchanged themes are
    skipped, and applying is deferred while the printer is not in standby.
    """
    if os.environ.get("KOBRA_GUI_SCREEN_THEME") == "0":
        return {"ok": True, "skipped": "disabled by environment"}
    stock_path = os.path.join(GK_DIR, "K3SysUi")
    if not os.path.exists(stock_path):
        return {"ok": True, "skipped": "no K3SysUi (not on a Kobra printer)"}
    theme_id = theme["id"] if theme else "default"
    signature = hashlib.md5(json.dumps(
        {"id": theme_id, "version": VERSION,
         "colors": theme["colors"] if theme else None,
         "radius": theme.get("radius") if theme else None,
         "screen": theme.get("screen") if theme else None},
        sort_keys=True).encode()).hexdigest()
    state = load_json(SCREEN_STATE, {}) or {}
    if not force and state.get("signature") == signature \
            and state.get("applied"):
        # The themed K3SysUi only lives in memory: after a reboot (or any
        # K3SysUi restart) the stock UI is back even though the state file
        # says "applied". Only skip when the very process we started is
        # still running in the same boot.
        boot_id = _boot_id()
        if state.get("boot_id") == boot_id \
                and state.get("k3sysui_pid") in _pids_by_cmdline(
                    None, exact_arg="K3SysUi"):
            return {"ok": True, "skipped": "already applied",
                    "theme": theme_id}
    if theme is None and not force \
            and state.get("theme_id") in (None, "default"):
        # Stock colors selected and nothing themed by us: don't restart the
        # UI at every boot for default-theme users.
        return {"ok": True, "skipped": "stock theme, nothing to restore"}
    printer_state = _printer_state()
    if printer_state != "standby":
        return {"ok": False, "deferred": True, "theme": theme_id,
                "error": "printer state is %r, waiting for standby"
                         % printer_state}
    if not _pids_by_cmdline(None, exact_arg="K3SysUi"):
        return {"ok": False, "deferred": True, "theme": theme_id,
                "error": "K3SysUi is not running yet"}
    if not _screen_lock.acquire(False):
        return {"ok": False, "deferred": True, "error": "apply in progress"}
    try:
        patch_path = stock_path + ".patch"
        stock_md5 = _backup_screen_originals(stock_path, patch_path)
        # Base: Rinkhals-patched binary if present (keeps the Rinkhals menu
        # entry), otherwise the stock binary itself.
        base_path = patch_path if os.path.exists(patch_path) \
            and os.path.getsize(patch_path) == os.path.getsize(stock_path) \
            else stock_path
        _palette, primary = screen_palette(theme) if theme else (None, None)
        _patch_lvgl_ui(theme, primary)
        themed_path, replacements = _build_themed_binary(base_path, theme)
        new_pid = _restart_k3sysui(themed_path, stock_md5)
        save_json(SCREEN_STATE, {
            "theme_id": theme_id, "signature": signature, "applied": True,
            "stock_md5": stock_md5, "base": os.path.basename(base_path),
            "replacements": replacements, "k3sysui_pid": new_pid,
            "boot_id": _boot_id(),
            "applied_at": int(time.time()), "version": VERSION,
        })
        _screen_last_error[0] = None
        return {"ok": True, "theme": theme_id,
                "replacements": replacements, "pid": new_pid}
    except Exception as e:
        _screen_last_error[0] = str(e)
        # Best-effort rollback of the Rinkhals UI colors; K3SysUi itself is
        # protected by the swap-back in _restart_k3sysui / stock backup.
        try:
            _patch_lvgl_ui(None, None)
        except Exception:
            pass
        return {"ok": False, "theme": theme_id, "error": str(e)}
    finally:
        _screen_lock.release()


def screen_theme_status():
    state = load_json(SCREEN_STATE, {}) or {}
    settings = load_settings()
    return {
        "ok": True, "version": VERSION,
        "selected_theme": settings["theme"],
        "screen_theme_setting": settings["screen_theme"],
        "applied_theme": state.get("theme_id"),
        "applied_at": state.get("applied_at"),
        "replacements": state.get("replacements"),
        "stock_md5": state.get("stock_md5"),
        "last_error": _screen_last_error[0],
        "printer_state": _printer_state(),
    }


def desired_screen_theme():
    """Theme object for the touchscreen, or None for stock colors."""
    settings = load_settings()
    if settings["screen_theme"] == "off" or settings["theme"] == "default":
        return None
    return current_theme()


def screen_loop():
    """Keep the touchscreen in sync with the Manage apps theme choice.

    Runs at startup (re-applying after a reboot, which always boots the
    stock UI) and then polls, so changing the theme on the printer screen
    recolors the whole touchscreen within seconds. Deferred applies (print
    in progress) are retried until the printer is back in standby.
    """
    while True:
        try:
            result = apply_screen_theme(desired_screen_theme())
            if result.get("ok"):
                publish_report(current_theme())
        except Exception:
            pass
        time.sleep(10)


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

    def send_html(self, page):
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self.send_html(dashboard_page())
        elif path == "/settings":
            self.send_html(settings_page())
        elif path == "/status":
            self.send_json(get_status())
        elif path == "/themes":
            self.send_json(get_themes_index())
        elif path == "/theme":
            self.send_json(current_theme())
        elif path == "/screen-theme":
            self.send_json(screen_theme_status())
        else:
            self.send_json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length).decode("utf-8") if length else ""
            if "application/json" in (self.headers.get("Content-Type") or ""):
                data = json.loads(raw) if raw else {}
            else:
                data = dict((k, v[0]) for k, v in parse_qs(raw).items())
        except Exception as e:
            self.send_json({"ok": False, "error": str(e)}, 400)
            return
        if path == "/action":
            action = data.get("action")
            if action not in ACTIONS:
                self.send_json({"ok": False, "error": "unknown action"}, 400)
                return
            api_path, payload = ACTIONS[action]
            try:
                moonraker(api_path, payload)
                self.send_json({"ok": True, "action": action})
            except Exception as e:
                self.send_json({"ok": False, "error": str(e)})
        elif path == "/settings":
            try:
                result = {"ok": True}
                if data.get("themes_index_url") or data.get("themes_url"):
                    save_settings({"themes_url": data.get("themes_url")
                                   or data["themes_index_url"]})
                if data.get("theme_url"):
                    result["theme"] = apply_theme_url(data["theme_url"])
                self.send_json(result)
            except Exception as e:
                self.send_json({"ok": False, "error": str(e)})
        else:
            self.send_json({"ok": False, "error": "not found"}, 404)


if __name__ == "__main__":
    if "--restore-screen" in sys.argv:
        # Used by app.sh stop and for manual recovery over SSH:
        #   python kobra_gui.py --restore-screen
        print(json.dumps(apply_screen_theme(None, force=True)))
        sys.exit(0)
    if "--apply-screen" in sys.argv:
        print(json.dumps(apply_screen_theme(desired_screen_theme(),
                                            force=True)))
        sys.exit(0)
    # Publish the Manage apps status right away (cached/default theme, no
    # network wait), then keep it fresh in the background: the status used
    # to stay "-" until the first HTTP request hit the dashboard.
    try:
        cached = load_json(THEME_CACHE, None) or {}
        publish_report(sanitize_theme(cached.get("theme"))
                       if cached.get("theme") else dict(DEFAULT_THEME))
    except Exception:
        pass
    t = threading.Thread(target=report_loop)
    t.daemon = True
    t.start()
    # Touchscreen theme: apply at startup (a reboot boots the stock UI) and
    # follow Manage apps theme changes. Deferred while printing.
    t2 = threading.Thread(target=screen_loop)
    t2.daemon = True
    t2.start()
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
