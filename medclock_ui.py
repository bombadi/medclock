"""Senior-friendly 320x240 MedClock visual prototype, using RGB565."""

from display_test import HEIGHT, WIDTH, MASKS, pygame
from datetime import date as CalendarDate, timedelta
import math
import textwrap
from medclock_calendar import STATUS_LABELS

BG = (13, 22, 33)
TEXT = (245, 249, 252)
SECONDARY = (203, 217, 231)
ACCENT = (189, 246, 211)
ACCENT_TEXT = (15, 49, 31)
SECONDARY_BUTTON = (43, 62, 80)
WARNING = (255, 210, 105)
CALENDAR_COLORS = {"good": (189,246,211), "late": (255,190,85), "missed": (247,124,124),
                   "open": (128,151,171), "empty": (43,62,80)}
DAYS = ("MO", "DI", "MI", "DO", "FR", "SA", "SO")


class MedClockUI:
    def __init__(self):
        self.fonts = {}
        for size in (20, 23, 27, 31, 36, 40, 94):
            self.fonts[size] = pygame.font.Font(None, size)

    def text(self, surface, value, center, size, color=TEXT, max_width=None):
        font = self.fonts[size]
        rendered = font.render(value, True, color)
        # Keep long strings inside the display, including translated labels.
        limit = max_width or WIDTH - 20
        if rendered.get_width() > limit:
            ratio = limit / rendered.get_width()
            rendered = pygame.transform.smoothscale(
                rendered, (limit, max(1, round(rendered.get_height() * ratio)))
            )
        surface.blit(rendered, rendered.get_rect(center=center))

    def button(self, surface, button, pressed):
        rect = pygame.Rect(button.rect)
        if button.status:
            fill = CALENDAR_COLORS.get(button.status, SECONDARY_BUTTON)
            color = TEXT if button.status == "empty" else (18,25,30)
            if pressed:
                fill = tuple(max(0, int(c*.82)) for c in fill)
        elif button.warning:
            fill = (235, 181, 74) if pressed else WARNING
            color = (46, 32, 7)
        elif button.primary:
            fill = (124, 203, 157) if pressed else ACCENT
            color = ACCENT_TEXT
        else:
            fill = (75, 99, 123) if pressed else SECONDARY_BUTTON
            color = TEXT
        pygame.draw.rect(surface, fill, rect, border_radius=9)
        if not button.primary and not button.warning:
            pygame.draw.rect(surface, (116, 145, 171), rect, 2, border_radius=9)
        if button.subtitle:
            self.text(surface, button.label, (rect.centerx, rect.y + 17), 27 if button.status else 31, color, rect.width - 10)
            # Day cards show compact dates; group rows can wrap within the card.
            if button.action.startswith("history_group:"):
                import textwrap
                lines = textwrap.wrap(button.subtitle, width=36, break_long_words=True)
                if len(lines) > 2:
                    lines = lines[:2]
                    lines[-1] = lines[-1][:33] + " …"
                for i, line in enumerate(lines):
                    self.text(surface, line, (rect.centerx, rect.y + 35 + 17*i), 20, color, rect.width - 10)
            else:
                self.text(surface, button.subtitle, (rect.centerx, rect.y + 40), 23, color, rect.width - 10)
        else:
            self.text(surface, button.label, rect.center, 36, color, rect.width - 12)

    def network_icons(self, surface, wifi_level, internet):
        dim = (92,112,130)
        active = ACCENT
        # Left edge: three signal arcs + dot. Right edge: globe.
        for index, radius in enumerate((5, 9, 13), 1):
            color = active if wifi_level is not None and wifi_level >= index else dim
            rect = pygame.Rect(18-radius, 25-radius, 2*radius, 2*radius)
            pygame.draw.arc(surface, color, rect, math.pi/4, 3*math.pi/4, 2)
        pygame.draw.circle(surface, active if wifi_level else dim, (18, 25), 2)
        if wifi_level == 0:
            pygame.draw.line(surface, (247,124,124), (6, 11), (30, 27), 2)
        color = ACCENT if internet == "full" else dim
        meridian = (105, 185, 255) if internet == "full" else dim
        pygame.draw.circle(surface, color, (301, 19), 10, 2)
        pygame.draw.ellipse(surface, meridian, pygame.Rect(296,9,10,20), 1)
        pygame.draw.line(surface, meridian, (291,19), (311,19), 1)

    def draw(self, state, now, time_confirmed, pressed=None, ip_seconds=0, volume_feedback=False):
        surface = pygame.Surface((WIDTH, HEIGHT), 0, 16, MASKS)
        surface.fill(BG)

        if state.screen == "home":
            date_label = f"{DAYS[now.weekday()]}, {now:%d.%m.%Y}" if time_confirmed else "Zeit nicht bestätigt"
            if volume_feedback:
                self.text(surface, "Tonfehler – USB prüfen" if state.audio_failed else f"Lautstärke: {state.volume} %",
                          (160, 20), 27 if state.audio_failed else 31, WARNING if state.audio_failed else ACCENT, 252)
            else:
                self.text(surface, date_label, (160, 20), 31 if time_confirmed else 23,
                          SECONDARY if time_confirmed else WARNING, 252)
            self.network_icons(surface, state.wifi_level, state.internet)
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
                # The warning is now a large touch button, drawn below.
                pass
            elif state.next_label:
                self.text(surface, "Nächste Erinnerung", (160, 138), 23)
                self.text(surface, state.next_label, (160, 160), 31, ACCENT)
            else:
                self.text(surface, "Keine Erinnerung", (160, 138), 27)
                self.text(surface, "eingerichtet", (160, 159), 23, SECONDARY)

        elif state.screen == "menu":
            self.text(surface, f"Lautstärke {state.volume} %" if volume_feedback else "Menü", (160, 19), 27 if volume_feedback else 36)

        elif state.screen == "volume":
            self.text(surface, "Tonfehler – USB prüfen" if state.audio_failed else "Lautstärke",
                      (160, 16), 23 if state.audio_failed else 27, WARNING if state.audio_failed else SECONDARY)
            self.text(surface, f"{state.volume} %", (160, 44), 40, ACCENT)

        elif state.screen == "calendar":
            if not state.calendar_start:
                self.text(surface, "Zeit nicht bestätigt", (160, 65), 31, WARNING)
            else:
                start = CalendarDate.fromisoformat(state.calendar_start)
                end = start + timedelta(days=6)
                self.text(surface, f"{start:%d.%m.} – {end:%d.%m.%Y}", (160, 20), 27)
                if state.calendar_error:
                    self.text(surface, "Daten nicht verfügbar", (160, 39), 20, WARNING)

        elif state.screen == "history":
            try:
                day = CalendarDate.fromisoformat(state.selected_day).strftime("%d.%m.%Y")
            except ValueError:
                day = "Tagesübersicht"
            self.text(surface, day, (160, 16), 31)
            if state.history_error:
                self.text(surface, "Verlauf nicht verfügbar", (160, 76), 27, WARNING)
            elif not state.history_pages:
                self.text(surface, "Keine Einträge", (160, 76), 31, SECONDARY)

        elif state.screen == "group_detail":
            group = state.detail_group
            if group is not None:
                status = "late" if group.confirmed_late else group.status
                self.text(surface, f"{group.hhmm} · {STATUS_LABELS.get(status,status)}", (160, 15), 27,
                          WARNING if status in ("missed","late") else ACCENT if status == "confirmed" else TEXT)
                names = group.names[state.detail_offset:state.detail_offset+4]
                for index, name in enumerate(names):
                    self.text(surface, name, (160, 43+22*index), 23)
        elif state.screen in ("alarm", "missed_alarm"):
            missed = state.screen == "missed_alarm"
            alarm = state.review_alarm if missed else state.alarm
            page = state.review_page if missed else state.alarm_page
            if missed:
                try:
                    day = CalendarDate.fromisoformat(alarm.day).strftime("%d.%m.")
                except ValueError:
                    day = alarm.day
                header = f"Verpasst {day} {alarm.hhmm}"
            else:
                header = f"Erinnerung {alarm.hhmm}"
            if state.storage_error:
                header = "Speicherfehler – erneut versuchen"
            elif state.audio_failed:
                header = f"{alarm.hhmm} – Tonfehler"
            elif volume_feedback:
                header = f"{alarm.hhmm} – Ton {state.volume}%"
            elif state.page_count() > 1:
                header += f"  ({page + 1}/{state.page_count()})"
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
            self.text(surface, "TESTALARM", (160, 30), 36, WARNING)
            self.text(surface, f"Lautstärke {state.volume} %", (160, 80), 31, ACCENT)
            self.text(surface, "Tonfehler – USB prüfen" if state.audio_failed else "Keine Einnahme gespeichert",
                      (160, 125), 23, WARNING if state.audio_failed else SECONDARY)

        elif state.screen == "result":
            self.text(surface, f"Lautstärke: {state.volume} %" if volume_feedback else state.result, (160, 43), 36, ACCENT)
            self.text(surface, "Keine Einnahme", (160, 100), 27)
            self.text(surface, "gespeichert.", (160, 129), 27)

        elif state.screen == "ip":
            self.text(surface, f"Lautstärke: {state.volume} %" if volume_feedback else "IP-Adresse", (160, 30), 31 if volume_feedback else 40)
            if state.ip_address:
                self.text(surface, state.ip_address, (160, 105), 40, ACCENT)
                self.text(surface, "WLAN", (160, 143), 23, SECONDARY)
            else:
                self.text(surface, "Keine WLAN-IP", (160, 105), 36, WARNING)
                self.text(surface, "WLAN-Verbindung prüfen", (160, 143), 23, SECONDARY)
            self.text(surface, f"Zurück in {ip_seconds} s", (160, 186), 27)
            self.text(surface, "oder Taster erneut drücken", (160, 214), 20, SECONDARY)

        elif state.screen.startswith("wifi_"):
            flow=state.wifi
            screen=state.screen
            if screen=="wifi_confirm":
                self.text(surface,"WLAN einrichten?",(160,24),36)
                self.text(surface,"5 Minuten freigeben",(160,62),27,SECONDARY)
                self.text(surface,"auch im lokalen Webinterface",(160,88),23,SECONDARY)
            elif screen=="wifi_menu":
                self.text(surface,"WLAN einrichten",(160,19),36)
                seconds=flow.data.get("remaining",0)
                self.text(surface,f"Web-Freigabe: {seconds//60}:{seconds%60:02d}",(160,165),20,SECONDARY)
            elif screen in ("wifi_list","wifi_saved"):
                self.text(surface,"WLAN auswählen" if screen=="wifi_list" else "Gespeicherte WLANs",(160,17),31)
                if not flow.rows(screen):
                    self.text(surface,"Keine Netzwerke gefunden",(160,90),27,SECONDARY)
                    if flow.data.get("busy"):
                        self.text(surface,"Wird aktualisiert …",(160,120),23,SECONDARY)
            elif screen in ("wifi_choose","wifi_profile"):
                self.text(surface,flow.selected.get("ssid","WLAN"),(160,25),36,ACCENT)
                self.text(surface,"Verbindung einrichten" if screen=="wifi_choose" else "Gespeichertes WLAN",
                          (160,54),23,SECONDARY)
                if screen=="wifi_profile":
                    self.text(surface,"Bereits verbunden" if flow.selected.get("active") else "Beim Wechsel ändert sich ggf. die IP.",
                              (160,83),23,SECONDARY)
            elif screen=="wifi_wps_confirm":
                self.text(surface,"WPS-Pairing",(160,22),36)
                self.text(surface,"WPS-Taster am Router drücken.",(160,58),27,SECONDARY)
                self.text(surface,"Dann hier starten.",(160,86),27,SECONDARY)
            elif screen=="wifi_password":
                self.text(surface,flow.message if flow.error else flow.display_password() or "Passwort",(154,17),27,WARNING if flow.error else ACCENT,211)
            elif screen=="wifi_busy":
                self.text(surface,"Bitte warten",(160,34),40,ACCENT)
                text="WPS kann bis zu 100 Sekunden dauern." if flow.wait_op=="wps" else "WLAN wird bearbeitet."
                for i,line in enumerate(textwrap.wrap(text,34)):
                    self.text(surface,line,(160,85+25*i),27,SECONDARY)
                self.text(surface,"Erinnerungen bleiben aktiv.",(160,149),23,SECONDARY)
            elif screen=="wifi_result":
                self.text(surface,"WLAN-Status",(160,18),31,WARNING if flow.error else ACCENT)
                for i,line in enumerate(textwrap.wrap(flow.message or "Vorgang abgeschlossen.",35)[:3]):
                    self.text(surface,line,(160,42+23*i),23,WARNING if flow.error else TEXT)

        elif state.screen == "time_status":
            self.text(surface, f"Lautstärke: {state.volume} %" if volume_feedback else "Zeitstatus", (160, 26), 31 if volume_feedback else 40)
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
