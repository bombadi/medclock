"""Read-only, password-protected browser view of the monitor database."""
import base64
import binascii
import calendar
import hmac
import json
import os
import re
import sqlite3
from datetime import date, datetime, time as daytime
from html import escape
from urllib.parse import parse_qs, urlencode
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Zurich")
MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember")
WEEKDAYS = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
LABELS = {"confirmed": "Bestätigt", "late": "Zu spät bestätigt", "missed": "Verpasst",
          "pending": "Offen", "snoozed": "Verschoben", "planned": "Geplant",
          "unknown": "Status ausstehend", "good": "Bestätigt", "open": "Offen / geplant",
          "empty": "Keine Daten"}
STYLE = """
:root{color-scheme:light;--bg:#f1f5f4;--paper:#fff;--ink:#172a35;--muted:#526571;--line:#dde7e6;
--teal:#116b58;--teal-light:#ddefe8;--green:#17634c;--orange:#94530b;--red:#a32d37;
font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-size:16px;line-height:1.5}
a{color:inherit;text-decoration:none}
a:focus-visible{outline:3px solid #096d89;outline-offset:3px}
main{max-width:1180px;margin:auto;padding:32px 26px 48px}
h1,h2,h3,p{margin:0}
h1{font-size:clamp(1.55rem,4vw,2rem);font-weight:720;letter-spacing:-.04em}
h2{font-size:1.15rem;letter-spacing:-.02em;font-weight:680}
h3{font-size:1rem;font-weight:680}
.muted{color:var(--muted)}
.small{font-size:.83rem}
.header{display:flex;justify-content:space-between;align-items:center;gap:18px;margin-bottom:24px}
.brand{display:flex;align-items:center;gap:13px}
.mark{background:#125f50;color:white;width:46px;height:46px;border-radius:13px;display:grid;place-items:center;flex:none}
.mark svg{width:26px;height:26px}
.header-actions{display:flex;align-items:center;gap:12px}
.action{display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:44px;padding:0 14px;background:white;border:1px solid #c9dad6;border-radius:10px;font-weight:600;font-size:.9rem;white-space:nowrap}
.action:hover{background:#e5f0eb}
.action svg{width:18px;height:18px;flex:none}
.statusbar{display:flex;align-items:center;gap:15px;justify-content:space-between;background:#173d38;color:white;border-radius:16px;padding:19px 23px;margin:0 0 20px}
.statusbar.warning{background:#634222}.statusbar.danger{background:#742a34}.statusbar.neutral{background:#394954}
.statuscopy{display:flex;gap:12px;align-items:center}
.statusdot{width:12px;height:12px;border-radius:50%;background:#a4f5ce;box-shadow:0 0 0 5px #ffffff28;flex:none}
.warning .statusdot{background:#ffd18b}.danger .statusdot{background:#ffb5bd}.neutral .statusdot{background:#d0dbe3}
.statusbar h2{font-size:1.16rem}.statusbar .small{color:#f0f6f5}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:13px;margin-bottom:20px}
.stat,.panel{background:var(--paper);border:1px solid var(--line);border-radius:15px;min-width:0}
.stat{padding:17px 19px;display:grid;gap:3px;align-content:start}
.stat .value{font-size:1.85rem;line-height:1.2;font-weight:700;letter-spacing:-.045em;overflow-wrap:anywhere}
.stat .value.textvalue{font-size:1.25rem;letter-spacing:-.02em;padding:4px 0}
.stat .value.green{color:var(--green)}.stat .value.red{color:var(--red)}.stat .value.orange{color:var(--orange)}
.content{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px;align-items:start}
.panel{padding:22px 23px}
.panelhead{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:15px}
.calendarhead{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:16px 0 12px}
.nav{display:grid;place-items:center;border:1px solid #ccd9d6;border-radius:10px;width:43px;height:43px;font-size:1.5rem;font-weight:600;line-height:1}
.nav:hover{background:#e5f0eb}
.calendar{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px}
.weekday{font-size:.76rem;text-transform:uppercase;font-weight:650;color:var(--muted);text-align:center;padding:3px 0}
.day{display:grid;place-items:center;gap:4px;min-height:48px;border:1px solid #e1e9e8;background:#f2f5f5;border-radius:8px;position:relative;font-size:1rem;font-weight:590;padding:5px 0;color:#334851}
.day.good{background:#d8eee2;border-color:#c2e2d1;color:#18593f}
.day.late{background:#fce7c6;border-color:#f2d5a1;color:#824709}
.day.missed{background:#f9dce0;border-color:#f1c4cc;color:#8d2630}
.day.open{background:#e5ecee;border-color:#cfdddf;color:#395866}
.day.selected{outline:2px solid #176b58;outline-offset:-2px;box-shadow:inset 0 0 0 3px white;font-weight:750}
.day.today:not(.selected){border:2px solid #447d6f}
.day.other{border-color:transparent;background:transparent;color:#75878c;font-weight:400}
.day:hover:not(.other){filter:brightness(.96)}
.legend{display:flex;flex-wrap:wrap;gap:8px 13px;margin-top:16px;font-size:.76rem;color:var(--muted)}
.legend-item{display:flex;align-items:center;gap:6px}
.swatch{width:12px;height:12px;display:inline-block;border-radius:3px;border:1px solid #c6d3d2;background:#f2f5f5}
.swatch.good{background:#d8eee2;border-color:#a8d2ba}.swatch.late{background:#fce7c6;border-color:#e8bc75}.swatch.missed{background:#f9dce0;border-color:#e5adb5}.swatch.open{background:#e5ecee}
.eventlist{display:grid;gap:0}
.group{display:grid;grid-template-columns:68px minmax(0,1fr);gap:12px;padding:16px 0;border-bottom:1px solid var(--line);align-items:start}
.group:first-child{padding-top:5px}.group:last-child{border:0;padding-bottom:0}
.group time{font-size:1.35rem;font-weight:680;line-height:1.4;letter-spacing:-.025em;font-variant-numeric:tabular-nums}
.groupdetail{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;justify-content:space-between;min-height:32px}
.groupdetail p{flex-basis:100%}
.pill{display:inline-flex;align-items:center;gap:6px;width:max-content;max-width:100%;border-radius:99px;background:#edf2f2;color:#455b63;padding:5px 10px;font-weight:650;font-size:.8rem;line-height:1.3}
.pill:before{content:"";width:7px;height:7px;border-radius:50%;background:currentColor;flex:none}
.pill.confirmed,.pill.good{background:#def0e7;color:#17634c}
.pill.late,.pill.snoozed{background:#fbecd6;color:#875019}
.pill.missed{background:#fae0e3;color:#a32d37}
.note{padding:12px 14px;border-radius:9px;background:#edf3f1;font-size:.86rem;color:#455e63;margin-top:16px}
.note.alert{background:#fff0e1;color:#794715}
.empty-message{padding:20px 4px 22px;text-align:center;color:var(--muted)}
.noticepanel{margin-top:20px}
.notice{display:grid;grid-template-columns:130px minmax(0,1fr) auto;gap:14px;align-items:center;border-bottom:1px solid var(--line);padding:14px 0;font-size:.91rem}
.notice:last-child{border-bottom:0;padding-bottom:0}
.notice time{font-variant-numeric:tabular-nums;color:var(--muted);font-size:.84rem}
.incidents{display:grid;gap:7px;padding:13px 17px;background:#fff0e1;border:1px solid #f0ceab;border-radius:12px;margin-bottom:20px;color:#794715}
.incidents p{font-size:.9rem}
footer{margin-top:22px;display:flex;flex-wrap:wrap;gap:6px 20px;justify-content:space-between;color:var(--muted);font-size:.79rem}
@media(max-width:820px){main{padding:24px 16px 36px}.content{grid-template-columns:1fr}.stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:460px){main{padding:17px 12px 32px}.header{gap:7px;margin-bottom:17px}.brand{gap:9px}.mark{width:38px;height:38px;border-radius:10px}.mark svg{width:22px;height:22px}.header .action{padding:0 10px}.header-actions .refresh-label{display:none}.statusbar{padding:16px;gap:10px;align-items:flex-start;flex-wrap:wrap}.statusbar .updated{margin-left:24px}.stats{gap:8px;margin-bottom:13px}.stat{padding:13px}.stat .value{font-size:1.5rem}.stat .value.textvalue{font-size:1.1rem}.content{gap:13px}.panel{padding:17px 14px}.calendar{gap:4px}.day{min-height:44px}.noticepanel{margin-top:13px}.notice{grid-template-columns:1fr auto;gap:3px 8px}.notice time{grid-column:1/-1}.notice .pill{font-size:.72rem}.group{grid-template-columns:57px minmax(0,1fr);gap:9px}.group time{font-size:1.16rem}.legend{gap:6px 10px}}
@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto}}
"""


def e(value):
    return escape(str(value), quote=True)


def configured_credentials():
    user = os.environ.get("MONITOR_DASHBOARD_USER", "medclock")
    password = os.environ.get("MONITOR_DASHBOARD_PASSWORD", "")
    reserved = (os.environ.get("MEDCLOCK_API_TOKEN", ""), os.environ.get("MONITOR_ADMIN_TOKEN", ""))
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,40}", user) or len(password) < 16 or password in reserved or "CHANGE_ME" in password:
        return None
    return (user + ":" + password).encode("utf-8")


def authenticated(environ, expected):
    scheme, _, encoded = environ.get("HTTP_AUTHORIZATION", "").partition(" ")
    if scheme.lower() != "basic" or len(encoded) > 4096:
        return False
    try:
        return hmac.compare_digest(base64.b64decode(encoded, validate=True), expected)
    except (ValueError, binascii.Error):
        return False


def page_dates(query, today):
    try:
        if len(query) > 1024:
            raise ValueError
        args = parse_qs(query, max_num_fields=8)
    except ValueError:
        args = {}
    try:
        value = args.get("month", [""])[0]
        month = date.fromisoformat(value+"-01") if re.fullmatch(r"[0-9]{4}-[0-9]{2}", value) else today.replace(day=1)
        if not 1901 <= month.year <= 2098 or month > today.replace(day=1):
            month = today.replace(day=1)
    except ValueError:
        month = today.replace(day=1)
    default_day = today if month == today.replace(day=1) else month
    try:
        selected = date.fromisoformat(args.get("day", [""])[0])
        if selected.replace(day=1) != month or selected > today:
            selected = default_day
    except ValueError:
        selected = default_day
    return month, selected


def month_shift(month, step):
    year, m = divmod(month.year * 12 + month.month - 1 + step, 12)
    return date(year, m+1, 1)


def url_for(month, selected=None, anchor=""):
    args = {"month": month.strftime("%Y-%m")}
    if selected:
        args["day"] = selected.isoformat()
    return "/?" + urlencode(args) + anchor


def planned_epoch(day, hhmm):
    hours, minutes = map(int, hhmm.split(":"))
    epoch = int(datetime.combine(day, daytime(hours, minutes), tzinfo=ZONE).timestamp())
    if datetime.fromtimestamp(epoch, ZONE).strftime("%H:%M") != hhmm:
        return None
    return epoch


def display_status(row):
    return "late" if row["status"] == "confirmed" and row.get("confirmed_late") else row["status"]


def calendar_state(rows):
    states = {display_status(row) for row in rows}
    if "missed" in states:
        return "missed"
    if "late" in states:
        return "late"
    if states & {"unknown", "planned", "pending", "snoozed"}:
        return "open"
    return "good" if states == {"confirmed"} else "empty"


def read_model(db, now, query):
    """Purely read the stored history; project only the current day's plan."""
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    today = datetime.fromtimestamp(now, ZONE).date()
    month, selected = page_dates(query, today)
    weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(month.year, month.month)
    hb = db.execute("SELECT * FROM heartbeat WHERE id=1").fetchone()
    worker = db.execute("SELECT tick FROM worker_state WHERE id=1").fetchone()
    # Only the visible month, plus today's overview if a past month is selected.
    records = db.execute("""SELECT day,hhmm,scheduled_at,status,resolved_at,snooze_until,confirmed_late
                          FROM groups WHERE day BETWEEN ? AND ? OR day=? ORDER BY day,hhmm""",
                         (weeks[0][0].isoformat(), weeks[-1][-1].isoformat(), today.isoformat())).fetchall()
    by_day = {}
    for record in records:
        row = dict(record)
        by_day.setdefault(row["day"], []).append(row)
    todays_rows = by_day.setdefault(today.isoformat(), [])
    existing = {r["hhmm"] for r in todays_rows}
    if hb and hb["schedule"] is not None:
        for entry in json.loads(hb["schedule"]):
            hhmm = entry["hhmm"]
            if hhmm in existing:
                continue
            epoch = planned_epoch(today, hhmm)
            if epoch is None or entry["effective_from"] > epoch:
                continue
            # Never infer a missed intake from absent data.
            todays_rows.append({"day": today.isoformat(), "hhmm": hhmm,
                                "status": "planned" if epoch > now else "unknown",
                                "scheduled_at": epoch, "confirmed_late": 0,
                                "resolved_at": None, "snooze_until": None})
    todays_rows.sort(key=lambda r: r["hhmm"])
    notices = [dict(r) for r in db.execute("SELECT created,message,delivered,attempts FROM notices ORDER BY id DESC LIMIT 30")]
    incidents = [dict(r) for r in db.execute("SELECT opened,reason FROM incidents WHERE closed IS NULL ORDER BY opened DESC")]
    count = db.execute("SELECT COUNT(*) FROM notices WHERE delivered IS NULL").fetchone()[0]
    backups = [dict(r) for r in db.execute("""SELECT created_at,received_at,kind FROM config_backups
                WHERE device=? ORDER BY seq DESC LIMIT 5""", (os.environ.get("MEDCLOCK_DEVICE_ID","medclock-01"),))]
    return dict(today=today, month=month, selected=selected, weeks=weeks, by_day=by_day,
                today_rows=todays_rows, selected_rows=by_day.get(selected.isoformat(), []),
                heartbeat=dict(hb) if hb else None, tick=worker[0] if worker else None,
                notices=notices, incidents=incidents, pending_push=count, backups=backups)


def age_text(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "vor " + str(seconds) + " Sek."
    if seconds < 3600:
        return "vor " + str(seconds//60) + " Min."
    if seconds < 86400:
        return "vor " + str(seconds//3600) + " Std."
    return "vor " + str(seconds//86400) + " Tagen"


def format_time(timestamp, include_date=False):
    if timestamp is None:
        return "—"
    return datetime.fromtimestamp(timestamp, ZONE).strftime("%d.%m. · %H:%M" if include_date else "%H:%M")


def pill(label, tone=""):
    return f'<span class="pill {e(tone)}">{e(label)}</span>'


def stat(label, value, detail, tone="", textual=False):
    return (f'<div class="stat"><p class="small muted">{e(label)}</p>'
            f'<div class="value {e(tone)} {"textvalue" if textual else ""}">{e(value)}</div>'
            f'<p class="small muted">{e(detail)}</p></div>')


def render(model, now):
    today, month, selected = (model[key] for key in ("today", "month", "selected"))
    hb, tick = model["heartbeat"], model["tick"]
    registered = bool(hb)
    offline = hb is not None and now - hb["seen"] >= 300
    delayed = hb is not None and now - hb["seen"] >= 120
    healthy = bool(hb and not offline and hb["clock_ok"] and hb["gui_ok"])
    worker_ok = tick is not None and now-tick <= 120
    fresh = healthy and not delayed and not hb["queue_remaining"] and hb["schedule"] is not None and not any(row["status"] == "unknown" for row in model["today_rows"])
    # Health, with truthful fallback when a prior healthy report is stale.
    if not registered:
        state, color, explanation = "Warte auf MedClock", "neutral", "Noch kein Keepalive empfangen"
    elif offline:
        state, color, explanation = "MedClock offline", "danger", "Letzte Meldung " + age_text(now-hb["seen"])
    elif not healthy:
        state, color, explanation = "MedClock meldet eine Störung", "warning", "Zeit oder Erinnerungsdienst prüfen"
    elif delayed or not worker_ok or hb["queue_remaining"]:
        state, color, explanation = "MedClock verbunden", "warning", "Status verzögert oder Überwachung eingeschränkt"
    else:
        state, color, explanation = "MedClock online", "", "Letzte Meldung " + age_text(now-hb["seen"])
    if hb and not offline and not healthy:
        observed = "Störung"
    elif not hb or offline or delayed:
        observed = "Unbekannt"
    else:
        observed = "Aktiv"
    today_rows = model["today_rows"]
    confirmed = sum(r["status"] == "confirmed" for r in today_rows)
    missed = sum(r["status"] == "missed" for r in today_rows)
    late = sum(display_status(r) == "late" for r in today_rows)
    total = len(today_rows)
    visible = bool(registered and (today_rows or hb["schedule"] is not None))
    suffix = " · letzter Datenstand" if not fresh else ""
    stats = "".join((
        stat("Letzter Keepalive", age_text(now-hb["seen"]) if hb else "—",
             "Erwartet jede Minute", "orange" if delayed else "", True),
        stat("Erinnerungsdienst", observed,
             "Uhrzeit bestätigt" if healthy and not delayed else "Aktueller Zustand nicht sicher" if offline or delayed or not hb else "Zeit und Dienst prüfen",
             "green" if observed == "Aktiv" else "orange", True),
        stat("Heute bestätigt", f"{confirmed} / {total}" if visible else "—",
             (f"{late} davon zu spät" if late else "Erinnerungsgruppen") + suffix,
             "green" if fresh and total and confirmed == total else ""),
        stat("Heute verpasst", str(missed) if visible else "—",
             "Vom Gerät gemeldet" + suffix, "red" if missed else "green" if fresh and visible else ""),
    ))
    days = [f'<span class="weekday">{label}</span>' for label in WEEKDAYS]
    for week in model["weeks"]:
        for day in week:
            if day.month != month.month or day > today:
                days.append(f'<span class="day other" aria-hidden="true">{day.day}</span>')
                continue
            rows = model["by_day"].get(day.isoformat(), [])
            cls = calendar_state(rows)
            label = f"{day:%d.%m.%Y}: {LABELS[cls]}"
            selected_attr = ' aria-current="date"' if day == selected else ''
            classes = "day " + cls + (" selected" if day == selected else "") + (" today" if day == today else "")
            days.append(f'<a class="{classes}" href="{e(url_for(month,day,"#day"))}" title="{e(label)}" aria-label="{e(label)}"{selected_attr}>{day.day}</a>')
    prev = month_shift(month,-1)
    prev_link = f'<a class="nav" href="{e(url_for(prev))}" aria-label="Vormonat">‹</a>' if prev.year >= 1901 else '<span class="nav muted" aria-hidden="true">‹</span>'
    if month < today.replace(day=1):
        nxt = month_shift(month,1)
        next_link = f'<a class="nav" href="{e(url_for(nxt))}" aria-label="Nächster Monat">›</a>'
    else:
        next_link = '<span class="nav muted" aria-hidden="true">›</span>'
    legend = "".join(f'<span class="legend-item"><span class="swatch {key}"></span>{label}</span>'
                     for key,label in (("good","Bestätigt"),("late","Zu spät"),("missed","Verpasst"),("open","Offen / geplant"),("empty","Keine Daten")))
    calendar_html = f"""<section class="panel" aria-labelledby="cal-title">
    <div class="panelhead"><h2 id="cal-title">Kalender</h2><a class="action" href="/">Heute</a></div>
    <div class="calendarhead">{prev_link}<h3>{MONTHS[month.month-1]} {month.year}</h3>{next_link}</div>
    <div class="calendar">{''.join(days)}</div><div class="legend">{legend}</div>
    <p class="note">Vergangene Tage zeigen nur empfangene Ereignisse. Grau ohne Daten ist keine Aussage zur Einnahme.</p>
    </section>"""
    rows_html = []
    for row in model["selected_rows"]:
        key = display_status(row)
        detail = ""
        if row["status"] == "confirmed" and row.get("resolved_at") is not None:
            detail = "Bestätigt um " + format_time(row["resolved_at"])
        elif row["status"] == "snoozed" and row.get("snooze_until") is not None:
            detail = "Erneuter Alarm um " + format_time(row["snooze_until"])
        elif key == "missed":
            detail = "Keine Bestätigung vom Gerät"
        elif key == "unknown":
            detail = "Noch kein Ereignis empfangen"
        rows_html.append(f'<article class="group"><time>{e(row["hhmm"])}</time><div class="groupdetail">{pill(LABELS.get(key,"Unbekannt"),key)}'
                         + (f'<p class="small muted">{e(detail)}</p>' if detail else "") + '</div></article>')
    day_heading = ("Heute" if selected == today else f"{selected:%d.%m.%Y}")
    day_subtitle = f'<p class="small muted">{selected:%d.%m.%Y} · {len(rows_html)} Erinnerungsgruppen</p>' if selected == today else f'<p class="small muted">{len(rows_html)} empfangene Gruppen</p>'
    if rows_html:
        day_content = '<div class="eventlist">' + "".join(rows_html) + '</div>'
    else:
        day_content = '<p class="empty-message">Keine Daten für diesen Tag.</p>'
    day_note = '<p class="note alert">Der aktuelle Datenstand ist möglicherweise unvollständig.</p>' if selected == today and not fresh else ""
    day_html = f'<section class="panel" id="day" aria-labelledby="day-title"><div class="panelhead"><div><h2 id="day-title">{day_heading}</h2>{day_subtitle}</div></div>{day_content}{day_note}</section>'
    notice_html = []
    for notice in model["notices"]:
        pending = notice["delivered"] is None
        badge = "Wartet" if pending else "Verarbeitet"
        notice_html.append(f'<article class="notice"><time>{e(format_time(notice["created"],True))}</time>'
                           f'<span>{e(notice["message"])}</span>{pill(badge,"snoozed" if pending else "")}</article>')
    logs = "".join(notice_html) if notice_html else '<p class="empty-message">Noch keine Monitor-Ereignisse protokolliert.</p>'
    events_html = f'<section class="panel noticepanel"><div class="panelhead"><h2>Ereignisprotokoll</h2><span class="small muted">Letzte 30</span></div>{logs}</section>'
    labels={"initial":"Erstsicherung","plan":"Medikamentenplan","audio":"Ton / Lautstärke",
            "manual":"Manuell","restore":"Wiederherstellung"}
    backup_rows="".join(f'<article class="notice"><time>{e(format_time(row["received_at"],True))}</time>'
                        f'<span>{e(labels.get(row["kind"],"Konfiguration"))}</span>{pill("Gesichert")}</article>'
                        for row in model.get("backups",[]))
    backup_rows=backup_rows or '<p class="empty-message">Noch keine Konfigurationssicherung empfangen.</p>'
    backup_html=f'<section class="panel noticepanel"><div class="panelhead"><h2>Konfigurations-Backups</h2><span class="small muted">Letzte 5</span></div>{backup_rows}<p class="small muted">Wiederherstellung nur im lokalen MedClock-Webinterface.</p></section>'
    incident_html = ('<section class="incidents"><h3>Offene Monitor-Meldungen</h3>' +
                     "".join(f'<p>{e(i["reason"])}</p>' for i in model["incidents"][:10]) + '</section>') if model["incidents"] else ""
    # Auto-refresh the default overview only; historical day navigation does not jump.
    refresh = '<meta http-equiv="refresh" content="60">' if selected == today else ""
    stamp = datetime.fromtimestamp(now,ZONE).strftime("%H:%M:%S")
    refresh_href = "/" if selected == today else url_for(month,selected,"#day")
    push_configured = bool(os.environ.get("PUSHOVER_APP_TOKEN") and os.environ.get("PUSHOVER_USER_KEY"))
    push_label = "Pushover konfiguriert" if push_configured else "Pushover nicht konfiguriert"
    worker_label = "Monitor-Prüfung " + age_text(now-tick) if tick is not None else "Monitor-Worker noch nicht aktiv"
    if not worker_ok and tick is not None:
        worker_label += " (verzögert)"
    mark = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l3 2M5 4 2 7M19 4l3 3M7 21l-1 1M17 21l1 1"/></svg>'
    return f"""<!doctype html><html lang="de-CH"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">{refresh}<title>MedClock Monitor</title><style>{STYLE}</style></head>
    <body><main><header class="header"><div class="brand"><div class="mark">{mark}</div><div>
    <h1>MedClock Monitor</h1><p class="small muted">Erinnerungsübersicht · {today:%d.%m.%Y}</p></div></div>
    <div class="header-actions"><a class="action" href="{e(refresh_href)}" aria-label="Aktualisieren">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M20 7v5h-5M4 17v-5h5M6 8a7 7 0 0 1 12-1l2 5M4 12l2 5a7 7 0 0 0 12-1"/></svg><span class="refresh-label">Aktualisieren</span></a></div></header>
    <section class="statusbar {color}"><div class="statuscopy"><span class="statusdot"></span><div><h2>{e(state)}</h2><p class="small">{e(explanation)}</p></div></div><p class="small updated">Stand {stamp} Uhr</p></section>
    {incident_html}<div class="stats">{stats}</div><div class="content">{calendar_html}{day_html}</div>{backup_html}{events_html}
    <footer><span>{e(worker_label)} · {e(push_label)} · {model["pending_push"]} Meldungen ausstehend</span><span>Nur lesend · Keine Medikamentennamen in der Anzeige · Bestätigung ist keine Einnahmekontrolle</span></footer>
    </main></body></html>"""


def respond(environ, start_response, code, body, challenge=False):
    content = body.encode("utf-8")
    headers = [
        ("Content-Type", "text/html; charset=utf-8"),
        ("Content-Length", str(len(content))),
        ("Cache-Control", "no-store, private"),
        ("Vary", "Authorization"),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
        ("Referrer-Policy", "no-referrer"),
        ("Strict-Transport-Security", "max-age=31536000"),
        ("X-Robots-Tag", "noindex, nofollow"),
    ]
    if challenge:
        headers.append(("WWW-Authenticate", 'Basic realm="MedClock Monitor", charset="UTF-8"'))
    start_response(code, headers)
    return [] if environ.get("REQUEST_METHOD") == "HEAD" else [content]


def application(environ, start_response, database, now):
    expected = configured_credentials()
    if expected is None:
        return respond(environ,start_response,"503 Service Unavailable",
                       "<!doctype html><html lang='de'><meta charset='utf-8'><title>MedClock</title><p>Dashboard noch nicht eingerichtet.</p></html>")
    if not authenticated(environ,expected):
        return respond(environ,start_response,"401 Unauthorized",
                       "<!doctype html><html lang='de'><meta charset='utf-8'><title>MedClock</title><p>Anmeldung erforderlich.</p></html>",True)
    try:
        with database() as db:
            model = read_model(db, now, environ.get("QUERY_STRING", ""))
        return respond(environ,start_response,"200 OK",render(model,now))
    except sqlite3.Error:
        return respond(environ,start_response,"503 Service Unavailable",
                       "<!doctype html><html lang='de'><meta charset='utf-8'><title>MedClock</title><p>Monitoring-Daten momentan nicht verfügbar.</p></html>")
