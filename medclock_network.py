"""Local network information and optional physical IP button."""

import ipaddress
import json
from queue import Empty, SimpleQueue
import subprocess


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
