"""Optional, outbound-only monitoring. Never controls or blocks the alarm UI."""
import json
import os
import sqlite3
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from datetime import datetime
from medclock_store import Store, ZONE
from medclock_time import current_time_confirmed

VERSION = "0.7.2"
BATCH = 100


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def snapshot(store, clock_ok, gui_ok, now):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO monitor_state(id,stream_id) VALUES(1,?)", (uuid.uuid4().hex,))
        state = db.execute("SELECT * FROM monitor_state WHERE id=1").fetchone()
        if clock_ok and not state["bootstrapped"]:
            today = datetime.fromtimestamp(now, ZONE).date().isoformat()
            db.execute("""INSERT INTO monitor_outbox(day,hhmm,scheduled_at,status,resolved_at,snooze_until,confirmed_late)
                SELECT day,hhmm,scheduled_at,status,resolved_at,snooze_until,confirmed_late
                FROM occurrences WHERE day=? ORDER BY scheduled_at""", (today,))
            db.execute("UPDATE monitor_state SET bootstrapped=1 WHERE id=1")
        events = [dict(r) for r in db.execute("SELECT * FROM monitor_outbox ORDER BY seq LIMIT ?", (BATCH,))] if clock_ok else []
        count = db.execute("SELECT COUNT(*) FROM monitor_outbox").fetchone()[0]
        schedule = [dict(r) for r in db.execute("""SELECT hhmm,MIN(effective_from) AS effective_from
            FROM reminders WHERE enabled=1 GROUP BY hhmm ORDER BY hhmm""")] if clock_ok else None
        scan = db.execute("SELECT last_scan_at FROM scheduler_state WHERE id=1").fetchone()
        healthy = bool(gui_ok and clock_ok and scan and -5 <= now-scan[0] <= 150)
        return dict(stream_id=state["stream_id"], version=VERSION, clock_ok=bool(clock_ok),
                    gui_ok=healthy, queue_remaining=count-len(events), schedule=schedule, events=events,
                    sent_at=now if clock_ok else None)


def acknowledge(store, sent, ack):
    expected = [event["seq"] for event in sent]
    if type(ack) is not list or any(type(i) is not int for i in ack) or sorted(ack) != expected:
        raise ValueError("Ungültige Empfangsbestätigung")
    with store.connection() as db:
        db.executemany("DELETE FROM monitor_outbox WHERE seq=?", [(i,) for i in ack])


def gui_active():
    try:
        r = subprocess.run(["systemctl", "show", "medclock.service", "-p", "ActiveState", "-p", "StatusText"],
                           capture_output=True, text=True, timeout=3, check=True)
        return "ActiveState=active" in r.stdout.splitlines() and "StatusText=Erinnerungen aktiv" in r.stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return False


def transmit(url, token, payload):
    req = urllib.request.Request(url, data=json.dumps(payload, allow_nan=False).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"}, method="POST")
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=8) as response:
        result = json.loads(response.read(65536))
    return result["ack"]


def main():
    url = os.environ["MEDCLOCK_MONITOR_URL"]
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path != "/api/v1/sync":
        raise SystemExit("MEDCLOCK_MONITOR_URL muss eine HTTPS-Sync-Adresse sein")
    token = os.environ["MEDCLOCK_API_TOKEN"]
    device = os.environ.get("MEDCLOCK_DEVICE_ID", "medclock-01")
    if len(token) < 32:
        raise SystemExit("Ungültiger API-Token")
    store = Store()
    last_send, previous, retry_at, backoff = -1000, None, 0, 5
    while True:
        try:
            now = time.time()
            moment = time.monotonic()
            report = snapshot(store, current_time_confirmed(), gui_active(), now)
            report["device_id"] = device
            signature = (report["clock_ok"], report["gui_ok"], report["schedule"])
            if moment >= retry_at and (report["events"] or signature != previous or moment-last_send >= 60):
                ack = transmit(url, token, report)
                acknowledge(store, report["events"], ack)
                last_send, previous, backoff, retry_at = moment, signature, 5, 0
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            # No request body, credentials, or medication details in logs.
            print("Monitor: Übertragung fehlgeschlagen (" + type(exc).__name__ + ")", flush=True)
            retry_at = time.monotonic() + backoff
            backoff = min(60, backoff * 2)
        time.sleep(5)


if __name__ == "__main__":
    main()
