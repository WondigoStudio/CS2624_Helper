"""The persistent button menu (reply keyboard) shown in private chats.

Only labels and keyboards live here (no handler imports), so any module can use them
without import cycles. The router that maps a label to an action is handlers/menu.py.
"""

import re

from telegram import KeyboardButton, ReplyKeyboardMarkup
from telegram.ext import filters

# --- main menu -------------------------------------------------------------------------
TASKS = "📝 Задания"
SCHEDULE = "🗓 Расписание"
CALENDAR = "📆 Календарь"
GRADES = "🎓 Оценки и GPA"
REMINDERS = "⏰ Напоминания"
BIRTHDAYS = "🎂 Дни рождения"
APP = "📱 Приложение"
WEATHER = "🌤 Погода"
HELP = "ℹ️ Помощь"
HIDE = "⌨️ Скрыть меню"
BACK = "⬅️ Главное меню"
LMS = "🔗 LMS и edX"
MORE = "✨ Ещё"
ADMIN = "🛠 Админ"

# --- tasks ------------------------------------------------------------------------------
T_ADD = "➕ Добавить задание"
T_TODAY = "📋 Задания на сегодня"
T_WEEK = "🗓 Задания на неделю"
T_ALL = "📚 Все задания"
T_DONE = "✅ Отметить выполненным"
T_EDIT = "✏️ Изменить задание"
T_DELETE = "🗑 Удалить задание"
T_FILES = "📎 Вложения заданий"
T_LMS = "🔗 Подключить LMS"

# --- schedule ---------------------------------------------------------------------------
S_TODAY = "🕘 Пары сегодня"
S_WEEK = "📅 Пары на неделю"
S_DAY = "🔎 Пары на день"
S_ADD = "➕ Добавить пару"
S_EDIT = "✏️ Изменить пару"
S_DELETE = "🗑 Удалить пару"
S_PHOTOS = "🖼 Фото кабинетов"
S_COPY = "📤 Копировать расписание"
S_PHOTO_ADD = "📷 Добавить фото кабинета"

# --- LMS / edX (T_LMS above connects the LMS) -----------------------------------------------
L_EDX = "🔗 Подключить edX"
L_SYNC = "🔄 Обновить из LMS"
L_EDX_SYNC = "🔄 Обновить из edX"
L_STATUS = "📡 Что подключено"
L_COURSES = "📚 Курсы edX"
L_OFF = "⛔ Отключить LMS"
L_EDX_OFF = "⛔ Отключить edX"

# --- more -----------------------------------------------------------------------------------
M_ANON = "🕶 Анонимное сообщение"
M_ANON_OFF = "🔕 Не получать анонимки"
M_ANON_ON = "🔔 Получать анонимки"
M_GROUP = "⚙️ Настройки группы"
M_MORNING = "🌅 Проверить рассылку"
M_ANNOUNCE = "📢 Объявление в группу"
M_ABILITIES = "💡 Что ещё умею"

# --- admin (the handlers check the rights themselves) -----------------------------------------
A_USERS = "👥 Пользователи"
A_PERMS = "🔐 Права доступа"
A_VIEWSCH = "👀 Чьё-то расписание"
A_LMSUSERS = "🧾 Кто подключил LMS"
A_ACTIVITY = "📜 Журнал действий"
A_VACATION = "🏖 Режим каникул"
A_AUDIENCE = "📣 Кому пишет бот"
A_DB = "🗄 Статус базы"
A_BACKUP = "💾 Сделать бэкап"
A_EXPORT = "📤 Скачать базу"
A_SEMESTER = "🆕 Новый семестр"

# --- reminders / birthdays ----------------------------------------------------------------
R_ADD = "➕ Новое напоминание"
R_LIST = "📋 Мои напоминания"
R_DEADLINES = "📌 Напоминания о дедлайнах"
B_ADD = "🎂 Добавить день рождения"
B_NEXT = "🎉 Ближайший день рождения"
B_ALL = "📜 Все дни рождения"
B_IMPORT = "📥 Импорт списком"

# --- grades / GPA -------------------------------------------------------------------------
G_FINAL = "🎯 Итоговая оценка"
G_CALC = "🧮 Калькулятор GPA"
G_CUM = "📈 Кумулятивный GPA"
G_CONV = "🔄 Конвертер GPA"
G_ATT = "🏫 Посещаемость"
G_SCALE = "📊 Шкала оценок"
G_SYL = "📋 Силлабусы"
G_HELP = "📖 Инструкция"
G_RISK = "⚠️ Риски: FX и ретейк"

# labels that open a ConversationHandler (they are its entry points, see main.py)
CONVERSATION_LABELS = (M_ANNOUNCE, T_ADD, T_EDIT, T_LMS, S_ADD, S_EDIT, S_PHOTO_ADD, L_EDX, R_ADD, B_ADD, B_IMPORT)

# the reply keyboards of every section
_ROWS = {
    "main": [[TASKS, SCHEDULE, CALENDAR], [G_SYL, GRADES], [REMINDERS, BIRTHDAYS, WEATHER], [LMS, MORE], [APP, HELP, HIDE]],
    "tasks": [[T_ADD, T_TODAY], [T_WEEK, T_ALL], [T_DONE, T_EDIT], [T_DELETE, T_FILES], [T_LMS], [BACK]],
    "schedule": [[S_TODAY, S_WEEK], [S_DAY, S_ADD], [S_EDIT, S_DELETE], [S_PHOTOS, S_PHOTO_ADD], [S_COPY, BACK]],
    "lms": [[T_LMS, L_EDX], [L_SYNC, L_EDX_SYNC], [L_STATUS, L_COURSES], [L_OFF, L_EDX_OFF], [BACK]],
    "more": [[M_ANON], [M_ANON_OFF, M_ANON_ON], [M_GROUP, M_MORNING], [M_ANNOUNCE, M_ABILITIES], [BACK]],
    "admin": [[A_USERS, A_PERMS], [A_VIEWSCH, A_LMSUSERS], [A_ACTIVITY, A_VACATION], [A_AUDIENCE, A_SEMESTER],
              [A_DB, A_BACKUP], [A_EXPORT, M_ANNOUNCE], [BACK]],
    "reminders": [[R_ADD, R_LIST], [R_DEADLINES], [BACK]],
    "birthdays": [[B_ADD, B_NEXT], [B_ALL, B_IMPORT], [BACK]],
    "grades": [[G_FINAL, G_CALC], [G_CUM, G_CONV], [G_ATT, G_RISK], [G_SCALE, G_SYL], [G_HELP, BACK]],
}


def keyboard(section: str = "main", admin: bool = False) -> ReplyKeyboardMarkup:
    labels = list(_ROWS[section])
    if section == "main" and admin:
        labels[3] = labels[3] + [ADMIN]
    rows = [[KeyboardButton(label) for label in row] for row in labels]
    return ReplyKeyboardMarkup(rows, resize_keyboard=True, is_persistent=True)


def all_labels() -> list:
    seen = [ADMIN]  # added to the main rows for admins only
    for rows in _ROWS.values():
        for row in rows:
            for label in row:
                if label not in seen:
                    seen.append(label)
    return seen


def labels_pattern(labels) -> str:
    return "^(?:" + "|".join(re.escape(x) for x in labels) + ")$"


# matches any menu label (used to keep menu taps out of "type your answer" steps)
MENU_TEXT = filters.Regex(labels_pattern(all_labels()))


def entry(label: str):
    """Filter for one label — the menu twin of CommandHandler("add") as a conversation entry point."""
    return filters.Regex(labels_pattern([label])) & filters.ChatType.PRIVATE

