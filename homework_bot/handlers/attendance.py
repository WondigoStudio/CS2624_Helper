"""A vote in the morning group poll goes into the voter's own attendance record."""

import asyncio
from datetime import date

from telegram import Update
from telegram.ext import ContextTypes

from .. import attendance
from ..db import attendance_poll_date


def _record(poll_id: str, user_id: int, option_ids: list):
    day = attendance_poll_date(poll_id)
    if day:  # not one of the morning polls otherwise
        attendance.apply_poll_answer(user_id, date.fromisoformat(day), option_ids)


async def morning_poll_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    answer = update.poll_answer
    if answer.user is None:  # a vote on behalf of a channel
        return
    await asyncio.to_thread(_record, answer.poll_id, answer.user.id, list(answer.option_ids))
