"""Clock validity retained across process restarts, never across OS boots."""
from pathlib import Path
import subprocess
import tempfile
from medclock_store import data_dir

BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
SYNC_FLAG = Path("/run/systemd/timesync/synchronized")
RTC_FLAG = Path("/run/medclock-rtc-confirmed")


def boot_id():
    try:
        return BOOT_ID.read_text().strip() or None
    except OSError:
        return None


def confirmed_this_boot(directory=None):
    if SYNC_FLAG.exists():
        return True
    identity = boot_id()
    if not identity:
        return False
    try:
        if RTC_FLAG.read_text().strip() == identity:
            return True
    except OSError:
        pass
    try:
        return (Path(directory or data_dir()) / "clock-boot-id").read_text().strip() == identity
    except OSError:
        return False


def remember_confirmation(directory=None):
    identity = boot_id()
    if not identity:
        return
    directory = Path(directory or data_dir())
    temporary = None
    try:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as f:
            temporary = Path(f.name)
            f.write(identity + "\n")
        temporary.replace(directory / "clock-boot-id")
    except OSError:
        pass
    finally:
        if temporary:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def current_time_confirmed():
    if confirmed_this_boot():
        return True
    try:
        r = subprocess.run(["timedatectl", "show", "--property=NTPSynchronized", "--value"],
                           capture_output=True, text=True, timeout=1, check=True)
        if r.stdout.strip() == "yes":
            remember_confirmation()
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False
