"""Local network information and optional physical IP button."""

import ipaddress
import json
from queue import Empty, SimpleQueue
import subprocess
import time
from threading import Lock


def local_ipv4(interface="wlan0"):
    """Read the interface's IPv4 address locally (no DNS or internet needed)."""
    try:
        result = subprocess.run(
            ["ip", "-j", "-4", "address", "show", "dev", interface, "scope", "global"],
            capture_output=True, text=True, check=True, timeout=1.0,
        )
        for link in json.loads(result.stdout):
            for address in link.get("addr_info", []):
                if address.get("family") == "inet":
                    value = ipaddress.IPv4Address(address["local"])
                    if not (value.is_unspecified or value.is_loopback or value.is_link_local):
                        return str(value)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        pass
    return ""


class IPButton:
    """GPIO switch (active-low with pull-up); events queued for the GUI thread."""

    def __init__(self, pin=22):
        # Import lazily so desktop PNG previews and --no-ip-button work
        # even without GPIO Zero installed.
        from gpiozero import Button

        self.pending = SimpleQueue()
        self.button = Button(pin, pull_up=True, bounce_time=0.08)
        self.button.when_pressed = self.on_press

    def on_press(self):
        self.pending.put(True)

    def consume_press(self):
        try:
            return self.pending.get_nowait()
        except Empty:
            return False

    def close(self):
        self.button.close()


class NetworkButton(IPButton):
    """Taster 3 emits either short on release or hold once after 3 seconds."""
    HOLD_SECONDS = 3.0

    def __init__(self, pin=22):
        from gpiozero import Button
        self.pending = SimpleQueue()
        self.lock = Lock()
        self.pressed_at = None
        self.hold_sent = False
        self.button = Button(pin, pull_up=True, bounce_time=0.08,
                             hold_time=self.HOLD_SECONDS, hold_repeat=False)
        self.button.when_pressed = self.on_press
        self.button.when_held = self.on_hold
        self.button.when_released = self.on_release

    def on_press(self):
        with self.lock:
            if self.pressed_at is None:
                self.pressed_at = time.monotonic()
                self.hold_sent = False

    def on_hold(self):
        with self.lock:
            if (self.pressed_at is not None and not self.hold_sent
                    and time.monotonic()-self.pressed_at >= self.HOLD_SECONDS - 0.1):
                self.hold_sent = True
                self.pending.put("hold")

    def on_release(self):
        with self.lock:
            if self.pressed_at is None:
                return
            if not self.hold_sent:
                # Handle a delayed hold callback or a release at the exact
                # threshold without accidentally showing the IP first.
                self.pending.put("hold" if time.monotonic()-self.pressed_at >= self.HOLD_SECONDS else "short")
            self.pressed_at = None
            self.hold_sent = False


def wlan_network(interface):
    r = subprocess.run(["ip", "-j", "-4", "address", "show", "dev", interface, "scope", "global"],
                       capture_output=True, text=True, check=True, timeout=2)
    for link in json.loads(r.stdout):
        for entry in link.get("addr_info", []):
            if entry.get("family") == "inet":
                iface = ipaddress.IPv4Interface(f"{entry['local']}/{entry['prefixlen']}")
                if not (iface.ip.is_loopback or iface.ip.is_link_local or iface.ip.is_unspecified):
                    return str(iface.ip), iface.network
    raise RuntimeError("Keine WLAN-IP; erst mit WLAN verbinden.")


def signal_level(output):
    """nmcli active access-point strength: 0=no link; 1/2/3=weak/medium/strong."""
    for line in output.splitlines():
        fields = line.split(":")
        if len(fields) == 2 and fields[0] == "*":
            try:
                value = int(fields[1])
            except ValueError:
                return 0
            return 1 if value < 40 else 2 if value < 70 else 3
    return 0


class NetworkStatus:
    """Probe in a single worker thread; never block the reminder loop."""
    def __init__(self, interface="wlan0"):
        from threading import Event, Thread
        self.interface = interface
        self.latest = (None, "unknown")
        self.stop = Event()
        self.thread = Thread(target=self.run, daemon=True, name="network-status")
        self.thread.start()

    def cmd(self, args, timeout=4):
        try:
            result = subprocess.run(args, capture_output=True, text=True, check=True,
                                    timeout=timeout)
            return result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None

    def run(self):
        import time
        next_internet = 0
        internet = "unknown"
        while not self.stop.is_set():
            output = self.cmd(["nmcli", "-t", "-f", "IN-USE,SIGNAL", "device", "wifi",
                               "list", "ifname", self.interface, "--rescan", "no"])
            level = None if output is None else signal_level(output)
            if level == 0:
                internet = "none"
                next_internet = 0
            elif time.monotonic() >= next_internet:
                value = self.cmd(["nmcli", "networking", "connectivity", "check"], timeout=6)
                internet = value if value in ("full", "limited", "portal", "none") else "unknown"
                next_internet = time.monotonic() + 30
            self.latest = (level, internet)
            self.stop.wait(5)

    def close(self):
        self.stop.set()
