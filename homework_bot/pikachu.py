"""Read-only feed for the desktop pet "Пикачу": the person's own timetable, unfinished tasks,
the academic calendar and the attendance margin.

Access is a personal key made with /pikachu (handlers/pikachu.py). The database keeps only the
key's SHA-256, so neither a backup nor the admin can use it. The feed changes nothing in the
bot: with a leaked key one can read this one person's timetable and the shared task list, no more.
"""

import hashlib
import html
import re
import secrets

from . import academic, attendance
from .config import SHARED_TASKS_ID, WEBAPP_URL
from .constants import SUBJECT_EMOJI, SUBJECT_NAME
from .db import find_pika_user, get_lessons, get_tasks, save_pika_key
from .utils import describe_room, is_task_overdue, lesson_end, now_kz, today_kz

PATH = "/api/pikachu"
VERSION = 1
_KEY_RE = re.compile(r"^pk_[A-Za-z0-9_-]{43}$")
_MAX_TASKS = 100
_MAX_DESCRIPTION = 600
_TAG_RE = re.compile(r"<[^>]+>")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def new_code(user_id: int) -> str:
    """A fresh key for this person (the previous one stops working), as one string to paste:
    the server's address and the key together."""
    key = "pk_" + secrets.token_urlsafe(32)
    save_pika_key(user_id, _hash(key))
    return f"{WEBAPP_URL}#{key}"


def user_by_header(header: str):
    """The user id for "Authorization: Bearer pk_…", or None."""
    key = (header or "").removeprefix("Bearer ").strip()
    # the format is checked first, so junk requests never reach the database
    return find_pika_user(_hash(key)) if _KEY_RE.match(key) else None


def _task(row) -> dict:
    text = row["description"] or ""
    if row["description_html"]:
        text = html.unescape(_TAG_RE.sub("", text))
    return {
        "id": row["id"],
        "subject": SUBJECT_NAME.get(row["subject"], row["subject"]),
        "emoji": SUBJECT_EMOJI.get(row["subject"], "📘"),
        "title": row["title"],
        "description": text[:_MAX_DESCRIPTION],
        "date": row["due_date"],
        "time": row["due_time"] or "",
        "overdue": is_task_overdue(row),
    }


def feed(user_id: int) -> dict:
    today = today_kz()
    tasks = [r for r in get_tasks(SHARED_TASKS_ID, only_undone=False, viewer_id=user_id) if not r["my_done"]]
    return {
        "v": VERSION,
        "at": now_kz().isoformat(timespec="seconds"),
        "lessons": [
            {
                "weekday": r["weekday"],
                "time": r["time"],
                "end": lesson_end(r["time"]),
                "subject": SUBJECT_NAME.get(r["subject"], r["subject"]),
                "emoji": SUBJECT_EMOJI.get(r["subject"], "📘"),
                "room": r["room"] or "",
                "room_info": describe_room(r["room"], short=True) or "",
            }
            for r in get_lessons(user_id)
        ],
        "tasks": [_task(r) for r in tasks[:_MAX_TASKS]],
        "periods": [
            {"start": p["start"].isoformat(), "end": p["end"].isoformat(), "kind": p["kind"], "title": p["title"]}
            for p in academic.PERIODS
        ],
        "holidays": {d.isoformat(): name for d, name in academic.HOLIDAYS.items()},
        "attendance": [
            {"subject": s["name"], "emoji": s["emoji"], "left": s["left"], "status": s["status"]}
            for s in attendance.report(user_id, today).get("subjects", [])
        ],
    }
