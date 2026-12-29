"""Repeatable pure logic and audio-file tests for MedClock V0.2."""
import tempfile
import unittest
import wave
from datetime import datetime
from pathlib import Path

from medclock_store import Store, ZONE, SNOOZE_SECONDS, Alarm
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
