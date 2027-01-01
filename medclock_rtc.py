#!/usr/bin/env python3
"""Root-owned DS3231 boot helper. Never imports code from the user repository."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
import time

RTC_CLASS = Path("/sys/class/rtc")
COMMISSIONED = Path("/var/lib/medclock-rtc/commissioned")
CONFIRMED = Path("/run/medclock-rtc-confirmed")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
NTP_FLAG = Path("/run/systemd/timesync/synchronized")
NTP_CLOCK = Path("/var/lib/systemd/timesync/clock")
MAX_OFFLINE = 366 * 86400
TOLERANCE = 5
HW_CLOCK = "/usr/sbin/hwclock"


def find_rtc():
    """Do not assume rtc0 or accept a different RTC at another address."""
    for rtc in sorted(RTC_CLASS.glob("rtc[0-9]*")):
        try:
            if ((rtc / "device").resolve().name == "1-0068"
                    and (rtc / "device/name").read_text().strip() == "ds3231"):
                return rtc
        except OSError:
            continue
    raise OSError("DS3231 auf I2C1/0x68 nicht gefunden")


def read_epoch(rtc):
    # Linux's RTC read path validates the calendar and on newer kernels also
    # rejects the DS3231 oscillator-stop flag (OSF).
    return int((rtc / "since_epoch").read_text().strip())


def oscillator_warning():
    # Older rtc-ds1307 kernels could clear OSF during probe and only log a
    # warning. Fail closed when we cannot inspect the kernel log.
    result = subprocess.run(["/usr/bin/dmesg", "--color=never"], text=True,
                            capture_output=True, check=True, timeout=2)
    return any("1-0068:" in line and re.search(r"SET TIME|oscillator|invalid|low voltage",
                                               line, re.I)
               for line in result.stdout.splitlines())


def atomic_write(path, value):
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(str(value) + "\n")
            f.flush()
            os.fchmod(f.fileno(), 0o644)
            os.fsync(f.fileno())
            os.replace(tmp, path)
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def baseline():
    commissioned = int(COMMISSIONED.read_text().strip())
    if commissioned < 1577836800:  # 2020-01-01 UTC
        raise ValueError("Ungültiger RTC-Einrichtungszeitpunkt")
    try:
        last_known = max(commissioned, int(NTP_CLOCK.stat().st_mtime))
    except OSError:
        last_known = commissioned
    return commissioned, last_known


def plausible(epoch, commissioned, last_known):
    # timesyncd can save a timestamp even without NTP; use its clock file
    # only as a rollback floor, not as proof of a plausible future time.
    return last_known - TOLERANCE <= epoch <= commissioned + MAX_OFFLINE


def commission(refresh=False):
    """Explicitly initialize the clock from confirmed NTP, not a guessed date."""
    sync = subprocess.run(["/usr/bin/timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                          capture_output=True, text=True, check=True, timeout=5)
    if sync.stdout.strip() != "yes":
        if refresh:
            return
        raise ValueError("Zuerst NTP synchronisieren (timedatectl)")
    rtc = find_rtc()
    subprocess.run([HW_CLOCK, "--systohc", "--utc", "--noadjfile", "--rtc",
                    "/dev/" + rtc.name], check=True, timeout=5)
    epoch = read_epoch(rtc)
    if abs(epoch - time.time()) > TOLERANCE:
        raise ValueError("RTC-Zeit stimmt nach dem Schreiben nicht mit NTP überein")
    atomic_write(COMMISSIONED, epoch)
    print("DS3231 eingerichtet. Kaltstart ohne WLAN testen.", flush=True)


def boot():
    """Restore a commissioned, plausible RTC before reminders; otherwise NTP."""
    if NTP_FLAG.exists():
        return
    CONFIRMED.unlink(missing_ok=True)
    try:
        commissioned, last_known = baseline()
        deadline = time.monotonic() + 2
        while True:
            try:
                rtc = find_rtc()
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.2)
        if oscillator_warning():
            raise ValueError("Kernel meldet eine ungültige/gestoppte RTC")
        epoch = read_epoch(rtc)
        if not plausible(epoch, commissioned, last_known):
            raise ValueError("RTC vor letzter bekannter Zeit oder mehr als 366 Tage danach")
        if NTP_FLAG.exists():
            return
        if abs(time.time() - epoch) > 2:
            time.clock_settime(time.CLOCK_REALTIME, epoch)
        atomic_write(CONFIRMED, BOOT_ID.read_text().strip())
        print("DS3231: Zeit für diesen Boot bestätigt.", flush=True)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"RTC nicht bestätigt – warte auf NTP: {exc}", flush=True)


if __name__ == "__main__":
    import sys
    if os.geteuid() != 0 or len(sys.argv) != 2 or sys.argv[1] not in ("boot", "commission", "refresh"):
        raise SystemExit("Als root mit boot, commission oder refresh aufrufen.")
    if sys.argv[1] in ("commission", "refresh"):
        try:
            commission(refresh=sys.argv[1] == "refresh")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise SystemExit(str(exc))
    else:
        boot()
