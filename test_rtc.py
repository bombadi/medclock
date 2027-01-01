"""RTC commissioning, boot validity and offline fallback (no real clock writes)."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import medclock_rtc as rtc
import medclock_time as clock


class RTCTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.boot_id = self.root / "boot"
        self.boot_id.write_text("boot-1\n")
        self.flag = self.root / "confirmed"
        self.ntp = self.root / "ntp"
        self.commissioned = self.root / "commissioned"
        self.epoch = 1798790400
        self.commissioned.write_text(str(self.epoch))
        for mod, attrs in ((rtc, dict(BOOT_ID=self.boot_id, CONFIRMED=self.flag,
                                       NTP_FLAG=self.ntp, COMMISSIONED=self.commissioned,
                                       NTP_CLOCK=self.root / "last-sync")),
                           (clock, dict(BOOT_ID=self.boot_id, RTC_FLAG=self.flag, SYNC_FLAG=self.ntp))):
            p = patch.multiple(mod, **attrs)
            p.start()
            self.addCleanup(p.stop)

    def test_only_this_boot(self):
        self.flag.write_text("boot-1\n")
        self.assertTrue(clock.confirmed_this_boot(self.root))
        self.boot_id.write_text("boot-2\n")
        self.assertFalse(clock.confirmed_this_boot(self.root))
        self.ntp.touch()
        self.assertTrue(clock.confirmed_this_boot(self.root))

    def run_boot(self, value=None, warning=False, missing=False):
        with patch.object(rtc, "find_rtc", side_effect=OSError("missing") if missing else None,
                          return_value=Path("rtc7")), \
             patch.object(rtc, "read_epoch", return_value=value), \
             patch.object(rtc, "oscillator_warning", return_value=warning), \
             patch.object(rtc.time, "monotonic", side_effect=[0, 3] if missing else None, return_value=0), \
             patch.object(rtc.time, "time", return_value=self.epoch - 100), \
             patch.object(rtc.time, "clock_settime") as set_clock:
            rtc.boot()
        return set_clock

    def test_valid_rtc_restores_time(self):
        value = self.epoch + 60
        setter = self.run_boot(value)
        setter.assert_called_once_with(rtc.time.CLOCK_REALTIME, value)
        self.assertTrue(clock.confirmed_this_boot(self.root))

    def test_old_future_missing_and_osf_reject(self):
        for args in (dict(value=self.epoch-50), dict(value=self.epoch+rtc.MAX_OFFLINE+1),
                     dict(value=self.epoch+60, warning=True), dict(missing=True)):
            with self.subTest(args=args):
                self.run_boot(**args).assert_not_called()
                self.assertFalse(clock.confirmed_this_boot(self.root))

    def test_uncommissioned_does_not_set_time(self):
        self.commissioned.unlink()
        self.run_boot(self.epoch+60).assert_not_called()
        self.assertFalse(clock.confirmed_this_boot(self.root))

    def test_future_saved_system_clock_is_not_proof(self):
        import os
        future = self.epoch + rtc.MAX_OFFLINE + 100
        rtc.NTP_CLOCK.touch()
        os.utime(rtc.NTP_CLOCK, (future, future))
        self.run_boot(future).assert_not_called()
        self.assertFalse(clock.confirmed_this_boot(self.root))

    def test_refresh_without_ntp_does_not_write(self):
        with patch.object(rtc.subprocess, "run", return_value=Mock(stdout="no\n")) as run:
            rtc.commission(refresh=True)
            self.assertEqual(run.call_count, 1)
        self.assertEqual(int(self.commissioned.read_text()), self.epoch)

    def test_ntp_takes_precedence(self):
        self.ntp.touch()
        self.run_boot(self.epoch+60).assert_not_called()
        self.assertTrue(clock.confirmed_this_boot(self.root))
        self.assertFalse(self.flag.exists())

    def test_commission_requires_ntp_and_verified_write(self):
        self.commissioned.unlink()
        with patch.object(rtc.subprocess, "run", return_value=Mock(stdout="no\n")), \
             self.assertRaises(ValueError):
            rtc.commission()
        self.assertFalse(self.commissioned.exists())
        with patch.object(rtc.subprocess, "run", return_value=Mock(stdout="yes\n")) as run, \
             patch.object(rtc, "find_rtc", return_value=Path("rtc7")), \
             patch.object(rtc, "read_epoch", return_value=self.epoch), \
             patch.object(rtc.time, "time", return_value=self.epoch):
            rtc.commission()
            self.assertIn("/dev/rtc7", run.call_args.args[0])
        self.assertEqual(int(self.commissioned.read_text()), self.epoch)

    def test_select_only_ds3231_on_i2c1(self):
        # Fake sysfs symlinks, including an unrelated RTC on another bus.
        for n, address, name in ((0, "2-0068", "ds3231"), (1, "1-0068", "ds3231")):
            node = self.root / address
            node.mkdir()
            (node / "name").write_text(name)
            dev = self.root / f"rtc{n}"
            dev.mkdir()
            (dev / "device").symlink_to(node)
        with patch.object(rtc, "RTC_CLASS", self.root):
            self.assertEqual(rtc.find_rtc().name, "rtc1")


if __name__ == "__main__":
    unittest.main()
