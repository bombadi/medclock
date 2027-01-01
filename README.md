# MedClock

Ein eigenständiger Medikamentenwecker mit Raspberry Pi Zero W, 2,8″ Adafruit PiTFT-Touchscreen und optionaler DS3231-Hardwareuhr mit WLAN-basierter Zeitsynchronisation (NTP).

**Projektstatus:** V0.8 – optionale DS3231, lokale Erinnerungen vor WLAN, nachgelagerte Web-/VPS-Dienste. Alle bisherigen Funktionen bleiben erhalten. Hardware-Watchdog unverändert; Kaltstart- und Hardwaretests auf dem Pi ausstehend.

**V0.8-Update:** [RTC und schnellerer Start](#v08--rtc-und-schnellerer-start). **Aktuelle Installation:** siehe [V0.4 – Betriebssicherheit](#v04--betriebssicherheit). **Update bei bereits eingerichteten Diensten:** siehe [V0.7.1 – Taster und Menü](#v071--taster-und-menü) und bei noch nicht installiertem Backup [V0.7 – automatische Backups](#v07--automatische-backups). Optional: [Monitor einrichten und Dashboard aktivieren](monitor/README.md).

## Ziel

MedClock soll sich wie ein dediziertes Embedded-Gerät verhalten: Strom anschliessen, Uhr anzeigen, Erinnerungen auslösen und die Einnahme per Touch bestätigen.

- Betrieb ohne Desktop-Umgebung, Window Manager oder Browser
- Optionale DS3231 als lokale Zeitquelle; WLAN und NTP nach dem Displaystart
- Einfache Medikamentenplanung mit Namen und Erinnerungszeiten über ein intuitives Webinterface am Laptop im lokalen WLAN
- Bedienung am Gerät auf Uhr, Erinnerung und Bestätigung konzentrieren; eine Hardwaretaste blendet temporär die WLAN-IP ein
- Automatischer Start und Neustart der Applikation
- Beibehalten der Einstellungen und des Einnahmeprotokolls nach einem Neustart

## Hardware

| Komponente | Beschreibung |
| --- | --- |
| Raspberry Pi Zero W | Erste Generation, ARMv6, 512 MB RAM |
| Adafruit PiTFT 2,8″ | Touchscreen, 320 × 240 Pixel im Querformat |
| WLAN / NTP | DS3231 optional; NTP gleicht die Uhrzeit im Hintergrund ab |
| USB-Lautsprecher | Erkannt und mit ALSA erfolgreich getestet (`USB Audio Device`, Karte-ID `Device`) |
| microSD-Karte | Raspberry Pi OS und Applikation |
| 5-V-USB-Netzteil | Dauerhafte Stromversorgung |
| Gehäuse | Optional: eigenes 3D-gedrucktes Gehäuse |
| Stromversorgung | Ausschliesslich Netzbetrieb; keine Batterie oder USV geplant |

### Display-Variante identifizieren

Diese Anleitung geht von einem Adafruit **PiTFT für den Raspberry Pi mit GPIO-Steckverbinder** aus, nicht von einem separaten TFT-Breakout.

| Modell | Adafruit Product ID | Installer-Option |
| --- | --- | --- |
| PiTFT 2,8″ resistiv | 1601 | `28r` |
| PiTFT 2,8″ kapazitiv | 1983 | `28c` |

Auf der Zielhardware wurde das kapazitive Touch-Eingabegerät EP0110M09 erkannt, entsprechend der kapazitiven PiTFT-Variante (`28c`).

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
    E --> G["WLAN – NTP-Zeitsynchronisation"]
    E --> H["USB-Audio – ALSA"]
```

### Software-Stack (geplant)

- Raspberry Pi OS Lite, 32 Bit (kein grafischer Desktop)
- Python 3 für die Applikationslogik
- Pygame für die grafische Oberfläche
- Linux-Displaytreiber und ggf. direkte Framebuffer-Ausgabe
- Linux Input / evdev für Touch-Ereignisse
- USB-Audio über ALSA für akustische Erinnerungen; programmatische Alarmton-Steuerung noch zu implementieren
- Systemzeit über NTP (systemd-timesyncd); WLAN über NetworkManager
- Lokale Datenspeicherung (SQLite als Vorschlag)
- Leichtgewichtiges lokales Webinterface (Flask und Waitress) für Medikamentennamen und Erinnerungszeiten; ausdrücklich ohne Passwort, mit direkter Subnetzbeschränkung und CSRF-Schutz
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

Die konkrete OS-Version ist noch zu dokumentieren. Der Displaytreiber `fb_ili9340` wurde erkannt.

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

### Trixie-Paketproblem: tslib

Falls der Installer `E: Unable to locate package tslib` meldet, versuche die verfügbaren Bibliotheken zu installieren:

```bash
sudo apt update
sudo apt install -y libts-dev libts-bin
```

Der Installer kann danach erneut gestartet werden. Die Meldung ist nicht zwingend fatal, wenn der Fallback auf `libts-dev` erfolgreich ist.

### 7. Display prüfen

Nach einem erfolgreichen Neustart sollte die Linux-Konsole auf dem TFT erscheinen.

Via SSH:

```bash
ls -l /dev/fb*
cat /proc/fb
ls -l /dev/dri/ 2>/dev/null
```

Nicht voraussetzen, dass das Display immer `/dev/fb1` verwendet. Die Zuordnung hängt von Treiber und OS-Version ab.

**Auf der Zielhardware ermittelt:**

- Framebuffer: `/dev/fb1`, Treiber `fb_ili9340`
- Auflösung: 320 × 240 Pixel
- Farbtiefe: 16 Bit, RGB565 (`rgba 5/11,6/5,5/0,0/0`)
- Touch-Eingabegerät: `/dev/input/event0`, `1-0038 EP0110M09` (Gerätenummer kann sich ändern)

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

Der erste Grafiktest befindet sich in [`display_test.py`](display_test.py). Er rendert eine Pygame-Software-Surface in RGB565 direkt auf den Framebuffer. Er setzt weder X11 noch Wayland noch einen SDL-Videotreiber voraus. Er zeigt eine laufende Uhr, drei RGB-Farbbalken und vier Orientierungsmarkierungen. Touch-Koordinaten werden zusätzlich mit [`touch_test.py`](touch_test.py) überprüft.

```bash
# Wenn noch nicht vorhanden:
sudo apt install -y git python3-pygame fbset

git clone https://github.com/bombadi/medclock.git
cd medclock
sudo /usr/bin/python3 display_test.py
```

Bei einem bestehenden Checkout statt `git clone` einfach `git pull` ausführen. Der Test endet standardmässig nach 30 Sekunden (oder per Ctrl+C). Mit `--seconds 0` läuft er bis zum Abbruch.

Das Programm ist erst ein visueller Hardwaretest, keine Alarm-Applikation. Der Anwender hat die erfolgreiche Darstellung inklusive Eckmarkierungen auf der Zielhardware bestätigt. Die Touch-Events wurden inzwischen ebenfalls mit `evtest` empfangen. Die grafische Touch-Zuordnung wurde mit dem folgenden Test auf dem Zielgerät erfolgreich bestätigt.

### 10. Interaktiver Touch-Test

Die empfangenen Rohdaten liegen im Hochformat (ungefähr X=0…239, Y=0…319). Für die aktuell eingestellte Displayrotation werden die Achsen getauscht und die horizontale Richtung invertiert. Bei diesen nominellen Bereichen entspricht das `screen_x = 319 - raw_y`, `screen_y = raw_x`. Das Testprogramm skaliert die Achsen anhand der vom Linux-Eingabegerät gemeldeten Minimal-/Maximalwerte.

```bash
cd ~/medclock
git pull
sudo apt install -y python3-evdev
sudo /usr/bin/python3 touch_test.py
```

Auf dem Display nacheinander die vier Eckfelder (OL, OR, UL, UR) und MITTE berühren. Ein Treffer färbt das Feld grün, zeigt die aktuellen Roh- und Displaykoordinaten und schreibt den Treffer ins Terminal. Der Test endet mit Ctrl+C. Die EP0110M09-Schnittstelle wird automatisch gesucht; alternativ kann das Gerät mit `--input /dev/input/event0` ausgewählt werden.

Die Transformation wurde mit den gemeldeten Rohwerten rechnerisch sowie auf dem Pi durch den Anwender praktisch bestätigt. Der interaktive Touch-Test funktioniert einwandfrei.

## V0.1: Seniorenfreundlicher GUI-Prototyp (historisch)

MedClock verwendet anschliessend an die bestätigten Hardwaretests eine bewusst minimalistische Oberfläche: sehr grosse Uhrzeit, hoher Kontrast, grossflächige Buttons und wenige Bedienelemente. Die Buttons reagieren erst, wenn der Finger auf dem gewählten Feld losgelassen wird; ein Verlassen des Feldes vor dem Loslassen bricht die Aktion ab.

| Datei | Funktion |
| --- | --- |
| `medclock.py` | Hauptprogramm, Touch-Controller, Zeitstatus und direkter Framebuffer |
| `medclock_ui.py` | Grafische Oberfläche (Pygame-Software-Surfaces in RGB565) |
| `medclock_state.py` | Navigation und Touch-Ziele |
| `display_test.py`, `touch_test.py` | Hardwaretests und vorläufig wiederverwendete Hardware-Helfer |

```bash
cd ~/medclock
git pull
sudo apt install -y python3-pygame python3-evdev
/usr/bin/python3 medclock.py
```

Die Hauptansicht zeigt die Uhrzeit, das Datum (bei bestätigter Zeitbasis) und den Status „Keine Erinnerung eingerichtet“. Im Menü können über **Testalarm** die Alarmansicht und die beiden Test-Aktionen getestet werden. Unter **Zeitstatus** kann geprüft werden, ob seit dem Start eine gültige Internetzeit bestätigt wurde. Das Programm läuft bis Ctrl+C.

**Historischer Stand V0.1:** Der ursprüngliche Prototyp plante keine echten Erinnerungen und hatte keinen Ton. Seit V0.2 gibt es eine experimentelle Alarmplanung; siehe den folgenden Abschnitt. Der Menüpunkt Testalarm bleibt ein expliziter Test ohne Einnahmeprotokoll.

Optional können Vorschau-PNGs auf einem System mit Pygame erstellt werden:

```bash
/usr/bin/python3 medclock.py --preview-dir previews
```

Python-Syntax, Navigationslogik, Touch-Flächengrössen und simulierte Touch-Release-/Abbruchereignisse wurden geprüft. Die neue Oberfläche ist noch auf dem Raspberry Pi zu verifizieren.

### Hardwaretaste: WLAN-IP anzeigen

Einer der vier PiTFT-Taster zeigt die aktuelle lokale IPv4-Adresse des MedClock an. Die Ansicht endet automatisch nach zehn Sekunden (monotone Zeitbasis) oder sofort nach erneutem Drücken des Tasters; in beiden Fällen wird die Uhr angezeigt. Ein Alarm- oder Bestätigungsbildschirm wird nicht durch die IP-Ansicht unterbrochen.

Standardmässig wird BCM GPIO 22 verwendet (Eingang mit Pull-up und Entprellung). Die tatsächliche Tasterposition hängt von der PiTFT-Revision ab und muss auf dem Gerät bestätigt werden.

```bash
cd ~/medclock
git pull
sudo apt install -y python3-gpiozero python3-lgpio
/usr/bin/python3 medclock.py
```

Bei abweichender Tasterbelegung z.B. `/usr/bin/python3 medclock.py --ip-button 23` ausführen. `--no-ip-button` deaktiviert die Hardwaretaste. Standardinterface für die IP-Abfrage ist `wlan0`, alternativ `--network-interface <interface>`.

Die IP wird lokal ermittelt; bei fehlender WLAN-IP wird dies angezeigt. Das Webinterface ist seit V0.2 über die angezeigte WLAN-IP mit Port 8080 erreichbar, sofern der Webserver läuft. Programmsyntax, IP-Abfrage (simuliert), GPIO-Event-Verarbeitung, Zehn-Sekunden-Timer, manuelles Schliessen und Alarm-Priorität wurden geprüft; der physische Taster wurde auf dem Pi erfolgreich bestätigt.

## Phase 2: WLAN und NTP (geplant)

Die DS3231 ist seit V0.8 optional. Ohne eingerichtete RTC benötigt MedClock weiterhin eine beim aktuellen Boot bestätigte NTP-Zeit.

```bash
sudo timedatectl set-timezone Europe/Zurich
sudo timedatectl set-ntp true
timedatectl status
```

Zielzustand: `System clock synchronized: yes` und `NTP service: active`.

- Automatische Verbindung mit dem gespeicherten WLAN
- WLAN-Auswahl und Bildschirmtastatur bei fehlender WLAN-Verbindung über Taster 3 (3 Sekunden halten, ab V0.7.1); keine WPS-Auswahl und kein zusätzlicher Freigabedialog
- Alternative: manuelle WLAN-Konfiguration
- Der Pi Zero W benötigt ein 2,4-GHz-Netz
- Alarmsteuerung erst bei gültiger Uhrzeit freigeben
- Nach vorübergehendem WLAN-Verlust läuft die Systemuhr weiter; nach Neustart ohne gültige Uhrzeit muss eine deutliche Warnung angezeigt werden.
- Zeitzone und Sommer-/Winterzeit berücksichtigen

## USB-Audio – Hardwaretest (bestätigt)

Der USB-Lautsprecher ist als `USB Audio Device` mit ALSA-Karte-ID `Device` erkannt. Der Tontest auf dem Zielgerät wurde bestätigt.

```bash
sudo apt install -y alsa-utils
aplay -l
speaker-test -D plughw:CARD=Device,DEV=0 -c 2 -t sine -f 440 -l 1
alsamixer -c 0
```

Für den späteren Alarm sollte die Applikation das USB-Audiogerät über seine Karte-ID ansprechen (nicht ausschliesslich über eine wechselnde Kartennummer). Der integrierte Alarmton mit Start, Stopp, Wiederholung und Lautstärke ist seit V0.3 implementiert.

## V0.4.5 – Tagesgültigkeit, Kalender und Netzwerkstatus

### Alarmregeln

- Jede Uhrzeit pro Kalendertag ergibt **ein Ereignis**, auch wenn mehrere Medikamente zur selben Zeit geplant sind.
- Ein unbeantworteter Alarm gilt nach 15 Minuten ab Fälligkeit als verpasst. „Später“ verschiebt den nächsten Alarmversuch um fünf Minuten; der neue Versuch endet nach weiteren 15 Minuten ohne Bestätigung, spätestens bei Mitternacht. Unterschiedliche gleichzeitig offene Gruppen werden nacheinander behandelt. Die Uhr zeigt die Anzahl **heute** verpasster Gruppen, und Antippen öffnet die neueste.
- Bei einer bestätigten Einnahme mindestens 15 Minuten nach der ursprünglichen Sollzeit wird diese als verspätet gekennzeichnet (auch bei Schlummern). Statuserfassung ist eine Benutzerangabe, keine Anweisung, Medikamente nachzuholen.
- Mitternacht (Europe/Zurich) ist eine harte Grenze: offene/verpasste Termine früherer Kalendertage können weder klingeln noch nachträglich bestätigt werden. Sie bleiben als Historie erhalten; keine aufgestauten Bestätigungsdialoge nach Urlaub oder mehrtägiger Abwesenheit. Nach einem Neustart werden nur heute noch gültige Alarme wieder aufgenommen; alte Daten werden wie bisher maximal 30 zurückliegende Tage rekonstruiert, soweit die unveränderte Konfiguration bekannt ist.

### Kalender

**Am TFT:** Menü → Verlauf öffnet einen touchfreundlichen Wochenkalender mit sieben grossen Tagesflächen und Vor-/Zurück-Navigation. Antippen führt in die Tagesübersicht. Jede Uhrzeit ist eine Zeile mit zusammengehörenden Medikamentennamen, nicht ein eigener Eintrag pro Medikament. Bei längeren Listen wird innerhalb derselben Tagesübersicht gescrollt; Antippen einer Gruppe zeigt alle Namen in einer gemeinsamen Detailansicht (bei Bedarf innerhalb der Gruppe scrollen). Heute verpasste Gruppen öffnen die reguläre Bestätigungsansicht, ältere Gruppen sind nur lesbar.

**Im Webinterface:** Monatskalender, Monatsnavigation und anklickbare Tagesübersicht mit allen Gruppen. Farben in beiden Kalendern:

- Grün: alle erfassten/geplanten Gruppen bestätigt, keine verspätete Bestätigung.
- Orange: mindestens eine verspätete Bestätigung, keine verpasste Gruppe.
- Rot: mindestens eine verpasste, nicht bestätigte Gruppe.
- Grau/Blaugrau: keine Daten, noch offen oder geplant. Bei gemischten Status gilt Rot vor Orange vor Offen vor Grün. Daten für zurückliegende Tage beruhen auf gespeicherten Ereignissen, nicht auf nachträglich angenommenen Einnahmen.

### WLAN und Internet

Am linken Rand der Datumszeile zeigt das WLAN-Symbol drei Signalstufen (unter 40 %, 40–69 %, ab 70 %), am rechten Rand zeigt die Weltkugel den von NetworkManager ermittelten Internetstatus. Seit V0.5 grün/blau = erreichbar, grau = eingeschränkt/offline/unbekannt (etwa wenn NetworkManagers Connectivity-Check ausgeschaltet ist). Bei WLAN ohne Verbindung erscheint ein roter Strich. Die Abfragen erfolgen in einem Hintergrundthread, WLAN ohne aktiven Rescan. Die Internetanzeige ist unabhängig von der bereits bestätigten Uhrzeit. Kein zusätzlicher externer Prüfdienst und keine Medikamentendaten werden für diese Anzeige übertragen.

### Installation bei laufenden Diensten

```bash
cd ~/medclock
git pull --ff-only
sync
python3 -m unittest -v test_medclock
sudo systemctl restart medclock medclock-web
```

Kein Neustart nötig; keine Änderung am Hardware-Watchdog. 20 automatisierte Tests, inklusive Tagesablauf, Mitternacht mit Schlummerfunktion, Gruppierung, Kalenderfarben, Navigation und Signalauswertung; die tatsächliche Darstellung und Netzwerkprüfung müssen auf dem Gerät getestet werden. Das Jinja-Webtemplate wurde mit Beispieldaten gerendert, der Flask-/Waitress-End-to-End-Test steht noch aus.

## V0.8 – RTC und schnellerer Start

Ziel: Die Uhr und Erinnerungen funktionieren mit einer gültigen DS3231 auch ohne WLAN. Die Raspberry-Pi-OS-Installation und der separate Branch `embedded-linux` bleiben zwei unabhängige Entwicklungswege.

### Update auf dem vorhandenen Raspberry Pi

Nur mit korrekt verdrahtetem, einwandfreiem RTC-Modul fortfahren. Ein zuvor überhitztes Modul nicht für den endgültigen Einsatz verwenden. Die DS3231 liegt auf dem I²C-Bus 1 bei `0x68`, der Touchcontroller bei `0x38`. Bei einer aufgesteckten Mini-RTC vor dem Anschluss die Pinbelegung der PiTFT-Kopierleiste durchmessen, **3,3 V** verwenden. Unter `[all]` in `/boot/firmware/config.txt` müssen (falls nicht vorhanden) `dtparam=i2c_arm=on` und `dtoverlay=i2c-rtc,ds3231` stehen. Nach einer Overlay-Änderung neu starten und `timedatectl` sowie `ls -l /dev/rtc*` prüfen.

```bash
cd ~/medclock
git pull --ff-only
sudo apt install -y util-linux-extra
python3 -m unittest -v test_rtc test_medclock test_wifi test_monitor test_dashboard test_backup
bash install-systemd.sh
```

Wenn Monitoring und automatische Backups bereits installiert sind, ihre geänderten Hintergrunddienst-Units ebenfalls übernehmen:

```bash
bash install-monitor.sh
```

**Einmalig**, bei nachweislich korrekt per NTP synchronisierter Uhrzeit und funktionierender RTC:

```bash
timedatectl
sudo /usr/bin/python3 -I /usr/local/libexec/medclock-rtc.py commission
sync
sudo reboot
```

Die Einrichtung ist bewusst opt-in: Ohne den bei erfolgreichem RTC-Schreib-/Lesetest angelegten root-eigenen Zeitanker in `/var/lib/medclock-rtc/commissioned` bleibt das bisherige NTP-Verhalten erhalten. Ein bloss vorhandenes `/dev/rtc0` oder eine plausible Systemzeit reicht nicht als Freigabe. Der Helper wählt explizit das DS3231-Gerät auf I²C1/0x68, prüft den Kernel auf Oszillator-/Zeitfehler und das gelesene Datum gegen den letzten bestätigten Zeitanker bzw. den gespeicherten Systemzeitstand. Bei fehlender RTC, ungültigem Datum oder fehlgeschlagenem Lesen wird NTP benötigt. Maximal 366 Tage seit dem letzten NTP-basierten RTC-Abgleich werden offline akzeptiert. Der Refresh-Timer versucht nach zwei Minuten und danach täglich einen Abgleich, ausschliesslich wenn NTP tatsächlich synchronisiert ist. Die lokale UI und der Monitor verwenden dieselbe bootgebundene Bestätigung; die Hardware-Watchdog-Konfiguration bleibt unangetastet.

### Startreihenfolge und Kontrolle

1. Optionaler RTC-Helper (max. 8 s Start-Timeout, ohne RTC-Einrichtung übersprungen).
2. MedClock öffnet TFT und Touch, initialisiert die lokale Datenbank und zeichnet den ersten Bildschirm. Nur bei bestätigter Uhrzeit werden Erinnerungen freigegeben.
3. Erst nach `READY=1` der GUI (oder bei fehlgeschlagenem Start) wird NetworkManager regulär gestartet. Kein hartes Requires zwischen GUI und Netzwerk; bei GUI-Fehler ist die Verzögerung durch den Start-Timeout (45 s) begrenzt, damit SSH zur Fehlerbehebung erreichbar bleibt. NTP bleibt aktiviert.
4. Webinterface, Monitor und Backup werden nach der GUI gestartet; niedrigerer CPU-Scheduling-Vorrang (`Nice=5`), kein Warten auf `network-online.target` bei den VPS-Sendern. Offline-Fehler werden wie bisher im Hintergrund erneut versucht.

```bash
systemctl status medclock-rtc medclock medclock-web --no-pager
journalctl -b -u medclock-rtc -u medclock -u NetworkManager -o short-monotonic --no-pager
systemd-analyze critical-chain medclock.service
systemd-analyze
```

Für den Kaltstarttest geordnet herunterfahren, Netzteil trennen, WLAN am Router vorübergehend nicht erreichbar machen (nicht per SSH den Netzwerkdienst deaktivieren). Nach zwei Minuten wieder einschalten. Zeit, Erinnerungsstatus und einen fiktiven Testtermin direkt am TFT prüfen. Anschliessend WLAN wieder verfügbar machen und Webinterface, VPS-Keepalive und RTC-Refresh kontrollieren. Es gibt ohne Notstrom weiterhin keine Alarme während des Stromausfalls. Bootzeit und tatsächliche Hardwarefunktion sind auf dem Pi zu messen.

RTC-Freigabe bei Bedarf wieder deaktivieren (NTP-Fallback beim nächsten Boot):

```bash
sudo mv /var/lib/medclock-rtc/commissioned /var/lib/medclock-rtc/commissioned.disabled
sudo reboot
```

## V0.7.1 – Taster und Menü

| Taster (links nach rechts) | Aktion | BCM GPIO |
| --- | --- | --- |
| 1 | Lauter | 27 |
| 2 | Leiser | 23 |
| 3 kurz | IP-Adresse für 10 Sekunden anzeigen / schliessen | 22 |
| 3 3 Sekunden halten | WLAN-Einrichtung nur ohne bestehendes WLAN | 22 |
| 4 | Menü öffnen / zur Uhr zurück | 17 |

Ein langer Druck auf Taster 3 löst **keine** IP-Anzeige aus. Bei aktiviertem WLAN bleibt der lange Druck ohne Funktion (ein fehlendes Internet allein reicht nicht). Die Menü-Schaltfläche auf dem normalen Grundbildschirm entfällt; Zeit und Erinnerungsstatus werden grösser dargestellt. Die Schaltfläche für verpasste Erinnerungen bleibt erhalten. Nach zehn Sekunden ohne Bedienung verlassen das Menü und seine Unterseiten automatisch die Ansicht. Jeder gültige Tastendruck bzw. Touch-Vorgang setzt die Frist neu. Echte Alarm- und Nachbestätigungsdialoge sowie die WLAN-Einrichtung werden nicht durch den Menü-Timer beendet. Ein Testalarm endet hingegen mit der Rückkehr zur Uhr.

Seit V0.7.2 verwendet Taster 4 BCM GPIO 17 (vorher fälschlicherweise 18). Die [Adafruit-Dokumentation](https://learn.adafruit.com/adafruit-2-8-pitft-capacitive-touch?view=all#python-button-inputs-with-blinka) verwendet die GPIOs 17, 22, 23 und 27 für die Taster; GPIO 18 ist für die Hintergrundbeleuchtung vorgesehen. Falls dieser GPIO nicht geöffnet werden kann, erscheint ausnahmsweise ein Touch-Menüknopf, damit die Bedienung weiterhin möglich ist. Mit `--menu-button BCM_NUMMER` kann die Belegung angepasst werden; `--no-menu-button` aktiviert bewusst den Touch-Ersatz. Die bisherigen CLI-Argumente `--setup-button` und `--no-setup-button` sind als Aliasse für die physische vierte Taste erhalten; Taster 3 wird weiterhin durch `--ip-button` konfiguriert.

Update von **bereits installiertem V0.7** auf dem Pi (kein VPS-Update):

```bash
cd ~/medclock
git pull --ff-only
python3 -m unittest -v test_backup test_wifi test_medclock test_monitor test_dashboard
sudo systemctl restart medclock.service
sudo systemctl try-restart medclock-monitor.service
```

Falls V0.7 noch nicht eingerichtet ist, zuerst die VPS-/Pi-Aktualisierung im nächsten Abschnitt durchführen. Am Pi kurze und lange Betätigung von Taster 3, Taster 4, Timeout mit erneuter Eingabe sowie Alarmvorrang prüfen.

## V0.7 – automatische Backups

Das optionale Backup verwendet den bestehenden HTTPS-Monitor und dessen Geräte-Token. **Nur Einstellungen**: Medikamentennamen, tägliche Uhrzeiten, Aktiv/Inaktiv, Alarmton und Lautstärke. Keine Einnahmehistorie, offenen Alarme, Monitor-Streams, WLAN-Profile/Passwörter oder API-Tokens. Der Benutzer hat Speicherung im Klartext auf dem eigenen VPS gewählt; HTTPS schützt die Übertragung. Die gesicherten Namen sind daher sensible Daten auf dem VPS, auch wenn das Dashboard nur Backup-Metadaten zeigt.

### Update (bereits eingerichteter Monitor)

Zuerst auf dem VPS:

```bash
cd /opt/medclock-monitor
git pull --ff-only
cd monitor
sudo docker compose up -d --build
sudo docker compose ps
curl -fsS https://medclock.lmjp.ch/healthz
```

Das persistente Docker-Volume `monitor-data` und die vorhandene `.env` bleiben erhalten. Keine neuen Ports, keine Token- oder nginx-Änderungen. **Nicht** `docker compose down -v` ausführen.

Danach auf dem Pi:

```bash
cd ~/medclock
git pull --ff-only
python3 -m unittest -v test_backup test_wifi test_medclock test_monitor test_dashboard
bash install-monitor.sh
sudo systemctl restart medclock.service medclock-web.service
systemctl status medclock-backup.service --no-pager
```

Bei bestehender WLAN-Einrichtung ist kein neuer WLAN-Installer nötig. Die Datei `/etc/medclock-monitor.env` wird weiterverwendet; ohne eingerichteten Monitor zuerst die [Monitor-Anleitung](monitor/README.md) befolgen. Der Backup-Dienst ist unabhängig vom Keepalive-Dienst, der Alarm-GUI und dem Webserver. Der Hardware-Watchdog wird nicht verändert.

### Bedienung und Verhalten

- Lokal im Webinterface **System** öffnen. Die fünf letzten auf dem VPS bestätigten Versionen werden mit Erstellung/Empfang und Änderungsart angezeigt; die VPS-Dashboard-Seite zeigt dieselbe Historie nur lesend.
- Reale Planänderungen (Hinzufügen, Bearbeiten, Entfernen, Aktiv/Inaktiv) und Audioänderungen (auch Taster 1/2) erfassen automatisch eine Version. Unveränderte Einstellungen werden nicht erneut gesichert. **Jetzt sichern** erstellt auf Wunsch eine neue manuelle Version. Ist noch kein Backup vorhanden, erfolgt eine Erstsicherung.
- Bei fehlender Verbindung bleiben die letzten fünf noch nicht übertragenen Versionen in der lokalen SQLite-Datenbank. Ein Hintergrunddienst sendet sie in Reihenfolge mit Wiederholungsversuchen; das VPS-Archiv behält maximal fünf Versionen. Die Übertragung blockiert keine Erinnerungen. Zeiten der Erstellung können bei noch nicht synchronisierter Pi-Uhr abweichen; VPS-Empfangszeit wird separat angezeigt.
- **Ansehen / Restore** lädt die ausgewählte Version als Vorschau. Den vollständigen Medikamentenplan, Ton und Lautstärke prüfen und ausdrücklich bestätigen. Nur bei gültiger Uhrzeit; wenn sich die aktuelle Konfiguration in der Zwischenzeit geändert hat, Vorschau abbrechen und neu laden.
- Die Wiederherstellung verändert niemals bereits erzeugte Erinnerungen, Bestätigungen, Einnahmehistorie, Monitor-Stream oder Scheduler-Checkpoint. Unveränderte Einträge behalten ihren ursprünglichen Gültigkeitsbeginn; neu hinzukommende/geänderte Einträge gelten ab Wiederherstellung, ohne rückwirkende Alarme. Eine Wiederherstellung selbst erstellt eine neue Backup-Version.
- Auf einer neu installierten SD-Karte wird bei vorhandenen VPS-Versionen keine automatische leere Erstsicherung hochgeladen. Mit bestehendem Geräte-Token kann die Konfiguration wiederhergestellt werden. WLAN, Betriebssystem und Monitor-Zuordnung müssen separat eingerichtet werden. Bei einer neuen lokalen Monitor-Stream-ID ist ggf. eine separate manuelle Monitor-Neuregistrierung erforderlich; dies ist kein vollständiges SD-Karten-Abbild.

### Praxistest

Mit einem Testeintrag und/oder Lautstärkeänderung eine neue Version erzeugen, unter **System** die Übertragung beobachten und die Backup-Historie auf dem VPS-Dashboard prüfen. Eine frühere Version in der Vorschau ansehen, bewusst wiederherstellen und kontrollieren, dass der Einnahmeverlauf unverändert ist. Vor produktiver Nutzung genau prüfen, ob der gesamte Plan und die Audioeinstellungen stimmen. Bei Fehlern: `journalctl -u medclock-backup.service -n 30 --no-pager`.

## V0.6.1 – WLAN-Einrichtung

NetworkManager verwaltet die WLAN-Zugangsdaten dauerhaft in seinen systemeigenen, root-geschützten Profilen. Bestehende WLAN-Profile werden übernommen, nicht umgeschrieben. Profile mit aktivierter Auto-Verbindung können bei fehlender Verbindung automatisch wiederverwendet werden. Unter mehreren gleichzeitig verfügbaren Profilen entscheidet die höhere Priorität; eine bereits funktionierende Verbindung wird nicht allein wegen eines höher priorisierten WLANs getrennt. Prioritäten: Bevorzugt +100, Normal 0, Reserve −100.

### Installation auf einem bereits eingerichteten Pi

```bash
cd ~/medclock
git pull --ff-only
sudo apt install -y python3-dbus
python3 -m unittest -v test_wifi test_medclock test_monitor test_dashboard
bash install-wifi.sh
```

Der Installer richtet einen **lokalen Unix-Socket** und einen separat isolierten, root-eigenen NetworkManager-Dienst ein. Er öffnet keinen neuen Netzwerkport. Die GUI, das Webinterface und der Monitor laufen weiterhin als normaler Benutzer. Der Dienst berührt weder die SQLite-Erinnerungsdatenbank noch den Hardware-Watchdog. Kein VPS-Update nötig. Die bestehenden WLAN-Profile bleiben erhalten; die Installation selbst wechselt nicht das Netzwerk.

### TFT

- Seit V0.7.1: Taster 3 (BCM GPIO 22, 3 Sekunden halten) öffnet bei **fehlender WLAN-Verbindung** direkt die WLAN-Suche mit anschliessender Netzwerkauswahl. Bei bestehendem WLAN, auch wenn nur das Internet ausgefallen ist, bleibt der lange Tastendruck ohne Wirkung. Keine zusätzliche Freigabe und kein WLAN-Punkt im normalen Menü.
- Neues WPA2-/WPA3-Personal-Netz auswählen, Passwort auf der Bildschirmtastatur eingeben und mit OK verbinden. Bei einem sichtbaren gespeicherten WLAN werden zunächst die vorhandenen Zugangsdaten versucht; schlägt das fehl, wird die Passworteingabe angeboten. Das alte Passwort bleibt bei fehlgeschlagener Passwortkorrektur erhalten, sofern NetworkManager es bereitstellt. Die neue Verbindung wird erst nach erfolgreicher IPv4-Verbindung dauerhaft gespeichert.
- Tastatur: Klein-/Grossbuchstaben, Zahlen, ASCII-Sonderzeichen und Leerzeichen; Nicht-ASCII-Passwörter gegebenenfalls im lokalen Webinterface eingeben. Passwort standardmässig verdeckt; optional anzeigen.
- Erfolgreiche Wiederverbindung führt automatisch zurück zur Uhr. "Zur Uhr" bricht den Dialog ab, ein bereits gestarteter Netzwerkvorgang kann im Hintergrund weiterlaufen. Ein echter Alarm hat stets Vorrang und verwirft noch nicht übermittelte Passworteingaben.
- Kein WPS-Dialog. Gespeicherte WLANs werden weiterhin von NetworkManager automatisch verwendet.
- Taster 3 nutzt BCM GPIO 22 (`--ip-button BCM_NUMMER`). Die IP-Anzeige erscheint bei kurzem Druck.
- Beim Wechsel versucht NetworkManager bei Fehlschlag mittels Checkpoint die bisherige Verbindung wiederherzustellen. Bei erfolgreichem Wechsel kann sich die IP ändern: Taster 3 zeigt die neue Adresse.

### Im lokalen Webinterface

Oben **WLAN** wählen (`http://<Pi-IP>:8080/wlan`). Gespeicherte Profile werden mit Verbindungsstatus, Priorität und automatischer Verbindung angezeigt. **Direkt verwaltbar, ohne Freigabe am TFT**: WLAN suchen, WPA2-/WPA3-Personal-Profile hinzufügen (auch versteckte SSID), Passwort ändern, automatische Verbindung und Priorität einstellen, manuell verbinden und unbenutzte Profile entfernen. Aktive Profile lassen sich nicht löschen. Ein neuer Eintrag wird standardmässig gespeichert, ohne die aktuelle Verbindung zu wechseln; optional direkt verbinden. WPA3 hängt vom Pi und Access Point ab.

Das Webinterface bleibt ohne Login, auf das lokale WLAN beschränkt und CSRF-geschützt. Damit können auch andere Geräte im vertrauenswürdigen lokalen Subnetz die WLAN-Einstellungen verändern. WLAN-Passwörter werden über lokales HTTP an den Pi übertragen, also nicht anwendungsseitig verschlüsselt. Gespeicherte Passwörter werden nicht im Web angezeigt, nicht in der MedClock-Datenbank gespeichert, nicht geloggt und nicht zum VPS übertragen.

### Test

1. Bei verbundenem WLAN Taster 3 drei Sekunden drücken: Die Uhr bleibt unverändert. Im Webinterface WLAN direkt öffnen und Profile prüfen.
2. In der Webverwaltung optional ein zweites Test-WLAN speichern und automatische Wiederverbindung prüfen. Das bisherige Profil nicht löschen.
3. Für den Offline-Test alle bekannten erreichbaren Access Points vorübergehend ausschalten; dabei wird SSH unterbrochen. WLAN nicht per `nmcli radio wifi off` deaktivieren, da der Pi sonst nicht suchen kann.
4. Taster 3 drei Sekunden halten: verfügbare WLANs erscheinen. Einen neuen Test-Access-Point auswählen, Passwort eingeben, verbinden. Uhr erscheint nach erfolgreicher Wiederverbindung. Taster 3 zeigt die aktuelle IP.
5. Optional falsches Passwort testen: die Eingabe soll erneut angeboten werden; Alarme haben Vorrang. Das bisherige Profil muss erhalten bleiben.

Automatische Tests: offline-only TFT, direkt zugängliche LAN-Webverwaltung, CSRF, Geheimnisse nicht im Status, Checkpoint-Rollback, Alarmvorrang und Tastatur. Unix-Socket- und Flask-Integrationstest bei verfügbarer Laufzeit; tatsächliche WLAN-, GPIO- und TFT-Funktion am Pi testen.

## V0.5 – Optionaler MedClock Monitor

Ein unabhängiger Dienst auf dem Infomaniak VPS empfängt authentifizierte HTTPS-Keepalives und Gruppenstatus. Ein separater Worker prüft den Gerätezustand, fehlende Bestätigungen und Entwarnungen und kann sie via Pushover ans iPhone melden. Keepalives und Push-Nachrichten enthalten keine Medikamentennamen. Das separate V0.7-Konfigurationsbackup enthält Namen wie ausdrücklich gewählt. Keine Fernsteuerung; Restore ausschliesslich nach lokaler Bestätigung. Erinnerungen funktionieren ohne Monitor wie bisher. Einrichten: [Monitor-README](monitor/README.md).

WLAN: bei fehlender Verbindung grau mit rotem Strich; Weltkugel: grün/blau bei verfügbarem Internet, sonst grau.

## V0.4.4 – Schneller, sanfter Lautstärke-Beep

Bei jedem physischen oder Touch-Lautstärketastendruck im Ruhezustand wird unmittelbar nach dem Speichern der neuen Lautstärke ein eigener sanfter Beep (`sounds/volume-feedback.wav`) gestartet: 210 ms Dauer, etwa 6 ms Einschwingen und weiches Ausklingen. Er wird in der neuen Lautstärke einmal abgespielt; auch wiederholte Tastendrücke an der Lautstärkegrenze geben Rückmeldung. Der Beep zählt nicht zu den zehn auswählbaren Alarmtönen.

Die kurze PCM-Datei wird im RAM skaliert und über stdin an ALSA übergeben, ohne eine WAV-Datei auf die SD-Karte zu schreiben. Nur für den Beep werden eine Pufferzeit von 80 ms, eine Periodenzeit von 20 ms und ein Startdelay von 10 ms angefragt; ALSA kann je nach USB-Gerät davon abweichen. Der reguläre Alarm und der Testalarm bleiben unverändert und haben Vorrang. Die tatsächliche Audio-Latenz ist hardwareabhängig.

```bash
cd ~/medclock
git pull --ff-only
sync
python3 -m unittest -v test_medclock
sudo systemctl restart medclock medclock-web
```

18 automatisierte Tests bestanden, einschliesslich schneller Hüllkurve, einmaliger Wiedergabe, relativer Lautstärke und Priorität normaler Alarme. ALSA-Aufruf simuliert; die reale Latenz und Klangwahrnehmung auf dem Pi prüfen.

## V0.4.3 – Verpasste Erinnerungen nachträglich bestätigen (historischer Stand)

- Tippen auf **Verpasst: n** öffnet direkt die aktuellste noch unbestätigte verpasste Gruppe von heute in derselben Ansicht wie eine aktuelle Erinnerung. Die ursprüngliche Uhrzeit und das Datum werden angezeigt; grosse Gruppen werden wie bei regulären Alarmen seitenweise dargestellt.
- **Eingenommen** ist eine ausdrückliche nachträgliche Bestätigung einer bereits erfolgten Einnahme. Sie ändert den SQLite-Status zu `confirmed`, speichert den tatsächlichen Bestätigungszeitpunkt und kennzeichnet den Eintrag zusätzlich über `confirmed_late=1`. Die ursprüngliche Alarmzeit bleibt erhalten. Es gibt keine automatische Bestätigung oder Aufforderung, einen verpassten Termin nachzuholen.
- **Zurück** lässt den Termin unverändert. Ein blosses Öffnen löst keinen Alarmton aus. Eine neu fällige reguläre Erinnerung behält Vorrang.
- **Verlauf** zeigt die letzten 30 Gruppen, inklusive älterer verpasster Termine. Bei einem verpassten Eintrag öffnet **Öffnen** dieselbe Erinnerungsansicht zur optionalen Bestätigung. Nachträgliche Bestätigungen sind auch im Webinterface gekennzeichnet.
- Fehler bei der Datumsformatierung in der Verlaufsansicht korrigiert. Menü: **Verlauf**, **Ton & Lautstärke**, **Zur Uhr**. Der separate Zeitstatus entfällt; Warnung bei nicht bestätigter Uhrzeit bleibt auf dem Grundbildschirm.

### Update

```bash
cd ~/medclock
git pull --ff-only
sync
python3 -m unittest -v test_medclock
sudo systemctl restart medclock medclock-web
```

Die Datenbank migriert bestehende Einträge automatisch und nichtdestruktiv beim Start (neue Spalte `confirmed_late` mit Standardwert 0). Kein erneutes Installationsskript und kein Neustart des Pi nötig. Die Hardware-Watchdog-Konfiguration bleibt unverändert. 16 automatisierte Tests erfolgreich, darunter die beiden tatsächlichen Rendering-Codepfade mit simulierten Pygame-Oberflächen, Datenbankmigration, Bestätigung und Priorität eines neuen Alarms. Die Darstellung und Touch-Bedienung müssen am Pi geprüft werden.

## V0.4.2 – Lautstärke und Erinnerungsverlauf (historischer Stand)

- Physische Taster 1 und 2 speichern die Lautstärke in 10-Prozentpunkt-Schritten. Beim Verstellen erscheint die Lautstärke drei Sekunden lang in der Kopfzeile, auch wenn Erinnerungen verpasst wurden. Im Ruhezustand wird der aktuelle Alarmton einmal kurz mit der neuen Lautstärke abgespielt; laufende Medikamentenerinnerungen haben immer Vorrang.
- Auf dem Grundbildschirm wird „Verpasst: n“ als grosse gelbe Schaltfläche angezeigt. Antippen öffnet die Details aller heute verpassten Gruppen mit Datum, Uhrzeit und Medikamentennamen; „Vorher“ und „Weiter“ blättern bei Bedarf. Das Anschauen verändert den Einnahmestatus nicht.
- Menü: **Verlauf** (letzte 30 Ereignisse), **Ton & Lautstärke** (Touch-Taster Leiser/Lauter, Testalarm mit separatem Stopptaster), **Zeitstatus**, **Zur Uhr**.
- Ein Testton oder der Testalarm schreibt keine Einnahmebestätigung. Bei einer echten Erinnerung wird jede Testwiedergabe abgelöst.

### Update bei bereits eingerichteten systemd-Diensten

```bash
cd ~/medclock
git pull --ff-only
sync
python3 -m unittest -v test_medclock
sudo systemctl restart medclock medclock-web
systemctl status medclock medclock-web --no-pager
```

Die vorhandene SQLite-Datenbank und die systemd-Konfiguration bleiben unverändert. Kein Neustart des gesamten Pi oder erneutes Installationsskript erforderlich. Der Hardware-Watchdog wird nicht verändert.

13 automatisierte Tests erfolgreich (unter anderem Verlauf, Navigation, Touch-Zielgrössen und Lautstärkevorschau mit Alarmpriorität); Pygame-Darstellung und tatsächliche Tonausgabe auf dem Pi prüfen.

## V0.4 – Betriebssicherheit

Der Wecker bleibt **rein lokal funktionsfähig**; Webserver und GUI starten unabhängig voneinander und ohne Desktop. Alle Dienste laufen unter dem bisherigen normalen Benutzer; die vorhandene SQLite-Datenbank und Alarmtöne bleiben erhalten.

### Installation auf dem Pi

Falls GUI und Webserver bisher manuell in SSH-Terminals laufen: beide zuerst mit **Ctrl+C** beenden. Keine zweite Instanz neben systemd starten.

```bash
cd ~/medclock
git pull --ff-only
/usr/bin/python3 -m unittest -v test_medclock
bash install-systemd.sh
```

Das Installationsskript benötigt die bereits installierten Python-/Hardwarepakete und Gruppen `video,input,gpio,audio`. Es installiert zwei systemd-Dienste mit dem aktuellen Benutzer, dessen Home-Verzeichnis und dem tatsächlichen Repository-Pfad. Die Service-Dateien werden vor dem Reload atomar ersetzt und mit `sync` dauerhaft geschrieben. **Der Hardware-Watchdog wird dabei nicht verändert.** Die Software-Watchdogs der beiden MedClock-Dienste bleiben aktiv.

#### Falls der Zero beim Installieren unerwartet neu startet

Auf dem ersten Zero trat beim systemd-Reload ein ungeplanter Neustart mit leeren Unit-Dateien auf. Der bereits konfigurierte Hardware-Watchdog (1 Minute) ist ein möglicher Auslöser, noch nicht nachgewiesen. Für den isolierten Software-Watchdog-Test den systemweiten Runtime-Watchdog vorübergehend durch einen eigenen Drop-in ausschalten und die Änderung vor einem geordneten Neustart synchronisieren:

```bash
sudo install -d /etc/systemd/system.conf.d
printf '[Manager]\nRuntimeWatchdogSec=0\n' | sudo tee /etc/systemd/system.conf.d/99-medclock-watchdog-debug.conf
sync
sudo reboot
```

Nach dem Neustart prüfen: `systemctl show -p RuntimeWatchdogUSec` muss 0 melden. Danach `sudo systemctl unmask medclock.service medclock-web.service` ausführen und die Installation erneut starten. Die alten leeren Unit-Dateien werden ersetzt. Der systemweite Hardware-Watchdog bleibt bis zur separaten Prüfung ausgeschaltet; dieser Debug-Drop-in ist ausdrücklich temporär. Keine bestehenden fremden Watchdog-Einstellungen löschen.

Hardware-Watchdog später separat prüfen: die Beispielkonfiguration `systemd/90-medclock-watchdog.conf` wird nicht automatisch installiert. Erst nach stabilem Betrieb und Prüfung des tatsächlichen Hardware-Timeouts entscheiden, ob und mit welchem Timeout sie aktiviert wird. Den Debug-Drop-in dann gezielt entfernen; zuvor Konfiguration und Logs prüfen.

```bash
sudo reboot
```

Nach erneutem SSH-Login:

```bash
systemctl status medclock medclock-web --no-pager
systemctl show -p RuntimeWatchdogUSec
ls -l /dev/watchdog*
sudo journalctl -b -g '[Ww]atchdog' --no-pager
```

Der Webserver ist weiterhin über Taster 3 (IP-Adresse, Port 8080) erreichbar. Ohne WLAN-IP wartet er automatisch; er bindet sich bei verfügbarer oder geänderter IP erneut an die WLAN-Adresse. Die Erinnerung läuft davon unabhängig.

### Fehlerüberwachung

| Ebene | Verhalten |
| --- | --- |
| GUI | Neustart nach Prozessende (5 Sekunden Wartezeit); ein systemd-Watchdog von 30 Sekunden erkennt eine blockierte Hauptschleife |
| Webinterface | Supervisor prüft WLAN-IP und tatsächliche HTTP-Antwort mit Datenbankzugriff; nach 15 Sekunden ohne gesunde Antwort oder bei Prozessende Neustart durch systemd |
| Betriebssystem | Hardware-Watchdog separat zu prüfen; nicht automatisch installiert oder aktiviert |
| USB-Audio | Blockierte Wiedergabe wird nach fünf Sekunden beendet und beim nächsten Impuls erneut versucht; Fehleranzeige am Alarm |

Fehlendes WLAN oder fehlende NTP-Bestätigung sind erwartete Zustände und werden **nicht** mit einem Reboot bestraft. Die GUI zeigt einen Zeit-/Speicherfehler an; der Web-Supervisor wartet auf eine nutzbare Adresse. Ein lokaler HTTP-Status unter `/healthz` meldet ausschliesslich `ok` oder einen Fehler und unterliegt derselben LAN-Zugriffsbeschränkung. Externe Statusmeldungen wurden später mit V0.5 ergänzt.

### Stromausfall und Wiederherstellung

- Ohne Batterie gibt es während des Stromausfalls keine Erinnerungen. Nach einem vollständigen Neustart muss die Zeit erneut bestätigt sein (eingerichtete, validierte DS3231 oder NTP); bis dahin bleibt die Alarmplanung inaktiv und das Display warnt.
- Nach bestätigter Zeit im selben OS-Boot darf die GUI bei WLAN-Ausfall weiterlaufen, auch wenn nur die Anwendung neu startet. Eine Boot-ID verhindert, dass eine alte Bestätigung nach Stromausfall als frisch gilt.
- Bereits bestätigte Ereignisse bleiben bestätigt. Seit V0.4.5 werden nur noch heute gültige offene Erinnerungen bis 15 Minuten nach Fälligkeit wieder angezeigt; ab Mitternacht verfallen alle offenen Termine des Vortags. Nicht fällige Schlummerzeiten bleiben innerhalb desselben Tages erhalten.
- Der Scheduler speichert einen Fortschrittszeitpunkt transaktional, höchstens einmal pro Minute. Nach einem bereits erfolgten Scan werden Lücken bis zu 30 zurückliegende Kalendertage plus heute anhand der weiterhin aktiven, unveränderten Zeitpläne rekonstruiert. Beim ersten Start nach dem V0.3-Update beginnt die automatische Erfassung wie bisher mit gestern. Gelöschte/geänderte Zeitpläne und ältere Lücken lassen sich ohne frühere Konfigurationshistorie nicht vollständig rekonstruieren.
- Der Grundbildschirm zeigt heute verpasste Erinnerungen; ältere Einträge im Verlauf (die letzten 30 Ereignisse).
- Es wird keine tatsächliche Medikamenteneinnahme erkannt; nur die manuelle Bestätigung gespeichert.

### Wartung und Tests

```bash
sudo systemctl restart medclock medclock-web
journalctl -u medclock -u medclock-web -n 80 --no-pager
```

Bei Entwicklung per SSH zuerst `sudo systemctl stop medclock medclock-web` verwenden; danach sind die manuellen Startbefehle aus V0.3 weiterhin verfügbar.

Tests ausschliesslich mit fiktiven Medikamenten durchführen und eine unabhängige Erinnerung nutzen:

1. Neustart: Uhr, Touch, Audio und Webinterface müssen ohne SSH-Eingriff verfügbar sein.
2. Absturztest: `sudo systemctl kill --kill-whom=main --signal=SIGKILL medclock.service`, nach etwa 10 Sekunden Status prüfen. Dasselbe für `medclock-web.service`.
3. Hängertest: `sudo systemctl kill --kill-whom=main --signal=SIGSTOP medclock.service`, nach etwa 60 Sekunden Status und Journal prüfen; die GUI soll neu gestartet sein. Dasselbe für `medclock-web.service`. Falls nötig, Dienst manuell via `sudo systemctl restart ...` wiederherstellen.
4. Netzteil-Ausfall mit fiktiven Terminen vor und während der Unterbrechung simulieren; nach neuem Start NTP, Verlauf und die nächste Erinnerung prüfen. Strom nicht während einer SD-Karten-Schreiboperation absichtlich trennen; zunächst mit geordnetem Shutdown testen.
5. WLAN am Router kurz unterbrechen (nicht während eines echten Alarms). Die lokale Uhr und fiktive Erinnerung müssen weiterlaufen, das Webinterface nach Wiederverbindung zurückkehren.
6. Hardware-Watchdog: Existenz des Geräts und aktive Konfiguration prüfen (keinen absichtlichen Kernelabsturz im Produktivbetrieb auslösen).

Bei Problemen Autostart und eine zuvor manuell installierte MedClock-Hardware-Watchdog-Konfiguration rückgängig machen:

```bash
sudo systemctl disable --now medclock medclock-web
sudo rm -f /etc/systemd/system.conf.d/90-medclock-watchdog.conf
sync
sudo reboot
```

V0.4 wurde mit zehn automatisierten Tests, Python-Syntaxprüfung, Bash-Syntaxprüfung und `systemd-analyze verify` geprüft. Die systemd-Notify-Kommunikation und der HTTP-Healthcheck wurden im Test simuliert. Tatsächlicher Watchdog, Ganzeräteverhalten, GPIO, Flask/Waitress und ALSA sind auf dem Pi zu prüfen.

### Roadmap (aktuell)

- **V0.4** Betriebssicherheit und lokale Watchdogs.
- **V0.5 / V0.5.1** MedClock Monitor auf Infomaniak: HTTPS-Keepalive, Bestätigungsereignisse, Push-Benachrichtigungen und passwortgeschütztes Nur-Lese-Dashboard.
- **V0.6.1** WLAN-Recovery nur bei fehlendem WLAN (damals Taster 4, seit V0.7.1 Taster 3), manuelle Bildschirmtastatur und direkt im LAN verwaltbare WLAN-Profile. Kein Hotspot nötig für die manuelle TFT-Einrichtung.
- **V0.7** automatische Konfigurationsbackups (letzte fünf auf dem VPS), Vorschau und lokal bestätigter Restore; manueller Backup-Knopf.
- **V0.7.1** Netzwerkfunktionen auf Taster 3, physisches Menü auf Taster 4, automatischer Menü-Timeout und grössere Uhr.
- **V0.7.2** Korrektur der physischen Menütaste auf BCM GPIO 17.
- **V0.8** Optionale DS3231 und lokaler Display-/Erinnerungsstart vor WLAN; NTP-Fallback.
- **V1.0** Dauertest und Fehlersimulation. Keine Batterie, kein Nachtmodus.

## V0.3: Zehn Alarmtöne und Lautstärke

Die zehn **original synthetisierten WAV-Alarmtöne** liegen im Verzeichnis [`sounds/`](sounds/) im Git-Repository. Es sind kurze, nicht-musikalische Klangsignale von ca. 1–2 Sekunden mit sanftem Ein- und Ausklingen.

| Alarmton | Beschreibung |
| --- | --- |
| Sanfter Gong | Ruhiger, tiefer Gong |
| Kristallglocke | Zwei helle Glockenimpulse |
| Warme Doppelimpulse | Zwei weiche gleichartige Signale |
| Holzglocke | Warme, kurze Holzklänge |
| Klangschale | Tiefer, ausklingender Klang |
| Sanfter Morgenruf | Leicht ansteigendes Signal |
| Glastropfen | Kurze abfallende Glasimpulse |
| Ruhige Glocken | Zwei weiche Glockenklänge |
| Luftklang | Sanfter, schwebender Klang |
| Sanfter Dreifachruf | Drei kurze Impulse |

Das lokale Webinterface bietet unter **Alarmton und Lautstärke** einen Auswahlbereich mit Browser-Probehören. Der gespeicherte Ton gilt für alle Medikamentenerinnerungen und den Testalarm. Der Standard ist „Sanfter Gong“ mit 35 % Software-Lautstärke. Die Lautstärke wird in SQLite gespeichert; der Regelbereich beträgt 10–100 %, um ein versehentliches vollständiges Stummschalten zu verhindern. Die WAV-Dateien werden bei der Wiedergabe entsprechend skaliert. Die tatsächliche Lautstärke hängt auch vom USB-Lautsprecher ab; die Browser-Vorschau verwendet den Laptop-Lautsprecher.

Die physischen Taster in der beim Anwender verwendeten Einbaulage:

| Taster (von links) | Funktion | BCM GPIO (Startbelegung) |
| --- | --- | --- |
| 1 | Lauter (+10 Prozentpunkte) | 27 |
| 2 | Leiser (−10 Prozentpunkte) | 23 |
| 3 | Kurz: IP 10 Sekunden; lang (3 s): WLAN-Einrichtung ohne Verbindung | 22 (bestätigt) |
| 4 | Menü öffnen/schliessen, 10 s Inaktivität | 17 |

GPIO 22 für Taster 3 wurde am Gerät bestätigt. Der Anwender bestätigte die Änderung der gespeicherten Lautstärke über die physischen Taster in 10-Prozentpunkt-Schritten. Bei abweichender Belegung können die Pins mit `--volume-up-button <GPIO>` und `--volume-down-button <GPIO>` geändert werden. `--no-volume-buttons` deaktiviert beide. Seit V0.4.2 wird die Lautstärke auch bei verpassten Erinnerungen für drei Sekunden auf der Uhr bzw. beim laufenden Alarm angezeigt, direkt gespeichert und im Ruhezustand kurz vorgespielt. Ein aktiver Alarm wird durch die Taster nicht beendet.

Die Alarmanzeige zeigt bei Bedarf bis zu vier Medikamentennamen pro Bildschirm. Bei längeren Gruppen führt „Weiter“ zur nächsten Seite; erst auf der letzten Seite steht „Eingenommen“ zur Bestätigung der gemeinsamen Gruppe.

### Update und Test

Beide laufenden Prozesse (GUI und Webserver) beenden, dann:

```bash
cd ~/medclock
git pull
/usr/bin/python3 -m unittest -v test_medclock
```

GUI und Webserver erneut in zwei SSH-Terminals ohne sudo starten:

```bash
/usr/bin/python3 medclock.py
/usr/bin/python3 medclock_web.py
```

Die zweite Zeile in einem separaten SSH-Terminal ausführen. Beim Datenbankstart werden die neuen globalen Audio-Einstellungen automatisch ergänzt; die bestehenden Medikamenteneinträge und der Verlauf bleiben erhalten.

Die WAV-Dateien sind reproduzierbar mit `python3 generate_sounds.py`. Syntax, Datenbank-Persistenz, zehn unterschiedliche WAV-Dateien, Lautstärkeskalierung und Gruppennavigation sind geprüft. Klangwahrnehmung, Hardwaretaster, Darstellung und Web-Audiovorschau sind auf dem Zielgerät zu bestätigen.

## V0.2: Medikamentenplanung, Webinterface und Signalton

### Einrichtung

GUI und Webserver müssen **als derselbe normale Benutzer ohne sudo** laufen, damit beide dieselbe private SQLite-Datenbank verwenden. Die Datenbank liegt standardmässig in `~/.local/share/medclock/medclock.sqlite3`, nicht im Git-Repository.

```bash
cd ~/medclock
git pull
sudo apt install -y python3-flask python3-waitress python3-pygame python3-evdev python3-gpiozero python3-lgpio alsa-utils
id -nG
```

Falls der Benutzer nicht in den benötigten Gruppen ist (Raspberry Pi OS), ergänzen:

```bash
sudo usermod -aG video,input,gpio,audio "$USER"
```

SSH-Verbindung danach beenden und neu verbinden, damit die Gruppenzugehörigkeiten wirksam sind.

**SSH-Terminal 1:**

```bash
cd ~/medclock
/usr/bin/python3 medclock.py
```

**SSH-Terminal 2:**

```bash
cd ~/medclock
/usr/bin/python3 medclock_web.py
```

Im Webbrowser am Laptop die vom Webserver ausgegebene Adresse öffnen, z.B. `http://192.168.1.42:8080`. Der Hardware-IP-Taster zeigt die jeweils aktuelle IP.

### Webinterface

- Medikamentenname (bis 42 Zeichen), tägliche Uhrzeit und Aktiv/Inaktiv
- Bearbeiten und Löschen mit separatem Bestätigungsschritt
- Anzeige der letzten 30 gemeinsamen Erinnerungsereignisse
- **Kein Passwort**, gemäss Projektentscheidung; HTTP, Bindung an die WLAN-IPv4-Adresse und Begrenzung auf das lokale IPv4-Subnetz; CSRF-Schutz gegen fremde Webseiten
- Der Server ist nicht für eine Internetfreigabe vorgesehen. Alle Geräte im zugelassenen Subnetz können die Daten lesen und bearbeiten. Keine Portweiterleitung einrichten; Fernzugriff ausserhalb des Heimnetzes separat absichern.
- Keine personenbezogenen Daten oder Einstellungen im Git-Repository speichern.

### Gemeinsame Erinnerung und Ton

Medikamente mit identischer täglicher Uhrzeit werden in einer einzigen persistenten Alarmgruppe zusammengefasst. Die Gruppe zeigt die Namen (bis zu vier pro Seite seit V0.3) und wird einmal bestätigt. **Später (5 Min.)** setzt die Erinnerung um fünf Minuten aus. Dabei wird die Gruppe nicht als bestätigt gespeichert.

Der USB-Lautsprecher spielt den global gewählten originalen Alarmton über `aplay -D plughw:CARD=Device,DEV=0`. Die Wiedergabe wiederholt sich etwa alle sechs Sekunden und stoppt bei Bestätigung oder Verschieben. Der Testalarm unter Menü → Ton & Lautstärke spielt ebenfalls den Ton, speichert aber keine Einnahmebestätigung. Ein Audiofehler wird auf der Alarmansicht angezeigt.

Beispieltest: ein fiktives Medikament „Test A“ und „Test B“ auf dieselbe Uhrzeit in der nächsten Minute setzen, auf Alarmgruppe warten, Verschieben oder Eingenommen testen. Danach die Testeinträge löschen.

### Validierung und Grenzen

```bash
/usr/bin/python3 -m unittest -v test_medclock
```

Syntax und automatisierte Tests für Gruppierung, Schlummerfunktion, persistente Bestätigung, verpasste Alarme, Seitenwechsel, Alarmpriorität und WAV-Format sind erfolgreich. Flask, die vollständige Darstellung, GPIO und die integrierte ALSA-Wiedergabe müssen auf dem Pi getestet werden.

V0.2 ist ein Entwicklungsstand und noch kein zuverlässig validierter Medikamentenwecker. Es werden tägliche Zeiten unterstützt, keine individuellen Wochentage. Die Planung setzt eine bestätigte Systemzeit voraus. Beim Neustart werden über 90 Sekunden alte offene bzw. fällige verschobene Ereignisse als verpasst markiert, statt alte Alarme unbemerkt nachzuholen. V0.2 erfasste nur heute und gestern. Ab V0.4 werden nach einem bereits erfolgten Scan bis zu 30 zurückliegende Kalendertage anhand der bekannten unveränderten Konfiguration rekonstruiert (siehe V0.4). Eingabebestätigung ist eine Benutzerangabe, kein Nachweis der tatsächlichen Einnahme. Eine unabhängige Erinnerung muss bis zur zuverlässigen Erprobung bestehen bleiben.

## Phase 3: Minimal Viable Product (MVP)

### Oberfläche

| Ansicht | Inhalt |
| --- | --- |
| Uhr | Grosse Uhrzeit, Datum, nächste Erinnerung |
| Aktiver Alarm | Erinnerung, „Eingenommen“, „Später erinnern“ |
| Tagesübersicht | Geplante, bestätigte und verpasste Erinnerungen |
| Einstellungen | Gerätestatus am Touchscreen; Medikamentennamen, Alarmzeiten und weitere Einstellungen hauptsächlich über das Webinterface |

Designziel: minimalistisch und besonders seniorenfreundlich. Eine klare, kontrastreiche Oberfläche mit grossen Touch-Zielen, gut lesbaren Schriften, wenigen Aktionen pro Ansicht und 320 × 240 Pixel im Querformat. Die Hauptansicht zeigt eine sehr grosse Uhrzeit und den Erinnerungsstatus; das Menü wird über Taster 4 geöffnet. Nur bei nicht initialisierbarem GPIO-Menü-Taster erscheint ein Touch-Menüknopf als Ersatz. Bei Alarmen sind Beschriftungen wichtiger als Icons oder Farben allein.

### Funktionsumfang

- [x] Mehrere tägliche Erinnerungen mit Medikamentennamen (V0.2)
- [ ] Wählbare Wochentage (spätere Erweiterung)
- [x] Lokales Webinterface am Laptop zur Konfiguration (V0.2, Zielgerätetest ausstehend)
- [x] Lokale GUI/Web-Datenbank und LAN-Bindung mit CSRF-Schutz implementiert; bewusst ohne Passwort (alle Geräte im erlaubten Subnetz können Einstellungen ändern)
- [ ] Akustische und visuelle Alarmierung
- [ ] Bestätigung der Erinnerung per Touch
- [ ] Schlummerfunktion und wiederholte Erinnerungen
- [ ] Lokale Speicherung von Einstellungen und Bestätigungen
- [ ] Anzeige verpasster Erinnerungen
- [x] Reiner Netzbetrieb, Display dauerhaft an (kein Nachtmodus)
- [x] Autostart und automatischer Neustart über systemd implementiert (V0.4; Pi-Test offen)
- [x] WLAN-Profile und vereinfachte TFT-/Web-Konfiguration implementiert (V0.6.1); Netzwerkwechsel am Pi testen

Erfasste Bestätigungen sind Benutzerangaben und kein Nachweis der tatsächlichen Medikamenteneinnahme.

## Entwicklung und Validierung

- [ ] Raspberry Pi OS Lite und SSH einrichten
- [x] Kapazitive PiTFT-Variante und Framebuffer identifizieren
- [x] PiTFT-Treiber installiert und Framebuffer erkannt
- [x] Touch-Eingabegerät erkannt
- [x] Touch-Rohereignisse (ABS_X, ABS_Y, BTN_TOUCH) empfangen
- [x] Interaktiver Touch-Test mit Landscape-Transformation erstellt
- [x] Touch-Zuordnung auf dem Zielgerät bestätigt
- [x] Pygame-Grafiktest erstellt
- [x] Pygame-Grafiktest auf Zielhardware erfolgreich ausgeführt
- [ ] NTP integrieren und Verhalten nach Neustart und Netzverlust prüfen
- [x] USB-Lautsprecher erkannt und Tontest erfolgreich
- [ ] Integrierten akustischen Alarm testen
- [x] V0.1 GUI-Prototyp mit Uhr, Menü, Testalarm und Zeitstatus implementieren
- [x] V0.1 GUI-Prototyp auf dem Pi verifiziert
- [x] Temporäre IP-Ansicht per Hardwaretaste implementiert
- [x] Physische IP-Taste auf dem Pi verifiziert
- [x] V0.2: tägliche Alarmplanung, Signalton, gemeinsames Bestätigen, Webinterface und persistente SQLite-Ereignisse implementiert
- [x] V0.2: End-to-End-Test auf dem Pi durch Anwender bestätigt
- [x] V0.3: zehn WAV-Töne, Webauswahl, Lautstärketasten und Vier-Namen-Ansicht implementiert
- [ ] V0.3: vollständiger End-to-End-Test auf dem Pi (Lautstärketaster/Persistenz bestätigt)
- [x] V0.4: systemd-Einheiten, Watchdog und Recovery implementiert und automatisiert geprüft
- [x] V0.4.1: Start beider systemd-Dienste auf dem Pi bestätigt
- [ ] V0.4: Neustart- und Software-Watchdog-Fehlersimulation auf dem Pi; Hardware-Watchdog separat prüfen
- [x] V0.4.2: Verlauf und hörbare Lautstärke-Rückmeldung implementiert, 13 automatisierte Tests bestanden
- [ ] Neustart, Stromausfall, verpasste Alarme und Zeitumstellungen testen
- [x] V0.5 / V0.5.1: VPS-Monitor, Dashboard und Push-Keepalive vom Anwender bestätigt
- [x] V0.6.1: direkte WLAN-Profilverwaltung und Offline-TFT-Einrichtung implementiert
- [x] V0.7: automatische Settings-Backups und lokaler Restore implementiert; End-to-End-Test ausstehend
- [x] V0.7.1: Taster 3/4, Menü-Timeout und Alarmvorrang automatisiert getestet; GPIO/TFT am Gerät prüfen
- [ ] WLAN-Wiederverbindung und Verhalten bei Internet-Ausfall verifizieren
- [ ] Optional Read-only-Root-Dateisystem mit separatem beschreibbarem Datenbereich evaluieren
- [ ] Gehäuse entwerfen und drucken

WLAN bleibt sowohl während der Entwicklung als auch im Betrieb aktiv. Das Webinterface gehört zum MVP und ist in V0.2 ohne Passwort implementiert. Die Konfiguration soll vom Laptop im lokalen Netzwerk erfolgen, die alltägliche Bedienung am Gerät möglichst einfach bleiben. Keine Fernverwaltung ausserhalb des Heimnetzes geplant. Den Webserver nicht direkt via Portweiterleitung im Internet exponieren.

## Zuverlässigkeit

MedClock ist ein DIY-Erinnerungsgerät in Entwicklung und kein validiertes Medizinprodukt. Bis zur zuverlässigen Erprobung muss eine unabhängige Erinnerung bestehen bleiben.

Bei einem Stromausfall kann der Wecker ohne eigene Notstromversorgung keine Erinnerung auslösen. Nach Neustart muss die Zeit aus der validierten DS3231 oder NTP stammen. Bei fehlender Zeitbasis muss die Oberfläche deutlich warnen, statt einen fehlerhaften Alarmzustand als normal darzustellen. Beim Neustart müssen verpasste Erinnerungen sichtbar gemacht werden. Zeit-, Netzwerk-, Konfigurations- und Speicherfehler dürfen nicht unbemerkt zu stillen Ausfällen führen.

## Referenzen

- [Adafruit PiTFT 2,8″ – resistiver Touchscreen](https://learn.adafruit.com/adafruit-pitft-28-inch-resistive-touchscreen-display-raspberry-pi)
- [Adafruit PiTFT 2,8″ – kapazitiver Touchscreen](https://learn.adafruit.com/adafruit-2-8-pitft-capacitive-touch)
- [Adafruit Raspberry Pi Installer Scripts](https://github.com/adafruit/Raspberry-Pi-Installer-Scripts)
- [Swisscom – Internet und WLAN einrichten (WPS)](https://www.swisscom.ch/de/privatkunden/hilfe/internet/internet-wlan-einrichten.html)
- [systemd-timesyncd](https://www.freedesktop.org/software/systemd/man/latest/systemd-timesyncd.service.html)
- [Pygame-Dokumentation](https://www.pygame.org/docs/)

