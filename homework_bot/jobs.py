"""Background jobs run on the PTB JobQueue: the adaptive morning
schedule/task reminders, per-lesson heads-up pings, and the morning poll."""

import asyncio
import html
import sqlite3
from datetime import datetime, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from . import academic, attendance, audience, deadlines, vacation
from .config import DATABASE_URL_BACKUP2, DATABASE_URL_BACKUP3, SHARED_TASKS_ID, logger
from .constants import SUBJECT_NAME, WEEKDAY_NAMES_FULL_RU
from .handlers.deadlines import reminder_keyboard
from .handlers.weather import morning_weather_text
from .lms_sync import sync_all_feeds
from .lms_edx import sync_all_edx
from .db import (
    save_attendance_poll,
    all_chat_ids,
    chats_with_flag_off,
    bump_reminder_nag,
    db,
    get_all_enabled_reminders,
    done_users_for,
    first_lesson_times,
    get_chat_thread,
    lessons_starting_at,
    get_lessons,
    get_reminders_awaiting_confirmation,
    get_room_photo,
    get_tasks,
    init_db,
    list_known_users,
    list_edx_cookies,
    list_lms_feeds,
    set_edx_cookie_result,
    set_lms_feed_result,
    mark_reminder_fired,
    mark_task_deadline_steps,
    mirror_active_db_to,
    pending_deadline_tasks,
    users_who_finished,
    viewer_for_chat,
)
from .formatting import format_lessons_block, format_task_line
from .states import LESSON_REMINDER_MINUTES
from .utils import (
    continues_previous,
    describe_room,
    room_base,
    room_caption,
    DEFAULT_SCHEDULE_TIME,
    DEFAULT_TASKS_TIME,
    SCHEDULE_OFFSET_MINUTES,
    TASKS_OFFSET_MINUTES,
    _chunk_text,
    _time_minus_minutes,
    now_kz,
    task_due_datetime,
    today_kz,
)


def _topic(chat_id: int) -> dict:
    """send_* kwargs that route a message to the group's chosen topic."""
    try:
        thread = get_chat_thread(chat_id)
    except Exception:
        thread = None
    return {"message_thread_id": thread} if thread else {}


async def send_morning_poll_job(context: ContextTypes.DEFAULT_TYPE):
    if vacation.silent() or academic.no_classes(today_kz()):  # vacation mode, holiday or break
        return
    # 1. Сначала подготавливаем данные из базы
    conn = db()
    conn.row_factory = sqlite3.Row
    chat_ids = []
    group_members_map = {}

    try:
        # Выбираем только те чаты, где утренний опрос включен (enabled = 1)
        rows = conn.execute(
            "SELECT chat_id FROM report_chats WHERE enabled = 1"
        ).fetchall()
        chat_ids = [r["chat_id"] for r in rows]

        # Лог для проверки
        logger.info(
            f"[POLL_DEBUG] Найдено чатов в report_chats: {len(chat_ids)} -> {chat_ids}"
        )

        if not chat_ids:
            logger.warning(
                "[POLL_DEBUG] Список chat_ids пуст! Вызовите /setreport в группе."
            )
            return

        # Для каждого чата забираем сохраненных участников
        for cid in chat_ids:
            members = conn.execute(
                "SELECT user_id, first_name FROM group_members WHERE chat_id = ?",
                (cid,),
            ).fetchall()
            group_members_map[cid] = members

    except Exception as e:
        logger.error(
            f"Ошибка чтения из БД в send_morning_poll_job: {e}", exc_info=True
        )
        return
    finally:
        conn.close()

    # 2. Выполняем асинхронную отправку сообщений без открытых транзакций БД
    options = attendance.POLL_OPTIONS

    for chat_id in chat_ids:
        try:
            # Отправка опроса
            poll_msg = await context.bot.send_poll(
                chat_id=chat_id,
                **_topic(chat_id),
                question="Кто идет в университет?",
                options=options,
                is_anonymous=False,
            )
            save_attendance_poll(poll_msg.poll.id, today_kz().isoformat())

            # Закрепление опроса
            try:
                await context.bot.pin_chat_message(
                    chat_id=chat_id,
                    message_id=poll_msg.message_id,
                    disable_notification=True,
                )
            except Exception as pin_err:
                logger.warning(f"Не удалось закрепить сообщение в {chat_id}: {pin_err}")

            # Формирование созыва
            users_to_tag = {}

            # Получаем админов из Telegram API
            try:
                admins = await context.bot.get_chat_administrators(chat_id)
                for a in admins:
                    if not a.user.is_bot:
                        users_to_tag[a.user.id] = a.user.first_name or "Участник"
            except Exception:
                pass

            # Добавляем участников из словаря (который мы заранее прочитали из БД)
            for m in group_members_map.get(chat_id, []):
                users_to_tag[m["user_id"]] = m["first_name"] or "Участник"

            # Отправка тэгов
            if users_to_tag:
                mentions = [
                    f'<a href="tg://user?id={uid}">{html.escape(name)}</a>'
                    for uid, name in users_to_tag.items()
                ]
                call_text = ("📢 <b>Пройдите утренний опрос:</b>\n" + " ".join(mentions)
                             + "\n\n<i>«Нет», «Заболел(а)» и «Опаздываю» попадут в ваш учёт пропусков. Поправить можно в /app.</i>")
                await context.bot.send_message(chat_id=chat_id, **_topic(chat_id), text=call_text, parse_mode=ParseMode.HTML)

        except Exception as e:
            logger.error(f"Ошибка отправки опроса в {chat_id}: {e}")


def _adaptive_target_time(first_lesson, chat_id: int, chat_type, offset_minutes: int, default_time: str) -> str:
    """For a private chat with lessons today, the target send time is
    offset_minutes before their first lesson (first_lesson = its earliest
    time today, or None). Everyone else (groups, a private chat with no
    lessons today / unknown chat_type from before this feature existed)
    falls back to the same fixed time used for everyone previously."""
    is_private = chat_type == "private" or (chat_type is None and chat_id > 0)
    if is_private and first_lesson:
        return _time_minus_minutes(first_lesson, offset_minutes)
    return default_time


def _chats_due_now(offset_minutes: int, default_time: str, flag: str = None, kinds=()):
    """Blocking (DB). Chats whose personal send time is this minute — a single
    pass over the data for all chats instead of a query per chat. `kinds`: the
    kinds of message this run may send; a chat must be allowed at least one."""
    now = now_kz()
    now_str = now.strftime("%H:%M")
    firsts = first_lesson_times(now.weekday())
    muted = chats_with_flag_off(flag) if flag else set()
    return [
        row["chat_id"]
        for row in list_known_users()
        if row["chat_id"] not in muted
        and (any(audience.allowed(row["chat_id"], k) for k in kinds) if kinds else audience.allowed(row["chat_id"]))
        and _adaptive_target_time(firsts.get(row["chat_id"]), row["chat_id"], row["chat_type"],
                                  offset_minutes, default_time) == now_str
    ]


async def check_adaptive_schedule(context: ContextTypes.DEFAULT_TYPE):
    """Runs every minute: sends each chat's morning timetable (+ room
    photos) once, at the moment that matches its target send time — fixed
    07:30 for groups, or SCHEDULE_OFFSET_MINUTES before that person's first
    lesson today for a private chat with a schedule."""
    if vacation.silent():  # vacation mode: the bot stays quiet
        return
    weekday = now_kz().weekday()
    day_off = academic.no_classes(today_kz())  # holiday or break: no timetable, the weather still goes out
    due = await asyncio.to_thread(_chats_due_now, SCHEDULE_OFFSET_MINUTES, DEFAULT_SCHEDULE_TIME, None, ("schedule", "weather"))
    no_schedule = await asyncio.to_thread(chats_with_flag_off, "schedule")
    for chat_id in due:
        try:
            if not day_off and chat_id not in no_schedule and audience.allowed(chat_id, "schedule"):
                await send_morning_schedule_for_chat(context.bot, chat_id, weekday)
        except Exception as e:
            logger.warning("Could not send morning schedule to chat %s: %s", chat_id, e)
        try:
            no_weather = chat_id in await asyncio.to_thread(chats_with_flag_off, "weather") or not audience.allowed(chat_id, "weather")
            weather = await morning_weather_text() if weekday != 6 and not no_weather else None  # в воскресенье без погоды
            if weather:
                await context.bot.send_message(chat_id=chat_id, **_topic(chat_id), text=weather, parse_mode=ParseMode.HTML)
        except Exception as e:
            logger.warning("Could not send morning weather to chat %s: %s", chat_id, e)


def _task_reminder_texts(due_chat_ids, today_iso: str, tomorrow_iso: str) -> dict:
    """Blocking (DB). {chat_id: reminder text} for the chats that have something
    to be reminded about — tasks and everyone's personal "done" marks are
    loaded once for all chats."""
    rows = get_tasks(SHARED_TASKS_ID, only_undone=False, start=today_iso, end=tomorrow_iso)
    rows = [r for r in rows if not r["my_done"]]  # not finished globally (legacy flag)
    if not rows:
        return {}
    done_by = done_users_for([r["id"] for r in rows])
    out = {}
    for chat_id in due_chat_ids:
        viewer = viewer_for_chat(chat_id)  # a person for private chats, None for groups
        mine = [r for r in rows if viewer is None or viewer not in done_by.get(r["id"], ())]
        if mine:
            out[chat_id] = "🔔 Напоминание (общий список заданий):\n" + "\n".join(format_task_line(r) for r in mine)
    return out


async def check_adaptive_tasks(context: ContextTypes.DEFAULT_TYPE):
    """Runs every minute: sends the shared homework reminder to each chat
    once, at the moment that matches its target send time — fixed 08:00 for
    groups, or TASKS_OFFSET_MINUTES before that person's first lesson today
    for a private chat with a schedule."""
    if vacation.silent():  # vacation mode: the bot stays quiet
        return
    due = await asyncio.to_thread(_chats_due_now, TASKS_OFFSET_MINUTES, DEFAULT_TASKS_TIME, "tasks", ("tasks",))
    if not due:
        return
    today_iso = today_kz().isoformat()
    tomorrow_iso = (today_kz() + timedelta(days=1)).isoformat()
    texts = await asyncio.to_thread(_task_reminder_texts, due, today_iso, tomorrow_iso)
    for chat_id, chat_text in texts.items():
        try:
            for chunk in _chunk_text(chat_text):
                await context.bot.send_message(chat_id=chat_id, **_topic(chat_id), text=chunk)
        except Exception as e:
            logger.warning("Could not message chat %s: %s", chat_id, e)


async def send_morning_schedule_for_chat(bot, chat_id: int, weekday: int = None) -> bool:
    if weekday is None:
        weekday = now_kz().weekday()

    rows = get_lessons(chat_id, weekday)
    if not rows:
        return False

    heading = f"🌅 Расписание на {WEEKDAY_NAMES_FULL_RU[weekday].lower()}"
    text = format_lessons_block(rows, heading)
    soon = academic.week_ahead(today_kz())
    if soon:
        text += f"\n\n{soon}"
    await bot.send_message(chat_id=chat_id, **_topic(chat_id), text=text, parse_mode=ParseMode.HTML)

    seen_rooms = []
    for r in rows:
        base = room_base(r["room"])  # lecture and practice in one room -> one photo
        if base not in seen_rooms:
            seen_rooms.append(base)

    for room in seen_rooms:
        photo = get_room_photo(chat_id, room)
        if not photo:
            continue
        file_id, kind = photo
        caption = room_caption(room)
        if kind == "document":
            await bot.send_document(chat_id=chat_id, **_topic(chat_id), document=file_id, caption=caption)
        else:
            await bot.send_photo(chat_id=chat_id, **_topic(chat_id), photo=file_id, caption=caption)

    return True


REMINDER_NAG_MINUTES = 5


def _reminder_fire_keyboard(reminder_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Подтверждаю", callback_data=f"remconfirm:{reminder_id}"),
        InlineKeyboardButton("⏱ Отложить на 10 мин", callback_data=f"remsnooze:{reminder_id}"),
    ]])


async def check_reminders(context: ContextTypes.DEFAULT_TYPE):
    """Runs every minute, two passes:

    1. Fires any personal reminder (/remind) that's due — a one-time
       reminder on/after its date+time, a daily one from its time onward
       today, a weekly one from its time onward on its weekday — each at
       most once per calendar day, tracked via last_sent_date. The message
       asks for confirmation instead of just informing, and starts the nag
       cycle (see mark_reminder_fired).

       Uses "is it due yet" (<=) rather than "does it match this exact
       minute" (==) on purpose: a free-tier host can spin the bot down
       between requests, or a scheduler misfire can skip a single run (both
       observed in production), so the one exact minute a reminder was due
       can pass while nothing checks it. With <=, the first check that does
       run still catches it and sends it late, instead of silently skipping
       it forever.

    2. Re-sends (nags) any reminder still awaiting confirmation whose last
       nag was REMINDER_NAG_MINUTES or more ago — whether the person
       actively said "not yet" or just never answered, the bot keeps
       reminding every 5 minutes either way, until "✅ Подтверждаю" is
       tapped (or the reminder is snoozed/deleted)."""
    if vacation.silent(personal=True):  # vacation mode (only if the admin also silenced personal reminders)
        return
    now = now_kz()
    now_str = now.strftime("%H:%M")
    today_iso = now.date().isoformat()
    weekday = now.weekday()
    now_iso = now.isoformat()

    for row in await asyncio.to_thread(get_all_enabled_reminders):
        if row["repeat"] == "once":
            should_send = (
                bool(row["remind_date"]) and not row["last_sent_date"]
                and (
                    row["remind_date"] < today_iso
                    or (row["remind_date"] == today_iso and row["time"] <= now_str)
                )
            )
        elif row["repeat"] == "daily":
            should_send = row["time"] <= now_str and row["last_sent_date"] != today_iso
        elif row["repeat"] == "weekly":
            should_send = (
                row["weekday"] == weekday
                and row["time"] <= now_str
                and row["last_sent_date"] != today_iso
            )
        else:
            should_send = False
        if not should_send:
            continue

        try:
            await context.bot.send_message(
                chat_id=row["chat_id"],
                text=f"🔔 Напоминание: {row['text']}\n\nСделано?",
                reply_markup=_reminder_fire_keyboard(row["id"]),
            )
        except Exception as e:
            logger.warning("Could not send reminder %s to chat %s: %s", row["id"], row["chat_id"], e)
            continue

        await asyncio.to_thread(mark_reminder_fired, row["id"], today_iso, now_iso)

    for row in await asyncio.to_thread(get_reminders_awaiting_confirmation):
        last_nag = row["last_nag_at"]
        if not last_nag:
            continue
        try:
            last_nag_dt = datetime.fromisoformat(last_nag)
        except ValueError:
            continue
        if now - last_nag_dt < timedelta(minutes=REMINDER_NAG_MINUTES):
            continue
        try:
            await context.bot.send_message(
                chat_id=row["chat_id"],
                text=f"⚠️ Всё ещё не подтверждено: {row['text']}",
                reply_markup=_reminder_fire_keyboard(row["id"]),
            )
        except Exception as e:
            logger.warning("Could not nag reminder %s in chat %s: %s", row["id"], row["chat_id"], e)
            continue
        bump_reminder_nag(row["id"], now_iso)


async def backup_to_secondary(context: ContextTypes.DEFAULT_TYPE):
    """Runs every 6 hours: mirrors the active database into the first
    backup database (DATABASE_URL_BACKUP2). No-op if that env var isn't
    set — failover/backups stay fully opt-in."""
    if not DATABASE_URL_BACKUP2:
        return
    try:
        await asyncio.to_thread(init_db, DATABASE_URL_BACKUP2)
        ok = await asyncio.to_thread(mirror_active_db_to, DATABASE_URL_BACKUP2)
        logger.info("Backup to secondary DB: %s", "ok" if ok else "skipped (not Postgres)")
    except Exception as e:
        logger.error("Backup to secondary DB failed: %s", e)


async def backup_to_tertiary(context: ContextTypes.DEFAULT_TYPE):
    """Runs once a night (see main.py's run_daily): mirrors the active
    database into the second backup database (DATABASE_URL_BACKUP3)."""
    if not DATABASE_URL_BACKUP3:
        return
    try:
        await asyncio.to_thread(init_db, DATABASE_URL_BACKUP3)
        ok = await asyncio.to_thread(mirror_active_db_to, DATABASE_URL_BACKUP3)
        logger.info("Backup to tertiary DB: %s", "ok" if ok else "skipped (not Postgres)")
    except Exception as e:
        logger.error("Backup to tertiary DB failed: %s", e)


async def sync_lms_job(context: ContextTypes.DEFAULT_TYPE):
    """Pulls every connected person's LMS calendar into the shared task list.
    If someone's link stops working, tell them once (not every run)."""
    feeds = {f["user_id"]: f for f in await asyncio.to_thread(list_lms_feeds)}
    if not feeds:
        return
    results = await asyncio.to_thread(sync_all_feeds)
    quiet = vacation.silent()  # still syncing, but no "your link broke" messages while the bot is silent
    for user_id, report, error in results:
        if error is None or quiet:
            continue
        if not feeds[user_id]["error_notified"]:
            try:
                await context.bot.send_message(
                    chat_id=user_id,
                    text=f"⚠️ Не получилось обновить дедлайны из LMS: {error}.\n"
                         "Пришли новую ссылку командой /lms.",
                )
            except Exception as e:
                logger.warning("Could not notify %s about broken LMS link: %s", user_id, e)
            set_lms_feed_result(user_id, ok=False, error_notified=True)


async def sync_edx_job(context: ContextTypes.DEFAULT_TYPE):
    """Same idea as sync_lms_job, for edX session cookies (see lms_edx.py)."""
    cookies = {c["user_id"]: c for c in await asyncio.to_thread(list_edx_cookies)}
    if not cookies:
        return
    results = await asyncio.to_thread(sync_all_edx)
    quiet = vacation.silent()
    for user_id, report, error in results:
        if error is None or quiet:
            continue
        if not cookies[user_id]["error_notified"]:
            try:
                await context.bot.send_message(
                    chat_id=user_id,
                    text=f"⚠️ Не получилось обновить дедлайны из edX: {error}.\n"
                         "Пришли новую сессию командой /lmscookie.",
                )
            except Exception as e:
                logger.warning("Could not notify %s about broken edX cookie: %s", user_id, e)
            set_edx_cookie_result(user_id, ok=False, error_notified=True)


async def check_task_deadline_reminders(context: ContextTypes.DEFAULT_TYPE):
    """Runs every minute: for every undone task that has an exact due_time, sends a heads-up
    a day, 12, 6, 3 and 1 hour before the deadline (see deadlines.py) to every chat the audience
    setting allows and that has not switched it off. Steps that fall into the night wait until
    morning; when several are due at once one message goes out. The handled steps are stored on
    the task, so nothing is sent twice, and cleared when the deadline moves."""
    if vacation.silent():  # vacation mode: the bot stays quiet
        return
    now = now_kz()
    rows = await asyncio.to_thread(pending_deadline_tasks, SHARED_TASKS_ID)
    for row in rows:
        if row["deadline_notified"]:
            continue
        due_dt = task_due_datetime(row)
        if due_dt is None:
            continue
        sent = deadlines.parse_sent(row["deadline_sent"])
        fresh, handled = deadlines.plan(due_dt, now, sent)
        if not handled:
            continue
        if fresh:
            text = deadlines.message(SUBJECT_NAME[row["subject"]], row["title"], due_dt,
                                     (due_dt - now).total_seconds() / 60)
            finished = await asyncio.to_thread(users_who_finished, row["id"])
            muted = await asyncio.to_thread(chats_with_flag_off, "deadlines")
            for chat_id in await asyncio.to_thread(all_chat_ids):
                if chat_id in muted or not audience.allowed(chat_id, "deadlines"):
                    continue
                if chat_id in finished:
                    continue  # this person already marked it done — no need to nag
                if not await asyncio.to_thread(deadlines.wants, chat_id, fresh):
                    continue  # this person turned these steps off
                try:
                    await context.bot.send_message(
                        chat_id=chat_id, **_topic(chat_id), text=text,
                        reply_markup=reminder_keyboard() if chat_id > 0 else None,
                    )
                except Exception as e:
                    logger.warning("Could not send deadline reminder to chat %s: %s", chat_id, e)
        done = sent | set(handled)
        await asyncio.to_thread(mark_task_deadline_steps, row["id"], deadlines.dump_sent(done), 60 in done)


async def check_lesson_reminders(context: ContextTypes.DEFAULT_TYPE):
    """Runs every minute: finds every lesson today (any chat) whose start
    time is exactly LESSON_REMINDER_MINUTES from now, and sends a heads-up.
    Minute-granularity matching means each lesson fires once, at the minute
    that lines up — no separate dedupe bookkeeping needed. One query for all
    chats; nothing else is touched on the minutes when nothing is due."""
    if vacation.silent() or academic.no_classes(today_kz()):  # vacation mode, holiday or break
        return
    now = now_kz()
    target_time = (now + timedelta(minutes=LESSON_REMINDER_MINUTES)).strftime("%H:%M")
    rows = await asyncio.to_thread(lessons_starting_at, now.weekday(), target_time)

    muted = await asyncio.to_thread(chats_with_flag_off, "lessons")
    for r in rows:
        chat_id = r["chat_id"]
        if chat_id in muted or not audience.allowed(chat_id, "lessons"):
            continue
        # The same subject in the same room right after the previous lesson (a double
        # lesson): the person is already there, a "10 minutes left" ping would only be noise.
        if any(continues_previous(p, r, LESSON_REMINDER_MINUTES) for p in get_lessons(chat_id, r["weekday"])):
            continue
        info = describe_room(r["room"])
        text = (
            f"⏰ Через {LESSON_REMINDER_MINUTES} минут: "
            f"[{SUBJECT_NAME[r['subject']]}] в {r['time']}, каб. {r['room']}"
            + (f"\n📍 {info}" if info else "")
        )
        try:
            await context.bot.send_message(chat_id=chat_id, **_topic(chat_id), text=text)
        except Exception as e:
            logger.warning("Could not send lesson reminder to chat %s: %s", chat_id, e)
            continue

        photo = await asyncio.to_thread(get_room_photo, chat_id, r["room"])
        if not photo:
            continue
        file_id, kind = photo
        try:
            caption = room_caption(r["room"])
            if kind == "document":
                await context.bot.send_document(chat_id=chat_id, **_topic(chat_id), document=file_id, caption=caption)
            else:
                await context.bot.send_photo(chat_id=chat_id, **_topic(chat_id), photo=file_id, caption=caption)
        except Exception as e:
            logger.warning("Could not send room photo reminder to chat %s: %s", chat_id, e)

