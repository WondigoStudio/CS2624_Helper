"""/pikachu — connects the desktop pet: makes a personal read-only key (see ../pikachu.py).
/pikachu_off takes it back."""

from telegram import Update
from telegram.ext import ContextTypes

from ..config import WEBAPP_URL
from ..db import delete_pika_key, has_pika_key, register_chat
from ..pikachu import new_code


async def pikachu_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register_chat(update)
    if update.effective_chat.type != "private":
        await update.message.reply_text("Код личный, в группу его нельзя. Напиши мне в личку: /pikachu")
        return
    if not WEBAPP_URL:
        await update.message.reply_text("Не выйдет: у бота нет адреса в интернете (WEBAPP_URL).")
        return
    user_id = update.effective_user.id
    if has_pika_key(user_id) and "new" not in [a.lower() for a in (context.args or [])]:
        await update.message.reply_text(
            "⚡ Пикачу уже подключён.\n\nНовый код: /pikachu new (старый перестанет работать)\nОтключить: /pikachu_off"
        )
        return
    code = new_code(user_id)
    await update.message.reply_text(
        "⚡ <b>Код для Пикачу</b> (нажми, чтобы скопировать)\n\n"
        f"<code>{code}</code>\n\n"
        "На компьютере: Настройки → Подключения → «Учёба», вставь код.\n\n"
        "Пикачу увидит твоё расписание, задания, календарь и запас пропусков. Менять он ничего не может. "
        "Код никому не показывай, а после вставки удали это сообщение. Отключить: /pikachu_off",
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


async def pikachu_off_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register_chat(update)
    if delete_pika_key(update.effective_user.id):
        await update.message.reply_text("Отключил: код больше не работает.")
    else:
        await update.message.reply_text("Пикачу и не был подключён (/pikachu).")
