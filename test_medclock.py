"""Repeatable pure logic and audio-file tests for MedClock V0.2."""
import tempfile
import unittest
import wave
from datetime import datetime
from pathlib import Path

from medclock_store import Store, ZONE, SNOOZE_SECONDS, Alarm
from medclock_state import AppState
from medclock_audio import make_tone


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

    def test_paging_and_alarm_priority(self):
        state = AppState()
        state.set_alarm(Alarm(1, "2026-12-29", "08:00", ("A", "B", "C", "D", "E"), "pending"))
        self.assertFalse(state.toggle_ip(1, "192.0.2.1"))
        self.assertFalse(state.activate("alarm_confirm"))
        self.assertTrue(state.activate("alarm_next"))
        self.assertEqual(state.visible_names(), ("C", "D"))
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
                self.assertEqual(wav.getframerate(), 48000)
                self.assertGreater(wav.getnframes(), 0)


if __name__ == "__main__":
    unittest.main()
