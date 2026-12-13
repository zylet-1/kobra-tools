# Kobra Tools

One `.swu` package with eight lightweight Rinkhals apps for Anycubic Kobra
printers (2 Pro / 3 / 3 V2, S1, 3 Max). All apps install at once and are
enabled right away.

## Included apps

| App | Port | What it does | How to use |
|---|---|---|---|
| **Kobra Sleep 1.2.0** | 7130 | Put the printer to sleep and wake it over IP, preview and touch its touchscreen (Remote display VNC 5900) | Page `http://PRINTER-IP:7130/`, commands `POST /sleep_off` and `POST /wake_on` |
| **STL AutoPrint** | 7131 | Detects `.stl` files on the printer and USB, generates `.gcode` itself with a simple slicer | Settings and **end g-code** field at `http://PRINTER-IP:7131/` |
| **Kobra Panel** | 7132 | Status and control: temperatures, print state and progress, ACE Pro slots | Pause / Resume / Cancel / Heaters off buttons at `http://PRINTER-IP:7132/` |
| **Kobra Files** | 7133 | List of G-code/STL files on the printer and USB flash drive | Download, delete and upload files at `http://PRINTER-IP:7133/` |
| **Kobra Temps** | 7134 | Live nozzle and bed temperatures with a chart | PLA/PETG heating and cooldown at `http://PRINTER-IP:7134/` |
| **Kobra ACE** | 7135 | ACE Pro slot status: material, color, active filament | View at `http://PRINTER-IP:7135/` |
| **Kobra Notify** | 7136 | M300 melody after a print finishes | Enable/disable and melody editing at `http://PRINTER-IP:7136/` |
| **Kobra GUI 1.2.0** | 7137 | Deep themes restyle the whole touchscreen: gradient backgrounds, buttons and borders (home, menus, settings) plus a web dashboard | Pick a theme in **Manage apps > Kobra GUI** settings; choose `default` for stock colors |

All apps are pure Python with no dependencies and talk to Moonraker
locally on the printer (127.0.0.1:7125).

## Installation

1. Download the `.swu` file for your model from the Release:
   - `app-kobra-tools-k2p-k3.swu` — Kobra 2 Pro / 3 / 3 V2
   - `app-kobra-tools-ks1.swu` — Kobra S1
   - `app-kobra-tools-k3m.swu` — Kobra 3 Max
2. Copy it to a FAT32 flash drive as `aGVscF9zb3Nf/update.swu`.
3. Insert the flash drive into the powered-on printer with Rinkhals and
   wait for the beep.
4. Restart the printer — all 8 apps are already enabled
   (the installer creates `.enabled` files).

An installed Rinkhals is required. Apps can later be disabled
individually in **Manage apps** on the printer screen.

## Notes

- Kobra Sleep is sleep, not power-off: a printer switched off at the
  power switch has no network and will not wake up over IP.
- STL AutoPrint uses a simple slicer (no supports, a single perimeter,
  linear infill) — for simple models; for the rest, Anycubic Slicer Next.
- The app pages are available to devices on the same Wi-Fi network
  or in Tailscale; do not expose them to the internet.
