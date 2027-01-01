#!/usr/bin/env python3
"""MedClock V0.8 — on-device reminder and alarm prototype."""

import argparse
from datetime import datetime, date, timedelta
import os
from pathlib import Path
import select
import sqlite3
import subprocess
import time

from display_test import framebuffer_stride, frame_bytes, write_frame, pygame
from medclock_state import AppState, MENU_SCREENS
from medclock_network import IPButton, NetworkButton, local_ipv4, NetworkStatus
from medclock_wifi import WifiClient
from medclock_store import Store, data_dir, ZONE
from medclock_audio import AlarmAudio
from medclock_tones import VOLUME_STEP
from medclock_time import confirmed_this_boot, remember_confirmation
from medclock_watchdog import Watchdog
import signal
from medclock_ui import MedClockUI
from touch_test import find_touch_device, map_touch
from evdev import ecodes


class TimeConfirmation:
    """Asynchronous check for a successful time sync since startup.

    RTC or NTP confirmation is retained for the current OS boot.
    A full reboot requires a newly validated time source.
    """

    def __init__(self):
        self.confirmed = False
        self.process = None
        self.started = 0.0
        self.next_check = 0.0

    def poll(self):
        old = self.confirmed
        if self.confirmed:
            return False
        now = time.monotonic()
        if confirmed_this_boot():
            self.confirmed = True
        elif self.process is not None:
            if self.process.poll() is not None:
                stdout, _ = self.process.communicate()
                self.confirmed = self.process.returncode == 0 and stdout.strip() == "yes"
                self.process = None
            elif now - self.started > 2:
                self.close()
        elif now >= self.next_check:
            self.next_check = now + 10
            try:
                self.process = subprocess.Popen(
                    ["timedatectl", "show", "--property=NTPSynchronized", "--value"],
                    text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                self.started = now
            except OSError:
                self.process = None
        if self.confirmed and self.process is not None:
            self.close()
        if self.confirmed and not old:
            remember_confirmation()
        return self.confirmed != old

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.kill()
            self.process.communicate()
            self.process = None


class TouchController:
    """Dispatch a single action only when a tap is released on its target."""

    def __init__(self, device, state):
        self.device = device
        self.state = state
        self.ax = device.absinfo(ecodes.ABS_X)
        self.ay = device.absinfo(ecodes.ABS_Y)
        if self.ax is None or self.ay is None:
            raise RuntimeError("Touch device lacks ABS_X / ABS_Y")
        self.x, self.y = self.ax.value, self.ay.value
        self.down = self.was_down = False
        self.pressed = None
        self.dropped = False

    def read(self):
        changed = False
        try:
            for event in self.device.read():
                if event.type == ecodes.EV_SYN and event.code == ecodes.SYN_DROPPED:
                    self.dropped = True
                    self.pressed = None
                    changed = True
                    continue
                if self.dropped:
                    if event.type == ecodes.EV_SYN and event.code == ecodes.SYN_REPORT:
                        self.x = self.device.absinfo(ecodes.ABS_X).value
                        self.y = self.device.absinfo(ecodes.ABS_Y).value
                        self.down = self.was_down = ecodes.BTN_TOUCH in self.device.active_keys()
                        self.dropped = False
                    continue
                if event.type == ecodes.EV_ABS:
                    if event.code == ecodes.ABS_X:
                        self.x = event.value
                    elif event.code == ecodes.ABS_Y:
                        self.y = event.value
                elif event.type == ecodes.EV_KEY and event.code == ecodes.BTN_TOUCH:
                    self.down = bool(event.value)
                elif event.type == ecodes.EV_SYN and event.code == ecodes.SYN_REPORT:
                    point = map_touch(self.x, self.y, self.ax.min, self.ax.max,
                                      self.ay.min, self.ay.max)
                    target = self.state.button_at(point)
                    if self.down and not self.was_down:
                        self.pressed = target
                        if target is not None:
                            self.state.menu_activity(time.monotonic())
                        changed = True
                    elif self.down and self.was_down:
                        if self.pressed is not None and target != self.pressed:
                            self.pressed = None
                            changed = True
                    elif self.was_down and not self.down:
                        if self.pressed is not None and target == self.pressed:
                            self.state.activate(self.pressed)
                        self.pressed = None
                        changed = True
                    self.was_down = self.down
        except BlockingIOError:
            pass
        return changed


def previews(ui, directory):
    directory.mkdir(parents=True, exist_ok=True)
    for screen in ("home", "menu", "volume", "test_alarm", "result", "ip", "calendar", "history"):
        state = AppState(screen=screen, result="Test bestätigt", ip_address="192.0.2.10",
                         today="2026-12-29", wifi_level=3, internet="full")
        if screen == "calendar":
            state.open_calendar()
            state.set_calendar({"2026-12-28": "good", "2026-12-29": "late", "2026-12-30": "missed"})
        if screen == "history":
            state.selected_day = "2026-12-29"
            state.set_history([{"day": "2026-12-29", "hhmm": "08:00", "status": "missed", "names": ["Beispiel A", "Beispiel B"]}])
        surface = ui.draw(state, datetime.now(ZONE), True, ip_seconds=10 if screen == "ip" else 0)
        pygame.image.save(surface, str(directory / f"{screen}.png"))
    print(f"Preview PNGs saved to {directory}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="/dev/fb1")
    parser.add_argument("--input", help="Touch event device (auto-detected by default)")
    parser.add_argument("--ip-button", type=int, default=22, help="BCM GPIO of button 3 (short: IP, hold: WLAN recovery)")
    parser.add_argument("--no-ip-button", action="store_true", help="Disable physical IP and WLAN recovery button")
    parser.add_argument("--volume-up-button", type=int, default=27, help="BCM GPIO of button 1 (louder)")
    parser.add_argument("--volume-down-button", type=int, default=23, help="BCM GPIO of button 2 (quieter)")
    parser.add_argument("--no-volume-buttons", action="store_true", help="Disable physical volume buttons")
    parser.add_argument("--menu-button", "--setup-button", dest="menu_button", type=int, default=17,
                        help="BCM GPIO of button 4 (menu)")
    parser.add_argument("--no-menu-button", "--no-setup-button", dest="no_menu_button", action="store_true",
                        help="Use touchscreen menu fallback instead of physical button 4")
    parser.add_argument("--network-interface", default="wlan0", help="Network interface for the IP view")
    parser.add_argument("--audio-device", default="plughw:CARD=Device,DEV=0", help="ALSA playback device")
    parser.add_argument("--preview-dir", type=Path, help="Save UI PNGs instead of opening hardware")
    args = parser.parse_args()
    pins = ([] if args.no_ip_button else [args.ip_button]) + ([] if args.no_volume_buttons else [args.volume_up_button, args.volume_down_button])
    if not args.no_menu_button:
        pins.append(args.menu_button)
    if not args.preview_dir and len(set(pins)) != len(pins):
        parser.error("Alle Taster müssen unterschiedliche GPIOs verwenden.")
    if not args.preview_dir and os.geteuid() == 0:
        parser.error("Bitte als normaler Benutzer ohne sudo starten; GUI und Webinterface teilen dieselbe Datenbank.")

    # Graceful systemd shutdown (including cleanup of ALSA/GPIO).
    def terminate(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    watchdog = Watchdog()
    pygame.font.init()
    touch = None
    ip_button = None
    menu_button = None
    wifi_client = None
    volume_buttons = []
    audio = None
    store = None
    fd = None
    network_status = None
    clock = TimeConfirmation()
    try:
        ui = MedClockUI()
        if args.preview_dir:
            previews(ui, args.preview_dir)
            return

        touch = find_touch_device(args.input)
        stride = framebuffer_stride(args.device)
        fd = os.open(args.device, os.O_WRONLY)
        state = AppState()
        controller = TouchController(touch, state)
        wifi_client = WifiClient()
        next_wifi_status = 0.0
        if not args.no_menu_button:
            try:
                menu_button = IPButton(args.menu_button)
                print(f"Menü-Taster: BCM GPIO {args.menu_button}",flush=True)
            except Exception:
                print("WARNING: Menü-Taster nicht verfügbar; Touch-Menü als Ersatz.",flush=True)
        state.menu_button_available = menu_button is not None
        if not args.no_ip_button:
            try:
                ip_button = NetworkButton(args.ip_button)
                print(f"Netzwerk-Taster: BCM GPIO {args.ip_button} (IP / WLAN)",flush=True)
            except Exception as exc:
                # The clock and touch UI must still work if a GPIO is unavailable.
                print(f"WARNING: IP button unavailable: {exc}", flush=True)
        if not args.no_volume_buttons:
            for pin, delta in ((args.volume_up_button, VOLUME_STEP), (args.volume_down_button, -VOLUME_STEP)):
                try:
                    button = IPButton(pin)
                    volume_buttons.append((button, delta))
                    print(f"Lautstärke {delta:+}%: BCM GPIO {pin}", flush=True)
                except Exception as exc:
                    print(f"WARNING: Volume button GPIO {pin} unavailable: {exc}", flush=True)
        print(f"MedClock V0.8: {args.device}, {touch.name}")
        print("Experimental reminder prototype. Ctrl+C ends the program.")
        try:
            store = Store()
            audio = AlarmAudio(data_dir(), args.audio_device)
        except (OSError, sqlite3.Error) as exc:
            print(f"WARNING: Initialization failed: {exc}", flush=True)
            if store is None:
                state.storage_error = True
        next_scan = 0.0
        recovered = False
        acknowledgement_failed = False

        def change_volume(delta):
            if store is None:
                state.storage_error = True
                return
            try:
                tone, volume = store.adjust_volume(delta)
                tick = time.monotonic()
                state.volume_changed(tone, volume, tick)
                # Start the short feedback now, rather than waiting for
                # the scheduler scan or the next screen redraw.
                if audio is not None and state.screen not in ("alarm", "test_alarm"):
                    audio.poll(state.sound_key(tick), tone, volume)
                print(f"Lautstärke: {volume} %", flush=True)
            except (OSError, sqlite3.Error, ValueError) as exc:
                state.storage_error = True
                print(f"WARNING: Cannot save volume: {exc}", flush=True)

        previous = None
        ready = False
        last_status = None
        while True:
            clock.poll()
            tick = time.monotonic()
            if clock.confirmed:
                state.today = datetime.now(ZONE).date().isoformat()
            if network_status is not None:
                state.wifi_level, state.internet = network_status.latest
            if state.alarm is not None and state.alarm.day != state.today:
                state.set_alarm(None)
                controller.pressed = None
                next_scan = 0
            if state.review_alarm is not None and state.review_alarm.day != state.today:
                state.finish_review()
                controller.pressed = None
            if state.action_request and store is not None and clock.confirmed:
                alarm_id, action = state.action_request
                state.action_request = None
                try:
                    store.resolve(alarm_id, action, time.time())
                    if action == "confirm_missed":
                        state.finish_review()
                    else:
                        state.set_alarm(None)
                    state.storage_error = False
                    acknowledgement_failed = False
                except (OSError, sqlite3.Error, RuntimeError) as exc:
                    state.storage_error = True
                    acknowledgement_failed = True
                    print(f"WARNING: Cannot save acknowledgement: {exc}", flush=True)
                next_scan = 0
            for button, delta in volume_buttons:
                while button.consume_press():
                    change_volume(delta)
            if state.volume_request:
                delta, state.volume_request = state.volume_request, 0
                change_volume(delta)
            if state.review_request is not None:
                try:
                    if store is None:
                        raise RuntimeError("Speicher nicht verfügbar")
                    if state.review_request == 0:
                        review = store.missed_alarm(day=datetime.now(ZONE).date().isoformat())
                    else:
                        review = store.missed_alarm(day=state.today, alarm_id=state.review_request)
                    state.set_review(review)
                except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
                    state.finish_review()
                    state.storage_error = True
                    print(f"WARNING: Cannot open missed reminder: {exc}", flush=True)
                next_scan = 0
            if state.calendar_request is not None:
                try:
                    if store is None:
                        raise RuntimeError("Speicher nicht verfügbar")
                    start = date.fromisoformat(state.calendar_request)
                    state.set_calendar(store.calendar_summary(start, start + timedelta(days=6), time.time()))
                except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
                    state.set_calendar({}, error=True)
                    print(f"WARNING: Cannot read calendar: {exc}", flush=True)
            if state.history_request is not None:
                try:
                    if store is None:
                        raise RuntimeError("Speicher nicht verfügbar")
                    rows = store.day_details(state.selected_day, time.time())
                    state.set_history(rows)
                except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
                    state.set_history((), error=True)
                    print(f"WARNING: Cannot read history: {exc}", flush=True)
            if tick >= next_scan:
                next_scan = tick + 1
                if store is None:
                    try:
                        store = Store()
                    except (OSError, sqlite3.Error):
                        state.storage_error = True
                if audio is None and store is not None:
                    try:
                        audio = AlarmAudio(store.directory, args.audio_device)
                    except OSError:
                        pass
                audio_settings_ok = False
                if store is not None:
                    try:
                        state.alarm_tone, state.volume = store.audio_settings()
                        audio_settings_ok = True
                    except (OSError, sqlite3.Error) as exc:
                        state.storage_error = True
                        print(f"WARNING: Cannot read audio settings: {exc}", flush=True)
                if clock.confirmed and store is not None:
                    try:
                        wall = time.time()
                        if not recovered:
                            store.recover(wall)
                            recovered = True
                        alarm, state.next_label, state.missed_today = store.scan(wall)
                        if state.set_alarm(alarm):
                            controller.pressed = None
                        state.storage_error = acknowledgement_failed or not audio_settings_ok
                    except (OSError, sqlite3.Error, ValueError) as exc:
                        state.storage_error = True
                        print(f"WARNING: Reminder storage unavailable: {exc}", flush=True)
            if menu_button is not None:
                while menu_button.consume_press():
                    if state.toggle_menu(time.monotonic()):
                        controller.pressed=None
            if ip_button is not None:
                while True:
                    gesture=ip_button.consume_press()
                    if not gesture:
                        break
                    if gesture=="hold":
                        if state.open_wifi_dialog():
                            controller.pressed=None
                            next_wifi_status=0
                    elif gesture=="short":
                        address=local_ipv4(args.network_interface) if state.screen in MENU_SCREENS | {"home"} and state.alarm is None else ""
                        if state.toggle_ip(time.monotonic(),address):
                            controller.pressed=None
            if state.expire_menu(time.monotonic()):
                controller.pressed=None
            # WLAN work is performed by an optional, isolated broker and a
            # client worker thread. Never wait for scans or pairing here.
            while True:
                wifi_result=wifi_client.receive()
                if wifi_result is None:
                    break
                old_screen=state.screen
                state.screen=state.wifi.receive(state.screen,*wifi_result)
                if state.screen!=old_screen:
                    controller.pressed=None
            if state.close_wifi_when_connected():
                controller.pressed=None
            if state.wifi.pending is not None:
                job=state.wifi.pending
                if wifi_client.send(job["op"],**{k:v for k,v in job.items() if k!="op"}):
                    state.wifi.pending=None
                    job.clear()
                    next_wifi_status=tick+1
            elif state.screen.startswith("wifi_") and tick>=next_wifi_status:
                if wifi_client.send("status"):
                    next_wifi_status=tick+1
            sound_key = state.sound_key(time.monotonic())
            if audio is not None:
                audio.poll(sound_key, state.alarm_tone, state.volume)
                state.audio_failed = audio.failed if sound_key is not None else False
            else:
                state.audio_failed = sound_key is not None
            tick = time.monotonic()
            if state.expire_ip(tick):
                controller.pressed = None
            tick = time.monotonic()
            now = datetime.now(ZONE)
            ip_seconds = state.ip_seconds_left(tick)
            volume_feedback = tick < state.volume_until
            current = (state.screen, state.result, controller.pressed,
                       clock.confirmed, now.strftime("%Y-%m-%d %H:%M"),
                       state.ip_address, ip_seconds, state.alarm, state.alarm_page,
                       state.next_label, state.missed_today, state.audio_failed, state.storage_error, state.volume, volume_feedback, state.history_mode, state.history_index,
                       state.history_pages, state.history_error, state.review_alarm, state.review_page,
                       state.calendar_start, state.calendar_status, state.calendar_error, state.selected_day,
                       state.detail_group, state.detail_offset, state.wifi_level, state.internet, state.today, state.wifi.revision)
            if current != previous:
                surface = ui.draw(state, now, clock.confirmed, controller.pressed, ip_seconds, volume_feedback)
                write_frame(fd, frame_bytes(surface, stride))
                previous = current

            readable, _, _ = select.select([touch.fd], [], [], 0.1)
            if readable:
                controller.read()
            # A hung event loop, database access or framebuffer write cannot
            # be hidden by a watchdog thread.
            status = ("Speicherfehler" if state.storage_error else
                      "Warte auf gültige Uhrzeit" if not clock.confirmed else
                      "Tonfehler" if state.audio_failed else
                      "Erinnerungen aktiv" if recovered else "Initialisierung")
            if not ready:
                watchdog.ready(status)
                ready = True
                # NetworkManager may now start; avoid competing with the
                # first local frame and scheduler scan.
                network_status = NetworkStatus(args.network_interface)
            elif status != last_status:
                watchdog.status(status)
            last_status = status
            watchdog.healthy()
    except KeyboardInterrupt:
        print("\nMedClock stopped.")
    finally:
        clock.close()
        if network_status is not None:
            network_status.close()
        if audio is not None:
            audio.stop()
        if wifi_client is not None:
            wifi_client.close()
        if menu_button is not None:
            menu_button.close()
        if ip_button is not None:
            ip_button.close()
        for button, _delta in volume_buttons:
            button.close()
        if fd is not None:
            os.close(fd)
        if touch is not None:
            touch.close()
        pygame.font.quit()


if __name__ == "__main__":
    main()
