"""Repeatable pure logic and audio-file tests for MedClock V0.2."""
import tempfile
import unittest
import wave
from datetime import datetime, timedelta, date
from pathlib import Path

from medclock_store import Store, ZONE, SNOOZE_SECONDS, Alarm, RECOVERY_DAYS
from medclock_state import AppState
from medclock_audio import make_tone, render_scaled
from medclock_tones import TONE_OPTIONS, DEFAULT_TONE, DEFAULT_VOLUME, sound_path, MIN_VOLUME, MAX_VOLUME


class MedClockTests(unittest.TestCase):
    def test_group_snooze_confirm_and_missed(self):
        now = datetime(2026, 12, 29, 8, 0, tzinfo=ZONE).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            store.save("Test A", "08:00", now=now-3600)
            store.save("Test B", "08:00", now=now-3600)
            store.save("Test C", "18:00", now=now-3600)
            self.assertIsNone(store.scan(now-1)[0])
            alarm, next_label, missed = store.scan(now+1)
            self.assertEqual(alarm.names, ("Test A", "Test B"))
            self.assertEqual(next_label, "18:00")
            self.assertEqual(missed, 0)
            self.assertEqual(store.scan(now+2)[0].id, alarm.id)
            store.resolve(alarm.id, "snooze", now+3)
            self.assertIsNone(store.scan(now+4)[0])
            self.assertIn("später", store.scan(now+4)[1])
            self.assertEqual(store.scan(now+3+SNOOZE_SECONDS)[0].id, alarm.id)
            store.resolve(alarm.id, "confirm", now+3+SNOOZE_SECONDS)
            self.assertIsNone(Store(tmp).scan(now+4+SNOOZE_SECONDS)[0])
            store.save("Test D", "07:00", now=now+300)
            store.scan(now+11*3600)
            self.assertFalse(any("Test D" in r["names"] for r in store.history()))
            self.assertTrue(any(r["names"] == ["Test C"] and r["status"] == "missed" for r in store.history()))

    def test_recovery_long_gap_and_no_duplicate(self):
        now = datetime(2026, 12, 20, 8, 0, tzinfo=ZONE).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            s = Store(tmp)
            s.save("A", "08:00", now=now-3600)
            alarm = s.scan(now)[0]
            s.resolve(alarm.id, "confirm", now+1)
            # A second schedule added while the GUI is not running must
            # never be recreated for days before its actual creation.
            s.save("B", "08:00", now=now+3*86400+60)
            resumed = now + 5*86400 + 30
            s = Store(tmp)
            s.recover(resumed)
            alarm = s.scan(resumed)[0]
            self.assertEqual(alarm.names, ("A", "B"))
            rows = s.history()
            self.assertEqual(len(rows), 6)
            self.assertEqual(rows[-1]["status"], "confirmed")
            self.assertEqual(rows[-1]["names"], ["A"])
            self.assertEqual(rows[-2]["names"], ["A"])
            self.assertEqual(rows[1]["names"], ["A", "B"])
            self.assertTrue(all(row["status"] == "missed" for row in rows[1:-1]))
            self.assertEqual(Store(tmp).scan(resumed+1)[0].id, alarm.id)
            self.assertEqual(len(s.history()), 6)

    def test_old_pending_and_snooze_recovery(self):
        now = datetime(2026, 12, 29, 8, 0, tzinfo=ZONE).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            s = Store(tmp)
            s.save("A", "08:00", now=now-3600)
            alarm = s.scan(now)[0]
            s.resolve(alarm.id, "snooze", now+10)
            s = Store(tmp)
            s.recover(now+100)
            self.assertIsNone(s.scan(now+100)[0])
            self.assertEqual(s.scan(now+10+SNOOZE_SECONDS)[0].id, alarm.id)
            s.recover(now+10+SNOOZE_SECONDS+100)
            self.assertIsNone(s.scan(now+10+SNOOZE_SECONDS+100)[0])
            self.assertEqual(s.history()[0]["status"], "missed")

    def test_recovery_bound(self):
        now = datetime(2026, 9, 1, 8, 0, tzinfo=ZONE).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            s = Store(tmp)
            s.save("A", "08:00", now=now-3600)
            a = s.scan(now)[0]
            s.resolve(a.id, "confirm", now+1)
            resumed = datetime(2026, 12, 29, 10, 0, tzinfo=ZONE).timestamp()
            s.scan(resumed)
            rows = s.history(100)
            self.assertEqual(len(rows), RECOVERY_DAYS+2)
            self.assertEqual(rows[-1]["status"], "confirmed")
            self.assertEqual(rows[-2]["day"], (date(2026,12,29)-timedelta(days=RECOVERY_DAYS)).isoformat())

    def test_boot_scoped_clock_confirmation(self):
        from unittest.mock import patch
        import medclock_time
        with tempfile.TemporaryDirectory() as tmp:
            boot = Path(tmp) / "boot"
            flag = Path(tmp) / "flag"
            boot.write_text("boot-a")
            with patch.object(medclock_time, "BOOT_ID", boot), patch.object(medclock_time, "SYNC_FLAG", flag):
                self.assertFalse(medclock_time.confirmed_this_boot(tmp))
                medclock_time.remember_confirmation(tmp)
                self.assertTrue(medclock_time.confirmed_this_boot(tmp))
                boot.write_text("boot-b")
                self.assertFalse(medclock_time.confirmed_this_boot(tmp))
                flag.touch()
                self.assertTrue(medclock_time.confirmed_this_boot(tmp))

    def test_systemd_notify_and_watchdog(self):
        import os
        from unittest.mock import patch, call
        from medclock_watchdog import Watchdog
        with patch.dict(os.environ, NOTIFY_SOCKET="@medclock-test", WATCHDOG_USEC="30000000", WATCHDOG_PID=str(os.getpid())):
            with patch("medclock_watchdog.socket.socket") as socket_factory:
                sock = socket_factory.return_value.__enter__.return_value
                watchdog = Watchdog()
                watchdog.ready("bereit")
                watchdog.healthy()
                sock.connect.assert_called_with("\0medclock-test")
                self.assertEqual(sock.sendall.call_args_list,
                                 [call(b"READY=1\nSTATUS=bereit"), call(b"WATCHDOG=1")])
                self.assertGreater(watchdog.next_ping, 0)

    def test_web_health_probe(self):
        from unittest.mock import patch, MagicMock
        from medclock_web_service import healthy
        with patch("medclock_web_service.http.client.HTTPConnection") as cls:
            conn = cls.return_value
            conn.getresponse.return_value.status = 200
            conn.getresponse.return_value.read.return_value = b"ok\n"
            self.assertTrue(healthy("127.0.0.1", 8080))
            conn.request.assert_called_with("GET", "/healthz")
            conn.getresponse.return_value.status = 500
            self.assertFalse(healthy("127.0.0.1", 8080))
            conn.request.side_effect = OSError("down")
            self.assertFalse(healthy("127.0.0.1", 8080))

    def test_missed_history_read_only_and_paged(self):
        now = datetime(2026, 12, 29, 8, 0, tzinfo=ZONE).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            s = Store(tmp)
            for name in ("A", "B", "C", "D"):
                s.save(name, "08:00", now=now-3600)
            s.scan(now+120)
            rows = s.history(limit=1440, status="missed", day="2026-12-29")
            self.assertEqual(len(rows), 1)
            self.assertEqual(s.history(status="confirmed"), [])
            self.assertEqual(s.history(day="2026-12-28"), [])
            state = AppState(missed_today=1, next_label="18:00")
            self.assertEqual(state.button_at((150, 146)), "history_missed")
            self.assertTrue(state.activate("history_missed"))
            self.assertEqual(state.history_request, "missed")
            state.set_history(rows)
            self.assertEqual(state.history_page().names, ("A","B","C"))
            self.assertTrue(state.activate("history_next"))
            self.assertEqual(state.history_page().names, ("D",))
            self.assertFalse(state.activate("alarm_confirm"))
            self.assertIsNone(state.action_request)
            self.assertTrue(state.activate("history_back"))
            self.assertEqual(state.screen, "home")
            self.assertEqual(s.history()[0]["status"], "missed")

    def test_volume_feedback_and_alarm_priority(self):
        state = AppState(missed_today=1)
        self.assertTrue(state.activate("menu"))
        self.assertTrue(state.activate("volume"))
        self.assertTrue(state.activate("volume_up"))
        self.assertEqual(state.volume_request, 10)
        state.volume_changed(DEFAULT_TONE, 45, 100)
        self.assertEqual(state.volume, 45)
        self.assertEqual(state.sound_key(101), ("volume", 1))
        self.assertIsNone(state.sound_key(103))
        state.volume_changed(DEFAULT_TONE, 55, 104)
        self.assertEqual(state.sound_key(105), ("volume", 2))
        self.assertTrue(state.activate("test_alarm"))
        self.assertEqual(state.sound_key(105), "test")
        state.volume_changed(DEFAULT_TONE, 65, 106)
        self.assertEqual(state.sound_key(106), "test")
        self.assertTrue(state.activate("volume"))
        self.assertIsNone(state.sound_key(107))
        state.volume_changed(DEFAULT_TONE, 55, 108)
        state.set_alarm(Alarm(2, "2026-12-29", "09:00", ("A",), "pending"))
        self.assertEqual(state.sound_key(109), 2)
        state.volume_changed(DEFAULT_TONE, 65, 109)
        self.assertEqual(state.sound_key(110), 2)
        state.set_alarm(None)
        self.assertIsNone(state.sound_key(110))

    def test_menu_and_layout_hit_targets(self):
        state = AppState(screen="menu")
        self.assertEqual([b.action for b in state.buttons()],
                         ["history_all", "volume", "time_status", "home"])
        for screen in ("home", "menu", "volume", "test_alarm", "history"):
            state.screen = screen
            for button in state.buttons():
                x,y,w,h = button.rect
                self.assertGreaterEqual(w, 44)
                self.assertGreaterEqual(h, 44)
                self.assertTrue(0 <= x < x+w <= 320 and 0 <= y < y+h <= 240)
                self.assertEqual(state.button_at((x+w//2, y+h//2)), button.action)

    def test_paging_and_alarm_priority(self):
        state = AppState()
        state.set_alarm(Alarm(1, "2026-12-29", "08:00", ("A", "B", "C", "D", "E"), "pending"))
        self.assertFalse(state.toggle_ip(1, "192.0.2.1"))
        self.assertFalse(state.activate("alarm_confirm"))
        self.assertEqual(state.visible_names(), ("A", "B", "C", "D"))
        self.assertTrue(state.activate("alarm_next"))
        self.assertEqual(state.visible_names(), ("E",))
        self.assertTrue(state.activate("alarm_confirm"))
        self.assertEqual(state.action_request, (1, "confirm"))

    def test_audio_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tone.wav"
            make_tone(path)
            with wave.open(str(path), "rb") as wav:
                self.assertEqual(wav.getnchannels(), 2)
                self.assertEqual(wav.getsampwidth(), 2)
                self.assertEqual(wav.getframerate(), 24000)
                self.assertGreater(wav.getnframes(), 0)

    def test_ten_tones_and_settings_migration(self):
        import hashlib
        from array import array
        with tempfile.TemporaryDirectory() as tmp:
            s = Store(tmp)
            s.save("Existing", "08:00", now=1)
            self.assertEqual(s.audio_settings(), (DEFAULT_TONE, DEFAULT_VOLUME))
            tone = TONE_OPTIONS[9][0]
            s.save_audio_settings(tone, 65)
            self.assertEqual(Store(tmp).audio_settings(), (tone, 65))
            self.assertEqual(s.adjust_volume(100), (tone, MAX_VOLUME))
            self.assertEqual(s.adjust_volume(-100), (tone, MIN_VOLUME))
            self.assertEqual(s.reminders()[0]["name"], "Existing")
            with self.assertRaises(ValueError):
                s.save_audio_settings("../bad", 40)
            with self.assertRaises(ValueError):
                s.save_audio_settings(tone, 0)
            hashes = set()
            for key, label in TONE_OPTIONS:
                src = sound_path(key)
                hashes.add(hashlib.sha256(src.read_bytes()).hexdigest())
                with wave.open(str(src), "rb") as w:
                    self.assertEqual(w.getsampwidth(), 2)
                    self.assertGreater(w.getnframes(), 24000)
                    self.assertLess(w.getnframes(), 48000)
                test = Path(tmp) / "volume.wav"
                render_scaled(src, test, 50)
                with wave.open(str(src), "rb") as a, wave.open(str(test), "rb") as b:
                    raw, adjusted = array("h"), array("h")
                    raw.frombytes(a.readframes(a.getnframes()))
                    adjusted.frombytes(b.readframes(b.getnframes()))
                    self.assertEqual(len(raw), len(adjusted))
                    self.assertLessEqual(abs(max(abs(x) for x in adjusted) - max(abs(x) for x in raw)/2), 1)
            self.assertEqual(len(hashes), 10)


if __name__ == "__main__":
    unittest.main()
