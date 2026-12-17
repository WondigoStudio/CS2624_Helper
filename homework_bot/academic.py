"""Academic calendar 2026-2027, 1st year, Astana IT University.

The one place with the dates: both calendars (/calendar and the Mini App) read them from
here. Next year only PERIODS and HOLIDAYS below need replacing.
"""

from datetime import date

from .db import _all_lessons, get_lessons

TITLE = "Учебный год 2026–2027 · 1 курс"

# (first day, last day, kind, title, section). Some periods sit inside others on purpose:
# mid/end-term controls inside theory, the report defense inside the internship,
# the optional summer term inside the summer break.
_RAW = [
    ("2026-08-24", "2026-08-29", "intro", "Ознакомительная неделя", "Перед началом"),
    ("2026-08-31", "2026-09-05", "intro", "Регистрация на дисциплины", "Перед началом"),

    ("2026-09-07", "2026-11-14", "study", "Теоретическое обучение", "Осенний триместр"),
    ("2026-10-05", "2026-10-10", "control", "Рубежный контроль 1", "Осенний триместр"),
    ("2026-11-09", "2026-11-14", "control", "Рубежный контроль 2", "Осенний триместр"),
    ("2026-11-16", "2026-11-28", "exam", "Сессия", "Осенний триместр"),
    ("2026-11-30", "2026-12-05", "break", "Каникулы", "Осенний триместр"),

    ("2026-12-07", "2027-02-13", "study", "Теоретическое обучение", "Зимний триместр"),
    ("2027-01-04", "2027-01-09", "control", "Рубежный контроль 1", "Зимний триместр"),
    ("2027-02-08", "2027-02-13", "control", "Рубежный контроль 2", "Зимний триместр"),
    ("2027-02-15", "2027-02-27", "exam", "Сессия", "Зимний триместр"),
    ("2027-03-01", "2027-03-13", "break", "Каникулы", "Зимний триместр"),

    ("2027-03-15", "2027-05-22", "study", "Теоретическое обучение", "Весенний триместр"),
    ("2027-04-12", "2027-04-17", "control", "Рубежный контроль 1", "Весенний триместр"),
    ("2027-05-17", "2027-05-22", "control", "Рубежный контроль 2", "Весенний триместр"),
    ("2027-05-24", "2027-06-05", "exam", "Сессия", "Весенний триместр"),
    ("2027-06-07", "2027-06-19", "practice", "Учебная практика", "Лето"),
    ("2027-06-18", "2027-06-19", "practice", "Защита отчёта по практике", "Лето"),
    ("2027-06-21", "2027-08-31", "break", "Летние каникулы", "Лето"),
    ("2027-07-05", "2027-08-14", "summer", "Летний семестр", "Лето"),
]

PERIODS = [
    {"start": date.fromisoformat(a), "end": date.fromisoformat(b), "kind": k, "title": t, "section": s}
    for a, b, k, t, s in _RAW
]

HOLIDAYS = {
    date.fromisoformat(d): name for d, name in [
        ("2026-10-25", "День Республики"),
        ("2026-12-16", "День Независимости"),
        ("2027-01-01", "Новый год"),
        ("2027-01-02", "Новый год"),
        ("2027-01-07", "Рождество"),
        ("2027-03-08", "Международный женский день"),
        ("2027-03-15", "День Конституции"),
        ("2027-03-21", "Наурыз мейрамы"),
        ("2027-03-22", "Наурыз мейрамы"),
        ("2027-03-23", "Наурыз мейрамы"),
        ("2027-05-01", "Праздник единства народа Казахстана"),
        ("2027-05-07", "День защитника Отечества"),
        ("2027-05-09", "День Победы"),
        ("2027-07-06", "День Столицы"),
    ]
}

# what a day is called when several periods cover it: the first kind wins
_PRIORITY = ("break", "exam", "control", "practice", "study", "intro", "summer")

MARKS = {"holiday": "🎉", "break": "🏖", "exam": "📝", "control": "⚡", "practice": "🛠"}
ICONS = dict(MARKS, study="📚", intro="👋", summer="☀️")


def off_weekdays(chat_id: int = None) -> set:
    """Weekly days off (0 = Monday). Sunday always; Saturday when the timetable has no
    Saturday classes. A chat without its own timetable is judged by everyone's."""
    own = get_lessons(chat_id) if chat_id is not None else []
    lessons = own or _all_lessons()
    return {6} if any(r["weekday"] == 5 for r in lessons) else {5, 6}


def periods_on(d: date) -> list:
    found = [p for p in PERIODS if p["start"] <= d <= p["end"]]
    return sorted(found, key=lambda p: _PRIORITY.index(p["kind"]))


def mark(d: date, off: set) -> str:
    """The emoji for a day cell, '' for an ordinary day."""
    if d in HOLIDAYS:
        return MARKS["holiday"]
    found = periods_on(d)
    if not found:
        return ""
    kind = found[0]["kind"]
    if kind != "break" and d.weekday() in off:
        return ""  # no exam or control mark on a day off
    return MARKS.get(kind, "")


def day_info(d: date, off: set) -> str:
    """A few short lines about a day (it must fit into Telegram's 200-character popup)."""
    lines = []
    if d in HOLIDAYS:
        lines.append(f"🎉 Праздник: {HOLIDAYS[d]}")
    found = periods_on(d)
    if d.weekday() in off and found and found[0]["kind"] != "break":
        lines.append("🔴 Выходной")
    elif found and d not in HOLIDAYS:
        top = found[0]
        line = f"{ICONS[top['kind']]} {top['title']}"
        study = next((p for p in found if p["kind"] == "study"), None)
        if study:
            line += f" · {(d - study['start']).days // 7 + 1}-я неделя"
        lines.append(line)
    elif d.weekday() in off and not found:
        lines.append("🔴 Выходной")
    if any(p["kind"] == "summer" for p in found):
        lines.append("☀️ Идёт летний семестр")
    return "\n".join(lines)


def no_classes(d: date) -> str:
    """Why there are no classes on `d` (a holiday or a break), '' on an ordinary day."""
    if d in HOLIDAYS:
        return f"Праздник: {HOLIDAYS[d]}"
    found = periods_on(d)
    return found[0]["title"] if found and found[0]["kind"] == "break" else ""


def _days_word(n: int) -> str:
    if 10 < n % 100 < 20:
        return "дней"
    return {1: "день", 2: "дня", 3: "дня", 4: "дня"}.get(n % 10, "дней")


def _next(today: date, kind: str):
    return min((p for p in PERIODS if p["kind"] == kind and p["start"] > today), key=lambda p: p["start"], default=None)


def countdown(today: date) -> list:
    """Lines like "⚡ До рубежного контроля 1: 18 дней (04.01)"."""
    lines = [f"{ICONS[p['kind']]} Сейчас: {p['title'].lower()}, до {p['end'].strftime('%d.%m')}"
             for p in periods_on(today) if p["kind"] in ("control", "exam", "break")]
    targets = []
    control = _next(today, "control")
    if control:
        targets.append((control["start"], "⚡", "рубежного контроля " + control["title"].split()[-1]))
    exam = _next(today, "exam")
    if exam:
        targets.append((exam["start"], "📝", "сессии"))
    holiday = min((d for d in HOLIDAYS if d > today), default=None)
    if holiday and (holiday - today).days <= 30:
        targets.append((holiday, "🎉", f"праздника «{HOLIDAYS[holiday]}»"))
    for start, icon, what in sorted(targets):
        n = (start - today).days
        lines.append(f"{icon} До {what}: {n} {_days_word(n)} ({start.strftime('%d.%m')})")
    return lines


def week_ahead(today: date) -> str:
    """A footer for the morning timetable during the week before a control or the exams."""
    for kind in ("control", "exam"):
        p = _next(today, kind)
        if p and (p["start"] - today).days <= 7:
            n = (p["start"] - today).days
            return f"{ICONS[kind]} Через {n} {_days_word(n)}: {p['title'].lower()} (с {p['start'].strftime('%d.%m')})"
    return ""


def _span(start: date, end: date) -> str:
    if start == end:
        return start.strftime("%d.%m")
    return f"{start.strftime('%d.%m')}–{end.strftime('%d.%m')}"


def month_summary(year: int, month: int) -> str:
    """Periods and holidays that touch this month, '' outside the academic year."""
    key = (year, month)
    lines = [
        f"{ICONS[p['kind']]} {_span(p['start'], p['end'])} {p['title']}"
        for p in PERIODS
        if (p["start"].year, p["start"].month) <= key <= (p["end"].year, p["end"].month)
    ]
    lines += [
        f"🎉 {d.strftime('%d.%m')} {name}"
        for d, name in sorted(HOLIDAYS.items()) if (d.year, d.month) == key
    ]
    return "\n".join(lines)


def year_overview() -> str:
    """The whole academic year, section by section."""
    out = [f"🎓 {TITLE}"]
    section = None
    for p in PERIODS:
        if p["section"] != section:
            section = p["section"]
            out.append(f"\n{section.upper()}")
        out.append(f"{ICONS[p['kind']]} {_span(p['start'], p['end'])} {p['title']}")
    out.append("\nПРАЗДНИКИ")
    out += [f"🎉 {d.strftime('%d.%m.%Y')} {name}" for d, name in sorted(HOLIDAYS.items())]
    return "\n".join(out)


def as_json(chat_id: int) -> dict:
    """What the Mini App needs to draw the same calendar."""
    return {
        "title": TITLE,
        "off_weekdays": sorted(off_weekdays(chat_id)),
        "periods": [dict(p, start=p["start"].isoformat(), end=p["end"].isoformat()) for p in PERIODS],
        "holidays": {d.isoformat(): name for d, name in HOLIDAYS.items()},
    }
