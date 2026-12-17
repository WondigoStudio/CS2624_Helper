"""Weekly-timetable commands: /schedule_add, /schedule, /schedule_week,
/schedule_day, /schedule_delete, the /editschedule conversation, and the
admin allow-list toggle for who may manage the schedule."""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes, ConversationHandler

from .. import academic
from ..constants import ALL_USERS_SENTINEL, SUBJECT_NAME, WEEKDAY_EMOJI, WEEKDAY_NAMES_FULL_RU, WEEKDAY_NAMES_RU
from ..db import (
    add_lesson,
    all_chat_ids,
    delete_lesson,
    display_name,
    get_lessons,
    get_room_photo,
    list_known_users,
    register_chat,
    update_lesson_field,
)
from ..formatting import format_lessons_block
from ..keyboards import _edit_lesson_field_keyboard, subject_keyboard, target_user_keyboard, weekday_keyboard
from ..permissions import PERMS, is_admin, is_schedule_allowed, set_perm, user_perms
from ..states import (
    CHOOSING_TARGET_USER,
    EDIT_LESSON_FIELD,
    EDIT_LESSON_PICK,
    EDIT_LESSON_ROOM,
    EDIT_LESSON_SUBJECT,
    EDIT_LESSON_TIME,
    EDIT_LESSON_WEEKDAY,
    SCH_ROOM,
    SCH_SUBJECT,
    SCH_TIME,
    SCH_WEEKDAY,
)
from ..utils import describe_room, parse_due_time, reply_text_chunked, now_kz, room_base, room_caption


async def schedule_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_schedule_allowed(update.effective_user.id):
      await update.message.reply_text("У вас нет доступа к управлению расписанием.")
      return ConversationHandler.END
    register_chat(update)
    if is_admin(update.effective_user.id):
        await update.message.reply_text(
            "Кому добавляем пару в расписание?", reply_markup=target_user_keyboard("schtgt")
        )
        return CHOOSING_TARGET_USER

    context.user_data["sch_target_chat"] = update.effective_chat.id
    await update.message.reply_text(
        "В какой день недели этот урок?", reply_markup=weekday_keyboard("schwd")
    )
    return SCH_WEEKDAY

_PERM_ICON = {"tasks": "📝", "schedule": "🗓", "lms": "🎓"}


def _perm_summary(user_id: int) -> str:
    if is_admin(user_id):
        return "👑 админ"
    have = user_perms(user_id)
    return " ".join(f"{_PERM_ICON[k]}{'✅' if k in have else '❌'}" for k in PERMS)


def _perm_list_keyboard():
    rows = [
        [InlineKeyboardButton(f"{display_name(r)}  {_perm_summary(r['chat_id'])}", callback_data=f"permu:{r['chat_id']}")]
        for r in list_known_users()
        if r["chat_id"] > 0  # личные чаты (у старых записей chat_type пустой)
    ]
    return InlineKeyboardMarkup(rows) if rows else None


_PERM_HELP = "📝 Задания  🗓 Расписание  🎓 LMS"


async def permissions_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/permissions (and the old /allow_schedule): admin panel — which person
    may use tasks, the timetable and the LMS link."""
    register_chat(update)
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Эта команда доступна только администраторам.")
        return
    kb = _perm_list_keyboard()
    if kb is None:
        await update.message.reply_text("Пользователей не найдено.")
        return
    await update.message.reply_text(f"Права пользователей ({_PERM_HELP}). Выбери человека:", reply_markup=kb)


def _perm_user_view(target_id: int):
    name = next((display_name(r) for r in list_known_users() if r["chat_id"] == target_id), f"id{target_id}")
    if is_admin(target_id):
        return f"{name} — админ, у него есть все права.", InlineKeyboardMarkup(
            [[InlineKeyboardButton("⬅️ Назад", callback_data="permback")]]
        )
    have = user_perms(target_id)
    rows = [
        [InlineKeyboardButton(f"{'✅' if k in have else '❌'} {label}", callback_data=f"permt:{target_id}:{k}")]
        for k, label in PERMS.items()
    ]
    rows.append([
        InlineKeyboardButton("Всё включить", callback_data=f"permall:{target_id}:1"),
        InlineKeyboardButton("Всё выключить", callback_data=f"permall:{target_id}:0"),
    ])
    rows.append([InlineKeyboardButton("⬅️ Назад", callback_data="permback")])
    return f"Права: {name}\nНажми, чтобы включить/выключить.", InlineKeyboardMarkup(rows)


async def permissions_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_admin(query.from_user.id):
        return
    parts = query.data.split(":")
    action = parts[0]
    if action == "permback":
        kb = _perm_list_keyboard()
        await query.edit_message_text(f"Права пользователей ({_PERM_HELP}). Выбери человека:", reply_markup=kb)
        return
    target = int(parts[1])
    if action == "permt":
        set_perm(target, parts[2], parts[2] not in user_perms(target))
    elif action == "permall":
        for k in PERMS:
            set_perm(target, k, parts[2] == "1")
    text, kb = _perm_user_view(target)
    await query.edit_message_text(text, reply_markup=kb)


async def schedule_target_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    raw = query.data.split(":", 1)[1]
    if raw == "self":
        target = update.effective_chat.id
        who = "себя"
    elif raw == "all":
        target = ALL_USERS_SENTINEL
        who = "всех известных пользователей"
    else:
        target = int(raw)
        who = f"chat_id {target}"
    context.user_data["sch_target_chat"] = target
    await query.edit_message_text(
        f"Добавляем пару для: {who}\n\nВ какой день недели этот урок?",
        reply_markup=weekday_keyboard("schwd"),
    )
    return SCH_WEEKDAY
async def schedule_weekday_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    weekday = int(query.data.split(":")[1])
    context.user_data["sch_weekday"] = weekday
    await query.edit_message_text(
        f"День: {WEEKDAY_NAMES_FULL_RU[weekday]}\n\nВыбери предмет:",
    )
    await query.message.reply_text("Предмет:", reply_markup=subject_keyboard("schsub"))
    return SCH_SUBJECT


async def schedule_subject_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    subject = query.data.split(":")[1]
    context.user_data["sch_subject"] = subject
    await query.edit_message_text(
        f"Предмет: {SUBJECT_NAME[subject]}\n\nВо сколько начало? Напиши время в формате ЧЧ:ММ."
    )
    return SCH_TIME


async def schedule_time_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = parse_due_time(update.message.text)
    if not t:
        await update.message.reply_text(
            "Не понял время. Напиши в формате ЧЧ:ММ, например 09:00."
        )
        return SCH_TIME
    context.user_data["sch_time"] = t
    await update.message.reply_text("В каком кабинете? Напиши номер/название кабинета.")
    return SCH_ROOM


async def schedule_room_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    room = update.message.text.strip()
    target = context.user_data.pop("sch_target_chat")
    weekday = context.user_data.pop("sch_weekday")
    subject = context.user_data.pop("sch_subject")
    time_str = context.user_data.pop("sch_time")

    if target == ALL_USERS_SENTINEL:
        targets = all_chat_ids()
        for chat_id in targets:
            add_lesson(chat_id, weekday, time_str, subject, room)
        who_line = f"для всех известных пользователей ({len(targets)} чел.)"
    else:
        add_lesson(target, weekday, time_str, subject, room)
        who_line = ""

    await update.message.reply_text(
        f"Добавлено ✅ {who_line}\n{WEEKDAY_NAMES_FULL_RU[weekday]}, {time_str} — "
        f"[{SUBJECT_NAME[subject]}], каб. {room}"
        + (f"\n📍 {describe_room(room)}" if describe_room(room) else "")
        + "\n\n"
        "Если хочешь, чтобы бот присылал фото/карту этого кабинета по утрам — "
        "пришли его через /addroomphoto."
    )
    return ConversationHandler.END


async def schedule_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Отменено.")
    return ConversationHandler.END


async def schedule_today_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_schedule_allowed(update.effective_user.id):
      await update.message.reply_text("У вас нет доступа к просмотру расписания.")
      return
    register_chat(update)
    day_off = academic.no_classes(now_kz().date())
    if day_off:
        await update.message.reply_text(f"🎉 Сегодня пар нет. {day_off}.")
        return
    weekday = now_kz().weekday()
    rows = get_lessons(update.effective_chat.id, weekday)
    if not rows:
        await update.message.reply_text(
            f"На {WEEKDAY_NAMES_FULL_RU[weekday].lower()} пар не добавлено."
        )
        return
    heading = f"📅 Расписание на сегодня ({WEEKDAY_NAMES_FULL_RU[weekday].lower()})"
    text = format_lessons_block(rows, heading)
    await reply_text_chunked(update.message, text, parse_mode=ParseMode.HTML)


async def schedule_week_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_schedule_allowed(update.effective_user.id):
      await update.message.reply_text("У вас нет доступа к просмотру расписания.")
      return
    register_chat(update)
    rows = get_lessons(update.effective_chat.id)
    if not rows:
        await update.message.reply_text("Расписание пока пустое. Добавь уроки через /schedule_add.")
        return
    by_day = {i: [] for i in range(7)}
    for r in rows:
        by_day[r["weekday"]].append(r)
    today_weekday = now_kz().weekday()
    blocks = ["🗓 <b>Расписание на неделю</b>"]
    for i in range(7):
        if not by_day[i]:
            continue
        marker = " 📌" if i == today_weekday else ""
        heading = f"{WEEKDAY_EMOJI[i]} {WEEKDAY_NAMES_FULL_RU[i]}{marker}"
        blocks.append(format_lessons_block(by_day[i], heading))
    text = "\n\n".join(blocks)
    await reply_text_chunked(update.message, text, parse_mode=ParseMode.HTML)


async def schedule_delete_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_schedule_allowed(update.effective_user.id):
        await update.message.reply_text("У вас нет доступа к управлению расписанием.")
        return
    register_chat(update)
    here = update.effective_chat.id
    if is_admin(update.effective_user.id):
        kb = _schedule_owner_keyboard("sdowner", here)
        if kb is None:
            await update.message.reply_text("Ни у кого пока нет расписания.")
            return
        await update.message.reply_text("Из чьего расписания удалить пару?", reply_markup=kb)
        return
    if not get_lessons(here):
        await update.message.reply_text("Расписание пустое.")
        return
    await update.message.reply_text("Что удалить из расписания?", reply_markup=_lesson_buttons(here, "schdel"))


async def schedule_delete_owner_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_admin(query.from_user.id):
        return
    owner = int(query.data.split(":")[1])
    if not get_lessons(owner):
        await query.edit_message_text("У этого человека расписание пустое.")
        return
    await query.edit_message_text("Что удалить из расписания?", reply_markup=_lesson_buttons(owner, "schdel"))


async def schedule_delete_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    lesson_id = int(query.data.split(":")[1])
    delete_lesson(lesson_id)
    await query.edit_message_text("Удалено 🗑")


# --- /editschedule: change weekday, subject, time or room of a lesson -----
def _schedule_owner_keyboard(prefix: str, here: int):
    """Admin: whose timetable to work with (only people who have one)."""
    rows = []
    for u in list_known_users():
        n = len(get_lessons(u["chat_id"]))
        if n:
            name = "Моё расписание" if u["chat_id"] == here else display_name(u)
            rows.append([InlineKeyboardButton(f"{name} — {n} пар", callback_data=f"{prefix}:{u['chat_id']}")])
    return InlineKeyboardMarkup(rows) if rows else None


def _lesson_buttons(chat_id: int, prefix: str):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            f"{WEEKDAY_NAMES_RU[r['weekday']]} {r['time']} {SUBJECT_NAME[r['subject']]}",
            callback_data=f"{prefix}:{r['id']}",
        )]
        for r in get_lessons(chat_id)
    ])


async def editschedule_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_schedule_allowed(update.effective_user.id):
        await update.message.reply_text("У вас нет доступа к управлению расписанием.")
        return ConversationHandler.END
    register_chat(update)
    here = update.effective_chat.id
    if is_admin(update.effective_user.id):
        kb = _schedule_owner_keyboard("edowner", here)
        if kb is None:
            await update.message.reply_text("Ни у кого пока нет расписания. Добавь пару через /schedule_add.")
            return ConversationHandler.END
        await update.message.reply_text("Чьё расписание изменить?", reply_markup=kb)
        return EDIT_LESSON_PICK
    if not get_lessons(here):
        await update.message.reply_text("Расписание пустое. Добавь пару через /schedule_add.")
        return ConversationHandler.END
    await update.message.reply_text("Какую пару изменить?", reply_markup=_lesson_buttons(here, "editlesson"))
    return EDIT_LESSON_PICK


async def editschedule_owner_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not is_admin(query.from_user.id):
        return EDIT_LESSON_PICK
    owner = int(query.data.split(":")[1])
    if not get_lessons(owner):
        await query.edit_message_text("У этого человека расписание пустое.")
        return ConversationHandler.END
    await query.edit_message_text("Какую пару изменить?", reply_markup=_lesson_buttons(owner, "editlesson"))
    return EDIT_LESSON_PICK


async def editschedule_picked(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    lesson_id = int(query.data.split(":")[1])
    context.user_data["edit_lesson_id"] = lesson_id
    await query.edit_message_text(
        "Что изменить в этой паре?", reply_markup=_edit_lesson_field_keyboard()
    )
    return EDIT_LESSON_FIELD


async def editschedule_field_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    field = query.data.split(":", 1)[1]

    if field == "weekday":
        await query.edit_message_text("Выбери новый день недели:")
        await query.message.reply_text("День недели:", reply_markup=weekday_keyboard("editlwd"))
        return EDIT_LESSON_WEEKDAY
    if field == "subject":
        await query.edit_message_text("Выбери новый предмет:")
        await query.message.reply_text("Предмет:", reply_markup=subject_keyboard("editlsub"))
        return EDIT_LESSON_SUBJECT
    if field == "time":
        await query.edit_message_text("Напиши новое время начала в формате ЧЧ:ММ:")
        return EDIT_LESSON_TIME
    if field == "room":
        await query.edit_message_text("Напиши новый номер/название кабинета:")
        return EDIT_LESSON_ROOM


async def editschedule_weekday_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    weekday = int(query.data.split(":")[1])
    lesson_id = context.user_data.pop("edit_lesson_id")
    update_lesson_field(lesson_id, "weekday", weekday)
    await query.edit_message_text(f"Готово ✅ День изменён на {WEEKDAY_NAMES_FULL_RU[weekday]}.")
    return ConversationHandler.END


async def editschedule_subject_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    subject = query.data.split(":")[1]
    lesson_id = context.user_data.pop("edit_lesson_id")
    update_lesson_field(lesson_id, "subject", subject)
    await query.edit_message_text(f"Готово ✅ Предмет изменён на «{SUBJECT_NAME[subject]}».")
    return ConversationHandler.END


async def editschedule_time_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = parse_due_time(update.message.text)
    if not t:  # time is required for a lesson — "" (skip word) and None both invalid
        await update.message.reply_text(
            "Не понял время. Напиши в формате ЧЧ:ММ, например 09:00."
        )
        return EDIT_LESSON_TIME
    lesson_id = context.user_data.pop("edit_lesson_id")
    update_lesson_field(lesson_id, "time", t)
    await update.message.reply_text(f"Готово ✅ Время изменено на {t}.")
    return ConversationHandler.END


async def editschedule_room_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    room = update.message.text.strip()
    lesson_id = context.user_data.pop("edit_lesson_id")
    update_lesson_field(lesson_id, "room", room)
    await update.message.reply_text(f"Готово ✅ Кабинет изменён на «{room}».")
    return ConversationHandler.END


async def schedule_day_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_schedule_allowed(update.effective_user.id):
        await update.message.reply_text("У вас нет доступа к просмотру расписания.")
        return
    register_chat(update)
    await update.message.reply_text(
        "На какой день недели показать расписание?",
        reply_markup=weekday_keyboard("schday"),
    )


async def schedule_day_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    weekday = int(query.data.split(":")[1])
    chat_id = update.effective_chat.id

    rows = get_lessons(chat_id, weekday)
    if not rows:
        await query.edit_message_text(
            f"На {WEEKDAY_NAMES_FULL_RU[weekday].lower()} пар не добавлено."
        )
        return

    marker = " 📌 (сегодня)" if weekday == now_kz().weekday() else ""
    heading = f"{WEEKDAY_EMOJI[weekday]} Расписание: {WEEKDAY_NAMES_FULL_RU[weekday]}{marker}"
    text = format_lessons_block(rows, heading)
    await query.edit_message_text(text, parse_mode=ParseMode.HTML)

    seen_rooms = []
    for r in rows:
        base = room_base(r["room"])  # lecture and practice in one room -> one photo
        if base not in seen_rooms:
            seen_rooms.append(base)

    sent_any_photo = False
    for room in seen_rooms:
        photo = get_room_photo(chat_id, room)
        if not photo:
            continue
        file_id, kind = photo
        sent_any_photo = True
        caption = room_caption(room)
        if kind == "document":
            await query.message.reply_document(document=file_id, caption=caption)
        else:
            await query.message.reply_photo(photo=file_id, caption=caption)

    if not sent_any_photo:
        await query.message.reply_text(
            "ℹ️ Для кабинетов этого дня фото пока не сохранены (/addroomphoto)."
        )




# ---------------------------------------------------------------------------
# /copyschedule — copy a timetable (yours or someone else's) to another person
# ---------------------------------------------------------------------------
def _chat_label(chat_id: int, here: int) -> str:
    if chat_id == here:
        return "меня (этот чат)"
    for u in list_known_users():
        if u["chat_id"] == chat_id:
            return display_name(u)
    return f"id{chat_id}"


def _copy_mode_keyboard(src: int, dst: int):
    mine = len(get_lessons(dst))
    rows = [[InlineKeyboardButton("➕ Добавить к существующему", callback_data=f"cpgo:{src}:{dst}:add")]]
    if mine:
        rows.append([InlineKeyboardButton(f"♻️ Заменить ({mine} пар)", callback_data=f"cpgo:{src}:{dst}:replace")])
    rows.append([InlineKeyboardButton("✖️ Отмена", callback_data="cpgo:0:0:cancel")])
    return InlineKeyboardMarkup(rows)


async def copyschedule_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register_chat(update)
    if not is_schedule_allowed(update.effective_user.id):
        await update.message.reply_text("У вас нет доступа к управлению расписанием.")
        return
    here = update.effective_chat.id
    buttons = []
    for u in list_known_users():
        n = len(get_lessons(u["chat_id"]))
        if n:
            name = "Моё расписание" if u["chat_id"] == here else display_name(u)
            buttons.append([InlineKeyboardButton(f"{name} — {n} пар", callback_data=f"cpsrc:{u['chat_id']}")])
    if not buttons:
        await update.message.reply_text("Пока нет ни одного расписания, которое можно скопировать.")
        return
    await update.message.reply_text(
        "Чьё расписание копируем? (Потом его можно поправить через /editschedule.)",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def copyschedule_source_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_schedule_allowed(q.from_user.id):
        return
    src, here = int(q.data.split(":")[1]), q.message.chat.id
    if not get_lessons(src):
        await q.edit_message_text("У этого человека расписание пустое.")
        return
    if not is_admin(q.from_user.id):
        # обычный участник копирует только себе
        if src == here:
            await q.edit_message_text("Это и есть твоё расписание — выбери чужое.")
            return
        await q.edit_message_text(
            f"Скопировать расписание ({len(get_lessons(src))} пар) себе?", reply_markup=_copy_mode_keyboard(src, here)
        )
        return
    rows = []
    if src != here:
        rows.append([InlineKeyboardButton("Мне (этот чат)", callback_data=f"cptgt:{src}:{here}")])
    for u in list_known_users():
        if u["chat_id"] not in (src, here):
            rows.append([InlineKeyboardButton(display_name(u), callback_data=f"cptgt:{src}:{u['chat_id']}")])
    if not rows:
        await q.edit_message_text("Некому копировать: других пользователей нет.")
        return
    await q.edit_message_text(
        f"Копируем {'твоё расписание' if src == here else 'расписание «' + _chat_label(src, here) + '»'} — кому?", reply_markup=InlineKeyboardMarkup(rows)
    )


async def copyschedule_target_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin(q.from_user.id):
        return
    _, src, dst = q.data.split(":")
    src, dst = int(src), int(dst)
    await q.edit_message_text(
        f"Скопировать {len(get_lessons(src))} пар (и фото кабинетов) → {_chat_label(dst, q.message.chat.id)}?",
        reply_markup=_copy_mode_keyboard(src, dst),
    )


async def copyschedule_go(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from ..db import list_room_photos, set_room_photo

    q = update.callback_query
    await q.answer()
    _, src, dst, mode = q.data.split(":")
    if mode == "cancel":
        await q.edit_message_text("Отменено.")
        return
    uid, here = q.from_user.id, q.message.chat.id
    src, dst = int(src), int(dst)
    # обычным участникам — только в свой чат; чужим назначением могут распоряжаться админы
    if not is_schedule_allowed(uid) or (dst != here and not is_admin(uid)) or src == dst:
        return
    lessons = get_lessons(src)
    if mode == "replace":
        for old in get_lessons(dst):
            delete_lesson(old["id"])
    have = {(r["weekday"], r["time"], r["subject"], r["room"]) for r in get_lessons(dst)}
    added = 0
    for r in lessons:
        key = (r["weekday"], r["time"], r["subject"], r["room"])
        if key in have:
            continue
        add_lesson(dst, r["weekday"], r["time"], r["subject"], r["room"])
        have.add(key)
        added += 1
    photos = 0
    existing = set(list_room_photos(dst))
    for room in list_room_photos(src):
        if room in existing:
            continue
        p = get_room_photo(src, room)
        if p:
            set_room_photo(dst, room, p[0], p[1])
            photos += 1
    tail = "Поправить — /editschedule." if dst == here else "Человек увидит его в своём /schedule_week; править может он сам или админ."
    await q.edit_message_text(f"✅ Скопировано пар: {added}, фото кабинетов: {photos} → {_chat_label(dst, here)}.\n{tail}")

