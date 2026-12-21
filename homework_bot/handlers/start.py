"""/start — the welcome message and command list.

Sent as one Telegram rich message (Bot API 10.1: headings and collapsible sections).
If Telegram rejects it, the same content goes out as ordinary text messages."""

import html

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.error import BadRequest, EndPointNotFound
from telegram.ext import ContextTypes

from ..config import (
    WEBAPP_URL,
    REMINDER_HOUR,
    REMINDER_MINUTE,
    SCHEDULE_HOUR,
    SCHEDULE_MINUTE,
    TRANSCRIBE_ENABLED,
    TRANSLATE_ENABLED,
    logger,
)
from ..constants import SUBJECTS
from ..db import register_chat
from ..menu_kb import keyboard as menu_keyboard
from ..permissions import is_admin
from ..states import LESSON_REMINDER_MINUTES
from ..utils import SCHEDULE_OFFSET_MINUTES, TASKS_OFFSET_MINUTES, _chunk_text


async def app_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register_chat(update)
    if not WEBAPP_URL:
        await update.message.reply_text("Мини-приложение пока не настроено.")
        return
    if update.effective_chat.type != "private":
        await update.message.reply_text(
            f"Мини-приложение открывается в личке с ботом: напиши мне @{context.bot.username} и нажми /app."
        )
        return
    await update.message.reply_text(
        "Открывай 👇",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("📱 Открыть приложение", web_app=WebAppInfo(url=WEBAPP_URL))]]
        ),
    )


def _sections(bot_username: str, admin: bool) -> list:
    """[(title, [lines])] — one source for both the rich and the plain version."""
    daily = f"{SCHEDULE_HOUR:02d}:{SCHEDULE_MINUTE:02d}"
    tasks_time = f"{REMINDER_HOUR:02d}:{REMINDER_MINUTE:02d}"
    sections = [
        ("📚 Задания", [
            "/add — добавить (можно с фото и файлами, длинное описание бот сам оформит)",
            "/today — сдать сегодня",
            "/week — сдать на этой неделе",
            "/all — все предстоящие",
            "/done — отметить выполненным (только у тебя)",
            "/edittask — изменить текст, срок или вложения",
            "/deadlines — напоминания о дедлайнах: выбрать, за сколько напоминать, или отключить",
            "/delete — удалить",
            "/taskfile — вложения задания",
            "/lms — дедлайны из LMS сами попадают в список (проверка каждые 30 минут)",
            "/lmssync — обновить LMS сразу",
            "/lmsoff — отключить LMS",
        ]),
        ("🗓 Пары и кабинеты", [
            "/schedule — на сегодня",
            "/schedule_week — на неделю",
            "/schedule_day — на выбранный день, с фото кабинетов",
            "/schedule_add — добавить пару",
            "/editschedule — изменить пару",
            "/schedule_delete — удалить пару",
            "/copyschedule — скопировать расписание другому человеку",
            "/addroomphoto — прикрепить фото к кабинету",
            "/roomphotos — кабинеты с фото",
            "/testphoto — проверить сохранённое фото",
            "/testmorning — прислать утреннюю рассылку прямо сейчас",
        ]),
        ("📅 Календарь, напоминания, дни рождения", [
            "/calendar — месяц кнопками: задания, каникулы, сессии и праздники, весь учебный год",
            "/remind — новое напоминание: разовое, ежедневное или еженедельное",
            "/reminders — мои напоминания",
            "/addbirthday — добавить день рождения",
            "/importbirthdays — добавить сразу списком",
            "/birthdays — все дни рождения",
            "/nextbirthday — ближайший",
        ]),
        ("🎓 Учёба", [
            "/syllabus — силлабусы кратко: оценивание, сроки, правила",
            "/gpa — калькуляторы GPA и посещаемости",
            "Предметы: " + ", ".join(name for _code, name in SUBJECTS) + ".",
        ]),
        ("🔔 Что я присылаю сам", [
            f"В группах: расписание и фото кабинетов в {daily}, задания на сегодня и завтра в {tasks_time} "
            "(время Казахстана).",
            f"В личке: расписание за {SCHEDULE_OFFSET_MINUTES} минут, а задания за {TASKS_OFFSET_MINUTES} минут "
            "до твоей первой пары.",
            f"Перед каждой парой — за {LESSON_REMINDER_MINUTES} минут.",
            "Перед дедлайном, у которого есть время: за сутки, 12, 6, 3 часа и час. Ночью не беспокою. "
            "Настроить или отключить: /deadlines",
            "В праздники и каникулы расписание, напоминания о парах и опрос не приходят.",
            "/sethere — (админам группы) выбрать топик для рассылок",
            "/announce — (админам группы) объявление в группу: выбрать группу и топик, написать, закрепить и созвать всех",
        ]),
    ]
    extra = [
        "/app — мини-приложение (в личке)",
        "/weather — погода, можно с городом: /weather Алматы",
    ]
    if TRANSCRIBE_ENABLED:
        extra.append("🎙 Пришли голосовое, аудио, кружок или видео — расшифрую в текст.")
    if TRANSLATE_ENABLED:
        extra.append(
            f"🌐 Перевод: ответь на сообщение и упомяни @{bot_username} (на русский; другой язык — допиши после "
            f"упоминания). В любом чате: @{bot_username} en: привет."
        )
    extra.append("🎭 Ответь на чьё-то сообщение словом «обнять», «погладить» и т.п. — будет сценка.")
    extra.append("/topactions — топ по чату")
    sections.append(("✨ Ещё", extra))
    if admin:
        sections.append(("🛠 Для админа", [
            "/permissions — кому можно задания, расписание, LMS",
            "/users — кто писал боту",
            "/viewschedule — расписание любого пользователя",
            "/lmsusers — кто подключил LMS",
            "/exportdb — бэкап базы",
            "/dbstatus — какая база активна",
            "/backupnow — перенести данные в резерв сейчас",
        ]))
    return sections


_SHARED = "Список заданий общий: что добавил один, увидят все."


def _menu_hint(private: bool) -> str:
    if private:
        return "Всё есть в кнопках внизу. Вернуть их — /menu, скрыть — /hidemenu."
    return "В личке со мной есть кнопочное меню."


def _rich_text(sections: list, private: bool) -> str:
    e = html.escape
    parts = [
        "<h2>👋 Привет!</h2>",
        "<p>Помогу не забывать про домашку, пары и дедлайны.</p>",
        f"<blockquote>⚠️ {e(_SHARED)}</blockquote>",
        f"<p>⌨️ {e(_menu_hint(private))}</p>",
        "<hr/>",
        "<h3>Что я умею</h3>",
    ]
    for title, lines in sections:
        items = "".join(f"<li>{e(line)}</li>" for line in lines)
        parts.append(f"<details><summary><b>{e(title)}</b></summary><ul>{items}</ul></details>")
    parts.append("<footer>Нажми на раздел, чтобы раскрыть его.</footer>")
    return "".join(parts)


def _plain_text(sections: list, private: bool) -> str:
    blocks = [f"👋 Привет! Помогу не забывать про домашку, пары и дедлайны.\n\n⚠️ {_SHARED}\n⌨️ {_menu_hint(private)}"]
    blocks += [title + "\n" + "\n".join(lines) for title, lines in sections]
    return "\n\n".join(blocks)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register_chat(update)
    message = update.message
    private = update.effective_chat.type == "private"
    admin = is_admin(update.effective_user.id)
    # the admin list and the button menu are for private chats only: in a group everyone would see them
    sections = _sections(context.bot.username, admin and private)
    keyboard = menu_keyboard("main", admin=admin) if private else None

    request = {"chat_id": message.chat_id, "rich_message": {"html": _rich_text(sections, private)}}
    if keyboard:
        request["reply_markup"] = keyboard
    if message.is_topic_message:
        request["message_thread_id"] = message.message_thread_id
    try:
        # python-telegram-bot has no send_rich_message method yet, so the API is called directly
        await context.bot.do_api_request("sendRichMessage", api_kwargs=request)
        return
    except (BadRequest, EndPointNotFound) as exc:
        logger.warning("/start: rich message rejected, sending plain text: %s", exc)

    chunks = _chunk_text(_plain_text(sections, private))
    for i, chunk in enumerate(chunks):
        await message.reply_text(chunk, reply_markup=keyboard if i == len(chunks) - 1 else None)
