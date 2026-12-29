"""Pure navigation and hit targets for MedClock V0.1 (UI prototype)."""

from dataclasses import dataclass
from math import ceil
from medclock_tones import DEFAULT_TONE, DEFAULT_VOLUME, VOLUME_STEP


@dataclass(frozen=True)
class Button:
    action: str
    label: str
    rect: tuple
    primary: bool = False
    warning: bool = False
    subtitle: str = ""

    def contains(self, point):
        if point is None:
            return False
        x, y = point
        left, top, width, height = self.rect
        return left <= x < left + width and top <= y < top + height


BUTTONS = {
    "home": (Button("menu", "Menü", (12, 177, 296, 52), True),),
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

    def buttons(self):
        if self.screen == "home" and self.missed_today and not self.storage_error:
            subtitle = f"Nächste: {self.next_label}" if self.next_label else "Details anzeigen"
            return (Button("review_latest", f"Verpasst: {self.missed_today}", (12, 121, 296, 52),
                           warning=True, subtitle=subtitle),) + BUTTONS["home"]
        if self.screen == "history":
            buttons = []
            if self.history_index > 0:
                buttons.append(Button("history_prev", "Vorher", (12, 123, 144, 46)))
            if self.history_index + 1 < len(self.history_pages):
                buttons.append(Button("history_next", "Weiter", (164, 123, 144, 46), True))
            page = self.history_page()
            if page is not None and page.status == "missed" and page.occurrence_id:
                buttons.append(Button("history_back", "Zurück", (12, 177, 144, 52)))
                buttons.append(Button("review_selected", "Öffnen", (164, 177, 144, 52), True))
            else:
                buttons.append(Button("history_back", "Zurück", (12, 177, 296, 52), True))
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
            names = tuple(row["names"])
            for start in range(0, max(1, len(names)), 3):
                pages.append(HistoryPage(row["day"], row["hhmm"], row["status"], names[start:start + 3],
                                         row.get("id", 0), bool(row.get("confirmed_late", False))))
        self.history_pages = tuple(pages)
        self.history_index = 0
        self.history_error = error
        self.history_request = None

    def history_page(self):
        return self.history_pages[self.history_index] if self.history_pages else None

    def set_review(self, alarm):
        self.review_request = None
        if alarm is None or alarm.status != "missed":
            self.finish_review()
            return
        self.review_alarm = alarm
        self.review_page = 0
        self.volume_preview_until = 0
        self.screen = "missed_alarm"

    def finish_review(self):
        self.review_alarm = None
        self.review_request = None
        self.review_page = 0
        self.action_request = None
        self.screen = self.review_return
        if self.screen == "history":
            # Reload to display a possible late confirmation.
            self.history_request = self.history_mode

    def volume_changed(self, tone, volume, tick):
        self.alarm_tone, self.volume = tone, volume
        self.volume_until = tick + 3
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
                self.screen = "alarm"
                self.alarm_page = 0
                self.ip_until = 0
                self.action_request = None
                self.volume_preview_until = 0
                self.history_request = None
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

    def activate(self, action):
        # Never dispatch actions that are not visible on the current screen.
        if not any(button.action == action for button in self.buttons()):
            return False
        if action in ("review_latest", "review_selected"):
            self.review_return = self.screen
            self.review_request = 0 if action == "review_latest" else self.history_page().occurrence_id
        elif action == "review_next":
            self.review_page += 1
        elif action == "review_confirm":
            self.action_request = (self.review_alarm.id, "confirm_missed")
        elif action == "review_back":
            self.finish_review()
        elif action == "history_all":
            self.history_return = self.screen
            self.history_mode = "all"
            self.set_history(())
            self.history_request = self.history_mode
            self.screen = "history"
        elif action == "history_prev":
            self.history_index -= 1
        elif action == "history_next":
            self.history_index += 1
        elif action == "history_back":
            self.screen = self.history_return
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
        return True

    def toggle_ip(self, now, address=""):
        """Show IP for ten seconds or return immediately to the clock.

        Never interrupt an active alarm or its acknowledgement screen.
        """
        if self.screen == "ip":
            self.screen = "home"
            self.ip_until = 0.0
            return True
        if self.screen not in ("home", "menu", "time_status"):
            return False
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
