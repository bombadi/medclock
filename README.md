# MedClock

Ein eigenständiger Medikamentenwecker mit Raspberry Pi Zero W, 2,8″ Adafruit PiTFT-Touchscreen und WLAN-basierter Zeitsynchronisation (NTP).

**Projektstatus:** V0.2 (Webinterface, gemeinsame Erinnerungen und USB-Signalton) auf dem Pi bestätigt. V0.3 mit zehn Alarmtönen, globaler Lautstärke, Hardwaretastern und bis zu vier sichtbaren Medikamentennamen implementiert; Zielgerätetest ausstehend.

## Ziel

MedClock soll sich wie ein dediziertes Embedded-Gerät verhalten: Strom anschliessen, Uhr anzeigen, Erinnerungen auslösen und die Einnahme per Touch bestätigen.

- Betrieb ohne Desktop-Umgebung, Window Manager oder Browser
- Automatische WLAN-Verbindung und Internet-Zeitsynchronisation nach dem Start; kein RTC-Modul
- Einfache Medikamentenplanung mit Namen und Erinnerungszeiten über ein intuitives Webinterface am Laptop im lokalen WLAN
- Bedienung am Gerät auf Uhr, Erinnerung und Bestätigung konzentrieren; eine Hardwaretaste blendet temporär die WLAN-IP ein
- Automatischer Start und Neustart der Applikation
- Beibehalten der Einstellungen und des Einnahmeprotokolls nach einem Neustart

## Hardware

| Komponente | Beschreibung |
| --- | --- |
| Raspberry Pi Zero W | Erste Generation, ARMv6, 512 MB RAM |
| Adafruit PiTFT 2,8″ | Touchscreen, 320 × 240 Pixel im Querformat |
| WLAN / NTP | Zeit aus dem Internet; das RTC-Modul entfällt aus Platzgründen |
| USB-Lautsprecher | Erkannt und mit ALSA erfolgreich getestet (`USB Audio Device`, Karte-ID `Device`) |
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

Das RTC-Modul entfällt aus Platzgründen. Der Raspberry Pi bleibt im WLAN und nutzt die Internet-Zeit.

```bash
sudo timedatectl set-timezone Europe/Zurich
sudo timedatectl set-ntp true
timedatectl status
```

Zielzustand: `System clock synchronized: yes` und `NTP service: active`.

- Automatische Verbindung mit dem gespeicherten WLAN
- WPS-Push-Button-Pairing im Touch-Menü (Swisscom Internet-Box: Plus-Taste); Kompatibilität auf dem Pi prüfen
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

Für den späteren Alarm sollte die Applikation das USB-Audiogerät über seine Karte-ID ansprechen (nicht ausschliesslich über eine wechselnde Kartennummer). Der integrierte Alarmton mit Start, Stopp, Wiederholung und Lautstärke ist noch zu implementieren und zu testen.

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
| 3 | IP-Adresse für 10 Sekunden anzeigen | 22 (bestätigt) |
| 4 | Noch unbelegt | — |

GPIO 22 für Taster 3 wurde am Gerät bestätigt. Positionen von Taster 1 und 2 sind noch auf dem Pi zu prüfen. Bei abweichender Belegung können die Pins mit `--volume-up-button <GPIO>` und `--volume-down-button <GPIO>` geändert werden. `--no-volume-buttons` deaktiviert beide. Die Lautstärke wird für drei Sekunden auf der Uhr bzw. beim laufenden Alarm angezeigt und beim Hardware-Tastendruck direkt gespeichert. Ein aktiver Alarm wird durch die Taster nicht beendet.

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

Der USB-Lautsprecher spielt den global gewählten originalen Alarmton über `aplay -D plughw:CARD=Device,DEV=0`. Die Wiedergabe wiederholt sich etwa alle sechs Sekunden und stoppt bei Bestätigung oder Verschieben. Der Menüpunkt Testalarm spielt ebenfalls den Ton, speichert aber nichts. Ein Audiofehler wird auf der Alarmansicht angezeigt.

Beispieltest: ein fiktives Medikament „Test A“ und „Test B“ auf dieselbe Uhrzeit in der nächsten Minute setzen, auf Alarmgruppe warten, Verschieben oder Eingenommen testen. Danach die Testeinträge löschen.

### Validierung und Grenzen

```bash
/usr/bin/python3 -m unittest -v test_medclock
```

Syntax und automatisierte Tests für Gruppierung, Schlummerfunktion, persistente Bestätigung, verpasste Alarme, Seitenwechsel, Alarmpriorität und WAV-Format sind erfolgreich. Flask, die vollständige Darstellung, GPIO und die integrierte ALSA-Wiedergabe müssen auf dem Pi getestet werden.

V0.2 ist ein Entwicklungsstand und noch kein zuverlässig validierter Medikamentenwecker. Es werden tägliche Zeiten unterstützt, keine individuellen Wochentage. Die Planung setzt eine bestätigte Systemzeit voraus. Beim Neustart werden über 90 Sekunden alte offene bzw. fällige verschobene Ereignisse als verpasst markiert, statt alte Alarme unbemerkt nachzuholen. Die automatische Nachverfolgung erfasst nur heute und gestern anhand der bekannten Konfiguration, keine längeren Offline-Lücken. Eingabebestätigung ist eine Benutzerangabe, kein Nachweis der tatsächlichen Einnahme. Eine unabhängige Erinnerung muss bis zur zuverlässigen Erprobung bestehen bleiben.

## Phase 3: Minimal Viable Product (MVP)

### Oberfläche

| Ansicht | Inhalt |
| --- | --- |
| Uhr | Grosse Uhrzeit, Datum, nächste Erinnerung |
| Aktiver Alarm | Erinnerung, „Eingenommen“, „Später erinnern“ |
| Tagesübersicht | Geplante, bestätigte und verpasste Erinnerungen |
| Einstellungen | Gerätestatus am Touchscreen; Medikamentennamen, Alarmzeiten und weitere Einstellungen hauptsächlich über das Webinterface |

Designziel: minimalistisch und besonders seniorenfreundlich. Eine klare, kontrastreiche Oberfläche mit grossen Touch-Zielen, gut lesbaren Schriften, wenigen Aktionen pro Ansicht und 320 × 240 Pixel im Querformat. Die Hauptansicht zeigt eine sehr grosse Uhrzeit und nur einen Menü-Button. Bei Alarmen sind Beschriftungen wichtiger als Icons oder Farben allein.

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
- [ ] Helligkeit und optionaler Nachtmodus
- [ ] Autostart und automatischer Neustart über systemd
- [ ] WLAN-Konfiguration, optionales WPS-Pairing und NTP-Synchronisationsstatus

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
- [ ] V0.3: End-to-End-Test auf dem Pi
- [ ] Neustart, Stromausfall, verpasste Alarme und Zeitumstellungen testen
- [ ] WLAN-Wiederverbindung und Verhalten bei Internet-Ausfall verifizieren
- [ ] Optional Read-only-Root-Dateisystem mit separatem beschreibbarem Datenbereich evaluieren
- [ ] Gehäuse entwerfen und drucken

WLAN bleibt sowohl während der Entwicklung als auch im Betrieb aktiv. Das Webinterface gehört zum MVP und ist in V0.2 ohne Passwort implementiert. Die Konfiguration soll vom Laptop im lokalen Netzwerk erfolgen, die alltägliche Bedienung am Gerät möglichst einfach bleiben. Zugriff von ausserhalb des Heimnetzes ist eine separate Entscheidung; den Webserver nicht direkt via Portweiterleitung im Internet exponieren.

## Zuverlässigkeit

MedClock ist ein DIY-Erinnerungsgerät in Entwicklung und kein validiertes Medizinprodukt. Bis zur zuverlässigen Erprobung muss eine unabhängige Erinnerung bestehen bleiben.

Bei einem Stromausfall kann der Wecker ohne eigene Notstromversorgung keine Erinnerung auslösen. Da keine RTC vorhanden ist, muss die Zeit nach Neustart erneut zuverlässig synchronisiert werden. Bei fehlender Zeitbasis muss die Oberfläche deutlich warnen, statt einen fehlerhaften Alarmzustand als normal darzustellen. Beim Neustart müssen verpasste Erinnerungen sichtbar gemacht werden. Zeit-, Netzwerk-, Konfigurations- und Speicherfehler dürfen nicht unbemerkt zu stillen Ausfällen führen.

## Referenzen

- [Adafruit PiTFT 2,8″ – resistiver Touchscreen](https://learn.adafruit.com/adafruit-pitft-28-inch-resistive-touchscreen-display-raspberry-pi)
- [Adafruit PiTFT 2,8″ – kapazitiver Touchscreen](https://learn.adafruit.com/adafruit-2-8-pitft-capacitive-touch)
- [Adafruit Raspberry Pi Installer Scripts](https://github.com/adafruit/Raspberry-Pi-Installer-Scripts)
- [Swisscom – Internet und WLAN einrichten (WPS)](https://www.swisscom.ch/de/privatkunden/hilfe/internet/internet-wlan-einrichten.html)
- [systemd-timesyncd](https://www.freedesktop.org/software/systemd/man/latest/systemd-timesyncd.service.html)
- [Pygame-Dokumentation](https://www.pygame.org/docs/)

