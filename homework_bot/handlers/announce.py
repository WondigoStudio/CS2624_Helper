"""/announce — an announcement to a group, written in a private chat with the bot.

The admin picks a group (one they administer), a topic if the group has topics, sends the message
(text, photo or file, formatting is kept: the bot copies the message), switches pin / sound /
"call everyone" and presses send. After the announcement the bot mentions the group's people in
replies to it. The Bot API cannot list a group's members, so the call reaches the admins and
everyone the bot has seen write or join (the screen says how many that is).
"""

import asyncio
import html
import logging

from telegram import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup, ReplyParameters, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import ContextTypes, ConversationHandler

from .. import announce as A
from ..db import get_chat_thread, list_known_users, list_topics, remember_topic, remove_group_member
from ..roles import is_group_admin
from ..states import AN_CONFIRM, AN_GROUP, AN_LINK, AN_TEXT, AN_TOPIC

logger = logging.getLogger(__name__)

HTML = ParseMode.HTML
_seen_topics = {}  # (chat_id, thread_id) -> name already stored


# --- helpers -----------------------------------------------------------------------------------
def _st(context) -> dict:
    return context.user_data.setdefault("an", {})


def _where(st: dict) -> str:
    text = f"👥 {html.escape(st.get('title') or '')}"
    if st.get("thread"):
        text += f" › 🧵 {html.escape(st.get('thread_name') or '#' + str(st['thread']))}"
    elif st.get("forum"):
        text += " › 💬 Основной"
    return text


async def _say(update: Update, text: str, kb=None):
    """Edit the message under the pressed button, or send a new one after a typed message."""
    q = update.callback_query
    if q is not None:
        try:
            await q.edit_message_text(text, parse_mode=HTML, reply_markup=kb, disable_web_page_preview=True)
            return q.message
        except BadRequest as e:
            if "not modified" in str(e).lower():
                return q.message
            raise
    return await update.effective_message.reply_text(text, parse_mode=HTML, reply_markup=kb, disable_web_page_preview=True)


def _cancel_row():
    return [Btn("❌ Отмена", callback_data="an:x")]


async def _my_groups(bot, user_id: int) -> list:
    groups = []
    for r in list_known_users():
        cid = r["chat_id"]
        if cid >= 0:
            continue
        try:
            if not await is_group_admin(bot, cid, user_id):
                continue
            title = (await bot.get_chat(cid)).title or str(cid)
        except TelegramError:
            continue
        groups.append((cid, title))
    return groups


# --- steps -------------------------------------------------------------------------------------
async def announce_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != "private":
        await update.effective_message.reply_text("Объявления пишутся в личке с ботом. Напиши мне /announce там.")
        return ConversationHandler.END
    context.user_data.pop("an", None)
    return await _show_groups(update, context)


async def _show_groups(update: Update, context: ContextTypes.DEFAULT_TYPE):
    groups = await _my_groups(context.bot, update.effective_user.id)
    if not groups:
        await _say(update, "Не нашёл групп, где ты админ и есть бот. Добавь бота в группу и напиши там любое сообщение.")
        context.user_data.pop("an", None)
        return ConversationHandler.END
    rows = [[Btn(f"👥 {title[:40]}", callback_data=f"an:g:{cid}")] for cid, title in groups[:40]]
    rows.append(_cancel_row())
    await _say(update, "📢 <b>Объявление</b>\nВ какую группу отправить?", Markup(rows))
    return AN_GROUP


async def group_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    chat_id = int(q.data.split(":")[2])
    if not await is_group_admin(context.bot, chat_id, update.effective_user.id):
        await q.answer("Нужны права админа этой группы.", show_alert=True)
        return AN_GROUP
    try:
        chat = await context.bot.get_chat(chat_id)
    except TelegramError:
        await q.answer("Не вижу эту группу. Бот ещё в ней?", show_alert=True)
        return AN_GROUP
    await q.answer()
    old = _st(context)
    st = {
        "chat_id": chat_id, "title": chat.title or str(chat_id), "forum": bool(getattr(chat, "is_forum", False)),
        "username": chat.username, "thread": None, "thread_name": None,
        "pin": old.get("pin", False), "sound": old.get("sound", True), "call": old.get("call", True),
        "src_chat": old.get("src_chat"), "src_msg": old.get("src_msg"),
    }
    people = await A.collect_people(context.bot, chat_id)
    st["known"] = len(people)
    try:
        st["total"] = max(0, await context.bot.get_chat_member_count(chat_id) - 1)  # minus the bot
    except TelegramError:
        st["total"] = None
    context.user_data["an"] = st
    if st["forum"]:
        return await _show_topics(update, context)
    return await _after_place(update, context)


async def _show_topics(update: Update, context: ContextTypes.DEFAULT_TYPE):
    st = _st(context)
    chat_id = st["chat_id"]
    topics = {tid: name for tid, name in list_topics(chat_id)}
    bots_topic = get_chat_thread(chat_id)
    if bots_topic and bots_topic not in topics:
        topics[bots_topic] = None
    rows = [[Btn("💬 Основной (General)", callback_data="an:t:0")]]
    for tid, name in list(topics.items())[:30]:
        label = (name or f"Топик #{tid}") + (" (топик бота)" if tid == bots_topic else "")
        rows.append([Btn(f"🧵 {label[:40]}", callback_data=f"an:t:{tid}")])
    rows.append([Btn("🔗 Другой топик: по ссылке", callback_data="an:t:link")])
    rows.append([Btn("⬅️ Другая группа", callback_data="an:chg"), *_cancel_row()])
    await _say(update, f"📢 <b>Объявление</b>\n{_where(st)}\n\nВ какой топик отправить? "
                       "Бот знает те топики, где уже видел сообщения.", Markup(rows))
    return AN_TOPIC


async def topic_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    st = _st(context)
    value = q.data.split(":")[2]
    await q.answer()
    if value == "link":
        await _say(update, f"{_where(st)}\n\n🔗 Пришли ссылку на топик или на любое сообщение в нём "
                           "(в Telegram: нажать на сообщение → «Копировать ссылку»).",
                   Markup([[Btn("⬅️ К выбору топика", callback_data="an:topics"), *_cancel_row()]]))
        return AN_LINK
    thread = int(value)
    st["thread"] = thread or None
    names = dict(list_topics(st["chat_id"]))
    st["thread_name"] = (names.get(thread) or f"Топик #{thread}") if thread else None
    return await _after_place(update, context)


async def topics_back(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    return await _show_topics(update, context)


async def link_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    st = _st(context)
    thread = A.parse_topic_link(update.message.text, st["chat_id"], st.get("username"))
    if thread is None:
        await update.message.reply_text("Это не ссылка на сообщение или топик этой группы. Пришли ещё раз или вернись назад.")
        return AN_LINK
    try:  # a harmless call that fails when there is no such topic
        await context.bot.send_chat_action(st["chat_id"], "typing", message_thread_id=thread)
    except TelegramError:
        await update.message.reply_text("Не нашёл такого топика в группе. Проверь ссылку.")
        return AN_LINK
    names = dict(list_topics(st["chat_id"]))
    remember_topic(st["chat_id"], thread, None)
    st["thread"], st["thread_name"] = thread, names.get(thread) or f"Топик #{thread}"
    return await _after_place(update, context)


async def _after_place(update: Update, context: ContextTypes.DEFAULT_TYPE):
    st = _st(context)
    if st.get("src_msg"):
        return await _show_confirm(update, context)
    await _say(update, f"📢 <b>Объявление</b>\nКуда: {_where(st)}\n\n✍️ Пришли текст объявления одним сообщением. "
                       "Можно с форматированием, фото или файлом: в группу уйдёт ровно то, что ты пришлёшь.",
               Markup([[Btn("⬅️ Другое место", callback_data="an:chg"), *_cancel_row()]]))
    return AN_TEXT


async def text_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    st = _st(context)
    if not st.get("chat_id"):
        return ConversationHandler.END
    st["src_chat"], st["src_msg"] = update.message.chat_id, update.message.message_id
    return await _show_confirm(update, context)


def _screen(st: dict) -> str:
    lines = ["📢 <b>Объявление готово</b>", f"Куда: {_where(st)}", "Текст: твоё сообщение выше ⬆️", ""]
    if st["call"]:
        known, total = st.get("known", 0), st.get("total")
        coverage = f"{known} из {total}" if total else str(known)
        lines.append(f"📣 После объявления бот упомянет: {coverage} уч.")
        if total and known < total:
            lines.append("<i>Остальных бот не знает: они ещё ничего не писали в группе.</i>")
    else:
        lines.append("📣 Созыва не будет.")
    return "\n".join(lines)


def _confirm_kb(st: dict) -> Markup:
    mark = lambda v: "✅" if v else "❌"
    return Markup([
        [Btn(f"📌 Закрепить: {mark(st['pin'])}", callback_data="an:o:pin"),
         Btn(f"🔔 Со звуком: {mark(st['sound'])}", callback_data="an:o:snd")],
        [Btn(f"📣 Созвать всех: {mark(st['call'])}", callback_data="an:o:call")],
        [Btn("✏️ Другой текст", callback_data="an:edit"), Btn("📍 Другое место", callback_data="an:chg")],
        [Btn("🚀 Отправить", callback_data="an:go"), *_cancel_row()],
    ])


async def _show_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    st = _st(context)
    # a new control message goes under the admin's text; toggles then edit it in place
    msg = update.effective_message
    sent = await context.bot.send_message(update.effective_chat.id, _screen(st), parse_mode=HTML, reply_markup=_confirm_kb(st))
    st["ctrl"] = sent.message_id
    if update.callback_query is not None and msg is not None and msg.message_id != sent.message_id:
        try:  # the previous question is no longer needed
            await msg.delete()
        except TelegramError:
            pass
    return AN_CONFIRM


async def option_toggled(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    st = _st(context)
    key = {"pin": "pin", "snd": "sound", "call": "call"}[q.data.split(":")[2]]
    st[key] = not st[key]
    await q.answer()
    await _say(update, _screen(st), _confirm_kb(st))
    return AN_CONFIRM


async def edit_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    st = _st(context)
    st["src_chat"] = st["src_msg"] = None
    await update.callback_query.answer()
    await _say(update, f"📢 <b>Объявление</b>\nКуда: {_where(st)}\n\n✍️ Пришли новый текст объявления.",
               Markup([[Btn("⬅️ Другое место", callback_data="an:chg"), *_cancel_row()]]))
    return AN_TEXT


async def change_place(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    return await _show_groups(update, context)


async def go(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    st = _st(context)
    if not st.get("src_msg"):
        await q.answer("Сначала пришли текст объявления.", show_alert=True)
        return AN_TEXT
    if st.get("sending"):
        await q.answer("Уже отправляю…")
        return AN_CONFIRM
    if not await is_group_admin(context.bot, st["chat_id"], update.effective_user.id):
        await q.answer("Ты больше не админ этой группы.", show_alert=True)
        return AN_CONFIRM
    st["sending"] = True
    await q.answer("Отправляю…")
    chat_id, thread = st["chat_id"], st.get("thread")
    topic = {"message_thread_id": thread} if thread else {}
    try:
        sent = await context.bot.copy_message(
            chat_id=chat_id, from_chat_id=st["src_chat"], message_id=st["src_msg"],
            disable_notification=not st["sound"], **topic)
    except TelegramError as e:
        st["sending"] = False
        if isinstance(e, Forbidden):
            why = "Бот не может писать в эту группу: его убрали или запретили писать."
        else:
            why = f"Telegram не принял сообщение: {html.escape(getattr(e, 'message', str(e)))}"
        await _say(update, f"⚠️ <b>Не отправлено.</b>\n{why}\n\n" + _screen(st), _confirm_kb(st))
        return AN_CONFIRM
    logger.info("announcement from %s to %s (topic %s)", update.effective_user.id, chat_id, thread)

    report = [f"✅ <b>Отправлено</b>: {_where(st)}"]
    if st["pin"]:
        try:
            await context.bot.pin_chat_message(chat_id, sent.message_id, disable_notification=True)
            report.append("📌 Закреплено.")
        except TelegramError:
            report.append("⚠️ Не смог закрепить: у бота нет права «Закреплять сообщения».")
    if st["call"]:
        report.append(await _call_everyone(context.bot, chat_id, sent.message_id, topic))
    link = A.message_link(chat_id, sent.message_id, thread, st.get("username"))
    kb = Markup([[Btn("Открыть в группе", url=link)]]) if link else None
    context.user_data.pop("an", None)
    await _say(update, "\n".join(report), kb)
    return ConversationHandler.END


async def _call_everyone(bot, chat_id: int, message_id: int, topic: dict) -> str:
    people = await A.collect_people(bot, chat_id)
    if not people:
        return "⚠️ Созывать некого: бот пока никого не знает в этой группе."
    texts = A.mention_messages(people)
    failed = 0
    for i, text in enumerate(texts):
        try:
            await bot.send_message(
                chat_id, text, parse_mode=HTML, disable_web_page_preview=True, **topic,
                reply_parameters=ReplyParameters(message_id=message_id, allow_sending_without_reply=True))
        except TelegramError:
            logger.exception("call message %s/%s failed", i + 1, len(texts))
            failed += 1
        if i + 1 < len(texts):
            await asyncio.sleep(1.2)  # a group accepts about 20 messages a minute
    if failed:
        return f"⚠️ Созыв дошёл не полностью: упомянуто {len(people)} уч., сообщений не дошло: {failed}."
    return f"📣 Созвал {len(people)} уч."


async def cancel_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    context.user_data.pop("an", None)
    await _say(update, "Отменил, ничего не отправлено.")
    return ConversationHandler.END


async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("an", None)
    await update.message.reply_text("Отменил, ничего не отправлено.")
    return ConversationHandler.END


async def stale_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer("Диалог устарел. Начни заново: /announce", show_alert=True)
    return ConversationHandler.END


# --- what the bot learns in groups: topics and who joins or leaves ---------------------------------
async def track_group_events(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if msg is None or chat is None or chat.type not in ("group", "supergroup"):
        return
    from .social import _save_member  # the same table /call and the morning poll read

    for user in msg.new_chat_members or ():
        if not user.is_bot:
            await asyncio.to_thread(_save_member, chat.id, user.id, user.first_name)
    if msg.left_chat_member and not msg.left_chat_member.is_bot:
        await asyncio.to_thread(remove_group_member, chat.id, msg.left_chat_member.id)

    thread, name = None, None
    if msg.forum_topic_created:
        thread, name = msg.message_thread_id or msg.message_id, msg.forum_topic_created.name
    elif msg.forum_topic_edited and msg.forum_topic_edited.name:
        thread, name = msg.message_thread_id, msg.forum_topic_edited.name
    elif msg.is_topic_message and msg.message_thread_id:
        thread = msg.message_thread_id
        created = msg.reply_to_message.forum_topic_created if msg.reply_to_message else None
        name = created.name if created else None
    if not thread:
        return
    key = (chat.id, thread)
    if key in _seen_topics and (name is None or _seen_topics[key] == name):
        return
    _seen_topics[key] = name or _seen_topics.get(key)
    await asyncio.to_thread(remember_topic, chat.id, thread, name)
