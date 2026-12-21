"""Announcements to a group: the logic without Telegram dialogs.

Who gets called (the Bot API cannot list a group's members, so the bot uses the group's admins plus
everyone it has seen write or join), how the call is split into messages, and how a topic or a
message is found from a link.
"""

import html
import re

from .db import list_group_members

MENTIONS_PER_MESSAGE = 40  # Telegram allows up to 100 entities in one message; keep a safe margin
CALL_TITLE = "📢 <b>Созыв!</b>"

_LINK = re.compile(r"(?:https?://)?t\.me/(?:c/(\d+)|([A-Za-z][A-Za-z0-9_]{3,}))/(\d+)(?:/(\d+))?", re.I)


async def collect_people(bot, chat_id: int) -> dict:
    """{user_id: first_name} of the group's admins and of the people the bot has seen in it."""
    people = {}
    try:
        for a in await bot.get_chat_administrators(chat_id):
            if not a.user.is_bot:
                people[a.user.id] = a.user.first_name or "Участник"
    except Exception:
        pass
    for user_id, name in list_group_members(chat_id):
        people[user_id] = name or "Участник"
    return people


def mention_messages(people: dict, per_message: int = MENTIONS_PER_MESSAGE) -> list:
    """HTML texts with a clickable mention for every person, `per_message` mentions in each."""
    items = [f'<a href="tg://user?id={uid}">{html.escape(name or "Участник")}</a>' for uid, name in people.items()]
    texts = []
    for i in range(0, len(items), per_message):
        head = CALL_TITLE + "\n" if i == 0 else ""
        texts.append(head + " ".join(items[i:i + per_message]))
    return texts


def parse_topic_link(text: str, chat_id: int, username: str = None):
    """The topic id from a link to a topic or to a message in it, or None if the link is not from
    this group. t.me/c/<group>/<topic> opens the topic; t.me/c/<group>/<topic>/<message> is a message in it."""
    m = _LINK.search(text or "")
    if not m:
        return None
    private_id, public_name, first, second = m.groups()
    if private_id is not None:
        if chat_id != -int(f"100{private_id}"):
            return None
    elif not username or public_name.lower() != username.lower():
        return None
    return int(first)


def message_link(chat_id: int, message_id: int, thread_id=None, username: str = None):
    """A link to the sent message (works for supergroups), or None."""
    if username:
        base = f"https://t.me/{username}"
    elif str(chat_id).startswith("-100"):
        base = f"https://t.me/c/{str(chat_id)[4:]}"
    else:
        return None
    return f"{base}/{thread_id}/{message_id}" if thread_id else f"{base}/{message_id}"
