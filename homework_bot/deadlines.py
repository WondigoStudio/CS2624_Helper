"""Deadline reminders at several steps before a task's due time.

Pure scheduling logic (no Telegram): which steps are due now for a deadline, in which words, and
what a chat wants. A step that would fall into the night is moved to the morning (unless the deadline is at night itself), and when several
steps come due together (after the night, or after the bot was down) only one message is sent.
"""

from datetime import timedelta

from .db import group_flag

STEPS = (1440, 720, 360, 180, 60)  # minutes before the deadline
STEP_LABELS = {1440: "За сутки", 720: "За 12 часов", 360: "За 6 часов", 180: "За 3 часа", 60: "За час"}
QUIET_FROM, QUIET_TO = 23, 7  # no reminders from 23:00 to 07:00 (Kazakhstan time)
MIN_LEAD_MINUTES = 30  # moving to the morning is allowed only if it still leaves this much before the deadline
GRACE_MINUTES = 45  # a step older than this is considered missed and is not announced late
MASTER = "deadlines"  # per-chat switch, the same flag the group /settings uses


def step_flag(step: int) -> str:
    return f"dl_{step}"


def parse_sent(raw) -> set:
    return {int(x) for x in str(raw or "").split(",") if x.strip().isdigit()}


def dump_sent(steps) -> str:
    return ",".join(str(s) for s in sorted(steps, reverse=True))


def _out_of_night(t):
    if t.hour >= QUIET_FROM:
        return (t + timedelta(days=1)).replace(hour=QUIET_TO, minute=0, second=0, microsecond=0)
    if t.hour < QUIET_TO:
        return t.replace(hour=QUIET_TO, minute=0, second=0, microsecond=0)
    return t


def send_time(due, step: int):
    """When the reminder `step` minutes before `due` goes out. A night step waits for the morning,
    unless the deadline itself is at night or early morning and the morning would be too late: then it
    goes out at its normal time."""
    at = due - timedelta(minutes=step)
    morning = _out_of_night(at)
    if morning != at and morning > due - timedelta(minutes=MIN_LEAD_MINUTES):
        return at
    return morning


def plan(due, now, sent):
    """(fresh, handled): steps to announce now, and every step that has come due (fresh or missed),
    which the caller stores so it is never looked at again."""
    if now > due:
        return [], []
    fresh, handled = [], []
    for step in STEPS:
        if step in sent:
            continue
        at = send_time(due, step)
        if at > now:
            continue
        handled.append(step)
        if now - at <= timedelta(minutes=GRACE_MINUTES):
            fresh.append(step)
    return fresh, handled


def left_text(minutes: float) -> str:
    if minutes < 50:
        return f"через {max(1, round(minutes))} мин"
    if minutes < 70:
        return "через час"
    hours = round(minutes / 60)
    return "через сутки" if 23 <= hours <= 25 else f"через {hours} ч"


def message(subject: str, title: str, due, minutes: float) -> str:
    icon = "📌" if minutes >= 720 else "⏰" if minutes >= 180 else "🚨"
    return f"{icon} Дедлайн {left_text(minutes)}\n[{subject}] {title}\n🕒 {due.strftime('%d.%m.%Y %H:%M')}"


def master_on(chat_id: int) -> bool:
    return group_flag(chat_id, MASTER, True)


def step_on(chat_id: int, step: int) -> bool:
    return group_flag(chat_id, step_flag(step), True)


def wants(chat_id: int, fresh) -> bool:
    """The chat has the reminders on and at least one of the due steps switched on."""
    return master_on(chat_id) and any(step_on(chat_id, s) for s in fresh)
