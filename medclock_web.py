#!/usr/bin/env python3
"""No-password MedClock configuration for the trusted local WLAN only."""

import argparse
import ipaddress
import secrets
import socket
import time
from datetime import datetime

from flask import Flask, Response, abort, flash, redirect, render_template_string, request, send_file, session, url_for
from medclock_store import Store, ZONE
import medclock_backup_store as backups
from medclock_calendar import month_payload
from medclock_time import current_time_confirmed
from medclock_network import wlan_network
from medclock_wifi import wifi_call, EMPTY
from medclock_tones import TONE_OPTIONS, TONE_IDS, sound_path, MIN_VOLUME, MAX_VOLUME

PAGE = """<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MedClock</title><style>
:root{font-family:system-ui,sans-serif;color:#172c40;background:#f0f4f6;color-scheme:light}
*{box-sizing:border-box}body{margin:0}main{max-width:760px;margin:auto;padding:24px 16px 48px}
header{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:28px}
h1{font-size:2rem;margin:0}h2{font-size:1.35rem;margin:0 0 20px}p{line-height:1.5}
audio{width:100%;margin:8px 0 16px}input[type=range]{width:100%;accent-color:#18664c;height:40px;margin:4px 0 12px}.volume-label{display:flex;justify-content:space-between}section{background:white;padding:22px;border-radius:14px;margin:0 0 18px;box-shadow:0 1px 5px #17344712}
label{font-weight:650;display:block;margin-bottom:5px}input:not([type=checkbox]):not([type=range]),select{font:inherit;padding:12px;border:1px solid #8294a2;border-radius:7px;width:100%;min-height:48px}
form{margin:0}.fields{display:grid;grid-template-columns:minmax(0,1fr) 140px;gap:12px}
.check{display:flex;align-items:center;gap:10px;margin:16px 0}.check input{width:22px;height:22px}
button,.button{font:inherit;font-weight:700;min-height:44px;border:0;border-radius:8px;padding:11px 16px;background:#18664c;color:white;text-decoration:none;cursor:pointer;display:inline-flex;align-items:center;justify-content:center}
.secondary{background:#e7edf2;color:#183648}.danger{background:#fae5e4;color:#922c28}.badge{font-size:.85rem;background:#dcefe3;color:#205c39;padding:8px 10px;border-radius:6px}
.warn{background:#fff0cf;color:#72470d;padding:12px 14px;border-radius:8px;margin-bottom:16px}
.item{display:flex;align-items:center;gap:14px;padding:14px 0;border-top:1px solid #e0e7eb}
.item:first-of-type{border-top:0}.time{font-size:1.45rem;font-weight:750;min-width:72px;font-variant-numeric:tabular-nums}
.details{flex:1;min-width:0;overflow-wrap:anywhere}.muted{color:#586e7c;font-size:.9rem}.actions{display:flex;gap:8px;flex-wrap:wrap}
.calendar-nav{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px}.calendar-nav h3{margin:0}
.calendar-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:5px}.weekday{text-align:center;font-weight:650;color:#536675;font-size:.9rem}
.day{min-height:48px;border-radius:6px;background:#edf1f4;color:#172c40;text-decoration:none;display:flex;align-items:center;justify-content:center;font-size:1.15rem;font-weight:750;border:2px solid transparent}
.day.good,.event.good{background:#c6efd2}.day.late,.event.late{background:#ffd59a}.day.missed,.event.missed{background:#fac2c1}.day.open,.event.open{background:#d7e4ef}.day.other{opacity:.55}.day.selected{border-color:#172c40;box-shadow:0 0 0 1px #172c40}
.legend{display:flex;gap:10px;flex-wrap:wrap;font-size:.85rem;margin:14px 0 20px}.legend span{padding:5px 8px;border-radius:4px}.day-detail h3{margin:12px 0}.event{border-radius:8px;padding:12px;margin:8px 0;background:#edf1f4;display:grid;grid-template-columns:72px 1fr;gap:8px}.event strong{overflow-wrap:anywhere}
@media(max-width:540px){.fields{grid-template-columns:1fr}.item{flex-wrap:wrap}.actions{width:100%;justify-content:flex-end}main{padding:16px 12px}section{padding:16px}}
</style></head><body><main>
<header><h1>MedClock</h1><div class="actions"><a class="button secondary" href="{{ url_for('wifi_page') }}">WLAN</a><a class="button secondary" href="{{ url_for('backup_page') }}">System</a><span class="badge">Lokales WLAN</span></div></header>
{% if not time_ok %}<div class="warn">Uhrzeit noch nicht bestätigt. Warten Sie auf die Zeitsynchronisation.</div>{% endif %}
{% for message in get_flashed_messages() %}<div class="warn">{{ message }}</div>{% endfor %}
{% if removing %}
<section><h2>Erinnerung löschen?</h2><p><strong>{{ removing.name }}</strong> – täglich {{ removing.hhmm }}</p>
<p>Bereits erstellte Erinnerungen und Bestätigungen bleiben im Verlauf.</p>
<form method="post" action="{{ url_for('delete', reminder_id=removing.id) }}">
<input type="hidden" name="csrf" value="{{ csrf }}"><button class="danger">Löschen</button>
<a class="button secondary" href="{{ url_for('index') }}">Abbrechen</a></form></section>
{% else %}
<section><h2>{{ 'Erinnerung bearbeiten' if editing else 'Neue Erinnerung' }}</h2>
<form method="post" action="{{ url_for('save') }}">
<input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="id" value="{{ editing.id if editing else '' }}">
<div class="fields"><div><label for="name">Medikament</label><input id="name" name="name" maxlength="42" required value="{{ editing.name if editing else '' }}" placeholder="Medikamentenname"></div>
<div><label for="hhmm">Uhrzeit</label><input id="hhmm" name="hhmm" type="time" required value="{{ editing.hhmm if editing else '' }}"></div></div>
<label class="check"><input type="checkbox" name="enabled" {% if not editing or editing.enabled %}checked{% endif %}>Tägliche Erinnerung aktiv</label>
<button>Speichern</button> {% if editing %}<a class="button secondary" href="{{ url_for('index') }}">Abbrechen</a>{% endif %}
</form></section>
{% endif %}
<section><h2>Medikamentenplan</h2>
{% for r in reminders %}
<div class="item"><div class="time">{{ r.hhmm }}</div>
<div class="details"><strong>{{ r.name }}</strong><div class="muted">{{ 'Täglich · Aktiv' if r.enabled else 'Inaktiv' }}</div></div>
<div class="actions"><a class="button secondary" href="{{ url_for('index', edit=r.id) }}">Bearbeiten</a><a class="button danger" href="{{ url_for('index', remove=r.id) }}">Löschen</a></div></div>
{% else %}<p class="muted">Noch keine Erinnerungen eingerichtet.</p>{% endfor %}
</section>
<section><h2>Alarmton und Lautstärke</h2>
<form method="post" action="{{ url_for('save_audio') }}">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label for="tone">Alarmton (für alle Erinnerungen)</label>
<select id="tone" name="tone">
{% for key, label in tones %}<option value="{{ key }}" data-url="{{ url_for('sound', tone=key) }}" {% if key == current_tone %}selected{% endif %}>{{ label }}</option>{% endfor %}
</select>
<label for="tonePreview" class="muted" style="margin-top:12px">Probehören am Laptop</label>
<audio id="tonePreview" controls preload="none" src="{{ url_for('sound', tone=current_tone) }}"></audio>
<div class="volume-label"><label for="volume">Lautstärke am Gerät</label><strong id="volumeValue">{{ volume }} %</strong></div>
<input type="range" min="{{ min_volume }}" max="{{ max_volume }}" step="1" id="volume" name="volume" value="{{ volume }}">
<button>Ton und Lautstärke speichern</button>
</form></section>
<section id="kalender"><h2>Erinnerungskalender</h2>
<div class="calendar-nav"><a class="button secondary" href="{{ url_for('index', month=cal.prev_month) }}#kalender" aria-label="Vorheriger Monat">‹</a><h3>{{ cal.month_label }}</h3><a class="button secondary" href="{{ url_for('index', month=cal.next_month) }}#kalender" aria-label="Nächster Monat">›</a></div>
<div class="calendar-grid">
{% for weekday in cal.weekdays %}<div class="weekday">{{ weekday }}</div>{% endfor %}
{% for week in cal.weeks %}{% for cell in week %}
<a class="day {{ cell.status }}{% if not cell.in_month %} other{% endif %}{% if cell.selected %} selected{% endif %}" href="{{ url_for('index', month=cell.month, day=cell.day) }}#kalender" aria-label="{{ cell.day }}: {{ cal.labels[cell.status] }}" title="{{ cal.labels[cell.status] }}"{% if cell.selected %} aria-current="date"{% endif %}>{{ cell.num }}</a>
{% endfor %}{% endfor %}
</div>
<div class="legend"><span class="day good">Bestätigt</span><span class="day late">Zu spät</span><span class="day missed">Verpasst</span><span class="day open">Offen</span><span class="day empty">Keine Daten</span></div>
<div class="day-detail"><h3>{{ cal.day_label }}</h3>
{% for r in cal.rows %}{% set color = 'good' if r.display_status == 'confirmed' else 'open' if r.display_status in ['pending','snoozed','planned'] else r.display_status %}
<div class="event {{ color }}"><div class="time">{{ r.hhmm }}</div><div><strong>{{ r.names|join(', ') }}</strong><div class="muted">{{ cal.labels[r.display_status] }}</div></div></div>
{% else %}<p class="muted">Keine Einträge für diesen Tag.</p>{% endfor %}
</div>
</section></main><script src="{{ url_for(\'tone_script\') }}"></script></body></html>"""


WIFI_PAGE = PAGE.split("</style></head>",1)[0] + """
.profile{padding:18px 0;border-top:1px solid #e0e7eb}.profile:first-of-type{border:0;padding-top:0}
.profile h3{margin:0;font-size:1.2rem;overflow-wrap:anywhere}.profile-top{display:flex;justify-content:space-between;align-items:start;gap:12px}
.form-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.net-name{overflow-wrap:anywhere}
.online{color:#18664c;font-weight:700}.status-line{margin:8px 0}
@media(max-width:540px){.form-grid{grid-template-columns:1fr}.profile-top{flex-wrap:wrap}}
</style>{% if wifi.busy %}<meta http-equiv="refresh" content="3">{% endif %}</head><body><main>
<header><h1>WLAN-Netzwerke</h1><a class="button secondary" href="{{ url_for('index') }}">Zur Uhrplanung</a></header>
{% for message in get_flashed_messages() %}<div class="warn">{{ message }}</div>{% endfor %}
{% if service_error %}<div class="warn">{{ service_error }}</div>{% endif %}
{% if wifi.message %}<div class="{{ 'warn' if wifi.error else 'item' }}">{{ wifi.message }}</div>{% endif %}
<section>
<h2>Verbindung</h2>
{% set active = wifi.profiles|selectattr('active')|list %}
{% if active %}<p class="online net-name">{{ active[0].ssid }} · Verbunden</p>{% else %}<p>Kein verbundenes WLAN gemeldet.</p>{% endif %}
{% if wifi.busy %}<p class="warn">WLAN-Vorgang läuft. Die Seite aktualisiert sich automatisch.</p>{% endif %}
<div class="actions"><a class="button secondary" href="{{ url_for('wifi_page') }}">Aktualisieren</a>
{% if wifi.available and not wifi.busy %}<form method="post" action="{{ url_for('wifi_action') }}"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="scan"><button>WLAN suchen</button></form>{% endif %}
</div></section>
{% if selected and wifi.available and not wifi.busy %}
<section>
{% if operation == 'password' %}
<h2>Passwort ändern</h2><p class="net-name">{{ selected.ssid }}</p><p>Das neue Passwort wird ab der nächsten Verbindung verwendet. Das bisherige Passwort wird nicht angezeigt.</p>
<form method="post" action="{{ url_for('wifi_action') }}"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="password"><input type="hidden" name="uuid" value="{{ selected.uuid }}">
<label for="newpass">Neues WLAN-Passwort</label><input name="password" id="newpass" type="password" required maxlength="64" autocomplete="new-password">
<p class="muted">Passwortübertragung im lokalen HTTP-Netz ist unverschlüsselt. Alternativ lässt sich bei fehlender WLAN-Verbindung das Passwort am TFT eingeben.</p><button>Passwort speichern</button>
{% elif operation == 'connect' %}
<h2>WLAN wechseln?</h2><p class="net-name">{{ selected.ssid }}</p><p>Beim Wechsel wird die Verbindung zum Webinterface möglicherweise unterbrochen. Taster 3 zeigt danach die aktuelle IP-Adresse. Bei fehlgeschlagenem Wechsel wird eine Wiederherstellung versucht.</p>
<form method="post" action="{{ url_for('wifi_action') }}"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="connect"><input type="hidden" name="uuid" value="{{ selected.uuid }}"><button>Jetzt verbinden</button>
{% else %}
<h2>WLAN entfernen?</h2><p class="net-name">{{ selected.ssid }}</p><p>Das WLAN-Profil samt gespeichertem Passwort wird gelöscht. Das aktuell verbundene Profil kann nicht entfernt werden.</p>
<form method="post" action="{{ url_for('wifi_action') }}"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="delete"><input type="hidden" name="uuid" value="{{ selected.uuid }}"><button class="danger">Entfernen</button>
{% endif %}
<a class="button secondary" href="{{ url_for('wifi_page') }}">Abbrechen</a></form>
</section>
{% endif %}
<section><h2>Gespeicherte WLANs</h2>
{% for profile in wifi.profiles %}
<div class="profile">
<div class="profile-top"><div><h3>{{ profile.ssid or profile.name }}</h3><div class="muted">{{ profile.name }} · {{ 'Auto-Verbindung' if profile.auto else 'Nur manuell' }} · Priorität {{ profile.priority }}</div></div>
<span class="badge">{{ 'Verbunden' if profile.active else 'Verfügbar' if profile.visible else 'Nicht in Reichweite' }}</span></div>
{% if wifi.available and not wifi.busy %}
<form method="post" action="{{ url_for('wifi_action') }}">
<input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="settings"><input type="hidden" name="uuid" value="{{ profile.uuid }}">
<div class="form-grid"><div><label for="p{{ loop.index }}">Priorität</label><select name="priority" id="p{{ loop.index }}">
{% if profile.priority not in [100,0,-100] %}<option value="{{ profile.priority }}" selected>Aktuell ({{ profile.priority }})</option>{% endif %}
{% for n,label in [(100,'Bevorzugt'),(0,'Normal'),(-100,'Reserve')] %}<option value="{{ n }}" {% if profile.priority==n %}selected{% endif %}>{{ label }} ({{ n }})</option>{% endfor %}</select></div>
<label class="check"><input type="checkbox" name="auto" {% if profile.auto %}checked{% endif %}>Automatisch verbinden</label></div>
<div class="actions" style="margin-top:12px"><button>Einstellungen speichern</button>
{% if not profile.active %}<a class="button secondary" href="{{ url_for('wifi_page', connect=profile.uuid) }}">Verbinden</a><a class="button danger" href="{{ url_for('wifi_page', remove=profile.uuid) }}">Entfernen</a>{% endif %}
{% if profile.mode in ['wpa-psk','sae'] %}<a class="button secondary" href="{{ url_for('wifi_page', password=profile.uuid) }}">Passwort ändern</a>{% endif %}</div>
</form>{% endif %}
</div>{% else %}<p class="muted">Noch keine WLAN-Profile gemeldet.</p>{% endfor %}
<p class="muted">NetworkManager wählt bei fehlender Verbindung das verfügbare automatische Profil mit der höchsten Priorität. Eine funktionierende Verbindung wird nicht allein wegen eines höher priorisierten WLANs unterbrochen.</p></section>
<section><h2>Verfügbare WLANs</h2>
{% for net in wifi.networks %}<div class="item"><div class="details"><strong>{{ net.ssid }}</strong><div class="muted">{{ net.strength }} % · {{ 'Gespeichert' if net.saved else 'WPA2-Personal' if net.mode=='wpa-psk' else 'WPA3-Personal' if net.mode=='sae' else 'Nicht unterstützt' }}</div></div></div>
{% else %}<p class="muted">Keine WLANs gefunden. Bei Bedarf erneut nach WLANs suchen.</p>{% endfor %}</section>
{% if wifi.available and not wifi.busy %}
<section><h2>WLAN hinzufügen</h2>
<form method="post" action="{{ url_for('wifi_action') }}">
<input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="add">
<div class="form-grid"><div><label for="ssid">WLAN-Name</label><input name="ssid" id="ssid" required maxlength="32" list="wifi-ssids" autocomplete="off">
<datalist id="wifi-ssids">{% for net in wifi.networks if not net.saved and net.mode != 'unsupported' %}<option value="{{ net.ssid }}">{% endfor %}</datalist></div>
<div><label for="mode">Sicherheit</label><select name="mode" id="mode"><option value="wpa-psk">WPA2-Personal</option><option value="sae">WPA3-Personal (wenn unterstützt)</option></select></div></div>
<label for="password" style="margin-top:12px">WLAN-Passwort</label><input name="password" id="password" type="password" maxlength="64" required autocomplete="new-password">
<label class="check"><input type="checkbox" name="hidden">Verstecktes WLAN</label><label class="check"><input type="checkbox" name="connect">Direkt verbinden (IP kann wechseln)</label>
<p class="muted">Ohne direkten Verbindungsversuch wird das Profil gespeichert und bei Bedarf automatisch verwendet. Die Zugangsdaten werden nicht angezeigt. Passworteingabe über lokales HTTP ist unverschlüsselt; alternativ bei fehlender WLAN-Verbindung am TFT eingeben.</p>
<button>WLAN speichern</button></form></section>
{% endif %}
</main></body></html>"""


BACKUP_PAGE = PAGE.split("</style></head>",1)[0] + """
.backup-time{font-weight:700;font-variant-numeric:tabular-nums}.restore-list{margin:10px 0;padding-left:20px}
</style>{% if busy %}<meta http-equiv="refresh" content="5">{% endif %}</head><body><main>
<header><h1>System</h1><a class="button secondary" href="{{ url_for('index') }}">Zurück</a></header>
{% for message in get_flashed_messages() %}<div class="warn">{{ message }}</div>{% endfor %}
<section><h2>Automatische Sicherung</h2>
{% if connected %}<span class="badge">VPS erreichbar</span>{% elif state.status=='inactive' %}<p class="warn">Backup-Dienst noch nicht verbunden.</p>
{% else %}<p class="warn">VPS momentan nicht bestätigt erreichbar. Änderungen bleiben lokal gespeichert.</p>{% endif %}
<p>Medikamentenplan, Alarmton und Lautstärke werden bei Änderungen automatisch auf dem VPS gesichert. Maximal fünf Versionen.</p>
{% if state.pending %}<p class="warn">{{ state.pending }} Sicherung{{ 'en' if state.pending!=1 else '' }} warten auf Übertragung.</p>{% endif %}
{% if state.catalog_at %}<p class="muted">Letzte VPS-Abfrage: {{ stamp(state.catalog_at) }}</p>{% endif %}
<div class="actions"><form method="post" action="{{ url_for('backup_action') }}"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="manual"><button>Jetzt sichern</button></form>
<a class="button secondary" href="{{ url_for('backup_page') }}">Aktualisieren</a></div>
<p class="muted">Medikamentennamen werden unverschlüsselt auf deinem VPS gespeichert (Übertragung per HTTPS). Einnahmehistorie, WLAN-Zugangsdaten und Tokens werden nicht gesichert.</p></section>

{% if restore %}
<section><h2>Wiederherstellung</h2>
{% if restore.state=='requested' %}<p>Die ausgewählte Sicherung wird vom VPS geladen. Der aktuelle Plan bleibt unverändert.</p>
{% elif restore.state=='error' %}<p class="warn">{{ restore.message }}</p>
{% elif restore.state=='ready' %}
<p>Bitte den gesamten wiederherzustellenden Plan prüfen:</p>
{% for row in restore.config.reminders %}
<div class="item"><strong class="time">{{ row.hhmm }}</strong><div class="details"><strong>{{ row.name }}</strong><div class="muted">{{ 'Aktiv' if row.enabled else 'Inaktiv' }}</div></div></div>
{% else %}<p class="warn">Diese Sicherung enthält keine Erinnerungen.</p>{% endfor %}
<p>Alarmton: <strong>{{ tone_names[restore.config.tone] }}</strong> · Lautstärke: <strong>{{ restore.config.volume }} %</strong></p>
<p class="warn">Der bestehende Medikamentenplan wird ersetzt. Bereits erstellte Erinnerungen und bestätigte Einnahmen bleiben unverändert.</p>
{% if time_ok %}
<form method="post" action="{{ url_for('backup_action') }}">
<input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="apply"><input type="hidden" name="request_id" value="{{ restore.request_id }}">
<label class="check"><input type="checkbox" name="confirm" required>Ich habe den Plan geprüft und möchte diese Einstellungen übernehmen.</label>
<button class="danger">Einstellungen wiederherstellen</button></form>
{% else %}<p class="warn">Wiederherstellung erst nach bestätigter Uhrzeit möglich.</p>{% endif %}
{% endif %}
<form style="margin-top:12px" method="post" action="{{ url_for('backup_action') }}"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="cancel"><input type="hidden" name="request_id" value="{{ restore.request_id }}"><button class="secondary">Abbrechen</button></form>
</section>{% endif %}

<section><h2>Letzte fünf Backups auf dem VPS</h2>
{% for row in state.catalog %}<div class="item"><div class="details"><div class="backup-time">{{ stamp(row.received_at) }}{% if loop.first %} · Neueste{% endif %}</div><div class="muted">{{ kinds[row.kind] }} · Erstellt {{ stamp(row.created_at) }}</div></div>
{% if not restore %}
<form method="post" action="{{ url_for('backup_action') }}"><input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="op" value="preview"><input type="hidden" name="backup_id" value="{{ row.backup_id }}"><button class="secondary">Ansehen / Restore</button></form>
{% endif %}</div>
{% else %}<p class="muted">Noch keine Sicherung vom VPS bestätigt.</p>{% endfor %}
</section></main></body></html>"""


def create_app(store, address, network):
    app = Flask(__name__)
    app.secret_key = secrets.token_bytes(32)
    app.config.update(MAX_CONTENT_LENGTH=16384, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict")
    hostname = socket.gethostname().lower()
    allowed_hosts = {address, hostname, hostname + ".local"}

    @app.before_request
    def local_only():
        try:
            peer = ipaddress.ip_address(request.remote_addr or "")
        except ValueError:
            abort(403)
        if peer not in network or request.host.split(":")[0].lower() not in allowed_hosts:
            abort(403)
        if request.method == "POST":
            token = session.get("csrf", "")
            supplied = request.form.get("csrf", "")
            if not token or not supplied.isascii() or not secrets.compare_digest(token, supplied):
                abort(403)

    @app.after_request
    def privacy(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; media-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        return response

    @app.get("/healthz")
    def health():
        # No patient or medication data. Same LAN/host guard as other routes.
        store.audio_settings()
        return Response("ok\n", mimetype="text/plain")

    @app.get("/")
    def index():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        rows = store.reminders()
        edit_id = request.args.get("edit", type=int)
        remove_id = request.args.get("remove", type=int)
        tone, volume = store.audio_settings()
        now = time.time()
        cal = month_payload(store, datetime.fromtimestamp(now, ZONE).date(), now, request.args.get("month", ""), request.args.get("day", ""))
        return render_template_string(PAGE, csrf=session["csrf"], reminders=rows,
                                      tones=TONE_OPTIONS, current_tone=tone, volume=volume,
                                      min_volume=MIN_VOLUME, max_volume=MAX_VOLUME,
                                      editing=next((r for r in rows if r["id"] == edit_id), None),
                                      removing=next((r for r in rows if r["id"] == remove_id), None),
                                      time_ok=current_time_confirmed(), cal=cal)

    @app.get("/wlan")
    def wifi_page():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        wifi, service_error = wifi_call("status")
        wifi = wifi or dict(EMPTY)
        selected = None
        operation = None
        for param, action in (("connect","connect"),("password","password"),("remove","delete")):
            identifier=request.args.get(param,"")
            if identifier:
                selected=next((p for p in wifi["profiles"] if p["uuid"]==identifier),None)
                operation=action
                break
        if selected and (operation=="delete" and selected["active"] or
                         operation=="password" and selected["mode"] not in ("wpa-psk","sae")):
            selected=None
        return render_template_string(WIFI_PAGE,csrf=session["csrf"],wifi=wifi,
                                      service_error=service_error,selected=selected,operation=operation)

    @app.post("/wlan")
    def wifi_action():
        # LAN-only, CSRF-protected configuration. Expose only this explicit
        # allowlist, not the offline recovery operations of the TFT.
        op=request.form.get("op","")
        try:
            if op=="scan":
                args={}
            elif op=="add":
                args={"ssid":request.form.get("ssid",""),"mode":request.form.get("mode",""),
                      "password":request.form.get("password",""),"hidden":request.form.get("hidden")=="on",
                      "connect":request.form.get("connect")=="on"}
            elif op=="settings":
                args={"uuid":request.form.get("uuid",""),"priority":int(request.form.get("priority","")),
                      "auto":request.form.get("auto")=="on"}
            elif op in ("connect","delete"):
                args={"uuid":request.form.get("uuid","")}
            elif op=="password":
                args={"uuid":request.form.get("uuid",""),"password":request.form.get("password","")}
            else:
                abort(400)
            state,error=wifi_call(op,**args)
            if error:
                flash(error)
        except ValueError:
            flash("Ungültige WLAN-Einstellung.")
        return redirect(url_for("wifi_page"))

    @app.get("/system")
    def backup_page():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        state=backups.view(store)
        restore=state["restore"]
        connected=bool(state["status"]=="online" and state["catalog_at"] and time.time()-state["catalog_at"]<150)
        busy=bool((state["pending"] or (restore and restore["state"]=="requested")) and
                  not (restore and restore["state"]=="ready") and state["status"]!="inactive")
        kinds={"initial":"Erstsicherung","plan":"Medikamentenplan","audio":"Ton / Lautstärke",
               "manual":"Manuell","restore":"Wiederherstellung"}
        def stamp(value):
            return datetime.fromtimestamp(value,ZONE).strftime("%d.%m.%Y · %H:%M:%S")
        return render_template_string(BACKUP_PAGE,csrf=session["csrf"],state=state,restore=restore,
                                      connected=connected,busy=busy,time_ok=current_time_confirmed(),
                                      kinds=kinds,stamp=stamp,tone_names=dict(TONE_OPTIONS))

    @app.post("/system/backup")
    def backup_action():
        op=request.form.get("op","")
        try:
            if op=="manual":
                backups.manual(store)
                flash("Backup lokal gespeichert; wird automatisch übertragen.")
            elif op=="preview":
                backups.request_restore(store,request.form.get("backup_id",""))
            elif op=="cancel":
                backups.cancel_restore(store,request.form.get("request_id",""))
            elif op=="apply":
                if request.form.get("confirm")!="on":
                    raise ValueError("Bitte Wiederherstellung ausdrücklich bestätigen.")
                if not current_time_confirmed():
                    raise ValueError("Bitte auf die Zeitsynchronisation warten.")
                backups.apply_restore(store,request.form.get("request_id",""))
                flash("Einstellungen wiederhergestellt. Einnahmehistorie bleibt unverändert.")
            else:
                abort(400)
        except ValueError as exc:
            flash(str(exc))
        return redirect(url_for("backup_page"))

    @app.get("/sounds/<tone>.wav")
    def sound(tone):
        if tone not in TONE_IDS:
            abort(404)
        return send_file(sound_path(tone), mimetype="audio/wav", conditional=True)

    @app.get("/tone-controls.js")
    def tone_script():
        return Response("""
const choice = document.getElementById('tone');
const player = document.getElementById('tonePreview');
const volume = document.getElementById('volume');
const value = document.getElementById('volumeValue');
if (choice && player && volume && value) {
  const updateVolume = () => {
    value.textContent = volume.value + ' %';
    player.volume = Number(volume.value) / 100;
  };
  choice.addEventListener('change', () => {
    player.pause();
    player.src = choice.selectedOptions[0].dataset.url;
    player.load();
    updateVolume();
  });
  volume.addEventListener('input', updateVolume);
  updateVolume();
}
""", mimetype="application/javascript")

    @app.post("/audio")
    def save_audio():
        try:
            store.save_audio_settings(request.form.get("tone", ""), int(request.form.get("volume", "")))
            flash("Alarmton und Lautstärke gespeichert.")
        except ValueError as exc:
            flash(str(exc))
        return redirect(url_for("index"))

    @app.post("/save")
    def save():
        if not current_time_confirmed():
            flash("Uhrzeit noch nicht bestätigt. Bitte später erneut speichern.")
            return redirect(url_for("index"))
        try:
            raw_id = request.form.get("id", "")
            store.save(request.form.get("name", ""), request.form.get("hhmm", ""),
                       request.form.get("enabled") == "on", int(raw_id) if raw_id else None)
        except ValueError as exc:
            flash(str(exc))
        return redirect(url_for("index"))

    @app.post("/delete/<int:reminder_id>")
    def delete(reminder_id):
        store.delete(reminder_id)
        return redirect(url_for("index"))

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", default="wlan0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    import os
    if os.geteuid() == 0:
        parser.error("Bitte als normaler Benutzer ohne sudo starten.")
    from waitress import serve
    address, network = wlan_network(args.interface)
    app = create_app(Store(), address, network)
    print(f"MedClock: http://{address}:{args.port} (kein Passwort, nur lokales Subnetz {network})", flush=True)
    serve(app, host=address, port=args.port, threads=2)


if __name__ == "__main__":
    main()
