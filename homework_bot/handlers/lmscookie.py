"""/lmscookie — connects a person's edX (learn.astanait.edu.kz) session
cookie, so the bot can read quiz deadlines straight off the course pages
(see lms_edx.py). Unlike /lms this isn't a personal link with a long
lifetime — it's a copy of an active login, so it will eventually expire and
need to be sent again; the bot says so plainly when that happens instead of
silently going quiet.
"""

import asyncio

from telegram import Update
from telegram.ext import ContextTypes, ConversationHandler

from ..config import EDX_HOST
from ..db import get_edx_cookie, register_chat, set_edx_course_filter
from ..lms_edx import cookie_reject_reason, connect_cookie, disconnect_cookie, sync_all_edx, sync_edx
from ..permissions import can, is_admin
from ..states import EDX_COOKIE

_HOW_TO = (
    f"Как скопировать сессию (на {EDX_HOST}):\n"
    "1. Залогинься на сайте как обычно, в обычном браузере.\n"
    "2. Открой DevTools (F12) → вкладка Network, обнови страницу (Ctrl+R).\n"
    "3. Кликни на самый первый запрос в списке (dashboard / document).\n"
    "4. Справа → Headers → раздел Request Headers → найди строку «cookie:».\n"
    "5. Скопируй всё, что после «cookie:», и пришли сюда одним сообщением.\n\n"
    "⚠️ Через консоль (document.cookie) не сработает — так браузер прячет "
    "главную куку входа от JS-кода в целях безопасности. Нужна именно Network, "
    "там видно всё, что реально уходит на сервер.\n\n"
    "🔒 Это равносильно временному паролю, поэтому я удалю сообщение с ним "
    "из чата сразу после того, как прочитаю. Когда сессия протухнет (разлогинишься, "
    "пройдёт время), придётся прислать её заново — бот сам скажет, когда это нужно. "
    "/cancel — отмена."
)


def _format_report(report: dict) -> str:
    lines = [f"Квизов с дедлайном: {report['events']}"]
    if report["added"]:
        lines.append(f"\n➕ Добавлено заданий ({len(report['added'])}):")
        lines += [f"• {t}" for t in report["added"][:20]]
        if len(report["added"]) > 20:
            lines.append(f"…и ещё {len(report['added']) - 20}")
    if report["updated"]:
        lines.append(f"\n🔄 Обновлено ({len(report['updated'])}):")
        lines += [f"• {t}" for t in report["updated"][:10]]
    if not report["added"] and not report["updated"]:
        lines.append("Новых дедлайнов нет — всё уже в списке.")
    if report["unknown_subject"]:
        lines.append("\n⚠️ Не знаю предмет для: " + "; ".join(report["unknown_subject"][:5]))
    skipped = report.get("skipped_courses") or []
    if skipped:
        lines.append("\n🚫 Пропущено фильтром (/lmscookiecourses): " + "; ".join(skipped))
    return "\n".join(lines)


async def lmscookie_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register_chat(update)
    if update.effective_chat.type != "private":
        await update.message.reply_text(
            "Сессию нельзя присылать в группу. Напиши мне в личку и нажми /lmscookie."
        )
        return ConversationHandler.END
    if not can(update.effective_user.id, "lms"):
        await update.message.reply_text("У тебя нет доступа к LMS — попроси админа выдать.")
        return ConversationHandler.END
    row = get_edx_cookie(update.effective_user.id)
    head = (
        "✅ Сессия edX уже подключена — проверяю её каждые 30 минут. "
        "Чтобы заменить, пришли новую. Отключить: /lmscookieoff.\n\n"
        if row else
        "Подключим edX: бот сам будет забирать дедлайны квизов в список заданий.\n\n"
    )
    await update.message.reply_text(head + _HOW_TO)
    return EDX_COOKIE


async def lmscookie_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    raw = (msg.text or "").strip()
    try:
        await msg.delete()
    except Exception:
        pass
    chat_id = update.effective_chat.id
    reason = cookie_reject_reason(raw)
    if reason is not None:
        await context.bot.send_message(
            chat_id,
            f"Не принял: {reason}.\nПришли куку ещё раз (весь вывод document.cookie) или /cancel.",
        )
        return EDX_COOKIE
    status = await context.bot.send_message(chat_id, "⏳ Проверяю сессию и забираю дедлайны…")
    try:
        report = await asyncio.to_thread(connect_cookie, update.effective_user.id, raw)
    except Exception as e:
        await status.edit_text(f"❌ Не получилось: {e}\nПришли куку ещё раз или /cancel.")
        return EDX_COOKIE
    await status.edit_text(
        "✅ Сессия подключена. Дальше я сам проверяю её каждые 30 минут. "
        "Сообщение с кукой удалено.\n\n" + _format_report(report)
    )
    return ConversationHandler.END


async def lmscookie_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отменено.")
    return ConversationHandler.END


async def lmscookieoff_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    register_chat(update)
    if disconnect_cookie(update.effective_user.id):
        await update.message.reply_text(
            "Сессия edX отключена. Уже добавленные задания остаются в списке."
        )
    else:
        await update.message.reply_text("Сессия edX у тебя и не была подключена (/lmscookie).")


async def lmscookiesync_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Pull deadlines right now. Your own session; for an admin, everyone's."""
    register_chat(update)
    user_id = update.effective_user.id
    if is_admin(user_id):
        status = await update.message.reply_text("⏳ Обновляю edX-сессии всех подключённых…")
        results = await asyncio.to_thread(sync_all_edx)
        if not results:
            await status.edit_text("Пока никто не подключил сессию edX (/lmscookie).")
            return
        added = sum(len(r["added"]) for _, r, e in results if r)
        failed = sum(1 for _, _, e in results if e)
        text = f"✅ Сессий: {len(results)}, добавлено заданий: {added}"
        if failed:
            text += f"\n⚠️ Не удалось обновить: {failed}"
        await status.edit_text(text)
        return
    row = get_edx_cookie(user_id)
    if not row:
        await update.message.reply_text("Сессия edX не подключена — сделай это командой /lmscookie.")
        return
    status = await update.message.reply_text("⏳ Забираю дедлайны из edX…")
    try:
        report = await asyncio.to_thread(sync_edx, user_id)
    except Exception as e:
        await status.edit_text(f"❌ Не получилось: {e}")
        return
    await status.edit_text(_format_report(report))


async def lmscookiecourses_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/lmscookiecourses ADS, Cybersecurity — only sync courses whose name
    contains one of these (comma-separated, case-insensitive). No args shows
    the current filter; "all"/"off" clears it (syncs every course again)."""
    register_chat(update)
    user_id = update.effective_user.id
    row = get_edx_cookie(user_id)
    if not row:
        await update.message.reply_text("Сначала подключи сессию edX — /lmscookie.")
        return
    args = " ".join(context.args).strip() if context.args else ""
    if not args:
        current = row["course_filter"]
        if current:
            await update.message.reply_text(
                f"Сейчас синкаются только курсы с «{current}» в названии.\n"
                "Сбросить: /lmscookiecourses all\n"
                "Поменять: /lmscookiecourses новое, слово"
            )
        else:
            await update.message.reply_text(
                "Фильтра нет — синкаются все курсы с дашборда edX.\n"
                "Оставить только нужные: /lmscookiecourses algorithms, cybersecurity\n"
                "(сравнение по подстроке в названии курса, регистр не важен)"
            )
        return
    if args.lower() in ("all", "off", "сброс", "все"):
        set_edx_course_filter(user_id, None)
        await update.message.reply_text("Фильтр снят — в следующий раз синкаются все курсы с дашборда.")
        return
    set_edx_course_filter(user_id, args)
    status = await update.message.reply_text(f"Фильтр сохранён: «{args}». Проверяю прямо сейчас…")
    try:
        report = await asyncio.to_thread(sync_edx, user_id)
    except Exception as e:
        await status.edit_text(f"❌ Не получилось: {e}")
        return
    await status.edit_text(_format_report(report))

