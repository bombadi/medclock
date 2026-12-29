"""Senior-friendly 320x240 MedClock visual prototype, using RGB565."""

from display_test import HEIGHT, WIDTH, MASKS, pygame

BG = (13, 22, 33)
TEXT = (245, 249, 252)
SECONDARY = (203, 217, 231)
ACCENT = (189, 246, 211)
ACCENT_TEXT = (15, 49, 31)
SECONDARY_BUTTON = (43, 62, 80)
WARNING = (255, 210, 105)
DAYS = ("MO", "DI", "MI", "DO", "FR", "SA", "SO")


class MedClockUI:
    def __init__(self):
        self.fonts = {}
        for size in (20, 23, 27, 31, 36, 40, 94):
            self.fonts[size] = pygame.font.Font(None, size)

    def text(self, surface, value, center, size, color=TEXT):
        font = self.fonts[size]
        rendered = font.render(value, True, color)
        # Keep long strings inside the display, including translated labels.
        if rendered.get_width() > WIDTH - 20:
            ratio = (WIDTH - 20) / rendered.get_width()
            rendered = pygame.transform.smoothscale(
                rendered, (WIDTH - 20, max(1, round(rendered.get_height() * ratio)))
            )
        surface.blit(rendered, rendered.get_rect(center=center))

    def button(self, surface, button, pressed):
        rect = pygame.Rect(button.rect)
        if button.primary:
            fill = (124, 203, 157) if pressed else ACCENT
            color = ACCENT_TEXT
        else:
            fill = (75, 99, 123) if pressed else SECONDARY_BUTTON
            color = TEXT
        pygame.draw.rect(surface, fill, rect, border_radius=9)
        if not button.primary:
            pygame.draw.rect(surface, (116, 145, 171), rect, 2, border_radius=9)
        self.text(surface, button.label, rect.center, 36, color)

    def draw(self, state, now, time_confirmed, pressed=None, ip_seconds=0, volume_feedback=False):
        surface = pygame.Surface((WIDTH, HEIGHT), 0, 16, MASKS)
        surface.fill(BG)

        if state.screen == "home":
            date = f"{DAYS[now.weekday()]}, {now:%d.%m.%Y}" if time_confirmed else "Zeit nicht bestätigt"
            self.text(surface, date, (160, 20), 31 if time_confirmed else 23,
                      SECONDARY if time_confirmed else WARNING)
            self.text(surface, now.strftime("%H:%M") if time_confirmed else "--:--",
                      (160, 76), 94)
            pygame.draw.line(surface, SECONDARY_BUTTON, (16, 116), (304, 116))
            if state.storage_error:
                self.text(surface, "Speicherfehler", (160, 138), 27, WARNING)
                self.text(surface, "Erinnerungen prüfen!", (160, 159), 23, WARNING)
            elif not time_confirmed:
                self.text(surface, "Erinnerungen", (160, 138), 27, WARNING)
                self.text(surface, "noch nicht aktiv", (160, 159), 23, WARNING)
            elif state.missed_today:
                self.text(surface, f"Heute verpasst: {state.missed_today}", (160, 138), 27, WARNING)
                self.text(surface, f"Nächste: {state.next_label}" if state.next_label else "Keine weitere eingerichtet",
                          (160, 159), 23, SECONDARY)
            elif volume_feedback:
                self.text(surface, "Lautstärke", (160, 138), 23)
                self.text(surface, f"{state.volume} %", (160, 160), 31, ACCENT)
            elif state.next_label:
                self.text(surface, "Nächste Erinnerung", (160, 138), 23)
                self.text(surface, state.next_label, (160, 160), 31, ACCENT)
            else:
                self.text(surface, "Keine Erinnerung", (160, 138), 27)
                self.text(surface, "eingerichtet", (160, 159), 23, SECONDARY)

        elif state.screen == "menu":
            self.text(surface, f"Lautstärke {state.volume} %" if volume_feedback else "Menü", (160, 23), 31 if volume_feedback else 40)

        elif state.screen == "alarm":
            header = f"Erinnerung {state.alarm.hhmm}"
            if state.storage_error:
                header = "Speicherfehler – erneut versuchen"
            elif state.audio_failed:
                header = f"{state.alarm.hhmm} – Tonfehler"
            elif volume_feedback:
                header = f"{state.alarm.hhmm} – Ton {state.volume}%"
            elif state.page_count() > 1:
                header += f"  ({state.alarm_page + 1}/{state.page_count()})"
            self.text(surface, header, (160, 15), 27, WARNING)
            names = state.visible_names()
            layouts = {
                1: ((64,), 36),
                2: ((49, 83), 31),
                3: ((37, 65, 93), 27),
                4: ((33, 53, 73, 93), 23),
            }
            positions, font_size = layouts.get(len(names), ((64,), 31))
            for name, y in zip(names, positions):
                self.text(surface, name, (160, y), font_size)

        elif state.screen == "test_alarm":
            self.text(surface, "TESTALARM", (160, 22), 27, WARNING)
            self.text(surface, "Medikamente", (160, 55), 40)
            self.text(surface, "Tonfehler – USB prüfen" if state.audio_failed else (f"Lautstärke {state.volume} %" if volume_feedback else "Nur ein Test"), (160, 86), 23, WARNING)

        elif state.screen == "result":
            self.text(surface, state.result, (160, 43), 36, ACCENT)
            self.text(surface, "Keine Einnahme", (160, 100), 27)
            self.text(surface, "gespeichert.", (160, 129), 27)

        elif state.screen == "ip":
            self.text(surface, "IP-Adresse", (160, 30), 40)
            if state.ip_address:
                self.text(surface, state.ip_address, (160, 105), 40, ACCENT)
                self.text(surface, "WLAN", (160, 143), 23, SECONDARY)
            else:
                self.text(surface, "Keine WLAN-IP", (160, 105), 36, WARNING)
                self.text(surface, "WLAN-Verbindung prüfen", (160, 143), 23, SECONDARY)
            self.text(surface, f"Zurück in {ip_seconds} s", (160, 186), 27)
            self.text(surface, "oder Taster erneut drücken", (160, 214), 20, SECONDARY)

        elif state.screen == "time_status":
            self.text(surface, "Zeitstatus", (160, 26), 40)
            if time_confirmed:
                self.text(surface, "Zeit bestätigt", (160, 77), 36, ACCENT)
                self.text(surface, "Seit Gerätestart", (160, 118), 27, SECONDARY)
            else:
                self.text(surface, "Zeit nicht bestätigt", (160, 77), 31, WARNING)
                self.text(surface, "WLAN und NTP", (160, 115), 27)
                self.text(surface, "prüfen.", (160, 141), 27)

        for button in state.buttons():
            self.button(surface, button, pressed == button.action)
        return surface
