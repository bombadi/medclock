# MedClock

Ein eigenständiger Medikamentenwecker mit Raspberry Pi Zero W, 2,8″ Adafruit PiTFT-Touchscreen und batteriegepuffertem RTC-Modul.

**Projektstatus:** Konzeption und Hardware-Inbetriebnahme. Die eigentliche Wecker-Applikation ist noch nicht implementiert.

## Ziel

MedClock soll sich wie ein dediziertes Embedded-Gerät verhalten: Strom anschliessen, Uhr anzeigen, Erinnerungen auslösen und die Einnahme per Touch bestätigen.

- Betrieb ohne Desktop-Umgebung, Window Manager oder Browser
- Offline-Betrieb ohne WLAN oder Internet nach der Einrichtung
- Lokale Konfiguration der Erinnerungszeiten am Touchscreen
- Automatischer Start und Neustart der Applikation
- Beibehalten der Einstellungen und des Einnahmeprotokolls nach einem Neustart

## Hardware

| Komponente | Beschreibung |
| --- | --- |
| Raspberry Pi Zero W | Erste Generation, ARMv6, 512 MB RAM |
| Adafruit PiTFT 2,8″ | Touchscreen, 320 × 240 Pixel im Querformat |
| RTC-Modul | I²C-Echtzeituhr mit Pufferbatterie; genauer Typ noch zu bestimmen |
| Buzzer oder Lautsprecher | Akustische Erinnerung; passende Ansteuerung noch festzulegen |
| microSD-Karte | Raspberry Pi OS und Applikation |
| 5-V-USB-Netzteil | Dauerhafte Stromversorgung |
| Gehäuse | Optional: eigenes 3D-gedrucktes Gehäuse |
| USV | Optional: Betrieb auch bei einem Stromausfall |

### Display-Variante identifizieren

Diese Anleitung geht von einem Adafruit **PiTFT für den Raspberry Pi mit GPIO-Steckverbinder** aus, nicht von einem separaten TFT-Breakout.

| Modell | Adafruit Product ID | Installer-Option |
| --- | --- | --- |
| PiTFT 2,8″ resistiv | 1601 | `28r` |
| PiTFT 2,8″ kapazitiv | 1983 | `28c` |

Bitte die tatsächliche Ausführung anhand der Beschriftung oder Produktnummer bestätigen. Resistive Touchscreens reagieren auf Druck, kapazitive auf Fingerberührungen.

## Architektur

```mermaid
flowchart TD
    A["MedClock – Python und Pygame"] --> B["Displayausgabe – SDL / Framebuffer"]
    A --> C["Touch-Eingabe – Linux evdev"]
    A --> D["Alarmsteuerung und lokale Daten"]
    B --> E["Raspberry Pi OS Lite (32 Bit)"]
    C --> E
    D --> E
    E --> F["PiTFT – SPI"]
    E --> G["RTC – I²C"]
    E --> H["Buzzer – GPIO"]
```

### Software-Stack (geplant)

- Raspberry Pi OS Lite, 32 Bit (kein grafischer Desktop)
- Python 3 für die Applikationslogik
- Pygame für die grafische Oberfläche
- Linux-Displaytreiber und ggf. direkte Framebuffer-Ausgabe
- Linux Input / evdev für Touch-Ereignisse
- GPIO Zero oder passende GPIO-Bibliothek für den Alarm
- Systemzeit über batteriegepufferte RTC
- Lokale Datenspeicherung (SQLite als Vorschlag)
- systemd für Autostart und automatischen Neustart

CircuitPython/Blinka ist nicht erforderlich; entsprechende Bibliotheken können bei Bedarf ergänzt werden.

## Installation – Phase 1: Display und Touchscreen

### 1. Raspberry Pi OS vorbereiten

Im Raspberry Pi Imager:

- Gerät: Raspberry Pi Zero W
- Betriebssystem: **Raspberry Pi OS Lite (32-bit)**
- Hostname: `mediwecker`
- Eigenen Benutzer und Passwort bzw. SSH-Schlüssel konfigurieren
- SSH aktivieren
- WLAN vorerst konfigurieren
- Zeitzone: `Europe/Zurich`

Bei ausgeschaltetem Raspberry Pi das Display korrekt ausgerichtet auf den GPIO-Steckverbinder stecken. Danach die microSD-Karte einsetzen und den Pi einschalten.

Mit dem zuvor eingerichteten Benutzer verbinden:

```bash
ssh <benutzer>@mediwecker.local
```

Falls der Hostname nicht auflösbar ist, die IP-Adresse des Raspberry Pi verwenden.

### 2. Betriebssystem prüfen

```bash
cat /etc/os-release
uname -m
```

Die konkrete OS-Version und die Displaytreiber-Kompatibilität sind noch auf der Zielhardware zu prüfen.

### 3. Abhängigkeiten installieren

Für die Erstinstallation benötigt der Pi Internetzugang.

```bash
sudo apt update
sudo apt install -y git python3-pip python3-venv
```

### 4. Virtuelle Python-Umgebung erstellen

Bei Raspberry Pi OS Bookworm und neuer sollen Python-Pakete in einer virtuellen Umgebung installiert werden.

```bash
cd ~
python3 -m venv env --system-site-packages
source env/bin/activate
```

### 5. Offiziellen Adafruit-Installer herunterladen

```bash
pip install --upgrade adafruit-python-shell click Flask-SQLAlchemy

git clone https://github.com/adafruit/Raspberry-Pi-Installer-Scripts.git
cd Raspberry-Pi-Installer-Scripts
```

### 6. Display im Console-Modus installieren

Nur den Befehl für die tatsächlich vorhandene Display-Variante ausführen.

**Resistiv (28r):**

```bash
sudo -E env PATH="$PATH" python3 adafruit-pitft.py --display=28r --rotation=270 --install-type=console
```

**Kapazitiv (28c):**

```bash
sudo -E env PATH="$PATH" python3 adafruit-pitft.py --display=28c --rotation=270 --install-type=console
```

Die Rotation von 270° ist ein Startwert für das Querformat. Je nach Gehäuseausrichtung ist 90° die alternative Option.

Der Console-Modus ist für Raspberry Pi OS Lite vorgesehen. Es wird keine Desktop-Umgebung installiert. Die HDMI-Ausgabe kann dabei deaktiviert bzw. schwarz bleiben; SSH dient weiterhin als Wartungszugang.

Falls der Installer einen Neustart anbietet, akzeptieren. Andernfalls:

```bash
sudo reboot
```

### 7. Display prüfen

Nach einem erfolgreichen Neustart sollte die Linux-Konsole auf dem TFT erscheinen.

Via SSH:

```bash
ls -l /dev/fb*
cat /proc/fb
ls -l /dev/dri/ 2>/dev/null
```

Nicht voraussetzen, dass das Display immer `/dev/fb1` verwendet. Die Zuordnung hängt von Treiber und OS-Version ab.

### 8. Touchscreen prüfen

```bash
sudo apt install -y evtest
sudo evtest
```

Das passende Touchscreen-Gerät auswählen und mehrere Ecken des Displays berühren. Erwartet werden Eingabeereignisse und Koordinaten. Falls Achsen vertauscht oder invertiert sind, wird die Touch-Transformation im nächsten Schritt korrigiert. Test mit `Ctrl+C` beenden.

### 9. Vorbereitung für den Grafiktest

```bash
sudo apt install -y python3-pygame python3-evdev
```

Der nächste Entwicklungsschritt ist ein einfacher 320 × 240 Pixel Grafiktest mit Python und Pygame, zunächst ohne Weckerlogik. Abhängig von den Treibern wird die Anzeige entweder direkt über SDL oder über eine Framebuffer-Anbindung realisiert. Touch-Koordinaten werden im selben Test überprüft.

## Phase 2: RTC (geplant)

Den konkreten RTC-Chip und seine Belegung zuerst identifizieren. Bei einem I²C-Modul müssen Versorgungsspannung, Logikpegel, Pull-ups und mögliche Konflikte mit dem PiTFT geprüft werden.

Für die unterstützten RTC-Chips kann Linux über ein passendes Device-Tree-Overlay die Systemzeit beim Start übernehmen. Typische Varianten sind DS3231, DS1307 oder PCF8523.

Ziel:

- Uhrzeit ohne Netzverbindung verfügbar
- Pufferbatterie erhält die RTC-Zeit bei ausgeschaltetem Pi
- Einstellung von Uhrzeit und Datum am Touchscreen möglich
- Zeitzone und Sommer-/Winterzeit berücksichtigen

## Phase 3: Minimal Viable Product (MVP)

### Oberfläche

| Ansicht | Inhalt |
| --- | --- |
| Uhr | Grosse Uhrzeit, Datum, nächste Erinnerung |
| Aktiver Alarm | Erinnerung, „Eingenommen“, „Später erinnern“ |
| Tagesübersicht | Geplante, bestätigte und verpasste Erinnerungen |
| Einstellungen | Alarmzeit, Wochentage, Uhrzeit und weitere Geräteoptionen |

Designziel: klare, kontrastreiche Oberfläche mit grossen Touch-Zielen, gut lesbaren Schriften und maximal 320 × 240 Pixel im Querformat.

### Funktionsumfang

- [ ] Mehrere tägliche Erinnerungen und wählbare Wochentage
- [ ] Akustische und visuelle Alarmierung
- [ ] Bestätigung der Erinnerung per Touch
- [ ] Schlummerfunktion und wiederholte Erinnerungen
- [ ] Lokale Speicherung von Einstellungen und Bestätigungen
- [ ] Anzeige verpasster Erinnerungen
- [ ] Helligkeit und optionaler Nachtmodus
- [ ] Autostart und automatischer Neustart über systemd
- [ ] Offline-Betrieb nach Abschluss der Einrichtung

Erfasste Bestätigungen sind Benutzerangaben und kein Nachweis der tatsächlichen Medikamenteneinnahme.

## Entwicklung und Validierung

- [ ] Raspberry Pi OS Lite und SSH einrichten
- [ ] Displaymodell und RTC-Typ bestimmen
- [ ] PiTFT-Treiber installieren und Konsolenausgabe testen
- [ ] Touchscreen testen und kalibrieren
- [ ] Pygame-Grafiktest erfolgreich ausführen
- [ ] RTC integrieren und Offline-Uhrzeit nach vollständigem Stromverlust prüfen
- [ ] Akustischen Alarm testen
- [ ] MVP implementieren
- [ ] Neustart, Stromausfall, verpasste Alarme und Zeitumstellungen testen
- [ ] Offline Betrieb verifizieren und WLAN bei Bedarf deaktivieren
- [ ] Optional Read-only-Root-Dateisystem mit separatem beschreibbarem Datenbereich evaluieren
- [ ] Gehäuse entwerfen und drucken

WLAN bleibt während der Entwicklung aktiv. Es kann erst nach erfolgreichen Tests abgeschaltet werden. Updates und Wartung können später über einen bewusst wieder aktivierten Wartungszugang erfolgen. Ein Webinterface ist nicht Teil des Offline-MVP.

## Zuverlässigkeit

MedClock ist ein DIY-Erinnerungsgerät in Entwicklung und kein validiertes Medizinprodukt. Bis zur zuverlässigen Erprobung muss eine unabhängige Erinnerung bestehen bleiben.

Die RTC-Batterie versorgt lediglich die Echtzeituhr, nicht den Raspberry Pi oder den Alarm. Bei einem Stromausfall kann der Wecker ohne eigene Notstromversorgung keine Erinnerung auslösen. Beim Neustart müssen verpasste Erinnerungen sichtbar gemacht werden. Uhrzeit, RTC-Fehler, ungültige Konfigurationen und Speicherfehler dürfen nicht unbemerkt zu stillen Ausfällen führen.

## Referenzen

- [Adafruit PiTFT 2,8″ – resistiver Touchscreen](https://learn.adafruit.com/adafruit-pitft-28-inch-resistive-touchscreen-display-raspberry-pi)
- [Adafruit PiTFT 2,8″ – kapazitiver Touchscreen](https://learn.adafruit.com/adafruit-2-8-pitft-capacitive-touch)
- [Adafruit Raspberry Pi Installer Scripts](https://github.com/adafruit/Raspberry-Pi-Installer-Scripts)
- [Adafruit – Adding a Real Time Clock to Raspberry Pi](https://learn.adafruit.com/adding-a-real-time-clock-to-raspberry-pi)
- [Pygame-Dokumentation](https://www.pygame.org/docs/)

