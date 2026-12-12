# Kobra Tools

Jeden pakiet `.swu` z siedmioma lekkimi aplikacjami Rinkhals dla drukarek
Anycubic Kobra (2 Pro / 3 / 3 V2, S1, 3 Max). Wszystkie aplikacje instalują
się naraz i są od razu włączone.

## Aplikacje w pakiecie (included apps)

| Aplikacja | Port | Co robi | Jak używać |
|---|---|---|---|
| **Kobra Sleep** | 7130 | Usypianie i budzenie drukarki przez IP | Strona `http://IP-DRUKARKI:7130/`, komendy `POST /sleep_off` i `POST /wake_on` |
| **STL AutoPrint** | 7131 | Wykrywa pliki `.stl` na drukarce i USB, sama generuje `.gcode` prostym slicerem | Ustawienia i pole **end g-code** na `http://IP-DRUKARKI:7131/` |
| **Kobra Panel** | 7132 | Status i sterowanie: temperatury, stan i postęp druku, sloty ACE Pro | Przyciski Pauza / Wznów / Anuluj / Wyłącz grzałki na `http://IP-DRUKARKI:7132/` |
| **Kobra Files** | 7133 | Lista plików G-code/STL na drukarce i pendrive'ie USB | Pobieranie, usuwanie i upload plików na `http://IP-DRUKARKI:7133/` |
| **Kobra Temps** | 7134 | Temperatury dyszy i stołu na żywo z wykresem | Nagrzewanie PLA/PETG i chłodzenie na `http://IP-DRUKARKI:7134/` |
| **Kobra ACE** | 7135 | Status slotów ACE Pro: materiał, kolor, aktywny filament | Podgląd na `http://IP-DRUKARKI:7135/` |
| **Kobra Notify** | 7136 | Melodia M300 po zakończeniu druku | Włącz/wyłącz i edycja melodii na `http://IP-DRUKARKI:7136/` |

Wszystkie aplikacje to czysty Python bez zależności, komunikują się
z Moonrakerem lokalnie na drukarce (127.0.0.1:7125).

## Instalacja

1. Pobierz plik `.swu` dla swojego modelu z Release:
   - `app-kobra-tools-k2p-k3.swu` — Kobra 2 Pro / 3 / 3 V2
   - `app-kobra-tools-ks1.swu` — Kobra S1
   - `app-kobra-tools-k3m.swu` — Kobra 3 Max
2. Skopiuj go na pendrive FAT32 jako `aGVscF9zb3Nf/update.swu`.
3. Włóż pendrive do włączonej drukarki z Rinkhals i poczekaj na piknięcie.
4. Zrestartuj drukarkę — wszystkie 7 aplikacji jest już włączonych
   (instalator tworzy pliki `.enabled`).

Wymagany jest zainstalowany Rinkhals. Aplikacje można potem wyłączać
pojedynczo w **Manage apps** na ekranie drukarki.

## Uwagi

- Kobra Sleep to sen, a nie wyłączenie zasilania: drukarka wyłączona
  przełącznikiem nie ma sieci i nie obudzi się przez IP.
- STL AutoPrint używa prostego slicera (bez podpór, jeden obrys,
  wypełnienie liniowe) — do prostych modeli; do reszty Anycubic Slicer Next.
- Strony aplikacji są dostępne dla urządzeń w tej samej sieci Wi-Fi
  albo w Tailscale; nie wystawiaj ich do internetu.
