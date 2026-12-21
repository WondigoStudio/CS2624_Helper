"""/deadlines — a person's own switches for deadline reminders: everything on/off and each step
(a day, 12, 6, 3 hours, an hour). The same buttons sit under every reminder in a private chat.
Callback data ("dl:"): menu | off | on | all | s:<minutes>"""

import html

from telegram import InlineKeyboardButton as Btn, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from .. import audience, deadlines as D
from ..db import register_chat, set_group_flag


def reminder_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        Btn("⚙️ Настроить", callback_data="dl:menu"),
        Btn("🔕 Отключить", callback_data="dl:off"),
    ]])


def _menu(chat_id: int):
    on = D.master_on(chat_id)
    text = (
        "📌 <b>Напоминания о дедлайнах</b>\n"
        "Приходят о заданиях, у которых указано время сдачи. С 23:00 до 07:00 не беспокою: "
        "что пришлось на ночь, придёт утром одним сообщением. Если сам дедлайн ночью "
        "(например, в 00:00), напоминания придут вовремя.\n\n"
        "Нажми на пункт, чтобы включить или выключить. ✅ — приходит, ❌ — не приходит."
    )
    if not audience.allowed(chat_id, "deadlines"):
        text += (
            "\n\n⚠️ Сейчас бот не присылает тебе сообщения сам (нужен доступ от админа), "
            "поэтому настройки пока ни на что не влияют."
        )
    rows = [[Btn("🔔 Все напоминания: включены" if on else "🔕 Все напоминания: выключены", callback_data="dl:all")]]
    steps = [Btn(("✅ " if D.step_on(chat_id, s) else "❌ ") + D.STEP_LABELS[s], callback_data=f"dl:s:{s}")
             for s in D.STEPS]
    rows += [steps[i:i + 2] for i in range(0, len(steps), 2)]
    return text, InlineKeyboardMarkup(rows)


async def deadlines_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register_chat(update)
    chat = update.effective_chat
    if chat.type != "private":
        await update.message.reply_text(
            "Это личная настройка: напиши мне в личку /deadlines. Для всей группы: /settings (админам группы)."
        )
        return
    text, kb = _menu(chat.id)
    await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def deadlines_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    message = query.message
    if message is None or message.chat.type != "private":
        await query.answer("Это настраивается в личке с ботом.", show_alert=True)
        return
    chat_id = message.chat_id
    action = query.data.split(":")[1]
    if action == "menu":
        text, kb = _menu(chat_id)
        await query.answer()
        await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
        return
    if action == "off":
        set_group_flag(chat_id, D.MASTER, False)
        await query.answer("Напоминания о дедлайнах выключены. Вернуть: /deadlines", show_alert=True)
        await query.edit_message_reply_markup(InlineKeyboardMarkup([[Btn("🔔 Включить обратно", callback_data="dl:on")]]))
        return
    if action == "on":
        set_group_flag(chat_id, D.MASTER, True)
        await query.answer("Напоминания включены ✅")
        await query.edit_message_reply_markup(reminder_keyboard())
        return
    if action == "all":
        set_group_flag(chat_id, D.MASTER, not D.master_on(chat_id))
    elif action == "s":
        try:
            step = int(query.data.split(":")[2])
        except (IndexError, ValueError):
            step = 0
        if step in D.STEPS:
            set_group_flag(chat_id, D.step_flag(step), not D.step_on(chat_id, step))
    text, kb = _menu(chat_id)
    await query.answer("Сохранено ✅")
    try:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    except Exception:  # the same text again (nothing visibly changed)
        pass
