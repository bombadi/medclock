"""Pure navigation and hit targets for MedClock V0.1 (UI prototype)."""

from dataclasses import dataclass
from math import ceil
from medclock_tones import DEFAULT_TONE, DEFAULT_VOLUME


@dataclass(frozen=True)
class Button:
    action: str
    label: str
    rect: tuple
    primary: bool = False

    def contains(self, point):
        if point is None:
            return False
        x, y = point
        left, top, width, height = self.rect
        return left <= x < left + width and top <= y < top + height


BUTTONS = {
    "home": (Button("menu", "Menü", (12, 177, 296, 52), True),),
    "menu": (
        Button("test_alarm", "Testalarm", (12, 49, 296, 52), True),
        Button("time_status", "Zeitstatus", (12, 112, 296, 52)),
        Button("home", "Zur Uhr", (12, 175, 296, 54)),
    ),
    "test_alarm": (
        Button("confirm", "Eingenommen", (12, 112, 296, 53), True),
        Button("snooze", "Später", (12, 176, 296, 53)),
    ),
    "result": (Button("home", "Zur Uhr", (12, 177, 296, 52), True),),
    "time_status": (Button("menu", "Zurück", (12, 177, 296, 52), True),),
    "ip": (),
}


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

    def buttons(self):
        if self.screen == "alarm":
            if self.alarm_page + 1 < self.page_count():
                primary = Button("alarm_next", f"Weiter ({self.alarm_page + 2}/{self.page_count()})", (12, 112, 296, 53), True)
            else:
                primary = Button("alarm_confirm", "Eingenommen", (12, 112, 296, 53), True)
            return (primary, Button("alarm_snooze", "Später (5 Min.)", (12, 176, 296, 53)))
        return BUTTONS[self.screen]

    def page_count(self):
        return max(1, (len(self.alarm.names) + 3) // 4) if self.alarm else 1

    def visible_names(self):
        return self.alarm.names[self.alarm_page * 4:self.alarm_page * 4 + 4] if self.alarm else ()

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
        if action == "alarm_next":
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
