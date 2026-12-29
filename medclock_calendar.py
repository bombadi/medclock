"""Calendar presentation for recorded reminder groups."""
from datetime import date, datetime, timedelta
import calendar

DAY_LABELS = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
STATUS_LABELS = {"confirmed": "Bestätigt", "late": "Zu spät", "missed": "Verpasst",
                 "pending": "Offen", "snoozed": "Verschoben", "planned": "Geplant",
                 "open": "Offen", "empty": "Keine Daten", "good": "Bestätigt"}


def event_status(row):
    return "late" if row["status"] == "confirmed" and row.get("confirmed_late") else row["status"]


def day_status(rows):
    statuses = {event_status(row) for row in rows}
    if "missed" in statuses:
        return "missed"
    if "late" in statuses:
        return "late"
    if statuses & {"pending", "snoozed", "planned"}:
        return "open"
    return "good" if statuses == {"confirmed"} else "empty"


def week_start(day):
    return day - timedelta(days=day.weekday())


def month_weeks(month):
    return calendar.Calendar(firstweekday=0).monthdatescalendar(month.year, month.month)


def shift_month(day, delta):
    index = day.year * 12 + day.month - 1 + delta
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def month_payload(store, today, now, month_arg="", day_arg=""):
    try:
        month = date.fromisoformat(month_arg + "-01") if month_arg else today.replace(day=1)
        if not 1901 <= month.year <= 2098:
            raise ValueError
    except ValueError:
        month = today.replace(day=1)
    try:
        selected = date.fromisoformat(day_arg) if day_arg else (today if today.replace(day=1) == month else month)
        if selected.replace(day=1) != month:
            selected = month
    except ValueError:
        selected = month
    weeks = month_weeks(month)
    statuses = store.calendar_summary(weeks[0][0], weeks[-1][-1], now)
    cells = [[dict(day=day.isoformat(), num=day.day, month=day.strftime("%Y-%m"),
                   status=statuses.get(day.isoformat(), "empty"), in_month=day.month == month.month,
                   selected=day == selected) for day in week] for week in weeks]
    rows = store.day_details(selected, now)
    for row in rows:
        row["display_status"] = event_status(row)
    return dict(weeks=cells, month=month.strftime("%Y-%m"), month_label=month.strftime("%m.%Y"),
                prev_month=shift_month(month,-1).strftime("%Y-%m"), next_month=shift_month(month,1).strftime("%Y-%m"),
                selected=selected.isoformat(), day_label=selected.strftime("%d.%m.%Y"),
                rows=rows, labels=STATUS_LABELS, weekdays=DAY_LABELS)
