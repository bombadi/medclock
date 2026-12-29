"""Durable configuration backup queue and local-only restore staging.

No networking, credentials or crypto in the GUI/web/scheduler processes.
All change snapshots are recorded in the same transaction as the settings.
"""
import hashlib
import json
import re
import secrets
import time

from medclock_tones import TONE_IDS, validate_volume

RETAIN = 5
MAX_CONFIG_BYTES = 160 * 1024
KINDS = ("initial", "plan", "audio", "manual", "restore")
HEX_ID = re.compile(r"[0-9a-f]{32}")


def init(db):
    # execute(), not executescript(): caller owns the transaction.
    db.execute("""CREATE TABLE IF NOT EXISTS backup_state (
        id INTEGER PRIMARY KEY CHECK(id=1), initialized INTEGER NOT NULL DEFAULT 0,
        digest TEXT, catalog TEXT NOT NULL DEFAULT '[]', catalog_at REAL,
        status TEXT NOT NULL DEFAULT 'inactive')""")
    db.execute("INSERT OR IGNORE INTO backup_state(id) VALUES(1)")
    db.execute("""CREATE TABLE IF NOT EXISTS backup_queue (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, backup_id TEXT NOT NULL UNIQUE,
        created REAL NOT NULL, kind TEXT NOT NULL, config TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS backup_restore (
        id INTEGER PRIMARY KEY CHECK(id=1), request_id TEXT NOT NULL,
        backup_id TEXT NOT NULL, state TEXT NOT NULL, config TEXT,
        baseline TEXT NOT NULL, message TEXT NOT NULL DEFAULT '')""")


def read_config(db):
    row = db.execute("SELECT tone,volume FROM audio_settings WHERE id=1").fetchone()
    plan = [dict(r) for r in db.execute("SELECT name,hhmm,enabled FROM reminders ORDER BY hhmm,name")]
    return {"schema": 1, "reminders": plan, "tone": row["tone"], "volume": row["volume"]}


def canonical(config):
    return json.dumps(config, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(config):
    return hashlib.sha256(canonical(config).encode()).hexdigest()


def validate_config(config):
    # Reject unknown fields and unsupported schemas before any database write.
    from medclock_store import validate_reminder
    if type(config) is not dict or set(config) != {"schema", "reminders", "tone", "volume"}:
        raise ValueError("Ungültige Backup-Struktur.")
    if type(config["schema"]) is not int or config["schema"] != 1:
        raise ValueError("Unbekannte Backup-Version.")
    if type(config["tone"]) is not str or config["tone"] not in TONE_IDS or type(config["volume"]) is not int:
        raise ValueError("Ungültige Audio-Einstellungen im Backup.")
    validate_volume(config["volume"])
    rows = config["reminders"]
    if type(rows) is not list or len(rows) > 3000:
        raise ValueError("Ungültiger Medikamentenplan im Backup.")
    seen = set()
    for row in rows:
        if type(row) is not dict or set(row) != {"name", "hhmm", "enabled"}:
            raise ValueError("Ungültige Erinnerung im Backup.")
        if type(row["name"]) is not str or type(row["hhmm"]) is not str or type(row["enabled"]) is not int or row["enabled"] not in (0, 1):
            raise ValueError("Ungültige Erinnerung im Backup.")
        pair = validate_reminder(row["name"], row["hhmm"])
        if pair != (row["name"], row["hhmm"]) or pair in seen:
            raise ValueError("Doppelte oder ungültige Erinnerung im Backup.")
        seen.add(pair)
    if len(canonical(config).encode()) > MAX_CONFIG_BYTES:
        raise ValueError("Backup zu gross.")
    return config


def record(db, kind, *, force=False, now=None):
    """Called inside the settings write transaction; no change = no version."""
    if kind not in KINDS:
        raise ValueError("Ungültiger Backup-Typ.")
    config = read_config(db)
    checksum = digest(config)
    last = db.execute("SELECT digest FROM backup_state WHERE id=1").fetchone()[0]
    if checksum == last and not force:
        return None
    identifier = secrets.token_hex(16)
    db.execute("INSERT INTO backup_queue(backup_id,created,kind,config) VALUES(?,?,?,?)",
               (identifier, time.time() if now is None else now, kind, canonical(config)))
    db.execute("UPDATE backup_state SET digest=? WHERE id=1", (checksum,))
    # Only the last five configuration versions matter even during outages.
    db.execute("DELETE FROM backup_queue WHERE seq NOT IN (SELECT seq FROM backup_queue ORDER BY seq DESC LIMIT ?)", (RETAIN,))
    return identifier


def seed(store, remote):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        state = db.execute("SELECT initialized,digest FROM backup_state WHERE id=1").fetchone()
        if not state["initialized"]:
            # A new SD card must not retire a good remote backup with its
            # empty/default plan. Existing VPS versions can be restored first.
            if not remote and state["digest"] is None:
                record(db, "initial")
            db.execute("UPDATE backup_state SET initialized=1 WHERE id=1")


def view(store):
    with store.connection() as db:
        state = dict(db.execute("SELECT * FROM backup_state WHERE id=1").fetchone())
        pending = db.execute("SELECT COUNT(*) FROM backup_queue").fetchone()[0]
        row = db.execute("SELECT * FROM backup_restore WHERE id=1").fetchone()
        restore = dict(row) if row else None
    state["catalog"] = json.loads(state["catalog"])
    state["pending"] = pending
    if restore and restore["config"]:
        restore["config"] = json.loads(restore["config"])
    state["restore"] = restore
    return state


def manual(store):
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        # A manual backup is an explicit snapshot, even when unchanged.
        record(db, "manual", force=True)


def request_restore(store, backup_id):
    if not isinstance(backup_id, str) or not HEX_ID.fullmatch(backup_id):
        raise ValueError("Ungültige Backup-Version.")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        state = db.execute("SELECT catalog FROM backup_state WHERE id=1").fetchone()
        if not any(row["backup_id"] == backup_id for row in json.loads(state["catalog"])):
            raise ValueError("Diese Sicherung ist nicht mehr in der Liste.")
        if db.execute("SELECT 1 FROM backup_restore WHERE id=1").fetchone():
            raise ValueError("Bitte zuerst die aktuelle Wiederherstellung abschliessen oder abbrechen.")
        nonce = secrets.token_hex(16)
        db.execute("""INSERT INTO backup_restore(id,request_id,backup_id,state,baseline)
                      VALUES(1,?,?, 'requested',?)""", (nonce, backup_id, digest(read_config(db))))


def cancel_restore(store, request_id):
    with store.connection() as db:
        db.execute("DELETE FROM backup_restore WHERE id=1 AND request_id=?", (request_id,))


def apply_restore(store, request_id, now=None):
    """Only called after local preview/confirmation. Never touches occurrences,
    monitor stream/outbox or scheduler checkpoint. Preserves effective_from
    for unchanged rows; changed/new reminders start now, not in the past.
    """
    now = time.time() if now is None else now
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM backup_restore WHERE id=1 AND request_id=? AND state='ready'", (request_id,)).fetchone()
        if not row:
            raise ValueError("Keine bestätigungsbereite Wiederherstellung.")
        config = validate_config(json.loads(row["config"]))
        current = read_config(db)
        if digest(current) != row["baseline"]:
            raise ValueError("Einstellungen wurden seit der Auswahl geändert. Bitte abbrechen und erneut auswählen.")
        # Retain pre-restore configuration if it was not already captured.
        record(db, "manual")
        existing = {(r["name"], r["hhmm"]): dict(r) for r in db.execute("SELECT * FROM reminders")}
        target = {(r["name"], r["hhmm"]): r for r in config["reminders"]}
        for pair, old in existing.items():
            if pair not in target:
                db.execute("DELETE FROM reminders WHERE id=?", (old["id"],))
            elif old["enabled"] != target[pair]["enabled"]:
                db.execute("UPDATE reminders SET enabled=?,effective_from=? WHERE id=?",
                           (target[pair]["enabled"], now, old["id"]))
        for pair, new in target.items():
            if pair not in existing:
                db.execute("INSERT INTO reminders(name,hhmm,enabled,effective_from) VALUES(?,?,?,?)",
                           (new["name"], new["hhmm"], new["enabled"], now))
        db.execute("UPDATE audio_settings SET tone=?,volume=? WHERE id=1", (config["tone"], config["volume"]))
        record(db, "restore", force=True, now=now)
        db.execute("DELETE FROM backup_restore WHERE id=1")
