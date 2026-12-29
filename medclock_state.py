"""Pure navigation and hit targets for MedClock V0.1 (UI prototype)."""

from dataclasses import dataclass
from math import ceil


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

    def buttons(self):
        return BUTTONS[self.screen]

    def button_at(self, point):
        return next((b.action for b in self.buttons() if b.contains(point)), None)

    def activate(self, action):
        # Never dispatch actions that are not visible on the current screen.
        if not any(button.action == action for button in self.buttons()):
            return False
        if action in ("confirm", "snooze"):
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
