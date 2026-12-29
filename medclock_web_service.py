#!/usr/bin/env python3
"""Keep the LAN-only web service available as WLAN addresses change."""
import argparse
import http.client
from pathlib import Path
import os
import signal
import subprocess
import sys
import time

from medclock_watchdog import Watchdog
from medclock_network import wlan_network


def connection_key(interface):
    try:
        return wlan_network(interface)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None


def healthy(address, port):
    conn = http.client.HTTPConnection(address, port, timeout=2)
    try:
        conn.request("GET", "/healthz")
        response = conn.getresponse()
        return response.status == 200 and response.read(16) == b"ok\n"
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def stop(child):
    if child is not None and child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", default="wlan0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535 or os.geteuid() == 0:
        parser.error("Als normaler Benutzer mit gültigem Port starten.")

    def terminate(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    watchdog = Watchdog()
    current = child = None
    failed_since = None
    watchdog.ready("Warte auf WLAN")
    try:
        while True:
            target = connection_key(args.interface)
            if target != current or (target is not None and child is None):
                stop(child)
                child = None
                current = target
                failed_since = None
                if target is None:
                    watchdog.status("Warte auf WLAN")
                else:
                    address, _network = target
                    watchdog.status(f"Starte Webserver auf {address}:{args.port}")
                    env = os.environ.copy()
                    for key in ("NOTIFY_SOCKET", "WATCHDOG_USEC", "WATCHDOG_PID"):
                        env.pop(key, None)
                    child = subprocess.Popen(
                        [sys.executable, "-u", str(Path(__file__).with_name("medclock_web.py")),
                         "--interface", args.interface, "--port", str(args.port)], env=env)
            if current is None:
                # Offline is an expected condition, not a crashed process.
                watchdog.healthy()
            elif child.poll() is not None:
                raise RuntimeError(f"Webserver beendet (Status {child.returncode})")
            elif healthy(current[0], args.port):
                watchdog.status(f"Webserver aktiv: {current[0]}:{args.port}")
                failed_since = None
                watchdog.healthy()
            else:
                if failed_since is None:
                    failed_since = time.monotonic()
                if time.monotonic() - failed_since >= 15:
                    raise RuntimeError("Webserver antwortet nicht")
            time.sleep(3)
    except KeyboardInterrupt:
        pass
    finally:
        stop(child)


if __name__ == "__main__":
    main()
