"""Application entry point: builds the Telegram Application, registers every
command/conversation/callback handler, schedules the background jobs, and
starts polling.

Run with:  python -m homework_bot.main
"""

from datetime import time as dtime

from telegram import MenuButtonWebApp, WebAppInfo
from telegram.error import Conflict

from .activity import flush_activity_job, handler as activity_handler
from .bot_commands import sync_commands

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    PollAnswerHandler,
    ConversationHandler,
    InlineQueryHandler,
    MessageHandler,
    filters,
)

from .config import (
    ADMIN_IDS,
    BOT_TOKEN,
    GROQ_API_KEY,
    MEDIA_DOWNLOAD_ENABLED,
    POLL_HOUR,
    POLL_MINUTE,
    TIMEZONE,
    TRANSCRIBE_ENABLED,
    TRANSLATE_ENABLED,
    WEBAPP_URL,
    logger,
    requests,
    start_health_check_server,
)
from .constants import ACTIONS
from .db import init_db
from .states import (
    AN_CONFIRM, AN_GROUP, AN_LINK, AN_TEXT, AN_TOPIC,
    BDAY_DATE,
    BDAY_IMPORT,
    LMS_URL,
    EDX_COOKIE,
    BDAY_TARGET,
    CHOOSING_SUBJECT,
    CHOOSING_TARGET_USER,
    EDIT_LESSON_FIELD,
    EDIT_LESSON_PICK,
    EDIT_LESSON_ROOM,
    EDIT_LESSON_SUBJECT,
    EDIT_LESSON_TIME,
    EDIT_LESSON_WEEKDAY,
    EDIT_TASK_ATTACHMENT,
    EDIT_TASK_DATE,
    EDIT_TASK_DESCRIPTION,
    EDIT_TASK_FIELD,
    EDIT_TASK_PICK,
    EDIT_TASK_SUBJECT,
    EDIT_TASK_TIME,
    EDIT_TASK_TITLE,
    PHOTO_ROOM_NAME,
    PHOTO_TARGET_USER,
    PHOTO_WAITING,
    REMIND_CUSTOM_DATE,
    REMIND_CUSTOM_TIME,
    REMIND_DAILY_TIME,
    REMIND_TEXT,
    REMIND_WEEKLY_DAY,
    REMIND_WEEKLY_TIME,
    REMIND_WHEN,
    SCH_ROOM,
    SCH_SUBJECT,
    SCH_TIME,
    SCH_WEEKDAY,
    TYPING_ATTACHMENT,
    TYPING_DATE,
    TYPING_DESCRIPTION,
    TYPING_TIME,
    TYPING_TITLE,
)

from . import menu_kb as K
from .menu_kb import MENU_TEXT, entry as menu_entry
from .handlers.start import app_cmd, start
from .handlers.audience import audience_callback, audience_cmd
from .handlers.vacation import vacation_callback, vacation_cmd, vacation_text
from .handlers.gpa import gpa_callback, gpa_text, risk_cmd
from .handlers.menu import gpa_reset_handler, gpa_section_cmd, hide_menu, menu_cmd, menu_handler
from .handlers.weather import weather_cmd
from .handlers.lms import lms_cancel, lms_file_received, lms_start, lms_url_typed, lmsoff_cmd, lmssync_cmd
from .handlers.pikachu import pikachu_cmd, pikachu_off_cmd
from .handlers.lmscookie import (
    lmscookie_cancel,
    lmscookie_start,
    lmscookie_typed,
    lmscookiecourses_cmd,
    lmscookieoff_cmd,
    lmscookiesync_cmd,
)
from .handlers.tasks import (
    add_attachment_document,
    add_attachment_done,
    add_attachment_invalid,
    add_attachment_photo,
    add_cancel,
    add_date_typed,
    add_description_skip,
    add_description_typed,
    add_start,
    add_subject_chosen,
    add_time_skip,
    add_time_typed,
    add_title_typed,
    all_cmd,
    delete_chosen,
    delete_cmd,
    done_chosen,
    done_cmd,
    edittask_attachment_clear,
    edittask_attachment_document,
    edittask_attachment_done,
    edittask_attachment_invalid,
    edittask_attachment_photo,
    edittask_date_typed,
    edittask_description_clear,
    edittask_description_typed,
    edittask_field_chosen,
    edittask_picked,
    edittask_start,
    edittask_subject_chosen,
    edittask_time_skip,
    edittask_time_typed,
    edittask_title_typed,
    taskdesc_chosen,
    taskfile_chosen,
    taskfile_cmd,
    today_cmd,
    week_cmd,
)
from .handlers.schedule import (
    copyschedule_cmd,
    copyschedule_go,
    copyschedule_source_chosen,
    copyschedule_target_chosen,
    editschedule_field_chosen,
    editschedule_owner_chosen,
    editschedule_picked,
    editschedule_room_typed,
    editschedule_start,
    editschedule_subject_chosen,
    editschedule_time_typed,
    editschedule_weekday_chosen,
    schedule_add_start,
    schedule_cancel,
    schedule_day_chosen,
    schedule_day_start,
    schedule_delete_chosen,
    schedule_delete_owner_chosen,
    schedule_delete_cmd,
    schedule_room_typed,
    schedule_subject_chosen,
    schedule_target_chosen,
    schedule_time_typed,
    schedule_today_cmd,
    schedule_week_cmd,
    schedule_weekday_chosen,
    permissions_callback,
    permissions_cmd,
)
from .handlers.roomphotos import (
    addroomphoto_document_received,
    addroomphoto_not_a_photo,
    addroomphoto_photo_received,
    addroomphoto_room_typed,
    addroomphoto_start,
    addroomphoto_target_chosen,
    roomphotos_cmd,
    testphoto_chosen,
    testphoto_cmd,
)
from .handlers.attendance import morning_poll_answer
from .handlers.calendar import (
    academic_year,
    calendar_cmd,
    calendar_day_tap,
    calendar_nav,
    calendar_noop,
    private_task_description,
    private_task_file,
)
from .handlers.admin import (
    activity_cmd,
    backupnow_cmd,
    dbstatus_cmd,
    exportdb_cmd,
    lmsstatus_cmd,
    lmsusers_cmd,
    newsemester_callback,
    newsemester_cmd,
    testmorning_cmd,
    users_cmd,
    viewschedule_chosen,
    viewschedule_cmd,
)
from .handlers.syllabus import syllabus_callback, syllabus_cmd
from .handlers.deadlines import deadlines_callback, deadlines_cmd
from .handlers import announce as announce_h
from .handlers.groupset import morning_off_cmd, morning_on_cmd, settings_callback, settings_cmd
from .handlers.roles import roles_cmd, roles_off_cmd, roles_on_cmd, setrole_cmd, unrole_cmd
from .handlers.anon import anon_callback, anon_cmd, anon_log_cmd, anon_off_cmd, anon_on_cmd, anon_text
from .handlers.social import call_cmd, set_report_cmd, topactions_cmd, track_group_members, sethere_cmd
from .handlers.transcribe import handle_transcribe
from .handlers.translate import handle_translate_reply, inline_translate
from .handlers.media import handle_media_link, youtube_download_chosen
from .handlers.reminders import (
    remind_cancel,
    remind_custom_date_typed,
    remind_custom_time_typed,
    remind_daily_time_typed,
    remind_start,
    remind_text_typed,
    remind_weekly_day_chosen,
    remind_weekly_time_typed,
    remind_when_chosen,
    reminder_confirm_chosen,
    reminder_delete_chosen,
    reminder_snooze_chosen,
    reminders_cmd,
)
from .handlers.birthdays import (
    addbirthday_cancel,
    addbirthday_date_typed,
    addbirthday_start,
    addbirthday_target_chosen,
    birthday_delete_chosen,
    birthday_filter_chosen,
    birthdays_cmd,
    importbirthdays_cancel,
    importbirthdays_start,
    importbirthdays_text,
    nextbirthday_cmd,
)

from .jobs import (
    backup_to_secondary,
    backup_to_tertiary,
    check_adaptive_schedule,
    check_adaptive_tasks,
    check_lesson_reminders,
    check_reminders,
    check_task_deadline_reminders,
    send_morning_poll_job,
    sync_edx_job,
    sync_lms_job,
)


def main():
    if not BOT_TOKEN:
        raise SystemExit(
            "BOT_TOKEN is not set. Set it as an environment variable "
            "(locally: export BOT_TOKEN=...; on Render: Environment tab)."
        )
    init_db()
    start_health_check_server()
    async def _post_init(application):
        # The "/" command menu is generated from bot_commands.py. Failure here
        # must never stop the bot.
        try:
            await sync_commands(application.bot, ADMIN_IDS)
        except Exception as e:
            logger.warning("Could not update the command menu: %s", e)
        # Puts an "Открыть" button next to the message box in private chats
        # that launches the Mini App.
        if not WEBAPP_URL:
            return
        try:
            await application.bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="Открыть", web_app=WebAppInfo(url=WEBAPP_URL))
            )
            logger.info("Mini App menu button set to %s", WEBAPP_URL)
        except Exception as e:
            logger.warning("Could not set Mini App menu button: %s", e)

    async def _on_error(update, context):
        # "Conflict" = another copy of this bot is polling with the same token
        # (typically the old instance during a deploy, or a second service /
        # a computer still running it). One short line instead of a full
        # traceback every second.
        if isinstance(context.error, Conflict):
            logger.warning(
                "Telegram Conflict: another instance is polling with the same BOT_TOKEN. "
                "Harmless for a minute during a deploy; if it persists, stop the other copy."
            )
            return
        logger.error("Unhandled error", exc_info=context.error)

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(_post_init)
        # A slow handler (a video download, the AI, an upload) used to hold up
        # everyone else's commands: updates are now processed concurrently.
        .concurrent_updates(16)
        .connection_pool_size(32)
        .pool_timeout(10)
        .connect_timeout(10)
        .read_timeout(20)
        .write_timeout(30)
        .build()
    )
    app.add_error_handler(_on_error)

    # free-text steps of the dialogs; a tap on a menu button is never taken as the answer
    TEXT_INPUT = filters.TEXT & ~filters.COMMAND & ~MENU_TEXT

    add_conv = ConversationHandler(
        entry_points=[CommandHandler("add", add_start), MessageHandler(menu_entry(K.T_ADD), add_start)],
        allow_reentry=True,
        states={
            CHOOSING_SUBJECT: [CallbackQueryHandler(add_subject_chosen, pattern="^addsub:")],
            TYPING_TITLE: [MessageHandler(TEXT_INPUT, add_title_typed)],
            TYPING_DESCRIPTION: [
                CallbackQueryHandler(add_description_skip, pattern="^nodesc$"),
                MessageHandler(TEXT_INPUT, add_description_typed),
            ],
            TYPING_DATE: [MessageHandler(TEXT_INPUT, add_date_typed)],
            TYPING_TIME: [
                CallbackQueryHandler(add_time_skip, pattern="^notime$"),
                MessageHandler(TEXT_INPUT, add_time_typed),
            ],
            TYPING_ATTACHMENT: [
                CallbackQueryHandler(add_attachment_done, pattern="^attachdone$"),
                MessageHandler(filters.PHOTO, add_attachment_photo),
                MessageHandler(filters.Document.ALL, add_attachment_document),
                MessageHandler(~filters.COMMAND & ~MENU_TEXT, add_attachment_invalid),
            ],
        },
        fallbacks=[CommandHandler("cancel", add_cancel)],
    )

    schedule_add_conv = ConversationHandler(
        entry_points=[CommandHandler("schedule_add", schedule_add_start), MessageHandler(menu_entry(K.S_ADD), schedule_add_start)],
        allow_reentry=True,
        states={
            CHOOSING_TARGET_USER: [CallbackQueryHandler(schedule_target_chosen, pattern="^schtgt:")],
            SCH_WEEKDAY: [CallbackQueryHandler(schedule_weekday_chosen, pattern="^schwd:")],
            SCH_SUBJECT: [CallbackQueryHandler(schedule_subject_chosen, pattern="^schsub:")],
            SCH_TIME: [MessageHandler(TEXT_INPUT, schedule_time_typed)],
            SCH_ROOM: [MessageHandler(TEXT_INPUT, schedule_room_typed)],
        },
        fallbacks=[CommandHandler("cancel", schedule_cancel)],
    )

    addroomphoto_conv = ConversationHandler(
        entry_points=[CommandHandler("addroomphoto", addroomphoto_start), MessageHandler(menu_entry(K.S_PHOTO_ADD), addroomphoto_start)],
        allow_reentry=True,
        states={
            PHOTO_TARGET_USER: [CallbackQueryHandler(addroomphoto_target_chosen, pattern="^phtgt:")],
            PHOTO_ROOM_NAME: [MessageHandler(TEXT_INPUT, addroomphoto_room_typed)],
            PHOTO_WAITING: [
                MessageHandler(filters.PHOTO, addroomphoto_photo_received),
                MessageHandler(filters.Document.IMAGE, addroomphoto_document_received),
                MessageHandler(~filters.COMMAND & ~MENU_TEXT, addroomphoto_not_a_photo),
            ],
        },
        fallbacks=[CommandHandler("cancel", schedule_cancel)],
    )

    edittask_conv = ConversationHandler(
        entry_points=[CommandHandler("edittask", edittask_start), MessageHandler(menu_entry(K.T_EDIT), edittask_start)],
        allow_reentry=True,
        states={
            EDIT_TASK_PICK: [CallbackQueryHandler(edittask_picked, pattern="^edittask:")],
            EDIT_TASK_FIELD: [CallbackQueryHandler(edittask_field_chosen, pattern="^editfield:")],
            EDIT_TASK_SUBJECT: [CallbackQueryHandler(edittask_subject_chosen, pattern="^edittasksub:")],
            EDIT_TASK_TITLE: [MessageHandler(TEXT_INPUT, edittask_title_typed)],
            EDIT_TASK_DATE: [MessageHandler(TEXT_INPUT, edittask_date_typed)],
            EDIT_TASK_TIME: [
                CallbackQueryHandler(edittask_time_skip, pattern="^edittasktime:none$"),
                MessageHandler(TEXT_INPUT, edittask_time_typed),
            ],
            EDIT_TASK_DESCRIPTION: [
                CallbackQueryHandler(edittask_description_clear, pattern="^edittaskdesc:none$"),
                MessageHandler(TEXT_INPUT, edittask_description_typed),
            ],
            EDIT_TASK_ATTACHMENT: [
                CallbackQueryHandler(edittask_attachment_clear, pattern="^edittaskattach:clear$"),
                CallbackQueryHandler(edittask_attachment_done, pattern="^edittaskattach:done$"),
                MessageHandler(filters.PHOTO, edittask_attachment_photo),
                MessageHandler(filters.Document.ALL, edittask_attachment_document),
                MessageHandler(~filters.COMMAND & ~MENU_TEXT, edittask_attachment_invalid),
            ],
        },
        fallbacks=[CommandHandler("cancel", add_cancel)],
    )

    editschedule_conv = ConversationHandler(
        entry_points=[CommandHandler("editschedule", editschedule_start), MessageHandler(menu_entry(K.S_EDIT), editschedule_start)],
        allow_reentry=True,
        states={
            EDIT_LESSON_PICK: [
                CallbackQueryHandler(editschedule_owner_chosen, pattern="^edowner:"),
                CallbackQueryHandler(editschedule_picked, pattern="^editlesson:"),
            ],
            EDIT_LESSON_FIELD: [CallbackQueryHandler(editschedule_field_chosen, pattern="^editlfield:")],
            EDIT_LESSON_WEEKDAY: [CallbackQueryHandler(editschedule_weekday_chosen, pattern="^editlwd:")],
            EDIT_LESSON_SUBJECT: [CallbackQueryHandler(editschedule_subject_chosen, pattern="^editlsub:")],
            EDIT_LESSON_TIME: [MessageHandler(TEXT_INPUT, editschedule_time_typed)],
            EDIT_LESSON_ROOM: [MessageHandler(TEXT_INPUT, editschedule_room_typed)],
        },
        fallbacks=[CommandHandler("cancel", schedule_cancel)],
    )

    remind_conv = ConversationHandler(
        entry_points=[CommandHandler("remind", remind_start), MessageHandler(menu_entry(K.R_ADD), remind_start)],
        allow_reentry=True,
        states={
            REMIND_TEXT: [MessageHandler(TEXT_INPUT, remind_text_typed)],
            REMIND_WHEN: [CallbackQueryHandler(remind_when_chosen, pattern="^remwhen:")],
            REMIND_DAILY_TIME: [MessageHandler(TEXT_INPUT, remind_daily_time_typed)],
            REMIND_WEEKLY_DAY: [CallbackQueryHandler(remind_weekly_day_chosen, pattern="^remwd:")],
            REMIND_WEEKLY_TIME: [MessageHandler(TEXT_INPUT, remind_weekly_time_typed)],
            REMIND_CUSTOM_DATE: [MessageHandler(TEXT_INPUT, remind_custom_date_typed)],
            REMIND_CUSTOM_TIME: [MessageHandler(TEXT_INPUT, remind_custom_time_typed)],
        },
        fallbacks=[CommandHandler("cancel", remind_cancel)],
    )

    addbirthday_conv = ConversationHandler(
        entry_points=[CommandHandler("addbirthday", addbirthday_start), MessageHandler(menu_entry(K.B_ADD), addbirthday_start)],
        allow_reentry=True,
        states={
            BDAY_TARGET: [CallbackQueryHandler(addbirthday_target_chosen, pattern="^bdaytarget:")],
            BDAY_DATE: [MessageHandler(TEXT_INPUT, addbirthday_date_typed)],
        },
        fallbacks=[CommandHandler("cancel", addbirthday_cancel)],
    )

    announce_conv = ConversationHandler(
        entry_points=[CommandHandler("announce", announce_h.announce_start),
                      MessageHandler(menu_entry(K.M_ANNOUNCE), announce_h.announce_start)],
        allow_reentry=True,
        states={
            AN_GROUP: [CallbackQueryHandler(announce_h.group_chosen, pattern="^an:g:")],
            AN_TOPIC: [CallbackQueryHandler(announce_h.topic_chosen, pattern="^an:t:"),
                       CallbackQueryHandler(announce_h.change_place, pattern="^an:chg$")],
            AN_LINK: [MessageHandler(TEXT_INPUT, announce_h.link_typed),
                      CallbackQueryHandler(announce_h.topics_back, pattern="^an:topics$")],
            AN_TEXT: [MessageHandler(~filters.COMMAND & ~MENU_TEXT & filters.ChatType.PRIVATE, announce_h.text_received),
                      CallbackQueryHandler(announce_h.change_place, pattern="^an:chg$")],
            AN_CONFIRM: [CallbackQueryHandler(announce_h.option_toggled, pattern="^an:o:(pin|snd|call)$"),
                         CallbackQueryHandler(announce_h.edit_text, pattern="^an:edit$"),
                         CallbackQueryHandler(announce_h.change_place, pattern="^an:chg$"),
                         CallbackQueryHandler(announce_h.go, pattern="^an:go$")],
        },
        fallbacks=[CallbackQueryHandler(announce_h.cancel_pressed, pattern="^an:x$"),
                   CommandHandler("cancel", announce_h.cancel_cmd),
                   CallbackQueryHandler(announce_h.stale_pressed, pattern="^an:")],
    )

    lms_conv = ConversationHandler(
        entry_points=[CommandHandler("lms", lms_start), MessageHandler(menu_entry(K.T_LMS), lms_start)],
        allow_reentry=True,
        states={
            LMS_URL: [
                MessageHandler(filters.Document.ALL, lms_file_received),
                MessageHandler(TEXT_INPUT, lms_url_typed),
            ],
        },
        fallbacks=[CommandHandler("cancel", lms_cancel)],
    )

    lmscookie_conv = ConversationHandler(
        entry_points=[CommandHandler("lmscookie", lmscookie_start), MessageHandler(menu_entry(K.L_EDX), lmscookie_start)],
        allow_reentry=True,
        states={
            EDX_COOKIE: [MessageHandler(TEXT_INPUT, lmscookie_typed)],
        },
        fallbacks=[CommandHandler("cancel", lmscookie_cancel)],
    )

    importbirthdays_conv = ConversationHandler(
        entry_points=[CommandHandler("importbirthdays", importbirthdays_start), MessageHandler(menu_entry(K.B_IMPORT), importbirthdays_start)],
        allow_reentry=True,
        states={
            BDAY_IMPORT: [MessageHandler(TEXT_INPUT, importbirthdays_text)],
        },
        fallbacks=[CommandHandler("cancel", importbirthdays_cancel)],
    )

    # ----------------------------------------------------
    # Основные хэндлеры бота
    # ----------------------------------------------------
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("menu", menu_cmd))
    app.add_handler(CommandHandler("hidemenu", hide_menu))
    app.add_handler(CommandHandler("gpa", gpa_section_cmd))
    app.add_handler(CommandHandler("risk", risk_cmd))
    app.add_handler(CommandHandler("app", app_cmd))
    app.add_handler(CommandHandler("weather", weather_cmd))
    app.add_handler(add_conv)
    app.add_handler(schedule_add_conv)
    app.add_handler(addroomphoto_conv)
    app.add_handler(edittask_conv)
    app.add_handler(editschedule_conv)
    app.add_handler(remind_conv)
    app.add_handler(CommandHandler("reminders", reminders_cmd))
    app.add_handler(CallbackQueryHandler(reminder_delete_chosen, pattern="^remdel:"))
    app.add_handler(CallbackQueryHandler(reminder_snooze_chosen, pattern="^remsnooze:"))
    app.add_handler(CallbackQueryHandler(reminder_confirm_chosen, pattern="^remconfirm:"))
    # before the menu router: their menu buttons must reach the dialog first
    app.add_handler(lms_conv)
    app.add_handler(announce_conv)
    app.add_handler(CallbackQueryHandler(announce_h.stale_pressed, pattern="^an:"))  # buttons of a dialog that is over
    app.add_handler(lmscookie_conv)
    app.add_handler(addbirthday_conv)
    app.add_handler(importbirthdays_conv)
    # button menu (its dialog buttons are entry points of the conversations above) + GPA tools
    app.add_handler(gpa_reset_handler(), group=-1)
    app.add_handler(menu_handler())
    app.add_handler(CallbackQueryHandler(gpa_callback, pattern="^gpa:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & ~MENU_TEXT, gpa_text), group=2)
    app.add_handler(CommandHandler("birthdays", birthdays_cmd))
    app.add_handler(CommandHandler("nextbirthday", nextbirthday_cmd))
    app.add_handler(CallbackQueryHandler(birthday_delete_chosen, pattern="^bdaydel:"))
    app.add_handler(CallbackQueryHandler(birthday_filter_chosen, pattern="^bdayfilter:"))
    app.add_handler(CommandHandler("today", today_cmd))
    app.add_handler(CommandHandler("week", week_cmd))
    app.add_handler(CommandHandler("all", all_cmd))
    app.add_handler(CommandHandler("done", done_cmd))
    app.add_handler(CallbackQueryHandler(done_chosen, pattern="^done:"))
    app.add_handler(CommandHandler("delete", delete_cmd))
    app.add_handler(CallbackQueryHandler(delete_chosen, pattern="^del:"))
    app.add_handler(CommandHandler("taskfile", taskfile_cmd))
    app.add_handler(CallbackQueryHandler(taskfile_chosen, pattern="^taskfile:"))
    app.add_handler(CallbackQueryHandler(taskdesc_chosen, pattern="^taskdesc:"))
    app.add_handler(CallbackQueryHandler(private_task_description, pattern="^etaskdesc:"))
    app.add_handler(CallbackQueryHandler(private_task_file, pattern="^etaskfile:"))
    app.add_handler(CommandHandler("calendar", calendar_cmd))
    app.add_handler(PollAnswerHandler(morning_poll_answer))
    app.add_handler(CommandHandler("syllabus", syllabus_cmd))
    app.add_handler(CallbackQueryHandler(syllabus_callback, pattern="^syl:"))
    app.add_handler(CallbackQueryHandler(calendar_nav, pattern="^cal:"))
    app.add_handler(CallbackQueryHandler(academic_year, pattern="^acad:"))
    app.add_handler(CallbackQueryHandler(calendar_day_tap, pattern="^day:"))
    app.add_handler(CallbackQueryHandler(calendar_noop, pattern="^noop$"))
    app.add_handler(CommandHandler("schedule", schedule_today_cmd))
    app.add_handler(CommandHandler("schedule_week", schedule_week_cmd))
    app.add_handler(CommandHandler("schedule_day", schedule_day_start))
    app.add_handler(CallbackQueryHandler(schedule_day_chosen, pattern="^schday:"))
    app.add_handler(CommandHandler("schedule_delete", schedule_delete_cmd))
    app.add_handler(CallbackQueryHandler(schedule_delete_owner_chosen, pattern="^sdowner:"))
    app.add_handler(CallbackQueryHandler(schedule_delete_chosen, pattern="^schdel:"))
    app.add_handler(CommandHandler("roomphotos", roomphotos_cmd))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(CommandHandler("dbstatus", dbstatus_cmd))
    app.add_handler(CommandHandler("audience", audience_cmd))
    app.add_handler(CallbackQueryHandler(audience_callback, pattern="^aud:"))
    app.add_handler(CommandHandler("vacation", vacation_cmd))
    app.add_handler(CallbackQueryHandler(vacation_callback, pattern="^vac:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & ~MENU_TEXT & filters.ChatType.PRIVATE, vacation_text), group=3)
    app.add_handler(CommandHandler("newsemester", newsemester_cmd))
    app.add_handler(CallbackQueryHandler(newsemester_callback, pattern="^nsem:"))
    app.add_handler(CommandHandler("lmsoff", lmsoff_cmd))
    app.add_handler(CommandHandler("pikachu", pikachu_cmd))
    app.add_handler(CommandHandler("pikachu_off", pikachu_off_cmd))
    app.add_handler(CommandHandler("lmssync", lmssync_cmd))
    app.add_handler(CommandHandler("lmscookieoff", lmscookieoff_cmd))
    app.add_handler(CommandHandler("lmscookiesync", lmscookiesync_cmd))
    app.add_handler(CommandHandler("lmscookiecourses", lmscookiecourses_cmd))
    app.add_handler(CommandHandler("lmsusers", lmsusers_cmd))
    app.add_handler(CommandHandler("lmsstatus", lmsstatus_cmd))
    app.add_handler(CommandHandler("exportdb", exportdb_cmd))
    app.add_handler(CommandHandler("activity", activity_cmd))
    app.add_handler(CommandHandler("settings", settings_cmd))
    app.add_handler(CommandHandler("deadlines", deadlines_cmd))
    app.add_handler(CallbackQueryHandler(deadlines_callback, pattern="^dl:"))
    app.add_handler(CallbackQueryHandler(settings_callback, pattern="^gs:"))
    app.add_handler(CommandHandler("morning_off", morning_off_cmd))
    app.add_handler(CommandHandler("morning_on", morning_on_cmd))
    app.add_handler(CommandHandler("roles", roles_cmd))
    app.add_handler(CommandHandler("roles_on", roles_on_cmd))
    app.add_handler(CommandHandler("roles_off", roles_off_cmd))
    app.add_handler(CommandHandler("setrole", setrole_cmd))
    app.add_handler(CommandHandler("unrole", unrole_cmd))
    app.add_handler(CommandHandler("anon", anon_cmd))
    app.add_handler(CommandHandler("anon_off", anon_off_cmd))
    app.add_handler(CommandHandler("anon_on", anon_on_cmd))
    app.add_handler(CommandHandler("anon_log", anon_log_cmd))
    app.add_handler(CallbackQueryHandler(anon_callback, pattern="^anon:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE, anon_text), group=1)
    app.add_handler(CommandHandler("backupnow", backupnow_cmd))
    app.add_handler(CommandHandler("viewschedule", viewschedule_cmd))
    app.add_handler(CallbackQueryHandler(viewschedule_chosen, pattern="^viewsch:"))
    app.add_handler(CommandHandler("testphoto", testphoto_cmd))
    app.add_handler(CallbackQueryHandler(testphoto_chosen, pattern="^testph:"))
    app.add_handler(CommandHandler("testmorning", testmorning_cmd))

    # --- НОВЫЕ ХЭНДЛЕРЫ ---
    app.add_handler(CommandHandler("call", call_cmd))
    app.add_handler(CommandHandler("set_report", set_report_cmd))
    app.add_handler(CommandHandler("sethere", sethere_cmd))
    app.add_handler(CommandHandler("copyschedule", copyschedule_cmd))
    app.add_handler(CallbackQueryHandler(copyschedule_source_chosen, pattern="^cpsrc:"))
    app.add_handler(CallbackQueryHandler(copyschedule_target_chosen, pattern="^cptgt:"))
    app.add_handler(CallbackQueryHandler(copyschedule_go, pattern="^cpgo:"))
    app.add_handler(CommandHandler(["permissions", "allow_schedule"], permissions_cmd))
    app.add_handler(CallbackQueryHandler(permissions_callback, pattern="^perm(u|t|all|back)"))

    # ----------------------------------------------------
    # Модули расширений (Голос / Перевод)
    # ----------------------------------------------------
    # Журнал действий: кто какую команду/кнопку нажал (до всех остальных обработчиков)
    app.add_handler(activity_handler(), group=-2)
    # topics of forum groups and who joins or leaves (for /announce and the call)
    app.add_handler(MessageHandler(filters.ChatType.GROUPS, announce_h.track_group_events), group=-3)

    # Автоматическое отслеживание ВСЕХ участников группы (для созыва)
    app.add_handler(
        MessageHandler(filters.ChatType.GROUPS & ~filters.COMMAND, track_group_members),
        group=-1
    )
    if TRANSCRIBE_ENABLED and requests is not None:
        app.add_handler(
            MessageHandler(
                filters.VOICE | filters.AUDIO | filters.VIDEO_NOTE | filters.VIDEO,
                handle_transcribe,
            )
        )
        logger.info("Voice/audio/video transcription enabled (Groq).")
    elif GROQ_API_KEY and requests is None:
        logger.warning(
            "GROQ_API_KEY is set but the 'requests' package isn't installed — "
            "transcription is disabled. Run: pip install -r requirements.txt"
        )

    app.add_handler(
        MessageHandler(
            filters.TEXT
            & filters.Regex(
                r"https?://(?:www\.|vt\.|vm\.|m\.)?"
                r"(?:instagram\.com|instagr\.am|tiktok\.com|twitter\.com|x\.com|"
                r"youtube\.com|youtu\.be)/\S+"
            )
            & ~filters.COMMAND,
            handle_media_link,
        )
    )
    app.add_handler(CallbackQueryHandler(youtube_download_chosen, pattern="^ytdl:"))
    if MEDIA_DOWNLOAD_ENABLED:
        logger.info("Media downloader enabled (Instagram/TikTok/Twitter/YouTube).")
    else:
        logger.warning(
            "yt-dlp isn't installed — the media downloader is disabled. "
            "Run: pip install -r requirements.txt"
        )

    app.add_handler(
        MessageHandler(
            filters.TEXT & filters.REPLY & ~filters.COMMAND,
            handle_translate_reply,
        )
    )
    app.add_handler(CommandHandler("topactions", topactions_cmd))

    logger.info("Fun reply-actions enabled (%d actions).", len(ACTIONS))

    if TRANSLATE_ENABLED and requests is not None:
        app.add_handler(InlineQueryHandler(inline_translate))
        logger.info("Reply-to-translate and inline translation enabled (Groq).")

    # ----------------------------------------------------
    # Планировщик задач (JobQueue)
    # ----------------------------------------------------
    # Расписание и напоминание о заданиях теперь адаптивные: в личке время
    # отправки подстраивается под первую пару конкретного человека сегодня
    # (см. check_adaptive_schedule / check_adaptive_tasks), в группах — как
    # раньше, статично в 07:30/08:00. Поэтому вместо двух run_daily — две
    # поминутные проверки, как уже сделано для check_lesson_reminders.
    # Staggered `first=` offsets (5/15/25/35s) so these don't all land on the
    # same wall-clock second every minute and contend for the scheduler's
    # executor — when they piled up together, a slow job earlier in the
    # batch could push a later one past APScheduler's misfire grace window
    # and cause that entire run to be skipped outright (seen in production:
    # a reminder's exact-minute check got silently dropped this way).
    app.job_queue.run_repeating(check_adaptive_schedule, interval=60, first=5)
    app.job_queue.run_repeating(check_adaptive_tasks, interval=60, first=15)
    # Новый ежедневный утренний опрос (07:45 Вт-Сб)
    app.job_queue.run_daily(
        send_morning_poll_job,
        time=dtime(hour=POLL_HOUR, minute=POLL_MINUTE, tzinfo=TIMEZONE),
        days=(2, 3, 4, 5, 6),  # PTB: 0 = воскресенье, значит Вт-Сб
    )
    app.job_queue.run_repeating(check_lesson_reminders, interval=60, first=25)
    app.job_queue.run_repeating(check_reminders, interval=60, first=35)
    app.job_queue.run_repeating(check_task_deadline_reminders, interval=60, first=45)
    # LMS deadlines -> shared task list every 10 min (only for people who connected /lms)
    app.job_queue.run_repeating(sync_lms_job, interval=1800, first=120)
    app.job_queue.run_repeating(sync_edx_job, interval=1800, first=130)
    # Multi-database backup (no-op unless DATABASE_URL_BACKUP2/3 are set —
    # see config.py). Every 6 hours into the first backup, once a night
    # (00:00 Almaty time) into the second.
    app.job_queue.run_repeating(flush_activity_job, interval=60, first=60)
    app.job_queue.run_repeating(backup_to_secondary, interval=6 * 3600, first=300)
    app.job_queue.run_daily(backup_to_tertiary, time=dtime(hour=0, minute=0, tzinfo=TIMEZONE))

    logger.info("Bot starting (polling)...")
    app.run_polling()


if __name__ == "__main__":
    main()

