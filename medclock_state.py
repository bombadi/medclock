"""Pure navigation and hit targets for MedClock V0.1 (UI prototype)."""

from dataclasses import dataclass, field
from math import ceil
import time
from datetime import date, timedelta
from medclock_calendar import DAY_LABELS, STATUS_LABELS, week_start
from medclock_tones import DEFAULT_TONE, DEFAULT_VOLUME, VOLUME_STEP
from medclock_wifi_ui import WifiFlow


@dataclass(frozen=True)
class Button:
    action: str
    label: str
    rect: tuple
    primary: bool = False
    warning: bool = False
    subtitle: str = ""
    status: str = ""

    def contains(self, point):
        if point is None:
            return False
        x, y = point
        left, top, width, height = self.rect
        return left <= x < left + width and top <= y < top + height


MENU_TIMEOUT = 10.0
MENU_SCREENS = frozenset(("menu", "volume", "test_alarm", "result", "time_status",
                          "calendar", "history", "group_detail"))
FALLBACK_MENU = Button("menu", "Menü", (12, 177, 296, 52), True)

BUTTONS = {
    "home": (),
    "menu": (
        Button("history_all", "Verlauf", (12, 49, 296, 52), True),
        Button("volume", "Ton & Lautstärke", (12, 112, 296, 52)),
        Button("home", "Zur Uhr", (12, 175, 296, 54)),
    ),
    "volume": (
        Button("volume_down", "Leiser −", (12, 67, 144, 49)),
        Button("volume_up", "Lauter +", (164, 67, 144, 49), True),
        Button("test_alarm", "Testalarm", (12, 123, 296, 49)),
        Button("menu", "Zurück", (12, 179, 296, 50)),
    ),
    "test_alarm": (
        Button("volume", "Testalarm beenden", (12, 168, 296, 61), True),
    ),
    "result": (Button("home", "Zur Uhr", (12, 177, 296, 52), True),),
    "time_status": (Button("menu", "Zurück", (12, 177, 296, 52), True),),
    "ip": (),
}


@dataclass(frozen=True)
class HistoryPage:
    day: str
    hhmm: str
    status: str
    names: tuple
    occurrence_id: int = 0
    confirmed_late: bool = False


@dataclass
class AppState:
    screen: str = "home"
    result: str = ""
    ip_address: str = ""
    ip_until: float = 0.0
    menu_until: float = 0.0
    menu_button_available: bool = True
    alarm: object = None
    alarm_page: int = 0
    action_request: object = None
    next_label: str = ""
    missed_today: int = 0
    storage_error: bool = False
    audio_failed: bool = False
    alarm_tone: str = DEFAULT_TONE
    volume: int = DEFAULT_VOLUME
    volume_until: float = 0.0
    volume_preview_until: float = 0.0
    volume_preview_id: int = 0
    volume_request: int = 0
    history_request: object = None
    history_mode: str = "all"
    history_return: str = "menu"
    history_pages: tuple = ()
    history_index: int = 0
    history_error: bool = False
    review_request: object = None
    review_alarm: object = None
    review_page: int = 0
    review_return: str = "home"
    today: str = ""
    calendar_start: str = ""
    calendar_request: object = None
    calendar_status: tuple = ()
    calendar_error: bool = False
    selected_day: str = ""
    detail_group: object = None
    detail_offset: int = 0
    wifi_level: object = None
    internet: str = "unknown"
    wifi: WifiFlow = field(default_factory=WifiFlow,repr=False)

    def buttons(self):
        if self.screen.startswith("wifi_"):
            return self.wifi.buttons(self.screen,Button)
        if self.screen == "home":
            buttons = () if self.menu_button_available else (FALLBACK_MENU,)
            if self.missed_today and not self.storage_error:
                subtitle = f"Nächste: {self.next_label}" if self.next_label else "Details anzeigen"
                rect = (12, 153, 296, 68) if self.menu_button_available else (12, 121, 296, 52)
                return (Button("review_latest", f"Verpasst: {self.missed_today}", rect,
                               warning=True, subtitle=subtitle),) + buttons
            return buttons
        if self.screen == "calendar":
            buttons = []
            if self.calendar_start:
                start = date.fromisoformat(self.calendar_start)
                statuses = dict(self.calendar_status)
                for index in range(7):
                    day = start + timedelta(days=index)
                    key = day.isoformat()
                    buttons.append(Button("calendar_day:" + key, DAY_LABELS[index],
                                          (12+(index%4)*75, 45+(index//4)*66, 71, 60),
                                          subtitle=day.strftime("%d.%m."),
                                          status=statuses.get(key, "empty")))
                buttons += [Button("calendar_prev", "<", (12, 181, 92, 48)),
                            Button("menu", "Zurück", (110, 181, 100, 48), True),
                            Button("calendar_next", ">", (216, 181, 92, 48))]
            else:
                buttons.append(Button("menu", "Zurück", (12, 177, 296, 52), True))
            return tuple(buttons)
        if self.screen == "history":
            buttons = []
            for index, page in enumerate(self.history_pages[self.history_index:self.history_index+2], self.history_index):
                status = "late" if page.confirmed_late else page.status
                color = "good" if status == "confirmed" else ("open" if status in ("pending","planned","snoozed") else status)
                buttons.append(Button("history_group:" + str(index), f"{page.hhmm} · {STATUS_LABELS.get(status,status)}",
                                      (12, 39+(index-self.history_index)*67, 296, 62),
                                      subtitle=", ".join(page.names), status=color))
            if self.history_index > 0:
                buttons.append(Button("history_prev", "<", (12, 177, 88, 52)))
            buttons.append(Button("history_back", "Kalender", (106, 177, 108, 52), True))
            if self.history_index+2 < len(self.history_pages):
                buttons.append(Button("history_next", ">", (220, 177, 88, 52)))
            return tuple(buttons)
        if self.screen == "group_detail":
            buttons = []
            if self.detail_offset > 0:
                buttons.append(Button("detail_prev", "<", (12, 123, 144, 46)))
            if self.detail_group and self.detail_offset+4 < len(self.detail_group.names):
                buttons.append(Button("detail_next", ">", (164, 123, 144, 46)))
            buttons.append(Button("detail_back", "Zurück", (12, 177, 296, 52), True))
            return tuple(buttons)
        if self.screen == "missed_alarm":
            if self.review_alarm is None:
                return ()
            if self.review_page + 1 < self.page_count():
                primary = Button("review_next", f"Weiter ({self.review_page + 2}/{self.page_count()})", (12, 112, 296, 53), True)
            else:
                primary = Button("review_confirm", "Eingenommen", (12, 112, 296, 53), True)
            return (primary, Button("review_back", "Zurück", (12, 176, 296, 53)))
        if self.screen == "alarm":
            if self.alarm_page + 1 < self.page_count():
                primary = Button("alarm_next", f"Weiter ({self.alarm_page + 2}/{self.page_count()})", (12, 112, 296, 53), True)
            else:
                primary = Button("alarm_confirm", "Eingenommen", (12, 112, 296, 53), True)
            return (primary, Button("alarm_snooze", "Später (5 Min.)", (12, 176, 296, 53)))
        return BUTTONS[self.screen]

    def set_history(self, rows, error=False):
        pages = []
        for row in rows:
            pages.append(HistoryPage(row["day"], row["hhmm"], row["status"], tuple(row["names"]),
                                     row.get("id", 0), bool(row.get("confirmed_late", False))))
        self.history_pages = tuple(pages)
        self.history_index = 0
        self.history_error = error
        self.history_request = None

    def history_page(self):
        return self.history_pages[self.history_index] if self.history_pages else None

    def open_calendar(self):
        self.screen = "calendar"
        if not self.today:
            self.calendar_start = ""
            return
        self.calendar_start = week_start(date.fromisoformat(self.today)).isoformat()
        self.calendar_request = self.calendar_start

    def set_calendar(self, statuses, error=False):
        self.calendar_status = tuple(sorted(statuses.items()))
        self.calendar_error = error
        self.calendar_request = None

    def set_review(self, alarm):
        self.review_request = None
        if alarm is None or alarm.status != "missed" or alarm.day != self.today:
            self.finish_review()
            return
        self.review_alarm = alarm
        self.review_page = 0
        self.volume_preview_until = 0
        self.screen = "missed_alarm"
        self.menu_until = 0.0

    def finish_review(self):
        self.review_alarm = None
        self.review_request = None
        self.review_page = 0
        self.action_request = None
        self.screen = self.review_return
        self.menu_activity(time.monotonic())
        if self.screen == "history":
            # Reload to display a possible late confirmation.
            self.history_request = self.history_mode

    def volume_changed(self, tone, volume, tick):
        self.alarm_tone, self.volume = tone, volume
        self.volume_until = tick + 3
        self.menu_activity(tick)
        # One short sample only. Actual reminder and test alarm have priority.
        if self.screen not in ("alarm", "test_alarm"):
            self.volume_preview_id += 1
            self.volume_preview_until = tick + 3

    def sound_key(self, tick):
        if self.screen == "alarm" and self.alarm:
            return self.alarm.id
        if self.screen == "test_alarm":
            return "test"
        if tick < self.volume_preview_until:
            return ("volume", self.volume_preview_id)
        return None

    def page_count(self):
        alarm = self.review_alarm if self.screen == "missed_alarm" else self.alarm
        return max(1, (len(alarm.names) + 3) // 4) if alarm else 1

    def visible_names(self):
        alarm, page = (self.review_alarm, self.review_page) if self.screen == "missed_alarm" else (self.alarm, self.alarm_page)
        return alarm.names[page * 4:page * 4 + 4] if alarm else ()

    def set_alarm(self, alarm):
        old_id = self.alarm.id if self.alarm else None
        new_id = alarm.id if alarm else None
        self.alarm = alarm
        if alarm is not None:
            if old_id != new_id or self.screen != "alarm":
                if self.screen.startswith("wifi_"):
                    self.wifi.cancel()
                self.screen = "alarm"
                self.alarm_page = 0
                self.ip_until = 0
                self.menu_until = 0.0
                self.action_request = None
                self.volume_preview_until = 0
                self.history_request = None
                self.calendar_request = None
                self.review_request = None
                self.review_alarm = None
                self.review_page = 0
                return True
        elif self.screen == "alarm":
            self.screen = "home"
            self.alarm_page = 0
            self.action_request = None
            return True
        return False

    def button_at(self, point):
        return next((b.action for b in self.buttons() if b.contains(point)), None)

    def activate(self, action, now=None):
        # Never dispatch actions that are not visible on the current screen.
        if not any(button.action == action for button in self.buttons()):
            return False
        if self.screen.startswith("wifi_"):
            self.screen = self.wifi.activate(self.screen,action)
            return True
        if action == "review_latest":
            self.review_return = self.screen
            self.review_request = 0
        elif action == "review_next":
            self.review_page += 1
        elif action == "review_confirm":
            self.action_request = (self.review_alarm.id, "confirm_missed")
        elif action == "review_back":
            self.finish_review()
        elif action == "history_all":
            self.open_calendar()
        elif action in ("calendar_prev", "calendar_next"):
            days = -7 if action == "calendar_prev" else 7
            self.calendar_start = (date.fromisoformat(self.calendar_start) + timedelta(days=days)).isoformat()
            self.calendar_request = self.calendar_start
        elif action.startswith("calendar_day:"):
            self.selected_day = action.split(":", 1)[1]
            self.history_mode = "day"
            self.history_return = "calendar"
            self.set_history(())
            self.history_request = "day"
            self.screen = "history"
        elif action.startswith("history_group:"):
            group = self.history_pages[int(action.split(":", 1)[1])]
            if group.status == "missed" and group.day == self.today and group.occurrence_id:
                self.review_return = "history"
                self.review_request = group.occurrence_id
            else:
                self.detail_group = group
                self.detail_offset = 0
                self.screen = "group_detail"
        elif action == "history_prev":
            self.history_index = max(0, self.history_index-2)
        elif action == "history_next":
            self.history_index += 2
        elif action == "history_back":
            self.screen = self.history_return
            self.calendar_request = self.calendar_start
        elif action == "detail_prev":
            self.detail_offset = max(0, self.detail_offset-4)
        elif action == "detail_next":
            self.detail_offset += 4
        elif action == "detail_back":
            self.screen = "history"
        elif action in ("volume_up", "volume_down"):
            self.volume_request += VOLUME_STEP if action == "volume_up" else -VOLUME_STEP
        elif action == "test_alarm":
            self.volume_preview_until = 0
            self.screen = "test_alarm"
        elif action == "alarm_next":
            self.alarm_page += 1
        elif action in ("alarm_confirm", "alarm_snooze"):
            self.action_request = (self.alarm.id, "confirm" if action == "alarm_confirm" else "snooze")
        elif action in ("confirm", "snooze"):
            self.result = "Test bestätigt" if action == "confirm" else "Test verschoben"
            # A visual demo only: no medication intake is recorded, and
            # nothing is scheduled for later.
            self.screen = "result"
        else:
            self.screen = action
        self.menu_activity(time.monotonic() if now is None else now)
        return True

    def menu_activity(self, now):
        """Only real interaction extends the timeout, not a redraw or DB read."""
        self.menu_until = now + MENU_TIMEOUT if self.screen in MENU_SCREENS and self.alarm is None else 0.0

    def leave_menu(self):
        self.screen = "home"
        self.menu_until = 0.0
        self.ip_until = 0.0
        self.calendar_request = None
        self.history_request = None
        self.review_request = None
        self.volume_preview_until = 0.0

    def toggle_menu(self, now):
        if self.alarm is not None or self.screen in ("alarm","missed_alarm") or self.screen.startswith("wifi_"):
            return False
        if self.screen in MENU_SCREENS:
            self.leave_menu()
            return True
        if self.screen in ("home", "ip"):
            self.ip_until = 0.0
            self.screen = "menu"
            self.menu_activity(now)
            return True
        return False

    def expire_menu(self, now):
        if self.screen in MENU_SCREENS and self.alarm is None and self.menu_until and now >= self.menu_until:
            self.leave_menu()
            return True
        return False

    def open_wifi_dialog(self):
        """Only start local recovery when WLAN is known to be disconnected."""
        if self.wifi_level != 0 or self.screen not in MENU_SCREENS | {"home","ip"} or self.alarm is not None:
            return False
        self.screen=self.wifi.begin()
        self.menu_until=0.0
        self.ip_until=0
        return True

    def close_wifi_when_connected(self):
        if self.wifi_level in (1,2,3) and self.screen.startswith("wifi_") and self.screen!="wifi_busy":
            self.wifi.cancel()
            self.screen="home"
            return True
        return False

    def toggle_ip(self, now, address=""):
        """Show IP for ten seconds or return immediately to the clock.

        Never interrupt an active alarm or its acknowledgement screen.
        """
        if self.screen == "ip":
            self.screen = "home"
            self.ip_until = 0.0
            return True
        if self.alarm is not None or self.screen not in MENU_SCREENS | {"home"}:
            return False
        self.menu_until = 0.0
        self.ip_address = address
        self.ip_until = now + 10.0
        self.screen = "ip"
        return True

    def expire_ip(self, now):
        if self.screen == "ip" and now >= self.ip_until:
            self.screen = "home"
            self.ip_until = 0.0
            return True
        return False

    def ip_seconds_left(self, now):
        return max(0, ceil(self.ip_until - now)) if self.screen == "ip" else 0
