"""Minimal systemd notification client; no extra dependencies."""
import os
import socket
import time


def notify(message):
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return False
    if address.startswith("@"):
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.2)
            sock.connect(address)
            sock.sendall(message.encode("utf-8"))
        return True
    except OSError:
        return False


class Watchdog:
    def __init__(self):
        self.next_ping = 0.0
        try:
            timeout = int(os.environ.get("WATCHDOG_USEC", "0")) / 1_000_000
            pid = int(os.environ.get("WATCHDOG_PID", str(os.getpid())))
        except ValueError:
            timeout, pid = 0, 0
        self.interval = min(5.0, timeout / 3) if timeout > 0 and pid == os.getpid() else 0

    def ready(self, status):
        notify("READY=1\nSTATUS=" + status)

    def healthy(self):
        # Call only after actual work has completed, never from a timer thread.
        if self.interval and time.monotonic() >= self.next_ping:
            if notify("WATCHDOG=1"):
                self.next_ping = time.monotonic() + self.interval

    def status(self, status):
        notify("STATUS=" + status)
