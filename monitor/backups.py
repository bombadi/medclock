"""Device-scoped settings snapshots, retained in the monitor SQLite volume.

Only authenticated device API routes call these functions. The dashboard
reads metadata only; it cannot trigger a restore or display the plan.
"""
import json
import math
import re

LIMIT=5
MAX_CONFIG_BYTES=160*1024
KINDS=("initial","plan","audio","manual","restore")
ID=re.compile(r"[0-9a-f]{32}")
HHMM=re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
TONES={
    "01-sanfter-gong","02-kristall","03-warme-impulse","04-holzglocke",
    "05-klangschale","06-morgenruf","07-glastropfen","08-ruhige-glocken",
    "09-luftklang","10-dreifachruf",
}

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS config_backups (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, device TEXT NOT NULL,
        backup_id TEXT NOT NULL, created_at REAL NOT NULL, received_at REAL NOT NULL,
        kind TEXT NOT NULL, config TEXT NOT NULL, UNIQUE(device,backup_id))""")


def check(condition):
    if not condition:
        raise ValueError("invalid backup")


def number(n):
    return type(n) in (int,float) and math.isfinite(n) and 0<=n<4102444800


def validate(payload, device):
    check(type(payload) is dict and set(payload)=={"device_id","backup_id","created_at","kind","config"})
    check(payload["device_id"]==device)
    check(type(payload["backup_id"]) is str and ID.fullmatch(payload["backup_id"]))
    check(number(payload["created_at"]) and payload["kind"] in KINDS)
    config=payload["config"]
    check(type(config) is dict and set(config)=={"schema","reminders","tone","volume"})
    check(type(config["schema"]) is int and config["schema"]==1)
    check(type(config["tone"]) is str and config["tone"] in TONES)
    check(type(config["volume"]) is int and 10<=config["volume"]<=100)
    check(type(config["reminders"]) is list and len(config["reminders"])<=3000)
    seen=set()
    for row in config["reminders"]:
        check(type(row) is dict and set(row)=={"name","hhmm","enabled"})
        name,hhmm,enabled=row["name"],row["hhmm"],row["enabled"]
        check(type(name) is str and name==name.strip() and 1<=len(name)<=42 and not any(ord(c)<32 for c in name))
        check(type(hhmm) is str and HHMM.fullmatch(hhmm))
        check(type(enabled) is int and enabled in (0,1) and (name,hhmm) not in seen)
        seen.add((name,hhmm))
    data=json.dumps(config,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)
    check(len(data.encode())<=MAX_CONFIG_BYTES)
    return data


def metadata(db,device):
    return [dict(r) for r in db.execute("""SELECT backup_id,created_at,received_at,kind
            FROM config_backups WHERE device=? ORDER BY seq DESC LIMIT ?""",(device,LIMIT))]


def put(db,payload,now,device):
    data=validate(payload,device)
    db.execute("PRAGMA secure_delete=ON")
    db.execute("BEGIN IMMEDIATE")
    existing=db.execute("SELECT created_at,kind,config FROM config_backups WHERE device=? AND backup_id=?",
                        (device,payload["backup_id"])).fetchone()
    if existing:
        # Retries are idempotent; never replace the content of a version.
        check(existing["config"]==data and existing["created_at"]==payload["created_at"] and existing["kind"]==payload["kind"])
    else:
        db.execute("""INSERT INTO config_backups(device,backup_id,created_at,received_at,kind,config)
                      VALUES(?,?,?,?,?,?)""",(device,payload["backup_id"],payload["created_at"],now,payload["kind"],data))
        db.execute("""DELETE FROM config_backups WHERE device=? AND seq NOT IN
                      (SELECT seq FROM config_backups WHERE device=? ORDER BY seq DESC LIMIT ?)""",
                   (device,device,LIMIT))
    return {"ack":payload["backup_id"],"backups":metadata(db,device)}


def get(db,device,backup_id):
    row=db.execute("SELECT backup_id,created_at,received_at,kind,config FROM config_backups WHERE device=? AND backup_id=?",
                   (device,backup_id)).fetchone()
    if row is None:
        return None
    result=dict(row)
    result["config"]=json.loads(result["config"])
    return result
