"""SQLite-backed daily reminders and grouped alarm occurrences."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, date, time as daytime, timedelta
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from zoneinfo import ZoneInfo
from medclock_calendar import day_status
import medclock_backup_store as backups
from medclock_tones import DEFAULT_TONE, DEFAULT_VOLUME, MIN_VOLUME, MAX_VOLUME, TONE_IDS, validate_volume

ZONE = ZoneInfo("Europe/Zurich")
ALARM_TIMEOUT = 15 * 60
LATE_WINDOW = ALARM_TIMEOUT
SNOOZE_SECONDS = 5 * 60
RECOVERY_DAYS = 30


def data_dir():
    return Path(os.environ.get("MEDCLOCK_DATA_DIR", Path.home() / ".local/share/medclock")).expanduser()


def validate_reminder(name, hhmm):
    name = name.strip()
    if not name or len(name) > 42 or any(ord(c) < 32 for c in name):
        raise ValueError("Medikamentenname: 1–42 Zeichen.")
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", hhmm):
        raise ValueError("Bitte eine gültige Uhrzeit eingeben.")
    return name, hhmm


def scheduled_epoch(day, hhmm):
    hour, minute = map(int, hhmm.split(":"))
    local = datetime.combine(day, daytime(hour, minute), tzinfo=ZONE)
    epoch = int(local.timestamp())
    # A non-existent local time at the spring DST change is not a valid
    # scheduled instant. It is recorded as missed, rather than silently moved.
    real_local = datetime.fromtimestamp(epoch, ZONE)
    valid = real_local.date() == day and real_local.strftime("%H:%M") == hhmm
    return epoch, valid


@dataclass(frozen=True)
class Alarm:
    id: int
    day: str
    hhmm: str
    names: tuple
    status: str


class Store:
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory else data_dir()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.directory / "medclock.sqlite3"
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                    hhmm TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
                    effective_from REAL NOT NULL, UNIQUE(name, hhmm)
                );
                CREATE TABLE IF NOT EXISTS audio_settings (
                    id INTEGER PRIMARY KEY CHECK(id=1),
                    tone TEXT NOT NULL, volume INTEGER NOT NULL CHECK(volume BETWEEN 10 AND 100)
                );
                CREATE TABLE IF NOT EXISTS scheduler_state (
                    id INTEGER PRIMARY KEY CHECK(id=1), last_scan_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS occurrences (
                    id INTEGER PRIMARY KEY, day TEXT NOT NULL, hhmm TEXT NOT NULL,
                    scheduled_at INTEGER NOT NULL, names_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','snoozed','confirmed','missed')),
                    snooze_until REAL, resolved_at REAL,
                    confirmed_late INTEGER NOT NULL DEFAULT 0 CHECK(confirmed_late IN (0,1)),
                    UNIQUE(day, hhmm)
                );
            """)
            # Serialize the migration even if GUI and web start simultaneously.
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(occurrences)")}
            if "confirmed_late" not in columns:
                db.execute("ALTER TABLE occurrences ADD COLUMN confirmed_late INTEGER NOT NULL DEFAULT 0 CHECK(confirmed_late IN (0,1))")
            # Optional monitoring: no queue until explicitly enabled. The
            # outbox is committed atomically with changes to an occurrence.
            db.execute("""CREATE TABLE IF NOT EXISTS monitor_state (
                id INTEGER PRIMARY KEY CHECK(id=1), stream_id TEXT NOT NULL,
                bootstrapped INTEGER NOT NULL DEFAULT 0)""")
            db.execute("""CREATE TABLE IF NOT EXISTS monitor_outbox (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                day TEXT NOT NULL, hhmm TEXT NOT NULL, scheduled_at INTEGER NOT NULL,
                status TEXT NOT NULL, resolved_at REAL, snooze_until REAL,
                confirmed_late INTEGER NOT NULL)""")
            for trigger, event, condition in (
                    ("monitor_insert", "INSERT", "1"),
                    ("monitor_update", "UPDATE OF status,resolved_at,snooze_until,confirmed_late",
                     "OLD.status IS NOT NEW.status OR OLD.resolved_at IS NOT NEW.resolved_at OR "
                     "OLD.snooze_until IS NOT NEW.snooze_until OR OLD.confirmed_late IS NOT NEW.confirmed_late")):
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS {trigger} AFTER {event} ON occurrences
                    WHEN EXISTS(SELECT 1 FROM monitor_state WHERE id=1) AND ({condition})
                    BEGIN INSERT INTO monitor_outbox(day,hhmm,scheduled_at,status,resolved_at,snooze_until,confirmed_late)
                    VALUES(NEW.day,NEW.hhmm,NEW.scheduled_at,NEW.status,NEW.resolved_at,NEW.snooze_until,NEW.confirmed_late); END""")
            db.execute("INSERT OR IGNORE INTO audio_settings(id,tone,volume) VALUES(1,?,?)", (DEFAULT_TONE, DEFAULT_VOLUME))
            backups.init(db)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def audio_settings(self):
        with self.connection() as db:
            row = db.execute("SELECT tone,volume FROM audio_settings WHERE id=1").fetchone()
            return row["tone"], row["volume"]

    def save_audio_settings(self, tone, volume):
        if tone not in TONE_IDS:
            raise ValueError("Unbekannter Alarmton.")
        validate_volume(volume)
        with self.connection() as db:
            changed = db.execute("UPDATE audio_settings SET tone=?,volume=? WHERE id=1 AND (tone!=? OR volume!=?)", (tone, volume, tone, volume)).rowcount
            if changed:
                backups.record(db, "audio")

    def adjust_volume(self, delta):
        if not isinstance(delta, int):
            raise ValueError("Ungültige Lautstärkeänderung.")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT tone,volume FROM audio_settings WHERE id=1").fetchone()
            volume = max(MIN_VOLUME, min(MAX_VOLUME, row["volume"] + delta))
            db.execute("UPDATE audio_settings SET volume=? WHERE id=1", (volume,))
            if volume != row["volume"]:
                backups.record(db, "audio")
            return row["tone"], volume

    def reminders(self):
        with self.connection() as db:
            return [dict(r) for r in db.execute("SELECT * FROM reminders ORDER BY hhmm,name")]

    def save(self, name, hhmm, enabled=True, reminder_id=None, now=None):
        name, hhmm = validate_reminder(name, hhmm)
        now = time.time() if now is None else now
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if reminder_id is None:
                    db.execute("INSERT INTO reminders(name,hhmm,enabled,effective_from) VALUES(?,?,?,?)",
                               (name, hhmm, int(enabled), now))
                else:
                    old = db.execute("SELECT name,hhmm,enabled FROM reminders WHERE id=?", (reminder_id,)).fetchone()
                    if old is None:
                        raise ValueError("Erinnerung nicht gefunden.")
                    if tuple(old)==(name,hhmm,int(enabled)):
                        return
                    db.execute("UPDATE reminders SET name=?,hhmm=?,enabled=?,effective_from=? WHERE id=?",
                               (name, hhmm, int(enabled), now, reminder_id))
                backups.record(db, "plan")
            except sqlite3.IntegrityError as exc:
                raise ValueError("Dieses Medikament ist zu dieser Uhrzeit bereits eingetragen.") from exc

    def delete(self, reminder_id):
        with self.connection() as db:
            if db.execute("DELETE FROM reminders WHERE id=?", (reminder_id,)).rowcount:
                backups.record(db, "plan")
            # Never alter an existing occurrence or acknowledgement snapshot.

    def expire(self, db, now):
        today = datetime.fromtimestamp(now, ZONE).date().isoformat()
        db.execute("""UPDATE occurrences SET status='missed',resolved_at=?,snooze_until=NULL
                      WHERE status IN ('pending','snoozed')
                      AND (day < ? OR (day = ? AND COALESCE(snooze_until,scheduled_at) <= ?))""",
                   (now, today, today, now - ALARM_TIMEOUT))

    def recover(self, now):
        """Recover only today's still-valid unresolved events."""
        with self.connection() as db:
            self.expire(db, now)

    def scan(self, now):
        """Create at most one immutable group per date/time.

        Recover gaps since the last durable scan (up to 30 previous calendar
        days), using only unchanged active schedules and their effective_from.
        Existing occurrences and confirmations are never overwritten.
        """
        local = datetime.fromtimestamp(now, ZONE)
        today = local.date()
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT * FROM reminders WHERE enabled=1 ORDER BY hhmm,name").fetchall()
            grouped = {}
            for row in rows:
                grouped.setdefault(row["hhmm"], []).append(row)
            checkpoint = db.execute("SELECT last_scan_at FROM scheduler_state WHERE id=1").fetchone()
            previous = checkpoint["last_scan_at"] if checkpoint else None
            first_day = today - timedelta(days=1)
            if previous is not None:
                previous_day = datetime.fromtimestamp(previous, ZONE).date()
                first_day = min(first_day, max(today - timedelta(days=RECOVERY_DAYS), previous_day))
            for offset in range((today - first_day).days + 1):
                day = first_day + timedelta(days=offset)
                for hhmm, group in grouped.items():
                    epoch, valid = scheduled_epoch(day, hhmm)
                    if epoch > now:
                        continue
                    names = [r["name"] for r in group if r["effective_from"] <= epoch]
                    if not names:
                        continue
                    status = "pending" if day == today and valid and now - epoch < ALARM_TIMEOUT else "missed"
                    db.execute("""INSERT OR IGNORE INTO occurrences
                                  (day,hhmm,scheduled_at,names_json,status,resolved_at)
                                  VALUES(?,?,?,?,?,?)""",
                               (day.isoformat(), hhmm, epoch, json.dumps(names, ensure_ascii=False),
                                status, now if status == "missed" else None))
            self.expire(db, now)
            # The checkpoint is committed in the same transaction as the
            # occurrences. At most one persistent checkpoint write per minute.
            if previous is None or now < previous or now - previous >= 60:
                db.execute("""INSERT INTO scheduler_state(id,last_scan_at) VALUES(1,?)
                              ON CONFLICT(id) DO UPDATE SET last_scan_at=excluded.last_scan_at""", (now,))
            active = db.execute("""SELECT * FROM occurrences WHERE day=? AND (status='pending'
                                  OR (status='snoozed' AND snooze_until<=?))
                                  ORDER BY scheduled_at,id LIMIT 1""", (today.isoformat(), now)).fetchone()
            missed = db.execute("SELECT COUNT(*) FROM occurrences WHERE day=? AND status='missed'",
                                (today.isoformat(),)).fetchone()[0]
            next_label = ""
            candidates = []
            for day in (today, today + timedelta(days=1)):
                for hhmm, group in grouped.items():
                    epoch, valid = scheduled_epoch(day, hhmm)
                    if valid and epoch > now and any(r["effective_from"] <= epoch for r in group):
                        candidates.append((epoch, hhmm, day))
            midnight = datetime.combine(today+timedelta(days=1), daytime.min, tzinfo=ZONE).timestamp()
            snooze = db.execute("SELECT MIN(snooze_until) FROM occurrences WHERE day=? AND status='snoozed' AND snooze_until>? AND snooze_until<?", (today.isoformat(), now, midnight)).fetchone()[0]
            if snooze is not None and (not candidates or snooze < min(candidates)[0]):
                next_label = datetime.fromtimestamp(snooze, ZONE).strftime("%H:%M") + " (später)"
            elif candidates:
                _, hhmm, day = min(candidates)
                next_label = hhmm if day == today else f"Morgen {hhmm}"
            alarm = None if active is None else Alarm(
                active["id"], active["day"], active["hhmm"], tuple(json.loads(active["names_json"])), active["status"])
            return alarm, next_label, missed

    def missed_alarm(self, day=None, alarm_id=None):
        conditions, values = ["status='missed'"], []
        if day is not None:
            conditions.append("day=?")
            values.append(day)
        if alarm_id is not None:
            conditions.append("id=?")
            values.append(alarm_id)
        with self.connection() as db:
            row = db.execute("SELECT * FROM occurrences WHERE " + " AND ".join(conditions) +
                             " ORDER BY scheduled_at DESC,id DESC LIMIT 1", values).fetchone()
            if row is None:
                return None
            return Alarm(row["id"], row["day"], row["hhmm"],
                         tuple(json.loads(row["names_json"])), row["status"])

    def resolve(self, alarm_id, action, now):
        today = datetime.fromtimestamp(now, ZONE).date().isoformat()
        with self.connection() as db:
            if action == "confirm":
                result = db.execute("""UPDATE occurrences SET status='confirmed',resolved_at=?,snooze_until=NULL,
                    confirmed_late=CASE WHEN ?-scheduled_at>=? THEN 1 ELSE 0 END
                    WHERE id=? AND day=? AND status IN ('pending','snoozed')""",
                    (now, now, ALARM_TIMEOUT, alarm_id, today))
            elif action == "confirm_missed":
                result = db.execute("""UPDATE occurrences SET status='confirmed',confirmed_late=1,
                    resolved_at=?,snooze_until=NULL WHERE id=? AND day=? AND status='missed'""",
                    (now, alarm_id, today))
            elif action == "snooze":
                midnight = datetime.combine(date.fromisoformat(today)+timedelta(days=1), daytime.min, tzinfo=ZONE).timestamp()
                result = db.execute("""UPDATE occurrences SET status='snoozed',snooze_until=?
                    WHERE id=? AND day=? AND status IN ('pending','snoozed')""",
                    (min(now + SNOOZE_SECONDS, midnight), alarm_id, today))
            else:
                raise ValueError("Unknown alarm action")
            if result.rowcount != 1:
                raise RuntimeError("Erinnerung nicht mehr verfügbar oder Tag abgelaufen.")

    def day_details(self, day, now):
        """One row per scheduled time; future groups are read-only projections."""
        day = date.fromisoformat(day) if isinstance(day, str) else day
        rows = self.history(limit=1440, day=day.isoformat())
        today = datetime.fromtimestamp(now, ZONE).date()
        if day >= today:
            groups = {}
            existing = {row["hhmm"] for row in rows}
            for reminder in self.reminders():
                hhmm = reminder["hhmm"]
                epoch, valid = scheduled_epoch(day, hhmm)
                if reminder["enabled"] and valid and epoch > now and reminder["effective_from"] <= epoch and hhmm not in existing:
                    groups.setdefault(hhmm, []).append(reminder["name"])
            rows.extend(dict(id=0, day=day.isoformat(), hhmm=hhmm, names=names,
                             status="planned", confirmed_late=0, resolved_at=None)
                        for hhmm, names in groups.items())
        return sorted(rows, key=lambda row: row["hhmm"])

    def calendar_summary(self, start, end, now):
        """Inclusive dates. Do not infer historical data from today's plan."""
        with self.connection() as db:
            rows = db.execute("""SELECT day,status,confirmed_late FROM occurrences
                              WHERE day BETWEEN ? AND ?""", (start.isoformat(), end.isoformat())).fetchall()
        dates = {}
        for row in rows:
            dates.setdefault(row["day"], []).append(dict(row))
        today = datetime.fromtimestamp(now, ZONE).date()
        if start <= today <= end:
            dates[today.isoformat()] = self.day_details(today, now)
        return {day: day_status(events) for day, events in dates.items()}

    def history(self, limit=30, status=None, day=None):
        conditions, values = [], []
        if status is not None:
            conditions.append("status=?")
            values.append(status)
        if day is not None:
            conditions.append("day=?")
            values.append(day)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self.connection() as db:
            result = []
            for row in db.execute("SELECT * FROM occurrences" + where +
                                  " ORDER BY scheduled_at DESC,id DESC LIMIT ?", (*values, limit)):
                entry = dict(row)
                entry["names"] = json.loads(entry.pop("names_json"))
                result.append(entry)
            return result
