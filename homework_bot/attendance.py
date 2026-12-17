"""Personal attendance tracker: lessons a person marked as missed, against the 30% limit.

The number of classes comes from the person's own timetable laid over the teaching weeks of
the current trimester (holidays excluded). Some syllabi count the limit per attestation,
so "left" is the stricter of the trimester and the current attestation.
"""

from datetime import date, timedelta

from . import academic
from .constants import SUBJECT_EMOJI, SUBJECT_NAME
from .db import get_absences, get_lessons
from .gpa import attendance as limit_math


def term_on(d: date):
    """The teaching period of the trimester that `d` belongs to (also during its exams and break)."""
    sections = [p["section"] for p in academic.periods_on(d)]
    return next((p for p in academic.PERIODS if p["kind"] == "study" and p["section"] in sections), None)


def is_teaching_day(d: date) -> bool:
    return d not in academic.HOLIDAYS and any(p["kind"] == "study" for p in academic.periods_on(d))


def _attestations(term: dict) -> list:
    """(first day, last day) of both attestations: the first one ends with mid-term control 1."""
    control = min((p for p in academic.PERIODS if p["kind"] == "control" and p["section"] == term["section"]),
                  key=lambda p: p["start"])
    return [(term["start"], control["end"]), (control["end"] + timedelta(days=1), term["end"])]


def _days(first: date, last: date):
    d = first
    while d <= last:
        yield d
        d += timedelta(days=1)


def report(user_id: int, today: date) -> dict:
    """{"term": name, "subjects": [...], "marks": [...]}, or {} between trimesters and in summer."""
    term = term_on(today)
    if not term:
        return {}
    lessons = get_lessons(user_id)
    first, last = term["start"], term["end"]
    marks = [m for m in get_absences(user_id) if first.isoformat() <= m["date"] <= last.isoformat()]
    windows = _attestations(term)
    current = 0 if today <= windows[0][1] else 1

    subjects = []
    for code in dict.fromkeys(r["subject"] for r in lessons):
        weekdays = [r["weekday"] for r in lessons if r["subject"] == code]
        missed_on = [date.fromisoformat(m["date"]) for m in marks if m["subject"] == code]

        def count(a, b):
            total = sum(weekdays.count(d.weekday()) for d in _days(a, b) if is_teaching_day(d))
            if not total:
                return None
            return limit_math(total, min(total, sum(a <= d <= b for d in missed_on)))

        whole = count(first, last)
        if not whole:
            continue
        parts = [count(a, b) for a, b in windows]
        now = parts[current]
        left = min(whole["left"], now["left"]) if now else whole["left"]
        exceeded = any(x and x["left"] < 0 for x in [whole, *parts])
        subjects.append({
            "code": code,
            "name": SUBJECT_NAME.get(code, code),
            "emoji": SUBJECT_EMOJI.get(code, "📘"),
            "total": whole["total"],
            "missed": whole["missed"],
            "left": max(left, 0),
            "attestation": current + 1,
            "status": "bad" if exceeded else "edge" if left <= 1 and whole["missed"] else "ok",
            "attestation_stricter": left < whole["left"],
        })
    return {"term": term["section"], "subjects": subjects, "marks": [dict(m) for m in marks]}
