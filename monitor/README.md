# MedClock Monitor (V0.7)

Optional für genau ein Gerät. Der Pi steuert Alarme und Bestätigungen lokal. Die Monitor-Telemetrie speichert Geräte-ID, Zeitplan (Gruppenzeiten), Zeit-/Dienststatus und Bestätigungen. Seit V0.7 werden zusätzlich auf ausdrücklichen Wunsch die letzten fünf Konfigurationsbackups inklusive Medikamentennamen im Klartext im VPS-Datenvolume gespeichert; der Transport ist HTTPS. Das Dashboard zeigt nur Backup-Metadaten, keine Medikamentennamen. Auch diese Daten sind sensibel. Push-Nachrichten enthalten Uhrzeit und Status, keine Namen. Pushover ist ein Drittanbieter. Keine Fernsteuerung, kein öffentliches Einstellungsinterface, kein Passwort für das lokale Pi-Webinterface; die Monitor-API ist token-geschützt und das neue öffentliche, rein lesende Dashboard hat ein separates Passwort.

## V0.7 – Konfigurations-Backups

```bash
cd /opt/medclock-monitor
git pull --ff-only
cd monitor
sudo docker compose up -d --build
sudo docker compose ps
curl -fsS https://medclock.lmjp.ch/healthz
```

Die bestehende `.env`, das Volume `monitor-data` und die Nginx-Konfiguration bleiben erhalten. Beim Containerstart wird die zusätzliche Tabelle automatisch angelegt. Nicht `down -v` verwenden. Die API nimmt über denselben Geräte-Token, TLS und dieselbe Geräte-ID maximal fünf Konfigurationsstände entgegen; auf dem VPS nur lesende Metadaten im Dashboard, kein Fern-Restore. Ein Restore wird im lokalen Pi-Webinterface unter **System** ausgewählt, geladen, geprüft und bewusst bestätigt. Der API-Token ist auch zum Lesen der sensiblen Backup-Inhalte berechtigt und muss geheim bleiben. Auch Host-/Volume-Sicherungen des VPS können ältere Daten enthalten.

Pi-Update und Ablauf: [V0.7 im Projekt-README](../README.md#v07--automatische-backups). Bei neuer SD-Karte bleiben die VPS-Backups unabhängig vom Monitor-Stream verfügbar; die Monitor-Stream-Zuordnung muss separat korrekt wiederhergestellt werden.


## Dashboard aktivieren / bestehende VPS-Installation aktualisieren

Das Dashboard unter https://medclock.lmjp.ch/ zeigt den letzten Keepalive, den gemeldeten Gerätezustand, die heutigen Gruppen, deren Bestätigungsstatus, Kalender mit Tagesdetails und die letzten 30 Monitor-Meldungen. Die Standardansicht aktualisiert sich alle 60 Sekunden; ausgewählte frühere Tage bleiben auf der Seite, bis man selbst weiter navigiert. Vergangene Tage beruhen ausschliesslich auf empfangenen Ereignissen; fehlende Daten bedeuten nicht automatisch eine verpasste Erinnerung. Die Anzeige beurteilt keine tatsächliche Medikamenteneinnahme.

Die separate Browseranmeldung (HTTP Basic über HTTPS) ist deaktiviert, solange kein gültiges Dashboard-Passwort konfiguriert ist. Das Passwort muss mindestens 16 Zeichen haben, darf keinem API-Token entsprechen und sollte zufällig generiert werden. Benutzername standardmässig `medclock`. Nie über unverschlüsseltes HTTP anmelden. Der Browser kann die Anmeldung bis zum Schliessen der Sitzung behalten; bei gemeinsam genutzten Geräten ein privates Browserfenster verwenden. Kein eigener Logout-Endpunkt.

Auf einem **bereits eingerichteten VPS** mit funktionierendem HTTPS:

```bash
cd /opt/medclock-monitor/monitor
git pull --ff-only
umask 077
chmod 600 .env
if ! grep -Eq '^MONITOR_DASHBOARD_PASSWORD=.{16,}$' .env; then
  sed -i '/^MONITOR_DASHBOARD_PASSWORD=/d' .env
  printf 'MONITOR_DASHBOARD_PASSWORD=%s\n' "$(openssl rand -hex 16)" >> .env
fi
sudo docker compose up -d --build api
curl -fsS https://medclock.lmjp.ch/healthz
curl -s -o /dev/null -w '%{http_code}\n' https://medclock.lmjp.ch/
```

Bei der zweiten Abfrage ohne Anmeldung wird HTTP 401 erwartet. Das Passwort nur lokal auf dem VPS ablesen:

```bash
sed -n 's/^MONITOR_DASHBOARD_PASSWORD=//p' .env
```

Anschliessend die HTTPS-Adresse im Browser aufrufen und den Benutzer `medclock` sowie das generierte Passwort eingeben. Optional `MONITOR_DASHBOARD_USER` in .env anpassen. Keine Zugangsdaten an Dritte weitergeben, in Git committen oder in den Chat kopieren. HTTPS und die automatische HTTP-zu-HTTPS-Weiterleitung in nginx beibehalten. Keine neue Datenbank, keine Port- oder nginx-Änderung, kein Pi-Update nötig. Nur der API-Container muss aktualisiert werden; der Worker läuft weiter.

## 1. VPS

Voraussetzung: Docker Compose, nginx, Certbot; DNS-A-Record für `medclock.lmjp.ch` zeigt auf den VPS. Port 8787 muss frei sein. Port 8080 bleibt anderen Apps vorbehalten. Bei einer neuen Installation:

```bash
sudo install -d -m0750 -o "$(id -un)" -g "$(id -gn)" /opt/medclock-monitor
git clone https://github.com/bombadi/medclock.git /opt/medclock-monitor
cd /opt/medclock-monitor/monitor
# Nur bei Ersteinrichtung: erzeugt zwei unterschiedliche Tokens, ohne sie auszugeben.
umask 077
if [ ! -e .env ]; then
{
  printf 'MEDCLOCK_DEVICE_ID=medclock-01\n'
  printf 'MEDCLOCK_API_TOKEN=%s\n' "$(openssl rand -hex 32)"
  printf 'MONITOR_ADMIN_TOKEN=%s\n' "$(openssl rand -hex 32)"
  printf 'PUSHOVER_APP_TOKEN=\nPUSHOVER_USER_KEY=\n'
} > .env
fi
docker compose up -d --build
docker compose ps
curl --fail http://127.0.0.1:8787/healthz
```

Falls .env bereits existiert, wird sie nicht überschrieben (die Tokens werden auf dem Pi benötigt).

Separater nginx-VHost, zunächst HTTP, z.B. `/etc/nginx/sites-available/medclock`:

```nginx
server {
    listen 80;
    server_name medclock.lmjp.ch;
    client_max_body_size 256k;
    location / {
        proxy_pass http://127.0.0.1:8787;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 15s;
    }
}
```

```bash
sudo ln -s /etc/nginx/sites-available/medclock /etc/nginx/sites-enabled/medclock
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d medclock.lmjp.ch --redirect
curl --fail https://medclock.lmjp.ch/healthz
```

Nur ein öffentliches HTTPS-Ziel, keine Portweiterleitung am Heimrouter. Der Dienst auf Port 8787 lauscht am VPS ausschliesslich auf Loopback. Die Health-URL ist ohne Authentifizierung erreichbar, enthält aber keine Gerätedaten. Status-API liefert Daten nur mit separatem Admin-Token. Beispiel direkt auf dem VPS:

```bash
cd /opt/medclock-monitor/monitor
set +x
curl --fail -sS -H "Authorization: Bearer $(sed -n 's/^MONITOR_ADMIN_TOKEN=//p' .env)" http://127.0.0.1:8787/api/v1/status | python3 -m json.tool
```

## 2. iPhone (optional, Pushover)

1. App [Pushover](https://pushover.net/) auf dem iPhone installieren, Account anmelden, Benachrichtigungen erlauben.
2. Im Pushover-Webkonto den User Key ablesen und eine Anwendung namens MedClock registrieren.
3. Diese beiden Werte **nur lokal auf dem VPS** in `.env` eintragen: `PUSHOVER_APP_TOKEN` und `PUSHOVER_USER_KEY`. Nicht auf GitHub, nicht im Chat und nicht auf dem Pi speichern.
4. `docker compose up -d --force-recreate` und `docker compose exec worker python app.py test-push`.

Ohne beide Werte werden Ereignisse nur protokolliert. Falls beide Werte eingetragen sind, werden Push-Fails mit Backoff wiederholt. Bei einem Absturz unmittelbar nach erfolgreichem Push kann dieselbe Meldung erneut ankommen. Meldungen sind nicht garantiert, beispielsweise bei VPS-/Push-Dienstausfall oder iPhone-Einstellungen. Keine nachzuholenden Medikationsanweisungen.

## 3. Pi

```bash
cd ~/medclock
git pull --ff-only
python3 -m unittest -v test_medclock test_monitor
sync
sudo systemctl restart medclock medclock-web
sudo test -e /etc/medclock-monitor.env || sudo install -m0600 /dev/null /etc/medclock-monitor.env
sudoedit /etc/medclock-monitor.env
```

Die Datei enthält (API-Token aus VPS-.env lokal übernehmen; nicht den Admin-Token):

```dotenv
MEDCLOCK_MONITOR_URL=https://medclock.lmjp.ch/api/v1/sync
MEDCLOCK_DEVICE_ID=medclock-01
MEDCLOCK_API_TOKEN=HIER_DEN_GERAETE_TOKEN_EINTRAGEN
```

```bash
bash install-monitor.sh
systemctl status medclock-monitor --no-pager
journalctl -u medclock-monitor -n 30 --no-pager
```

Keine Änderung am Hardware-Watchdog. Die Aktivierung erzeugt eine persistente SQLite-Outbox, die mit lokalen Ereignissen atomar geschrieben und nach Server-Ack geleert wird. Bei Neuregistrierung werden die bereits vorhandenen Ereignisse des aktuellen Tages übertragen, ab dann neue Statusänderungen. Keepalive etwa alle 60 s, Status-/Zeitplanänderungen innerhalb weniger Sekunden bei verfügbarer Verbindung, Fehler mit Backoff wiederholt. Bei abweichender Uhrzeit/TLS-Problemen ist keine verlässliche Übertragung möglich. Ein Ersatz der Pi-Datenbank erzeugt einen neuen Stream: der VPS lehnt diesen absichtlich bis zur manuellen Neuregistrierung (mit Datensicherung) ab.

## 4. Verhalten

- Nach erster erfolgreicher Registrierung: offline nach 5 Minuten ohne Keepalive, einmalige Meldung und Entwarnung.
- Zeit- oder Displaydienstfehler nach 2 Minuten anhaltend, einmalige Meldung und Entwarnung.
- Fehlende Bestätigung frühestens 15 Minuten plus 2 Minuten Übertragungsreserve nach ursprünglicher Fälligkeit bzw. Schlummerzeit. Nur wenn Synchronisierung aktuell, Zeit und GUI gesund und alle ausstehenden Ereignisse übertragen sind. Meldet „keine Bestätigung empfangen“, nicht „Medikament nicht eingenommen“.
- Nachträgliche Bestätigung am selben Tag nach einem entsprechenden Alarm: Entwarnung. Kein Erinnerungsstau nach Mitternacht. Reguläre Bestätigungen ohne Push.
- Keine neue fehlende-Bestätigung-Meldung bei Offlinezustand. Bei minutenlang fehlendem Heartbeat wird primär die Erreichbarkeit gemeldet.
- Serverzustand bleibt im Docker-Volume monitor-data erhalten; der Worker ist unabhängig vom Pi. Gruppen und geschlossene Vorfälle werden bei gesundem Sync-Kontext nach etwa einem Monat bereinigt. Empfangs-IDs bleiben zur Deduplizierung gespeichert.
- Kein Backup der Einnahmehistorie oder des gesamten VPS, kein externer VPS-Watchdog. Für eine komplette Überwachung auch des VPS wäre eine unabhängige Überwachung nötig. Für geplante Abwesenheit ist noch keine Pausenfunktion implementiert.
- Der Monitor ist eine Zusatzfunktion für einen experimentellen Erinnerungswecker, kein Nachweis der tatsächlichen Einnahme und kein Ersatz für eine unabhängige Erinnerung.

Tests: im Repository `python3 -m unittest -v test_backup test_medclock test_monitor test_dashboard`. API, Worker-Logik, Outbox und Dashboard (Authentifizierung, Status-/Kalenderlogik, HTML-Escaping, read-only Datenzugriff) werden ohne externe Dienste getestet; Darstellung im Browser, Docker, TLS und reale Hardware/Push-Zustellung separat erproben.
