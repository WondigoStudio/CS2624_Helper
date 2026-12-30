"""Personal attendance tracker: missed lessons and latenesses against the 30% limit.

The number of classes comes from the person's own timetable laid over the teaching weeks of
the current trimester (holidays excluded). Some syllabi count the limit per attestation,
so "left" is the stricter of the trimester and the current attestation.
A lateness costs LATE_WEIGHT of a missed lesson, unless the syllabus sets its own rule
(`lates_per_absence`: that many latenesses make one absence). Marks come from the Mini App or from the
morning poll in the group; totals can also be corrected by hand.
"""

from datetime import date, timedelta

from . import academic
from .constants import SUBJECT_EMOJI, SUBJECT_NAME
from .db import (
    get_absences, get_adjustments, get_lessons, replace_poll_marks, save_adjustment,
)
from .gpa import attendance as limit_math
from .syllabi import SYLLABI


LATE_WEIGHT = 0.5  # one point of two

# the morning poll: its options, and what each one means for the voter's record
POLL_OPTIONS = ["Да", "Заболел(а)", "Опаздываю", "Нет"]
_POLL_MEANING = {0: None, 1: "absent", 2: "late", 3: "absent"}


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
    marks = [dict(m) for m in get_absences(user_id) if first.isoformat() <= m["date"] <= last.isoformat()]
    fixes = get_adjustments(user_id, first.isoformat())
    windows = _attestations(term)
    current = 0 if today <= windows[0][1] else 1

    subjects = []
    for code in dict.fromkeys(r["subject"] for r in lessons):
        weekdays = [r["weekday"] for r in lessons if r["subject"] == code]
        mine = [m for m in marks if m["subject"] == code]
        per = SYLLABI.get(code, {}).get("lates_per_absence")

        def count(a, b, parts):
            total = sum(weekdays.count(d.weekday()) for d in _days(a, b) if is_teaching_day(d))
            if not total:
                return None
            n = {}
            for kind in ("absent", "late"):
                marked = sum(m["kind"] == kind and a.isoformat() <= m["date"] <= b.isoformat() for m in mine)
                fixed = sum(f[kind] for f in fixes if f["subject"] == code and f["attestation"] in parts)
                n[kind] = max(0, marked + fixed)
            late_cost = n["late"] // per if per else n["late"] * LATE_WEIGHT
            used = min(total, n["absent"] + late_cost)
            return dict(limit_math(total, used), **n)

        whole = count(first, last, (0, 1))
        if not whole:
            continue
        halves = [count(a, b, (i,)) for i, (a, b) in enumerate(windows)]
        now = halves[current]
        left = min(whole["left"], now["left"]) if now else whole["left"]
        exceeded = any(x and x["left"] < 0 for x in [whole, *halves])
        subjects.append({
            "code": code,
            "name": SUBJECT_NAME.get(code, code),
            "emoji": SUBJECT_EMOJI.get(code, "📘"),
            "total": whole["total"],
            "allowed": whole["allowed"],          # the most one may miss in the whole trimester
            "used": whole["missed"],              # what is already spent (a lateness may count as a part)
            "limit_pct": whole["limit_pct"],
            "absent": whole["absent"],
            "late": whole["late"],
            "lates_per_absence": per,
            "left": max(left, 0),
            "attestation": current + 1,
            "status": "bad" if exceeded else "edge" if left <= 1 and whole["missed"] else "ok",
            "attestation_stricter": left < whole["left"],
        })
    return {"term": term["section"], "subjects": subjects, "marks": marks}


def set_totals(user_id: int, subject: str, absent: int, late: int, today: date) -> bool:
    """The person states how many absences and latenesses they really have this trimester.
    The difference from the marks is kept as a correction of the current attestation, so later
    marks still add up on top. False when the numbers do not fit the subject."""
    data = report(user_id, today)
    row = next((s for s in data.get("subjects", []) if s["code"] == subject), None)
    if not row or absent < 0 or late < 0 or absent + late > row["total"]:
        return False
    term = term_on(today)
    current = row["attestation"] - 1
    others = [f for f in get_adjustments(user_id, term["start"].isoformat())
              if f["subject"] == subject and f["attestation"] != current]
    delta = {}
    for kind, wanted in (("absent", absent), ("late", late)):
        marked = sum(m["subject"] == subject and m["kind"] == kind for m in data["marks"])
        delta[kind] = wanted - marked - sum(f[kind] for f in others)
    save_adjustment(user_id, term["start"].isoformat(), current, subject, delta["absent"], delta["late"])
    return True


def apply_poll_answer(user_id: int, day: date, option_ids: list):
    """A vote in the morning poll: «Нет» and «Заболел(а)» mark the whole day as missed,
    «Опаздываю» the first lesson as late, «Да» (or a retracted vote) removes the poll's marks.
    Marks made by hand are never touched."""
    if not is_teaching_day(day):
        return
    lessons = get_lessons(user_id, day.weekday())
    if not lessons:
        return
    meaning = _POLL_MEANING.get(option_ids[0]) if option_ids else None
    chosen = [] if meaning is None else lessons[:1] if meaning == "late" else lessons
    replace_poll_marks(user_id, day.isoformat(), [(r["time"], r["subject"]) for r in chosen], meaning)
