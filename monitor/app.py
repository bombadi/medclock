"""Single-device MedClock monitoring API and independent notification worker."""
import hmac
import json
import math
import os
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from datetime import date, datetime, time as daytime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

if __package__:
    from . import dashboard, backups
else:
    import dashboard
    import backups

ZONE = ZoneInfo("Europe/Zurich")
PATH = Path(os.environ.get("MONITOR_DB", "/data/monitor.sqlite3"))
DEVICE = os.environ.get("MEDCLOCK_DEVICE_ID", "medclock-01")
OFFLINE = 300
GRACE = 120
TIMEOUT = 900
HHMM = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
MAX_BODY = 256 * 1024


@contextmanager
def database(path=None):
    db = sqlite3.connect(path or PATH, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def initialize(path=None):
    with database(path) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS heartbeat (
                id INTEGER PRIMARY KEY CHECK(id=1), first_seen REAL NOT NULL,
                seen REAL NOT NULL, clock_ok INTEGER NOT NULL, gui_ok INTEGER NOT NULL,
                queue_remaining INTEGER NOT NULL, schedule TEXT, version TEXT NOT NULL,
                stream_id TEXT NOT NULL, unhealthy_since REAL);
            CREATE TABLE IF NOT EXISTS received (
                stream_id TEXT NOT NULL, seq INTEGER NOT NULL, received REAL NOT NULL,
                PRIMARY KEY(stream_id,seq));
            CREATE TABLE IF NOT EXISTS groups (
                day TEXT NOT NULL, hhmm TEXT NOT NULL, scheduled_at INTEGER NOT NULL,
                status TEXT NOT NULL, resolved_at REAL, snooze_until REAL,
                confirmed_late INTEGER NOT NULL, stream_id TEXT NOT NULL, seq INTEGER NOT NULL,
                PRIMARY KEY(day,hhmm));
            CREATE TABLE IF NOT EXISTS incidents (
                key TEXT PRIMARY KEY, opened REAL NOT NULL, closed REAL, reason TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS notices (
                id INTEGER PRIMARY KEY, created REAL NOT NULL, message TEXT NOT NULL,
                delivered REAL, retry_at REAL NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS worker_state (
                id INTEGER PRIMARY KEY CHECK(id=1), tick REAL NOT NULL);
        """)
        backups.init(db)
    os.chmod(path or PATH, 0o600)


def require(condition):
    if not condition:
        raise ValueError("invalid payload")


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value < 4102444800


def valid_time(value):
    return isinstance(value, str) and HHMM.fullmatch(value) is not None


def validate(payload, now):
    require(type(payload) is dict and set(payload) == {
        "device_id","stream_id","version","clock_ok","gui_ok","queue_remaining","schedule","events","sent_at"})
    require(payload["device_id"] == DEVICE)
    require(isinstance(payload["stream_id"], str) and re.fullmatch("[0-9a-f]{32}", payload["stream_id"]))
    require(isinstance(payload["version"], str) and re.fullmatch("[0-9.]{1,20}", payload["version"]))
    require(type(payload["clock_ok"]) is bool and type(payload["gui_ok"]) is bool)
    require(type(payload["queue_remaining"]) is int and 0 <= payload["queue_remaining"] <= 100000000)
    require(isinstance(payload["events"], list) and len(payload["events"]) <= 100)
    if not payload["clock_ok"]:
        require(payload["schedule"] is None and payload["events"] == [] and payload["sent_at"] is None and not payload["gui_ok"])
        return
    require(number(payload["sent_at"]) and abs(payload["sent_at"]-now) <= 300)
    schedule = payload["schedule"]
    require(isinstance(schedule,list) and len(schedule) <= 1440)
    times = set()
    for group in schedule:
        require(type(group) is dict and set(group) == {"hhmm","effective_from"})
        require(valid_time(group["hhmm"]) and group["hhmm"] not in times and number(group["effective_from"]))
        times.add(group["hhmm"])
    last = 0
    for event in payload["events"]:
        require(type(event) is dict and set(event) == {"seq","day","hhmm","scheduled_at","status","resolved_at","snooze_until","confirmed_late"})
        require(type(event["seq"]) is int and last < event["seq"] <= 2**63-1)
        last = event["seq"]
        require(isinstance(event["day"],str) and re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}",event["day"]))
        date.fromisoformat(event["day"])
        require(valid_time(event["hhmm"]) and type(event["scheduled_at"]) is int and number(event["scheduled_at"]))
        require(event["status"] in ("pending","snoozed","confirmed","missed"))
        require(type(event["confirmed_late"]) is int and event["confirmed_late"] in (0,1))
        require(all(event[k] is None or number(event[k]) for k in ("resolved_at","snooze_until")))


def sync(payload, now, path=None):
    validate(payload, now)
    with database(path) as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM heartbeat WHERE id=1").fetchone()
        # A database replacement is an explicit maintenance operation.
        # Never let a replay from a different stream change the active schedule.
        if old and old["stream_id"] != payload["stream_id"]:
            raise ValueError("stream changed")
        unhealthy = not (payload["clock_ok"] and payload["gui_ok"])
        since = (old["unhealthy_since"] if old and old["unhealthy_since"] is not None else now) if unhealthy else None
        schedule = json.dumps(payload["schedule"], separators=(",",":")) if payload["clock_ok"] else (old["schedule"] if old else None)
        db.execute("""INSERT INTO heartbeat VALUES(1,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET seen=excluded.seen,clock_ok=excluded.clock_ok,
            gui_ok=excluded.gui_ok,queue_remaining=excluded.queue_remaining,schedule=excluded.schedule,
            version=excluded.version,unhealthy_since=excluded.unhealthy_since""",
            (old["first_seen"] if old else now,now,int(payload["clock_ok"]),int(payload["gui_ok"]),
             payload["queue_remaining"],schedule,payload["version"],payload["stream_id"],since))
        ack = []
        for event in payload["events"]:
            seq = event["seq"]
            new = db.execute("INSERT OR IGNORE INTO received VALUES(?,?,?)",
                             (payload["stream_id"],seq,now)).rowcount
            if new:
                db.execute("""INSERT INTO groups VALUES(?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(day,hhmm) DO UPDATE SET status=excluded.status,resolved_at=excluded.resolved_at,
                    snooze_until=CASE WHEN excluded.status='missed' THEN COALESCE(excluded.snooze_until,groups.snooze_until) ELSE excluded.snooze_until END,
                    confirmed_late=excluded.confirmed_late,seq=excluded.seq
                    WHERE excluded.seq>groups.seq AND (groups.status!='confirmed' OR excluded.status='confirmed')""",
                    tuple(event[k] for k in ("day","hhmm","scheduled_at","status","resolved_at","snooze_until","confirmed_late"))
                    + (payload["stream_id"],seq))
            ack.append(seq)
        return ack


def notice(db, now, message):
    db.execute("INSERT INTO notices(created,message) VALUES(?,?)",(now,message))
    print(message,flush=True)


def incident(db, now, key, active, reason, recovery=None):
    current = db.execute("SELECT * FROM incidents WHERE key=?",(key,)).fetchone()
    if active and (not current or current["closed"] is not None):
        db.execute("""INSERT INTO incidents VALUES(?,?,NULL,?) ON CONFLICT(key)
                    DO UPDATE SET opened=excluded.opened,closed=NULL,reason=excluded.reason""",(key,now,reason))
        notice(db,now,reason)
    elif not active and current and current["closed"] is None:
        db.execute("UPDATE incidents SET closed=? WHERE key=?",(now,key))
        if recovery:
            notice(db,now,recovery)


def epoch_for(day, hhmm):
    hour,minute = map(int,hhmm.split(":"))
    epoch = datetime.combine(day,daytime(hour,minute),tzinfo=ZONE).timestamp()
    if datetime.fromtimestamp(epoch,ZONE).strftime("%H:%M") != hhmm:
        return None
    return epoch


def evaluate(now, path=None):
    with database(path) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO worker_state VALUES(1,?) ON CONFLICT(id) DO UPDATE SET tick=excluded.tick",(now,))
        hb = db.execute("SELECT * FROM heartbeat WHERE id=1").fetchone()
        if not hb:
            return
        offline = now-hb["seen"] >= OFFLINE
        incident(db,now,"offline",offline,"MedClock seit mindestens 5 Minuten nicht erreichbar.","MedClock ist wieder online.")
        unhealthy = not hb["clock_ok"] or not hb["gui_ok"]
        if not offline:
            if unhealthy:
                if now-hb["unhealthy_since"] >= GRACE:
                    incident(db,now,"unhealthy",True,"MedClock meldet einen System- oder Zeitfehler.")
            else:
                incident(db,now,"unhealthy",False,"","MedClock meldet wieder normalen Betrieb.")
        today = datetime.fromtimestamp(now,ZONE).date()
        day = today.isoformat()
        prefix = "missing:"+day+":"
        # Older days are archived, not prompts to take medication.
        db.execute("UPDATE incidents SET closed=? WHERE closed IS NULL AND key LIKE 'missing:%' AND key NOT LIKE ?",
                   (now,prefix+"%"))
        if offline or unhealthy or hb["queue_remaining"] or hb["schedule"] is None:
            return
        groups = {r["hhmm"]:r for r in db.execute("SELECT * FROM groups WHERE day=?",(day,))}
        for hhmm,group in groups.items():
            if group["status"] == "confirmed":
                incident(db,now,prefix+hhmm,False,"",f"Erinnerung um {hhmm} Uhr nachträglich bestätigt.")
        due = {r["hhmm"]:epoch_for(today,r["hhmm"]) for r in json.loads(hb["schedule"])}
        effective = {r["hhmm"]:r["effective_from"] for r in json.loads(hb["schedule"])}
        for hhmm,group in groups.items():
            due[hhmm] = group["scheduled_at"]
        for hhmm,epoch in due.items():
            group = groups.get(hhmm)
            if epoch is None or (not group and effective[hhmm]>epoch):
                continue
            if group and group["status"] == "confirmed":
                continue
            # Do not infer a forgotten intake merely because connectivity is lost.
            if group and group["snooze_until"] is not None:
                epoch = max(epoch,group["snooze_until"])
            deadline = epoch+TIMEOUT+GRACE
            if group and group["status"] == "missed" and group["resolved_at"] is not None:
                deadline = max(deadline, group["resolved_at"]+GRACE)
            if now >= deadline:
                incident(db,now,prefix+hhmm,True,f"Erinnerung um {hhmm} Uhr: keine Bestätigung empfangen.")
        cutoff = (today-timedelta(days=30)).isoformat()
        db.execute("DELETE FROM groups WHERE day<?",(cutoff,))
        db.execute("DELETE FROM incidents WHERE closed IS NOT NULL AND closed<?",(now-31*86400,))
        db.execute("DELETE FROM notices WHERE delivered IS NOT NULL AND delivered<?",(now-31*86400,))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def push(message):
    token,key = os.environ.get("PUSHOVER_APP_TOKEN",""),os.environ.get("PUSHOVER_USER_KEY","")
    if not token and not key:
        return  # Log-only until explicit configuration.
    if not token or not key:
        raise ValueError("incomplete push configuration")
    data = urllib.parse.urlencode({"token":token,"user":key,"title":"MedClock","message":message}).encode()
    req = urllib.request.Request("https://api.pushover.net/1/messages.json",data=data,method="POST")
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=10) as resp:
        if json.loads(resp.read(65536)).get("status") != 1:
            raise ValueError("push rejected")


def deliver(now, path=None, sender=push):
    # Only one worker instance. Delivery is at-least-once on crashes.
    with database(path) as db:
        pending = db.execute("SELECT * FROM notices WHERE delivered IS NULL AND retry_at<=? ORDER BY id LIMIT 20",(now,)).fetchall()
    for row in pending:
        try:
            is_reminder = row["message"].startswith("Erinnerung um ")
            if not is_reminder or datetime.fromtimestamp(row["created"],ZONE).date() == datetime.fromtimestamp(now,ZONE).date():
                sender(row["message"])
            with database(path) as db:
                db.execute("UPDATE notices SET delivered=? WHERE id=?",(now,row["id"]))
        except Exception as exc:
            print("Push fehlgeschlagen: "+type(exc).__name__,flush=True)
            with database(path) as db:
                db.execute("UPDATE notices SET attempts=attempts+1,retry_at=? WHERE id=?",
                           (now+min(3600,60*2**min(row["attempts"],6)),row["id"]))


def status(path=None):
    with database(path) as db:
        hb = db.execute("SELECT * FROM heartbeat WHERE id=1").fetchone()
        tick = db.execute("SELECT tick FROM worker_state WHERE id=1").fetchone()
        return {"heartbeat":dict(hb) if hb else None,"worker_tick":tick[0] if tick else None,
                "open_incidents":[dict(r) for r in db.execute("SELECT * FROM incidents WHERE closed IS NULL")],
                "pending_push":db.execute("SELECT COUNT(*) FROM notices WHERE delivered IS NULL").fetchone()[0]}


def authorized(environ, name):
    token = os.environ.get(name,"")
    return len(token)>=32 and hmac.compare_digest(environ.get("HTTP_AUTHORIZATION","").encode(),("Bearer "+token).encode())


def application(environ,start_response):
    path,method = environ.get("PATH_INFO"),environ.get("REQUEST_METHOD")
    if path == "/" and method in ("GET", "HEAD"):
        return dashboard.application(environ, start_response, database, time.time())
    code,result = "404 Not Found",{"error":"not found"}
    try:
        if path=="/healthz" and method=="GET":
            with database() as db:
                db.execute("SELECT COUNT(*) FROM heartbeat").fetchone()
            code,result="200 OK",{"ok":True}
        elif path=="/api/v1/sync" and method=="POST":
            if not authorized(environ,"MEDCLOCK_API_TOKEN"):
                code,result="401 Unauthorized",{"error":"unauthorized"}
            else:
                size=int(environ.get("CONTENT_LENGTH") or "0")
                require(0<size<=MAX_BODY)
                payload=json.loads(environ["wsgi.input"].read(size))
                code,result="200 OK",{"ack":sync(payload,time.time())}
        elif path=="/api/v1/backups" and method in ("GET","POST"):
            if not authorized(environ,"MEDCLOCK_API_TOKEN"):
                code,result="401 Unauthorized",{"error":"unauthorized"}
            elif method=="GET":
                with database() as db:
                    code,result="200 OK",{"backups":backups.metadata(db,DEVICE)}
            else:
                size=int(environ.get("CONTENT_LENGTH") or "0")
                require(0<size<=MAX_BODY)
                payload=json.loads(environ["wsgi.input"].read(size))
                with database() as db:
                    code,result="200 OK",backups.put(db,payload,time.time(),DEVICE)
        elif path.startswith("/api/v1/backups/") and method=="GET":
            if not authorized(environ,"MEDCLOCK_API_TOKEN"):
                code,result="401 Unauthorized",{"error":"unauthorized"}
            else:
                identifier=path.rsplit("/",1)[-1]
                require(backups.ID.fullmatch(identifier))
                with database() as db:
                    item=backups.get(db,DEVICE,identifier)
                if item is not None:
                    code,result="200 OK",item
        elif path=="/api/v1/status" and method=="GET":
            if not authorized(environ,"MONITOR_ADMIN_TOKEN"):
                code,result="401 Unauthorized",{"error":"unauthorized"}
            else:
                code,result="200 OK",status()
    except (ValueError,TypeError,KeyError,OverflowError):
        code,result="400 Bad Request",{"error":"invalid request"}
    except sqlite3.Error:
        code,result="503 Service Unavailable",{"error":"database unavailable"}
    body=json.dumps(result,ensure_ascii=False,allow_nan=False).encode()
    start_response(code,[("Content-Type","application/json; charset=utf-8"),("Cache-Control","no-store"),
                         ("Content-Length",str(len(body)))])
    return [body]


def check_config():
    device_token=os.environ.get("MEDCLOCK_API_TOKEN","")
    admin=os.environ.get("MONITOR_ADMIN_TOKEN","")
    if min(len(device_token),len(admin))<32 or device_token==admin or "CHANGE_ME" in device_token+admin:
        raise SystemExit("Zwei unterschiedliche, zufällige API-Tokens konfigurieren.")
    initialize()


if __name__=="__main__":
    import sys
    check_config()
    if len(sys.argv)>1 and sys.argv[1]=="test-push":
        if not os.environ.get("PUSHOVER_APP_TOKEN") or not os.environ.get("PUSHOVER_USER_KEY"):
            raise SystemExit("Pushover noch nicht eingerichtet.")
        push("Testmeldung – MedClock Monitor ist eingerichtet.")
        print("Pushover hat die Testmeldung angenommen.")
    elif len(sys.argv)>1 and sys.argv[1]=="worker":
        while True:
            try:
                now=time.time()
                evaluate(now)
                deliver(now)
            except sqlite3.Error as exc:
                print("Monitor-Worker: "+type(exc).__name__,flush=True)
            time.sleep(15)
    else:
        from waitress import serve
        serve(application,host="0.0.0.0",port=8000,threads=4,max_request_body_size=MAX_BODY)
