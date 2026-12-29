"""Repeatable pure logic and audio-file tests for MedClock V0.2."""
import tempfile
import unittest
import wave
from datetime import datetime, timedelta, date
from pathlib import Path

from medclock_store import Store, ZONE, SNOOZE_SECONDS, Alarm, RECOVERY_DAYS, ALARM_TIMEOUT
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
            s.recover(now+10+SNOOZE_SECONDS+ALARM_TIMEOUT)
            self.assertIsNone(s.scan(now+10+SNOOZE_SECONDS+ALARM_TIMEOUT)[0])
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
            s.scan(now+ALARM_TIMEOUT+1)
            rows = s.history(limit=1440, status="missed", day="2026-12-29")
            self.assertEqual(len(rows), 1)
            self.assertEqual(s.history(status="confirmed"), [])
            self.assertEqual(s.history(day="2026-12-28"), [])
            state = AppState(missed_today=1, next_label="18:00", today="2026-12-29")
            self.assertEqual(state.button_at((150, 180)), "review_latest")
            self.assertTrue(state.toggle_menu(100.0))
            self.assertTrue(state.activate("history_all"))
            self.assertEqual(state.screen, "calendar")
            self.assertTrue(state.activate("calendar_day:2026-12-29"))
            self.assertEqual(state.history_request, "day")
            state.set_history(rows)
            self.assertEqual(len(state.history_pages), 1)
            self.assertEqual(state.history_page().names, ("A","B","C","D"))
            self.assertFalse(state.activate("history_next"))
            self.assertFalse(state.activate("alarm_confirm"))
            self.assertIsNone(state.action_request)
            self.assertTrue(state.activate("history_back"))
            self.assertEqual(state.screen, "calendar")
            self.assertEqual(s.history()[0]["status"], "missed")

    def test_late_confirmation_from_home_and_history(self):
        now = datetime(2026, 12, 29, 8, 0, tzinfo=ZONE).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            s = Store(tmp)
            s.save("Früher", "07:00", now=now-7200)
            for name in ("A", "B", "C", "D", "E"):
                s.save(name, "08:00", now=now-7200)
            self.assertEqual(s.scan(now+ALARM_TIMEOUT+1)[2], 2)
            state = AppState(missed_today=2, today="2026-12-29")
            self.assertTrue(state.activate("review_latest"))
            self.assertEqual(state.review_request, 0)
            review = s.missed_alarm(day="2026-12-29")
            state.set_review(review)
            self.assertEqual(state.screen, "missed_alarm")
            self.assertEqual(state.visible_names(), ("A","B","C","D"))
            self.assertIsNone(state.sound_key(100))
            self.assertFalse(state.activate("review_confirm"))
            self.assertTrue(state.activate("review_next"))
            self.assertEqual(state.visible_names(), ("E",))
            self.assertTrue(state.activate("review_back"))
            self.assertEqual(s.history()[0]["status"], "missed")
            state.activate("review_latest")
            state.set_review(review)
            state.activate("review_next")
            self.assertTrue(state.activate("review_confirm"))
            self.assertEqual(state.action_request, (review.id, "confirm_missed"))
            with self.assertRaises(RuntimeError):
                s.resolve(review.id, "confirm", now+ALARM_TIMEOUT+100)
            s.resolve(review.id, "confirm_missed", now+ALARM_TIMEOUT+100)
            state.finish_review()
            self.assertEqual(state.screen, "home")
            self.assertEqual(s.scan(now+ALARM_TIMEOUT+101)[2], 1)
            record = s.history()[0]
            self.assertEqual(record["status"], "confirmed")
            self.assertEqual(record["confirmed_late"], 1)
            self.assertEqual(record["scheduled_at"], now)
            self.assertEqual(record["resolved_at"], now+ALARM_TIMEOUT+100)
            with self.assertRaises(RuntimeError):
                s.resolve(review.id, "confirm_missed", now+ALARM_TIMEOUT+200)
            state.toggle_menu(100.0)
            state.activate("history_all")
            state.activate("calendar_day:2026-12-29")
            state.set_history(s.day_details("2026-12-29", now+ALARM_TIMEOUT+101))
            self.assertTrue(state.activate("history_group:0"))
            state.set_review(s.missed_alarm(alarm_id=state.review_request))
            self.assertEqual(state.review_alarm.names, ("Früher",))
            state.set_alarm(Alarm(999, "2026-12-29", "09:00", ("Neu",), "pending"))
            self.assertEqual(state.screen, "alarm")
            self.assertIsNone(state.review_alarm)
            self.assertFalse(state.activate("review_confirm"))
            self.assertEqual(state.sound_key(500), 999)

    def test_late_confirmation_schema_migration(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            with sqlite3.connect(Path(tmp) / "medclock.sqlite3") as db:
                db.execute("""CREATE TABLE occurrences (
                    id INTEGER PRIMARY KEY, day TEXT NOT NULL, hhmm TEXT NOT NULL,
                    scheduled_at INTEGER NOT NULL, names_json TEXT NOT NULL,
                    status TEXT NOT NULL, snooze_until REAL, resolved_at REAL,
                    UNIQUE(day, hhmm))""")
                db.execute("INSERT INTO occurrences VALUES(1, ?, ?, 1, ?, ?, NULL, 2)", ("2026-12-29", "08:00", '["A"]', "missed"))
            s = Store(tmp)
            self.assertEqual(s.history()[0]["confirmed_late"], 0)
            self.assertEqual(s.missed_alarm(alarm_id=1).names, ("A",))
            s.resolve(1, "confirm_missed", datetime(2026,12,29,9,tzinfo=ZONE).timestamp())
            self.assertEqual(Store(tmp).history()[0]["confirmed_late"], 1)

    def test_history_and_missed_screen_draw_without_pygame(self):
        # Run the actual view logic with mock surface/font operations. This
        # catches Python errors in rendering paths even on a headless runner.
        import importlib.util
        import sys
        from unittest.mock import MagicMock, patch
        display = MagicMock()
        display.HEIGHT, display.WIDTH, display.MASKS = 240, 320, (0xf800, 0x07e0, 0x001f, 0)
        spec = importlib.util.spec_from_file_location("_medclock_ui_test", Path(__file__).with_name("medclock_ui.py"))
        ui_module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"display_test": display}):
            spec.loader.exec_module(ui_module)
        ui = object.__new__(ui_module.MedClockUI)
        ui.text = MagicMock()
        ui.button = MagicMock()
        state = AppState(screen="history", today="2026-12-29", selected_day="2026-12-29")
        state.set_history([{"id":1,"day":"2026-12-29","hhmm":"08:00","status":"missed","names":["A"]}])
        ui.draw(state, datetime(2026,12,29,tzinfo=ZONE), True)
        self.assertIn("29.12.2026", [c.args[1] for c in ui.text.call_args_list])
        self.assertTrue(any(call.args[1].label.startswith("08:00") for call in ui.button.call_args_list))
        state.open_calendar()
        ui.draw(state, datetime(2026,12,29,tzinfo=ZONE), True)
        state.set_review(Alarm(1, "2026-12-29", "08:00", ("A",), "missed"))
        ui.text.reset_mock()
        ui.draw(state, datetime(2026,12,29,tzinfo=ZONE), True)
        self.assertIn("Verpasst 29.12. 08:00", [c.args[1] for c in ui.text.call_args_list])

    def test_15_minutes_and_midnight_expiration(self):
        now = datetime(2026,12,29,23,55,tzinfo=ZONE).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            s = Store(tmp)
            s.save("A", "23:55", now=now-1000)
            alarm = s.scan(now)[0]
            self.assertIsNotNone(alarm)
            s.resolve(alarm.id, "snooze", now+120)
            # 5-minute snooze would cross midnight, but the old day expires.
            midnight = datetime(2026,12,30,0,0,tzinfo=ZONE).timestamp()
            self.assertEqual(s.scan(midnight), (None, "23:55", 0))
            self.assertEqual(s.history()[0]["status"], "missed")
            with self.assertRaises(RuntimeError):
                s.resolve(alarm.id, "confirm_missed", midnight+1)
            state = AppState(today="2026-12-30", selected_day="2026-12-29", screen="history")
            state.set_history(s.day_details("2026-12-29", midnight+1))
            state.activate("history_group:0")
            self.assertEqual(state.screen, "group_detail")
            self.assertIsNone(state.review_request)
            self.assertFalse(state.activate("review_confirm"))

        day = datetime(2026,12,29,8,0,tzinfo=ZONE).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            s = Store(tmp)
            s.save("A", "08:00", now=day-1000)
            s.save("B", "09:00", now=day-1000)
            a = s.scan(day)[0]
            self.assertEqual(s.scan(day+ALARM_TIMEOUT-1)[0].id,a.id)
            self.assertIsNone(s.scan(day+ALARM_TIMEOUT)[0])
            self.assertEqual(s.scan(day+ALARM_TIMEOUT)[2],1)
            s.resolve(a.id, "confirm_missed", day+ALARM_TIMEOUT+10)
            self.assertEqual(s.scan(day+ALARM_TIMEOUT+11)[2],0)
            b = s.scan(day+3600)[0]
            self.assertEqual(b.names, ("B",))

    def test_calendar_grouped_colors_month_and_week(self):
        from medclock_calendar import day_status, month_payload
        from medclock_network import signal_level
        day = datetime(2026,12,29,8,0,tzinfo=ZONE).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            s = Store(tmp)
            for name in ("A","B","C","D"):
                s.save(name, "08:00", now=day-1000)
            s.save("E", "09:00", now=day-1000)
            a = s.scan(day)[0]
            s.resolve(a.id, "confirm", day+30)
            details = s.day_details("2026-12-29", day+60)
            self.assertEqual(len(details), 2)
            self.assertEqual(details[0]["names"], ["A","B","C","D"])
            self.assertEqual(day_status(details), "open")
            b = s.scan(day+3600)[0]
            s.scan(day+3600+ALARM_TIMEOUT)
            self.assertEqual(day_status(s.day_details("2026-12-29", day+5000)), "missed")
            s.resolve(b.id, "confirm_missed", day+5000)
            self.assertEqual(day_status(s.day_details("2026-12-29", day+5001)), "late")
            cal = month_payload(s, date(2026,12,29), day+5001, "2026-12", "2026-12-29")
            self.assertEqual(len(cal["rows"]),2)
            cell = next(c for week in cal["weeks"] for c in week if c["day"]=="2026-12-29")
            self.assertEqual(cell["status"], "late")
            self.assertEqual(cal["next_month"], "2027-01")
            self.assertEqual(day_status([{"status":"confirmed","confirmed_late":0}]),"good")
            state = AppState(today="2026-12-29")
            state.open_calendar()
            self.assertEqual(state.calendar_start, "2026-12-28")
            self.assertTrue(state.activate("calendar_day:2026-12-29"))
            state.set_history(cal["rows"])
            self.assertEqual(len(state.history_pages), 2)
            self.assertEqual(state.history_pages[0].names, ("A","B","C","D"))
        self.assertEqual(signal_level("*:25"),1)
        self.assertEqual(signal_level(":90\n*:55"),2)
        self.assertEqual(signal_level("*:85"),3)
        self.assertEqual(signal_level(":99"),0)

    def test_volume_feedback_and_alarm_priority(self):
        state = AppState(missed_today=1)
        self.assertTrue(state.toggle_menu(100.0))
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

    def test_physical_menu_idle_timeout_and_protected_screens(self):
        state=AppState(today="2026-12-29")
        self.assertEqual(state.buttons(),())
        self.assertFalse(state.activate("menu"))
        self.assertTrue(state.toggle_menu(0))
        self.assertEqual(state.menu_until,10)
        self.assertFalse(state.expire_menu(9.99))
        self.assertTrue(state.activate("history_all",now=8))
        self.assertEqual(state.screen,"calendar")
        self.assertFalse(state.expire_menu(17.99))
        self.assertTrue(state.expire_menu(18))
        self.assertEqual(state.screen,"home")
        self.assertTrue(state.toggle_menu(20))
        self.assertTrue(state.activate("volume",now=21))
        state.volume_changed(DEFAULT_TONE,55,28)
        self.assertFalse(state.expire_menu(37.99))
        self.assertTrue(state.expire_menu(38))
        self.assertTrue(state.toggle_menu(40))
        self.assertTrue(state.toggle_menu(41))
        self.assertEqual(state.screen,"home")
        self.assertTrue(state.toggle_menu(42))
        self.assertTrue(state.activate("volume",now=43))
        self.assertTrue(state.activate("test_alarm",now=44))
        self.assertEqual(state.sound_key(50),"test")
        self.assertTrue(state.expire_menu(54))
        self.assertIsNone(state.sound_key(54))
        self.assertTrue(state.toggle_menu(60))
        alarm=Alarm(1,"2026-12-29","08:00",("A",),"pending")
        self.assertTrue(state.set_alarm(alarm))
        self.assertFalse(state.expire_menu(80))
        self.assertFalse(state.toggle_menu(80))
        self.assertFalse(state.toggle_ip(80,"192.0.2.1"))
        self.assertFalse(state.open_wifi_dialog())
        self.assertEqual(state.screen,"alarm")
        state.set_alarm(None)
        state.review_return="home"
        state.set_review(Alarm(2,"2026-12-29","08:00",("A",),"missed"))
        self.assertFalse(state.expire_menu(100))
        self.assertFalse(state.toggle_menu(100))
        self.assertEqual(state.screen,"missed_alarm")

    def test_network_button_short_hold_and_release_race(self):
        from unittest.mock import MagicMock,patch
        import sys
        from medclock_network import NetworkButton
        gpio=MagicMock()
        now=[0.]
        with patch.dict(sys.modules,{"gpiozero":gpio}),patch("medclock_network.time.monotonic",side_effect=lambda:now[0]):
            btn=NetworkButton(22)
            gpio.Button.assert_called_once_with(22,pull_up=True,bounce_time=.08,hold_time=3.,hold_repeat=False)
            btn.on_press()
            self.assertFalse(btn.consume_press())
            now[0]=.4
            btn.on_release()
            self.assertEqual(btn.consume_press(),"short")
            self.assertFalse(btn.consume_press())
            now[0]=5
            btn.on_press()
            now[0]=8
            btn.on_hold()
            self.assertEqual(btn.consume_press(),"hold")
            btn.on_hold()
            btn.on_release()
            self.assertFalse(btn.consume_press())
            now[0]=10
            btn.on_press()
            now[0]=13.01
            btn.on_release()  # release raced ahead of delayed hold callback
            self.assertEqual(btn.consume_press(),"hold")
            btn.on_hold()
            self.assertFalse(btn.consume_press())
            btn.close()

    def test_network_navigation_and_touch_fallback(self):
        state=AppState(wifi_level=3)
        self.assertTrue(state.toggle_ip(1,"192.0.2.1"))
        self.assertFalse(state.expire_ip(10.99))
        self.assertTrue(state.expire_ip(11))
        self.assertFalse(state.open_wifi_dialog())
        state.wifi_level=0
        self.assertTrue(state.open_wifi_dialog())
        self.assertFalse(state.toggle_menu(13))
        self.assertFalse(state.expire_menu(30))
        state.screen="home"
        state.wifi.cancel()
        self.assertEqual(state.buttons(),())
        state.menu_button_available=False
        self.assertEqual([b.action for b in state.buttons()],["menu"])
        self.assertTrue(state.activate("menu",now=40))
        self.assertTrue(state.expire_menu(50))

    def test_menu_and_layout_hit_targets(self):
        state = AppState(screen="menu")
        self.assertEqual([b.action for b in state.buttons()],
                         ["history_all", "volume", "home"])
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

    def test_feedback_wave_fast_onset_and_duration(self):
        from array import array
        from medclock_tones import volume_feedback_path, TONE_IDS
        with wave.open(str(volume_feedback_path()), "rb") as w:
            rate = w.getframerate()
            channels = w.getnchannels()
            count = w.getnframes()
            pcm = array("h")
            pcm.frombytes(w.readframes(count))
        self.assertEqual(channels, 2)
        self.assertAlmostEqual(count/rate, .21, places=3)
        peak = max(abs(sample) for sample in pcm)
        self.assertGreater(max(abs(sample) for sample in pcm[:int(rate*.01)*2]), peak*.85)
        self.assertEqual(pcm[0], 0)
        self.assertEqual(pcm[-1], 0)
        self.assertNotIn("volume-feedback", TONE_IDS)

    def test_feedback_is_one_shot_and_low_latency(self):
        from unittest.mock import MagicMock, patch
        from medclock_audio import AlarmAudio
        from array import array
        recorded = []
        def fake_play(command, **kwargs):
            if "stdin" in kwargs:
                with wave.open(kwargs["stdin"], "rb") as w:
                    pcm = array("h")
                    pcm.frombytes(w.readframes(w.getnframes()))
                recorded.append((command, max(abs(s) for s in pcm)))
            return MagicMock(poll=lambda: 0, returncode=0)
        with tempfile.TemporaryDirectory() as tmp, patch("medclock_audio.subprocess.Popen", side_effect=fake_play) as spawn:
            audio = AlarmAudio(tmp)
            audio.poll(("volume",1), DEFAULT_TONE, 25)
            audio.poll(("volume",1), DEFAULT_TONE, 25)
            self.assertEqual(spawn.call_count, 1)
            self.assertEqual(len(recorded), 1)
            self.assertIn("80000", recorded[0][0])
            self.assertIn("10000", recorded[0][0])
            self.assertFalse(audio.path.exists(), "UI feedback must not write alarm WAV to disk")
            audio.poll(("volume",2), DEFAULT_TONE, 50)
            self.assertEqual(spawn.call_count, 2)
            self.assertAlmostEqual(recorded[1][1]/recorded[0][1], 2, places=2)
            # A real alarm retains its original WAV and independent playback.
            audio.poll(42, DEFAULT_TONE, 35)
            self.assertEqual(spawn.call_count, 3)
            self.assertTrue(audio.path.exists())
            self.assertEqual(len(recorded), 2)
            audio.stop()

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
