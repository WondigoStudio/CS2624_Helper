"""SQLite/Postgres storage layer: connection helper, schema creation and
migrations, and every read/write query used by the bot."""

import calendar
import os
import re
import sqlite3
import threading
import time
from datetime import date

from telegram import Update

from .config import (
    DATABASE_URL,
    DATABASE_URL_BACKUP2,
    DATABASE_URL_BACKUP3,
    DB_PATH,
    USE_POSTGRES,
    logger,
    psycopg2,
)
from .utils import is_task_overdue, now_kz, room_base

# --- Multi-database failover --------------------------------------------
# Postgres only. _DB_URLS is the priority order: the primary (DATABASE_URL)
# first, then whichever backups are configured. db() always tries the
# currently "active" one first; if it can't connect, it tries the next one
# down the list and — if that works — sticks with it as the new active DB
# until something explicitly switches back (see get_db_status below: there
# is no automatic switch-back, because data written during an outage lives
# only on the failover DB and would need a conscious merge before it's safe
# to call the original primary authoritative again).
_DB_URLS = [u for u in (DATABASE_URL, DATABASE_URL_BACKUP2, DATABASE_URL_BACKUP3) if u]
_active_db_index = 0


def _connect_pg(url: str):
    return psycopg2.connect(
        url,
        cursor_factory=psycopg2.extras.RealDictCursor,
        connect_timeout=5,
        # notice a connection the host silently dropped (Neon/Render idle
        # timeouts) instead of hanging on it
        keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3,
    )


def _connect_with_failover():
    """(connection, index of the database it belongs to)."""
    global _active_db_index
    last_err = None
    for offset in range(len(_DB_URLS)):
        idx = (_active_db_index + offset) % len(_DB_URLS)
        try:
            conn = _connect_pg(_DB_URLS[idx])
        except Exception as e:
            last_err = e
            logger.warning("Database #%d unreachable, trying next: %s", idx, e)
            continue
        if idx != _active_db_index:
            logger.error(
                "Database failover: switched from #%d to #%d — check what took #%d down "
                "and merge any data written here back before relying on it again.",
                _active_db_index, idx, _active_db_index,
            )
            _active_db_index = idx
        return conn, idx
    raise last_err


# --- Connection pool ------------------------------------------------------
# Opening a Postgres connection (TCP + TLS + auth) to a remote host costs
# 100-300 ms; the bot used to do it for every single query. Idle connections
# are now kept and reused. A connection that the server closed in the
# meantime is detected on first use and replaced transparently.
# The Mini App serves each open window from its own thread, and the bot adds
# its own queries on top: with only 8 spare connections a burst (the whole
# group opening the app before the first lesson) made the extra requests open
# brand-new connections (100-300 ms each) and throw them away afterwards.
_POOL_MAX = int(os.environ.get("DB_POOL_MAX", "16"))
_pool = []  # [(connection, db_index)]
_pool_lock = threading.Lock()


def _pool_take():
    with _pool_lock:
        while _pool:
            conn, idx = _pool.pop()
            if idx == _active_db_index and not conn.closed:
                return conn, idx
            try:
                conn.close()
            except Exception:
                pass
    return None


def _pool_give(conn, idx):
    try:
        if conn.closed or idx != _active_db_index:
            raise RuntimeError("stale")
        conn.rollback()  # never park a connection inside an open transaction
        with _pool_lock:
            if len(_pool) < _POOL_MAX:
                _pool.append((conn, idx))
                return
    except Exception:
        pass
    try:
        conn.close()
    except Exception:
        pass


def get_db_status() -> dict:
    """For an admin /dbstatus command: which DB is currently active and how
    many are configured as failover targets."""
    return {
        "using_postgres": USE_POSTGRES,
        "configured_count": len(_DB_URLS),
        "active_index": _active_db_index,
    }


# --- Read cache for the per-minute jobs -----------------------------------
# The scheduler wakes up every minute and used to run ~8 queries each time,
# which keeps a serverless Postgres (Neon) awake round the clock and burns
# its compute quota. Everything those jobs read is now cached in memory and
# only reloaded after a *write to one of the tables it depends on* (tracked
# per table, in this process — the bot is a single instance) or after
# _CACHE_MAX_AGE as a safety net. Quiet minutes cost zero queries.
_CACHE_MAX_AGE = 30 * 60
_tver = {}          # table -> number of committed writes seen
_ver_lock = threading.Lock()
_cache = {}         # key -> (versions, loaded_at, value)
_WRITE_RE = re.compile(
    r"^\s*(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM)\s+(?:ONLY\s+)?\"?(\w+)", re.I
)
_READ_WORDS = ("SELECT", "PRAGMA", "CREATE", "ALTER", "DROP", "SET", "SHOW", "BEGIN", "COMMIT", "ROLLBACK")


def _track_write(owner, sql: str):
    m = _WRITE_RE.match(sql)
    if m:
        name = m.group(1).lower()
    else:
        words = sql.lstrip().split(None, 1)
        if not words or words[0].upper() in _READ_WORDS:
            return
        name = "*"  # a write we could not attribute to a table: invalidate everything
    owner.__dict__.setdefault("_pending", set()).add(name)


def _flush_writes(owner):
    pending = owner.__dict__.pop("_pending", None)
    if pending:
        with _ver_lock:
            for t in pending:
                _tver[t] = _tver.get(t, 0) + 1


def _versions(tables):
    with _ver_lock:
        # the active DB index is part of the version: after a failover the
        # cache must not keep serving the other database's data
        return tuple(_tver.get(t, 0) for t in tables) + (_tver.get("*", 0), _active_db_index)


_CACHE_MAX_KEYS = 2000  # per-chat / per-user keys can pile up; start over rather than grow forever


def cached_read(key, tables, loader):
    """loader() result, reused until one of `tables` is written."""
    ver = _versions(tables)  # taken BEFORE loading: a write racing the load only causes a harmless reload
    hit = _cache.get(key)
    if hit and hit[0] == ver and time.time() - hit[1] < _CACHE_MAX_AGE:
        return hit[2]
    value = loader()
    if len(_cache) > _CACHE_MAX_KEYS:
        _cache.clear()
    _cache[key] = (ver, time.time(), value)
    return value


class _SQConn(sqlite3.Connection):
    def execute(self, sql, *args):
        _track_write(self, sql)
        return super().execute(sql, *args)

    def executemany(self, sql, *args):
        _track_write(self, sql)
        return super().executemany(sql, *args)

    def commit(self):
        super().commit()
        _flush_writes(self)


def db():
    if USE_POSTGRES:
        taken = _pool_take()
        if taken is None:
            taken = _connect_with_failover()
        return _PGConn(*taken)
    conn = sqlite3.connect(DB_PATH, timeout=10, factory=_SQConn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


class _PGConn:
    """Thin wrapper so the rest of the code (written for sqlite3) can use a
    Postgres connection unchanged: '?' placeholders are translated to '%s',
    and RealDictCursor rows already support row["col"] like sqlite3.Row.
    close() hands the connection back to the pool instead of closing it."""

    def __init__(self, conn, idx=0):
        self._conn = conn
        self._idx = idx
        self._statements = 0  # in the current transaction

    def execute(self, sql, params=()):
        sql = sql.replace("?", "%s")
        _track_write(self, sql)
        for attempt in (0, 1):
            try:
                cur = self._conn.cursor()
                cur.execute(sql, params)
                self._statements += 1
                return cur
            except (psycopg2.OperationalError, psycopg2.InterfaceError):
                # the server dropped an idle pooled connection: replace it and
                # retry — but only if nothing was done on it in this transaction
                if attempt or self._statements:
                    raise
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn, self._idx = _connect_with_failover()

    def commit(self):
        self._conn.commit()
        self._statements = 0
        _flush_writes(self)

    def close(self):
        _pool_give(self._conn, self._idx)


def _existing_columns(conn, table: str) -> set:
    """PRAGMA table_info doesn't exist in Postgres; this works on both."""
    if USE_POSTGRES:
        cur = conn.execute(
            "SELECT column_name AS name FROM information_schema.columns WHERE table_name = ?",
            (table,),
        )
        return {r["name"] for r in cur.fetchall()}
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def init_db(target_url: str = None):
    """With target_url, creates/migrates the schema on that specific
    Postgres database directly (bypassing the active/failover DB) — used to
    make sure a backup database is ready to receive mirrored data before
    the first backup job runs against it."""
    if target_url is not None:
        conn = _PGConn(_connect_pg(target_url), -1)
    else:
        conn = db()
    id_pk = "SERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS tasks (
            id {id_pk},
            chat_id BIGINT NOT NULL,
            subject TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT,
            due_date TEXT NOT NULL,
            due_time TEXT,
            done INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            created_by TEXT,
            attachment_file_id TEXT,
            attachment_kind TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chats (
            chat_id BIGINT PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            updated_at TEXT
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS schedule (
            id {id_pk},
            chat_id BIGINT NOT NULL,
            weekday INTEGER NOT NULL,
            time TEXT NOT NULL,
            subject TEXT NOT NULL,
            room TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS room_photos (
            chat_id BIGINT NOT NULL,
            room TEXT NOT NULL,
            file_id TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'photo',
            PRIMARY KEY (chat_id, room)
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS actions (
            id {id_pk},
            chat_id BIGINT NOT NULL,
            actor_id BIGINT NOT NULL,
            target_id BIGINT NOT NULL,
            action TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    # Таблица разрешенных пользователей для расписания
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schedule_allowed_users (
            user_id BIGINT PRIMARY KEY,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_perms (
            user_id BIGINT NOT NULL,
            perm TEXT NOT NULL,
            PRIMARY KEY (user_id, perm)
        )
        """
    )
    # One-time: people who had the old single "allowed" flag get all three rights.
    if not conn.execute("SELECT 1 FROM user_perms WHERE user_id = 0 AND perm = '_migrated'").fetchone():
        for old in conn.execute("SELECT user_id FROM schedule_allowed_users").fetchall():
            for perm in ("tasks", "schedule", "lms"):
                conn.execute(
                    "INSERT INTO user_perms (user_id, perm) VALUES (?, ?) ON CONFLICT(user_id, perm) DO NOTHING",
                    (old["user_id"], perm),
                )
        conn.execute("INSERT INTO user_perms (user_id, perm) VALUES (0, '_migrated')")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS report_settings (
            chat_id BIGINT PRIMARY KEY,
            enabled BOOLEAN DEFAULT TRUE,
            updated_at TEXT
        )
    """)
    
    # Создание таблицы участников группы
    conn.execute("""
        CREATE TABLE IF NOT EXISTS group_members (
            chat_id BIGINT,
            user_id BIGINT,
            first_name TEXT,
            updated_at TEXT,
            PRIMARY KEY (chat_id, user_id)
        )
    """)
    # Таблица чатов с включенным утренним опросом
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS report_chats (
            chat_id BIGINT PRIMARY KEY,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS reminders (
            id {id_pk},
            chat_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            text TEXT NOT NULL,
            repeat TEXT NOT NULL DEFAULT 'once',
            weekday INTEGER,
            remind_date TEXT,
            time TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            last_sent_date TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS task_attachments (
            id {id_pk},
            task_id INTEGER NOT NULL,
            file_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    # Which LMS calendar events have already been turned into tasks (see
    # lms_sync.py). Kept even after the task is deleted, so a deleted task
    # isn't re-imported on the next sync. signature = what the task looked
    # like when last synced, to notice when the LMS changes the event.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lms_synced (
            uid TEXT PRIMARY KEY,
            task_id INTEGER NOT NULL,
            signature TEXT NOT NULL
        )
        """
    )
    # Each person's own LMS calendar link (contains a personal token). One row
    # per person; see lms_sync.py / handlers/lms.py.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS lms_feeds (
            user_id BIGINT PRIMARY KEY,
            url TEXT NOT NULL,
            added_at TEXT NOT NULL,
            last_sync TEXT,
            error_notified INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    # /pikachu: a personal read-only key for the desktop pet, only its SHA-256 (see pikachu.py)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS pika_keys (user_id BIGINT PRIMARY KEY, key_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)"
    )
    # Each person's own edX (learn.astanait.edu.kz) session cookie — a short-lived
    # substitute for logging in, used to read quiz deadlines off course pages.
    # One row per person; see lms_edx.py / handlers/lmscookie.py.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS edx_cookies (
            user_id BIGINT PRIMARY KEY,
            cookie TEXT NOT NULL,
            added_at TEXT NOT NULL,
            last_sync TEXT,
            error_notified INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    edx_cols = _existing_columns(conn, "edx_cookies")
    if "course_filter" not in edx_cols:
        # Comma-separated keywords (substring match against the edX course
        # name), e.g. "algorithms,cybersecurity" — only courses matching one
        # of them get synced. NULL/empty = every course on the dashboard.
        conn.execute("ALTER TABLE edx_cookies ADD COLUMN course_filter TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_threads (
            chat_id BIGINT PRIMARY KEY,
            thread_id BIGINT NOT NULL
        )
        """
    )
    # Topics of forum groups the bot has seen (the Bot API cannot list them): used by /announce
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_topics (
            chat_id BIGINT NOT NULL,
            thread_id BIGINT NOT NULL,
            name TEXT,
            PRIMARY KEY (chat_id, thread_id)
        )
        """
    )
    # Per-person "done" marks: the task list is shared, but whether YOU have
    # finished a task is yours alone. (tasks.done = 1 is the legacy global
    # flag from before this table existed — still honored, so old finished
    # tasks stay finished for everyone.)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS task_done (
            task_id INTEGER NOT NULL,
            user_id BIGINT NOT NULL,
            done_at TEXT NOT NULL,
            PRIMARY KEY (task_id, user_id)
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS birthdays (
            id {id_pk},
            user_id BIGINT NOT NULL,
            chat_id BIGINT NOT NULL,
            display_name TEXT NOT NULL,
            day INTEGER NOT NULL,
            month INTEGER NOT NULL,
            year INTEGER,
            added_by BIGINT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    existing_cols = _existing_columns(conn, "tasks")
    if "due_time" not in existing_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN due_time TEXT")
    if "created_by" not in existing_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN created_by TEXT")
    if "description" not in existing_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN description TEXT")
    if "attachment_file_id" not in existing_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN attachment_file_id TEXT")
    if "attachment_kind" not in existing_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN attachment_kind TEXT")
    if "description_html" not in existing_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN description_html INTEGER NOT NULL DEFAULT 0")
    if "deadline_notified" not in existing_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN deadline_notified INTEGER NOT NULL DEFAULT 0")
    if "deadline_sent" not in existing_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN deadline_sent TEXT NOT NULL DEFAULT ''")
    # One-time migration: fold each task's old single attachment_file_id
    # (from before multiple attachments were supported) into the new
    # task_attachments table, so nothing already saved gets lost. Guarded by
    # an existence check so it's a no-op on every later startup.
    for old in conn.execute(
        "SELECT id, attachment_file_id, attachment_kind, created_at FROM tasks "
        "WHERE attachment_file_id IS NOT NULL"
    ).fetchall():
        already = conn.execute(
            "SELECT 1 FROM task_attachments WHERE task_id = ?", (old["id"],)
        ).fetchone()
        if already:
            continue
        conn.execute(
            "INSERT INTO task_attachments (task_id, file_id, kind, created_at) "
            "VALUES (?, ?, ?, ?)",
            (old["id"], old["attachment_file_id"], old["attachment_kind"] or "photo",
             old["created_at"]),
        )
    reminder_cols = _existing_columns(conn, "reminders")
    if "awaiting_confirmation" not in reminder_cols:
        conn.execute("ALTER TABLE reminders ADD COLUMN awaiting_confirmation INTEGER NOT NULL DEFAULT 0")
    if "last_nag_at" not in reminder_cols:
        conn.execute("ALTER TABLE reminders ADD COLUMN last_nag_at TEXT")
    room_cols = _existing_columns(conn, "room_photos")
    if "kind" not in room_cols:
        conn.execute("ALTER TABLE room_photos ADD COLUMN kind TEXT NOT NULL DEFAULT 'photo'")
    chat_cols = _existing_columns(conn, "chats")
    for col in ("username", "first_name", "last_name", "updated_at", "chat_type", "chat_title"):
        if col not in chat_cols:
            conn.execute(f"ALTER TABLE chats ADD COLUMN {col} TEXT")
    if USE_POSTGRES:
        # Widen chat_id to BIGINT for anyone whose database was created by
        # an earlier version of this schema that used plain INTEGER —
        # modern Telegram user/chat ids commonly exceed the 32-bit range.
        # Safe/no-op if the column is already BIGINT.
        for table in ("chats", "tasks", "schedule", "room_photos", "reminders", "birthdays"):
            conn.execute(f"ALTER TABLE {table} ALTER COLUMN chat_id TYPE BIGINT")
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS activity_log (
            id {id_pk},
            ts TEXT NOT NULL,
            user_id BIGINT,
            chat_id BIGINT,
            chat_type TEXT,
            chat_title TEXT,
            kind TEXT NOT NULL,
            name TEXT NOT NULL
        )
        """
    )
    # Groups used to be stored under the name of whoever wrote there last, so several
    # groups looked like the same person in every picker. Take the real group titles
    # from the activity log (kept for 30 days) where we already know them.
    conn.execute(
        "UPDATE chats SET chat_title = (SELECT a.chat_title FROM activity_log a WHERE a.chat_id = chats.chat_id "
        "AND a.chat_title IS NOT NULL ORDER BY a.id DESC LIMIT 1) WHERE chat_id < 0 AND chat_title IS NULL"
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS anon_messages (
            id {id_pk},
            ts TEXT NOT NULL,
            sender_id BIGINT NOT NULL,
            target_id BIGINT NOT NULL,
            target_kind TEXT NOT NULL,
            text TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'sent'
        )
        """
    )
    conn.execute("CREATE TABLE IF NOT EXISTS anon_blocks (target_id BIGINT NOT NULL, sender_id BIGINT NOT NULL, PRIMARY KEY (target_id, sender_id))")
    conn.execute("CREATE TABLE IF NOT EXISTS anon_optout (user_id BIGINT PRIMARY KEY)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_anon_sender ON anon_messages (sender_id, ts)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS group_settings (
            chat_id BIGINT PRIMARY KEY,
            roles_enabled INTEGER NOT NULL DEFAULT 0,
            enabled_by BIGINT,
            updated_at TEXT,
            morning_off INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    if "morning_off" not in _existing_columns(conn, "group_settings"):
        conn.execute("ALTER TABLE group_settings ADD COLUMN morning_off INTEGER NOT NULL DEFAULT 0")
    conn.execute("CREATE TABLE IF NOT EXISTS bot_settings (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS chat_send (chat_id BIGINT NOT NULL, kind TEXT NOT NULL, "
        "value INTEGER NOT NULL, PRIMARY KEY (chat_id, kind))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS group_flags (chat_id BIGINT NOT NULL, flag TEXT NOT NULL, "
        "value INTEGER NOT NULL, PRIMARY KEY (chat_id, flag))"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS group_roles (
            chat_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            role TEXT NOT NULL,
            assigned_by BIGINT,
            ts TEXT,
            PRIMARY KEY (chat_id, user_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS absences (
            user_id BIGINT NOT NULL,
            date TEXT NOT NULL,
            time TEXT NOT NULL,
            subject TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'absent',
            source TEXT NOT NULL DEFAULT 'manual',
            PRIMARY KEY (user_id, date, time, subject)
        )
        """
    )
    absence_cols = _existing_columns(conn, "absences")
    if "kind" not in absence_cols:
        conn.execute("ALTER TABLE absences ADD COLUMN kind TEXT NOT NULL DEFAULT 'absent'")
    if "source" not in absence_cols:
        conn.execute("ALTER TABLE absences ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attendance_adjust (
            user_id BIGINT NOT NULL,
            term TEXT NOT NULL,
            attestation INTEGER NOT NULL,
            subject TEXT NOT NULL,
            absent INTEGER NOT NULL DEFAULT 0,
            late INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, term, attestation, subject)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attendance_polls (
            poll_id TEXT PRIMARY KEY,
            date TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS grades (
            user_id BIGINT NOT NULL,
            subject TEXT NOT NULL,
            data TEXT NOT NULL,
            updated_at TEXT,
            PRIMARY KEY (user_id, subject)
        )
        """
    )
    for ddl in (
        "CREATE INDEX IF NOT EXISTS idx_tasks_chat_due ON tasks (chat_id, due_date)",
        "CREATE INDEX IF NOT EXISTS idx_task_done_user ON task_done (user_id)",
        "CREATE INDEX IF NOT EXISTS idx_schedule_chat_wd ON schedule (chat_id, weekday)",
        "CREATE INDEX IF NOT EXISTS idx_schedule_wd_time ON schedule (weekday, time)",
        "CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity_log (ts)",
        "CREATE INDEX IF NOT EXISTS idx_activity_user ON activity_log (user_id, ts)",
    ):
        conn.execute(ddl)
    if USE_POSTGRES:
        try:
            _sync_sequences(lambda sql: conn.execute(sql).fetchall())
        except Exception as e:
            logger.warning("Could not sync id sequences: %s", e)
    conn.commit()
    conn.close()

_chat_seen = {}  # chat_id -> (signature, monotonic time of the last write)
_CHAT_REFRESH_SECONDS = 300


def register_chat(update: Update):
    chat_id = update.effective_chat.id
    chat_type = update.effective_chat.type  # "private", "group", "supergroup", ...
    if chat_id < 0 and chat_id in ignored_chats():  # a group the admin removed from the list
        return
    user = update.effective_user
    username = user.username if user else None
    first_name = user.first_name if user else None
    last_name = user.last_name if user else None
    # Almost every command calls this. Writing the same row to the database on
    # each message is pure overhead, so repeat writes within a few minutes are skipped
    # (a changed name or chat type is written immediately).
    title = update.effective_chat.title if chat_type != "private" else None
    signature = (username, first_name, last_name, chat_type, title)
    seen = _chat_seen.get(chat_id)
    if seen and seen[0] == signature and time.monotonic() - seen[1] < _CHAT_REFRESH_SECONDS:
        return
    _chat_seen[chat_id] = (signature, time.monotonic())
    conn = db()
    conn.execute(
        """
        INSERT INTO chats (chat_id, username, first_name, last_name, updated_at, chat_type, chat_title)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(chat_id) DO UPDATE SET
            username = excluded.username,
            first_name = excluded.first_name,
            last_name = excluded.last_name,
            updated_at = excluded.updated_at,
            chat_type = excluded.chat_type,
            chat_title = excluded.chat_title
        """,
        (chat_id, username, first_name, last_name, now_kz().isoformat(), chat_type, title),
    )
    conn.commit()
    conn.close()


def add_task(chat_id: int, subject: str, title: str, due_date: str, due_time: str = None,
             created_by: str = None, description: str = None, description_html: bool = False) -> int:
    """Returns the new task's id, so the caller can attach files to it via
    add_task_attachment right after creation (see 'Task attachments'
    below — a task can now have any number of attachments, not just one)."""
    conn = db()
    cur = conn.execute(
        "INSERT INTO tasks (chat_id, subject, title, due_date, due_time, created_at, "
        "created_by, description, description_html) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
        (chat_id, subject, title, due_date, due_time, now_kz().isoformat(),
         created_by, description, 1 if description_html else 0),
    )
    row = cur.fetchone()
    task_id = row["id"] if row else None
    conn.commit()
    conn.close()
    return task_id


def update_task_description(task_id: int, description: str, description_html: bool = False):
    conn = db()
    conn.execute(
        "UPDATE tasks SET description = ?, description_html = ? WHERE id = ?",
        (description, 1 if description_html else 0, task_id),
    )
    conn.commit()
    conn.close()


def viewer_for_chat(chat_id: int):
    """Private chats have a positive chat_id equal to the person's user id,
    so "done" marks can be applied for them. Groups (negative ids) have no
    single person behind them — they only see the legacy global flag."""
    return chat_id if chat_id and chat_id > 0 else None


def get_tasks(chat_id: int, only_undone=True, start=None, end=None, viewer_id=None):
    """viewer_id: whose personal "done" marks to apply. Rows come back with
    my_done = 1 if the task is finished for that viewer (their own mark, or
    the legacy global flag); with only_undone=True those rows are left out."""
    vid = viewer_id if viewer_id is not None else -1  # -1 never matches a real user

    def load():
        conn = db()
        q = (
            "SELECT tasks.*, CASE WHEN tasks.done = 1 OR EXISTS ("
            "SELECT 1 FROM task_done td WHERE td.task_id = tasks.id AND td.user_id = ?"
            ") THEN 1 ELSE 0 END AS my_done FROM tasks WHERE chat_id = ?"
        )
        params = [vid, chat_id]
        if only_undone:
            q += (
                " AND done = 0 AND NOT EXISTS ("
                "SELECT 1 FROM task_done td WHERE td.task_id = tasks.id AND td.user_id = ?)"
            )
            params.append(vid)
        if start:
            q += " AND due_date >= ?"
            params.append(start)
        if end:
            q += " AND due_date <= ?"
            params.append(end)
        q += " ORDER BY due_date ASC"
        rows = conn.execute(q, params).fetchall()
        conn.close()
        return rows

    # Opening the list / the Mini App / a calendar month hits this every time;
    # it is re-read only after tasks or task_done are written.
    return list(cached_read(("tasks", chat_id, only_undone, start, end, vid), ("tasks", "task_done"), load))


def mark_done(task_id: int, user_id: int):
    """Marks the task finished for this one person only."""
    conn = db()
    conn.execute(
        "INSERT INTO task_done (task_id, user_id, done_at) VALUES (?, ?, ?) "
        "ON CONFLICT(task_id, user_id) DO NOTHING",
        (task_id, user_id, now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def unmark_done(task_id: int, user_id: int):
    conn = db()
    conn.execute("DELETE FROM task_done WHERE task_id = ? AND user_id = ?", (task_id, user_id))
    conn.commit()
    conn.close()


def done_users_for(task_ids) -> dict:
    """{task_id: {user ids who finished it}} for many tasks in one query."""
    ids = [int(t) for t in task_ids]
    if not ids:
        return {}
    conn = db()
    rows = conn.execute(
        f"SELECT task_id, user_id FROM task_done WHERE task_id IN ({','.join('?' * len(ids))})", ids
    ).fetchall()
    conn.close()
    out = {}
    for r in rows:
        out.setdefault(r["task_id"], set()).add(r["user_id"])
    return out


def users_who_finished(task_id: int) -> set:
    conn = db()
    rows = conn.execute("SELECT user_id FROM task_done WHERE task_id = ?", (task_id,)).fetchall()
    conn.close()
    return {r["user_id"] for r in rows}


def delete_task(task_id: int):
    conn = db()
    conn.execute("DELETE FROM task_done WHERE task_id = ?", (task_id,))
    conn.execute("DELETE FROM task_attachments WHERE task_id = ?", (task_id,))
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()


# whitelisted so it's always a fixed, known column name — never built from
# unsanitized user input, even though it's f-string-interpolated below
_TASK_EDITABLE_FIELDS = {"subject", "title", "due_date", "due_time", "description"}
def update_task_field(task_id: int, field: str, value):
    if field not in _TASK_EDITABLE_FIELDS:
        raise ValueError(f"Not an editable task field: {field}")
    conn = db()
    conn.execute(f"UPDATE tasks SET {field} = ? WHERE id = ?", (value, task_id))
    if field in ("due_date", "due_time"):  # a moved deadline gets its reminders again (also from /edittask)
        conn.execute("UPDATE tasks SET deadline_notified = 0, deadline_sent = '' WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()


def update_task_attachment(task_id: int, file_id, kind):
    conn = db()
    conn.execute(
        "UPDATE tasks SET attachment_file_id = ?, attachment_kind = ? WHERE id = ?",
        (file_id, kind, task_id),
    )
    conn.commit()
    conn.close()


# --- Task attachments ---------------------------------------------------
# A task can have any number of attachments (photos/files), added one at a
# time via /add or /edittask. The old single attachment_file_id/kind columns
# on `tasks` are kept only so existing rows aren't broken — init_db() folds
# any of those into this table on startup (see the migration above) and
# nothing new is written there.

def add_task_attachment(task_id: int, file_id: str, kind: str):
    conn = db()
    conn.execute(
        "INSERT INTO task_attachments (task_id, file_id, kind, created_at) VALUES (?, ?, ?, ?)",
        (task_id, file_id, kind, now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def _attachments_by_task() -> dict:
    """{task_id: [attachment rows]} for ALL tasks, cached until task_attachments
    changes. Formatting a task list used to cost one query per task."""
    def load():
        conn = db()
        rows = conn.execute("SELECT * FROM task_attachments ORDER BY id ASC").fetchall()
        conn.close()
        out = {}
        for r in rows:
            out.setdefault(r["task_id"], []).append(r)
        return out
    return cached_read("attachments_all", ("task_attachments",), load)


def get_task_attachments(task_id: int):
    try:
        task_id = int(task_id)
    except (TypeError, ValueError):
        return []
    return list(_attachments_by_task().get(task_id, ()))


def attachment_counts() -> dict:
    """{task_id: number of attachments} — lets a whole task list be built with no extra queries."""
    return {t: len(v) for t, v in _attachments_by_task().items()}


def clear_task_attachments(task_id: int):
    conn = db()
    conn.execute("DELETE FROM task_attachments WHERE task_id = ?", (task_id,))
    conn.commit()
    conn.close()


def mark_task_deadline_steps(task_id: int, steps_text: str, finished: bool):
    """Remember which reminder steps were handled; `finished` once the last one was."""
    conn = db()
    conn.execute(
        "UPDATE tasks SET deadline_sent = ?, deadline_notified = ? WHERE id = ?",
        (steps_text, 1 if finished else 0, task_id),
    )
    conn.commit()
    conn.close()


def save_lms_feed(user_id: int, url: str):
    conn = db()
    conn.execute(
        "INSERT INTO lms_feeds (user_id, url, added_at, last_sync, error_notified) VALUES (?, ?, ?, ?, 0) "
        "ON CONFLICT(user_id) DO UPDATE SET url = excluded.url, error_notified = 0",
        (user_id, url, now_kz().isoformat(), now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def get_lms_feed(user_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM lms_feeds WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return row


def save_pika_key(user_id: int, key_hash: str):
    conn = db()
    conn.execute(
        "INSERT INTO pika_keys (user_id, key_hash, created_at) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET key_hash = excluded.key_hash, created_at = excluded.created_at",
        (user_id, key_hash, now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def _pika_keys() -> dict:
    """{key hash: user id}, cached: the pet asks every half an hour."""
    def load():
        conn = db()
        rows = conn.execute("SELECT user_id, key_hash FROM pika_keys").fetchall()
        conn.close()
        return {r["key_hash"]: r["user_id"] for r in rows}
    return cached_read("pika_keys", ("pika_keys",), load)


def find_pika_user(key_hash: str):
    return _pika_keys().get(key_hash)


def has_pika_key(user_id: int) -> bool:
    return user_id in _pika_keys().values()


def delete_pika_key(user_id: int) -> bool:
    conn = db()
    cur = conn.execute("DELETE FROM pika_keys WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    return bool(cur.rowcount)


def list_lms_feeds():
    conn = db()
    rows = conn.execute("SELECT * FROM lms_feeds").fetchall()
    conn.close()
    return rows


def delete_lms_feed(user_id: int) -> bool:
    conn = db()
    cur = conn.execute("DELETE FROM lms_feeds WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    return bool(cur.rowcount)


def set_lms_feed_result(user_id: int, ok: bool, error_notified: bool = None):
    """After a sync attempt: stamp last_sync on success; error_notified
    remembers that the person was already told the link stopped working, so
    they get that message once, not every 10 minutes."""
    conn = db()
    if ok:
        conn.execute(
            "UPDATE lms_feeds SET last_sync = ?, error_notified = 0 WHERE user_id = ?",
            (now_kz().isoformat(), user_id),
        )
    elif error_notified is not None:
        conn.execute(
            "UPDATE lms_feeds SET error_notified = ? WHERE user_id = ?",
            (1 if error_notified else 0, user_id),
        )
    conn.commit()
    conn.close()


def save_edx_cookie(user_id: int, cookie: str):
    conn = db()
    conn.execute(
        "INSERT INTO edx_cookies (user_id, cookie, added_at, last_sync, error_notified) VALUES (?, ?, ?, ?, 0) "
        "ON CONFLICT(user_id) DO UPDATE SET cookie = excluded.cookie, error_notified = 0",
        (user_id, cookie, now_kz().isoformat(), now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def get_edx_cookie(user_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM edx_cookies WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return row


def list_edx_cookies():
    conn = db()
    rows = conn.execute("SELECT * FROM edx_cookies").fetchall()
    conn.close()
    return rows


def set_edx_course_filter(user_id: int, filter_text: str):
    """`filter_text` is comma-separated keywords, or None/"" to clear the
    filter and sync every course again. Doesn't touch the cookie itself."""
    conn = db()
    conn.execute(
        "UPDATE edx_cookies SET course_filter = ? WHERE user_id = ?",
        (filter_text or None, user_id),
    )
    conn.commit()
    conn.close()


def delete_edx_cookie(user_id: int) -> bool:
    conn = db()
    cur = conn.execute("DELETE FROM edx_cookies WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    return bool(cur.rowcount)


def set_edx_cookie_result(user_id: int, ok: bool, error_notified: bool = None):
    """Same idea as set_lms_feed_result: stamp last_sync on success;
    error_notified remembers the person was already told the cookie died,
    so they get that message once, not every sync."""
    conn = db()
    if ok:
        conn.execute(
            "UPDATE edx_cookies SET last_sync = ?, error_notified = 0 WHERE user_id = ?",
            (now_kz().isoformat(), user_id),
        )
    elif error_notified is not None:
        conn.execute(
            "UPDATE edx_cookies SET error_notified = ? WHERE user_id = ?",
            (1 if error_notified else 0, user_id),
        )
    conn.commit()
    conn.close()


def find_duplicate_task(subject: str, title: str, due_date: str, due_time):
    """An existing shared task that is the same assignment (same subject,
    title, date and time, ignoring case) — used so the same LMS deadline
    arriving from two people's feeds becomes ONE task."""
    conn = db()
    rows = conn.execute(
        "SELECT * FROM tasks WHERE chat_id = 0 AND subject = ? AND due_date = ?",
        (subject, due_date),
    ).fetchall()
    conn.close()
    want = (title.strip().lower(), due_time or "")
    for r in rows:
        if (r["title"].strip().lower(), r["due_time"] or "") == want:
            return r
    return None


def get_lms_link(uid: str):
    conn = db()
    row = conn.execute("SELECT * FROM lms_synced WHERE uid = ?", (uid,)).fetchone()
    conn.close()
    return row


def get_all_lms_links() -> dict:
    """{uid: row} for every synced LMS event — one query instead of one per event."""
    conn = db()
    rows = conn.execute("SELECT * FROM lms_synced").fetchall()
    conn.close()
    return {r["uid"]: r for r in rows}


def set_lms_link(uid: str, task_id: int, signature: str):
    conn = db()
    conn.execute(
        "INSERT INTO lms_synced (uid, task_id, signature) VALUES (?, ?, ?) "
        "ON CONFLICT(uid) DO UPDATE SET task_id = excluded.task_id, signature = excluded.signature",
        (uid, task_id, signature),
    )
    conn.commit()
    conn.close()


def reset_task_deadline_notified(task_id: int):
    """Called when a task's due date/time is changed, so the reminders
    can fire again for the new deadline."""
    conn = db()
    conn.execute("UPDATE tasks SET deadline_notified = 0, deadline_sent = '' WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()


def _task_index() -> dict:
    def load():
        conn = db()
        rows = conn.execute("SELECT * FROM tasks").fetchall()
        conn.close()
        return {r["id"]: r for r in rows}
    return cached_read("tasks_by_id", ("tasks",), load)


def get_task(task_id: int):
    try:
        task_id = int(task_id)
    except (TypeError, ValueError):
        return None
    return _task_index().get(task_id)


def get_task_dates_in_month(chat_id: int, year: int, month: int, viewer_id=None):
    start = date(year, month, 1).isoformat()
    last_day = calendar.monthrange(year, month)[1]
    end = date(year, month, last_day).isoformat()
    rows = get_tasks(chat_id, only_undone=True, start=start, end=end, viewer_id=viewer_id)
    return {r["due_date"] for r in rows}


def get_overdue_task_dates_in_month(chat_id: int, year: int, month: int, viewer_id=None):
    """Due dates in this month that still have an undone task whose
    deadline has already passed (see is_task_overdue) — used to fade those
    calendar days out instead of tagging them as 'просрочено' in text."""
    start = date(year, month, 1).isoformat()
    last_day = calendar.monthrange(year, month)[1]
    end = date(year, month, last_day).isoformat()
    rows = get_tasks(chat_id, only_undone=True, start=start, end=end, viewer_id=viewer_id)
    return {r["due_date"] for r in rows if is_task_overdue(r)}


def all_chat_ids():
    return [r["chat_id"] for r in list_known_users()]


def _all_lessons():
    """Whole timetable, cached until `schedule` changes."""
    def load():
        conn = db()
        rows = conn.execute("SELECT * FROM schedule").fetchall()
        conn.close()
        return rows
    return cached_read("schedule_all", ("schedule",), load)


def first_lesson_times(weekday: int) -> dict:
    """{chat_id: earliest lesson time that weekday} for everyone (from the cache)."""
    out = {}
    for r in _all_lessons():
        if r["weekday"] == weekday and (r["chat_id"] not in out or r["time"] < out[r["chat_id"]]):
            out[r["chat_id"]] = r["time"]
    return out


def lessons_starting_at(weekday: int, time_str: str):
    """Every lesson (all chats) that starts exactly at time_str that weekday."""
    return [r for r in _all_lessons() if r["weekday"] == weekday and r["time"] == time_str]


def get_chat_thread(chat_id: int):
    """Topic (message_thread_id) of a forum supergroup where the bot's daily
    messages go, or None for the default (General / ordinary chat)."""
    def load():
        conn = db()
        rows = conn.execute("SELECT chat_id, thread_id FROM chat_threads").fetchall()
        conn.close()
        return {r["chat_id"]: r["thread_id"] for r in rows}
    return cached_read("chat_threads_all", ("chat_threads",), load).get(chat_id)


def set_chat_thread(chat_id: int, thread_id):
    conn = db()
    if thread_id is None:
        conn.execute("DELETE FROM chat_threads WHERE chat_id = ?", (chat_id,))
    else:
        conn.execute(
            "INSERT INTO chat_threads (chat_id, thread_id) VALUES (?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET thread_id = excluded.thread_id",
            (chat_id, thread_id),
        )
    conn.commit()
    conn.close()


def remember_topic(chat_id: int, thread_id: int, name=None):
    """Remember a topic of a forum group. A real name is never overwritten by an empty one."""
    conn = db()
    if name:
        conn.execute(
            "INSERT INTO chat_topics (chat_id, thread_id, name) VALUES (?, ?, ?) "
            "ON CONFLICT(chat_id, thread_id) DO UPDATE SET name = excluded.name",
            (chat_id, thread_id, name),
        )
    else:
        conn.execute(
            "INSERT INTO chat_topics (chat_id, thread_id, name) VALUES (?, ?, NULL) "
            "ON CONFLICT(chat_id, thread_id) DO NOTHING",
            (chat_id, thread_id),
        )
    conn.commit()
    conn.close()


def list_topics(chat_id: int) -> list:
    """[(thread_id, name or None)] of the topics the bot has seen in this group."""
    conn = db()
    rows = conn.execute("SELECT thread_id, name FROM chat_topics WHERE chat_id = ? ORDER BY thread_id", (chat_id,)).fetchall()
    conn.close()
    return [(r["thread_id"], r["name"]) for r in rows]


def remove_group_member(chat_id: int, user_id: int):
    conn = db()
    conn.execute("DELETE FROM group_members WHERE chat_id = ? AND user_id = ?", (chat_id, user_id))
    conn.commit()
    conn.close()


def list_group_members(chat_id: int) -> list:
    """[(user_id, first_name)] of the people the bot has seen writing in this group."""
    conn = db()
    rows = conn.execute("SELECT user_id, first_name FROM group_members WHERE chat_id = ?", (chat_id,)).fetchall()
    conn.close()
    return [(r["user_id"], r["first_name"]) for r in rows]


def list_known_users():
    def load():
        conn = db()
        rows = conn.execute("SELECT * FROM chats ORDER BY updated_at DESC").fetchall()
        conn.close()
        return rows
    return cached_read("chats_all", ("chats",), load)


def _col(row, key):
    return row[key] if key in row.keys() else None


def is_group_row(row) -> bool:
    return row["chat_id"] < 0  # Telegram: groups/channels have negative ids, people positive


def display_name(row) -> str:
    if is_group_row(row):
        # a group row holds the name of whoever wrote there last — showing that as the
        # label made every group look like a person (and the same person many times)
        title = _col(row, "chat_title")
        return f"👥 {title}" if title else f"👥 Группа (id{row['chat_id']})"
    name = " ".join(p for p in (row["first_name"], row["last_name"]) if p)
    username = f"@{row['username']}" if row["username"] else None
    if name and username:
        return f"{name} ({username})"
    if name:
        return name
    if username:
        return username
    return f"id{row['chat_id']}"


def list_people():
    """Known private chats only (real people), without groups."""
    return [r for r in list_known_users() if not is_group_row(r)]


def add_lesson(chat_id: int, weekday: int, time_str: str, subject: str, room: str):
    conn = db()
    conn.execute(
        "INSERT INTO schedule (chat_id, weekday, time, subject, room, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (chat_id, weekday, time_str, subject, room, now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def get_lessons(chat_id: int, weekday: int = None):
    # served from the whole-timetable cache (the table is tiny) instead of a query
    rows = [
        r for r in _all_lessons()
        if r["chat_id"] == chat_id and (weekday is None or r["weekday"] == weekday)
    ]
    rows.sort(key=lambda r: (r["weekday"], r["time"], r["id"]))
    return rows


def delete_lesson(lesson_id: int):
    conn = db()
    conn.execute("DELETE FROM schedule WHERE id = ?", (lesson_id,))
    conn.commit()
    conn.close()


_LESSON_EDITABLE_FIELDS = {"weekday", "subject", "time", "room"}
def update_lesson_field(lesson_id: int, field: str, value):
    if field not in _LESSON_EDITABLE_FIELDS:
        raise ValueError(f"Not an editable lesson field: {field}")
    conn = db()
    conn.execute(f"UPDATE schedule SET {field} = ? WHERE id = ?", (value, lesson_id))
    conn.commit()
    conn.close()


def get_lesson(lesson_id: int):
    for r in _all_lessons():
        if r["id"] == lesson_id:
            return r
    return None


def set_room_photo(chat_id: int, room: str, file_id: str, kind: str = "photo"):
    conn = db()
    conn.execute(
        "INSERT INTO room_photos (chat_id, room, file_id, kind) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(chat_id, room) DO UPDATE SET file_id = excluded.file_id, kind = excluded.kind",
        (chat_id, room, file_id, kind),
    )
    conn.commit()
    conn.close()


def _room_photos() -> dict:
    """{(chat_id, room): (file_id, kind)} — the whole table, cached."""
    def load():
        conn = db()
        rows = conn.execute("SELECT chat_id, room, file_id, kind FROM room_photos").fetchall()
        conn.close()
        return {(r["chat_id"], r["room"]): (r["file_id"], r["kind"]) for r in rows}
    return cached_read("room_photos_all", ("room_photos",), load)


def get_room_photo(chat_id: int, room: str):
    photos = _room_photos()
    hit = photos.get((chat_id, room))
    if hit is not None:
        return hit
    # C1.3.234, C1.3.234L and C1.3.234P are one physical room: a photo saved under
    # any of those spellings serves them all
    base = room_base(room)
    for (cid, r), value in photos.items():
        if cid == chat_id and room_base(r) == base:
            return value
    return None


def list_room_photos(chat_id: int):
    return sorted(room for (cid, room) in _room_photos() if cid == chat_id)


def log_action_and_count(chat_id: int, actor_id: int, target_id: int, action: str) -> int:
    """Records one occurrence of a fun reply-action and returns how many
    times this exact actor -> target -> action combo has now happened in
    this chat (including this one)."""
    conn = db()
    conn.execute(
        "INSERT INTO actions (chat_id, actor_id, target_id, action, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (chat_id, actor_id, target_id, action, now_kz().isoformat()),
    )
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM actions WHERE chat_id = ? AND actor_id = ? "
        "AND target_id = ? AND action = ?",
        (chat_id, actor_id, target_id, action),
    ).fetchone()
    conn.commit()
    conn.close()
    return row["c"]


def top_actions(chat_id: int, limit: int = 5):
    """Most frequent actor->target->action combos in this chat."""
    conn = db()
    rows = conn.execute(
        "SELECT actor_id, target_id, action, COUNT(*) AS c FROM actions "
        "WHERE chat_id = ? GROUP BY actor_id, target_id, action "
        "ORDER BY c DESC LIMIT ?",
        (chat_id, limit),
    ).fetchall()
    conn.close()
    return rows


def get_chat_info(chat_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM chats WHERE chat_id = ?", (chat_id,)).fetchone()
    conn.close()
    return row


# --- Personal reminders ----------------------------------------------------
# Unlike tasks/schedule (shared across everyone), each reminder belongs to
# whoever created it (user_id) and fires in the chat it was created in
# (chat_id) — a private chat for a reminder to yourself, or a group chat if
# someone wants the whole group pinged.

def add_reminder(chat_id: int, user_id: int, text: str, repeat: str, time_str: str,
                  remind_date: str = None, weekday: int = None):
    conn = db()
    conn.execute(
        "INSERT INTO reminders (chat_id, user_id, text, repeat, weekday, remind_date, "
        "time, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (chat_id, user_id, text, repeat, weekday, remind_date, time_str, now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def get_reminders_for_user(user_id: int):
    # same rows the per-minute job already keeps cached (enabled ones only)
    rows = [r for r in get_all_enabled_reminders() if r["user_id"] == user_id]
    rows.sort(key=lambda r: (r["remind_date"] or "9999-99-99", r["time"]))
    return rows


def get_all_enabled_reminders():
    def load():
        conn = db()
        rows = conn.execute("SELECT * FROM reminders WHERE enabled = 1").fetchall()
        conn.close()
        return rows
    return cached_read("reminders_enabled", ("reminders",), load)


def get_reminder(reminder_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
    conn.close()
    return row


def delete_reminder(reminder_id: int):
    conn = db()
    conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
    conn.commit()
    conn.close()


def disable_reminder(reminder_id: int):
    """Used for a one-time reminder right after it fires — kept in the table
    (rather than deleted) just long enough that a "snooze" tap on its button
    can still look up its text, but it no longer shows in /reminders or
    matches in the once-a-minute job check."""
    conn = db()
    conn.execute("UPDATE reminders SET enabled = 0 WHERE id = ?", (reminder_id,))
    conn.commit()
    conn.close()


def mark_reminder_sent(reminder_id: int, date_iso: str):
    """For a recurring (daily/weekly) reminder: records the calendar date it
    last fired on, so the once-a-minute job doesn't send it again within the
    same matching minute or on a restart that re-scans the same minute."""
    conn = db()
    conn.execute("UPDATE reminders SET last_sent_date = ? WHERE id = ?", (date_iso, reminder_id))
    conn.commit()
    conn.close()


def mark_reminder_fired(reminder_id: int, date_iso: str, sent_at_iso: str):
    """Called right when a reminder's main message goes out: records the
    date (so once/daily/weekly all correctly skip re-firing until their next
    due occurrence — see check_reminders) and starts the confirmation-nag
    cycle by setting awaiting_confirmation and the nag clock."""
    conn = db()
    conn.execute(
        "UPDATE reminders SET last_sent_date = ?, awaiting_confirmation = 1, last_nag_at = ? WHERE id = ?",
        (date_iso, sent_at_iso, reminder_id),
    )
    conn.commit()
    conn.close()


def bump_reminder_nag(reminder_id: int, nag_at_iso: str):
    """Resets the 5-minute nag clock after a follow-up nag message is sent
    (or after a snooze, so the postponed reminder doesn't ALSO keep
    nagging about the original occurrence in the meantime)."""
    conn = db()
    conn.execute("UPDATE reminders SET last_nag_at = ? WHERE id = ?", (nag_at_iso, reminder_id))
    conn.commit()
    conn.close()


def confirm_reminder(reminder_id: int):
    """Stops the nag cycle — the person tapped "✅ Подтверждаю" (or
    snoozed, which counts as handling this occurrence)."""
    conn = db()
    conn.execute("UPDATE reminders SET awaiting_confirmation = 0 WHERE id = ?", (reminder_id,))
    conn.commit()
    conn.close()


def get_reminders_awaiting_confirmation():
    def load():
        conn = db()
        rows = conn.execute(
            "SELECT * FROM reminders WHERE enabled = 1 AND awaiting_confirmation = 1"
        ).fetchall()
        conn.close()
        return rows
    return cached_read("reminders_waiting", ("reminders",), load)


# --- Birthdays ---------------------------------------------------------
# One row per person whose birthday is tracked, scoped to the chat it was
# added in (a group's birthdays list is separate from a private chat's).
# display_name is a snapshot taken at add-time — the target may never have
# a row of their own in `chats` (e.g. someone only ever mentioned, not the
# one who pressed /start), so we can't rely on joining against chats.

def add_birthday(user_id: int, chat_id: int, display_name: str, day: int, month: int,
                  added_by: int, year: int = None):
    conn = db()
    conn.execute(
        "INSERT INTO birthdays (user_id, chat_id, display_name, day, month, year, "
        "added_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, chat_id, display_name, day, month, year, added_by, now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def get_birthdays():
    """Birthdays are shared across everyone, like tasks — not scoped to the
    chat they were added from (chat_id is kept only as a record of where
    each one was added, e.g. for /addbirthday's "known users" picker)."""
    def load():
        conn = db()
        rows = conn.execute("SELECT * FROM birthdays ORDER BY month ASC, day ASC").fetchall()
        conn.close()
        return rows
    return list(cached_read("birthdays_all", ("birthdays",), load))


def get_birthday(birthday_id: int):
    for r in get_birthdays():
        if r["id"] == birthday_id:
            return r
    return None


def delete_birthday(birthday_id: int):
    conn = db()
    conn.execute("DELETE FROM birthdays WHERE id = ?", (birthday_id,))
    conn.commit()
    conn.close()


# --- Multi-database backup (mirroring) ----------------------------------
# Copies every row of every table from the currently active DB into one of
# the configured backup DBs, overwriting whatever that backup already has.
# Postgres-to-Postgres only. Called from jobs.py on a schedule (every 6h
# into the first backup, once a night into the second) — never run this
# against SQLite or against DATABASE_URL itself as the target.
_MIRROR_TABLES = [
    "tasks", "task_attachments", "task_done", "lms_synced", "lms_feeds", "edx_cookies", "pika_keys", "chats", "schedule", "room_photos", "actions",
    "schedule_allowed_users", "user_perms", "report_settings", "group_members", "report_chats",
    "reminders", "birthdays", "chat_threads", "chat_topics", "grades", "anon_messages", "anon_blocks", "anon_optout", "group_settings", "group_roles", "group_flags", "bot_settings", "chat_send",
    "absences", "attendance_adjust", "attendance_polls",
]


def _sync_sequences(run):
    """Postgres only. Moves every table's id sequence past its largest id.
    Rows copied between databases (mirroring / restore) keep their explicit
    ids but not the sequence, so the next INSERT would reuse an existing id
    and fail with 'duplicate key value violates unique constraint ..._pkey'.
    `run(sql)` executes SQL and returns the fetched rows."""
    names = list(_MIRROR_TABLES) + ["activity_log"]
    listed = ", ".join(f"'{n}'" for n in names)
    tables = [
        r[0] if not isinstance(r, dict) else r["table_name"]
        for r in run(
            "SELECT table_name FROM information_schema.columns WHERE column_name = 'id' "
            f"AND table_schema = current_schema() AND table_name IN ({listed})"
        )
    ]
    for t in tables:
        run(
            f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), "
            f"GREATEST(COALESCE((SELECT MAX(id) FROM {t}), 0), 1), "
            f"COALESCE((SELECT MAX(id) FROM {t}), 0) > 0) "
            f"WHERE pg_get_serial_sequence('{t}', 'id') IS NOT NULL"
        )


def export_all_tables() -> dict:
    """{table: [row dicts]} for every table, for a downloadable backup.
    LMS calendar links hold personal access tokens, so they are left out."""
    out = {}
    conn = db()
    try:
        for table in _MIRROR_TABLES:
            try:
                rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            except Exception:
                continue
            items = [dict(r) for r in rows]
            if table == "lms_feeds":
                for it in items:
                    it["url"] = "<скрыто>"
            elif table == "edx_cookies":
                for it in items:
                    it["cookie"] = "<скрыто>"
            out[table] = items
    finally:
        conn.close()
    return out


def mirror_active_db_to(target_url: str) -> bool:
    if not USE_POSTGRES or not target_url:
        return False
    src = _connect_pg(_DB_URLS[_active_db_index])
    dst = _connect_pg(target_url)
    try:
        dst_cur = dst.cursor()
        for table in _MIRROR_TABLES:
            src_cur = src.cursor()
            try:
                src_cur.execute(f"SELECT * FROM {table}")
            except Exception:
                # table doesn't exist on the source (older schema) — skip it
                continue
            rows = src_cur.fetchall()
            dst_cur.execute(f"DELETE FROM {table}")
            if rows:
                columns = list(rows[0].keys())
                col_list = ", ".join(columns)
                placeholders = ", ".join(["%s"] * len(columns))
                values = [[r[c] for c in columns] for r in rows]
                psycopg2.extras.execute_batch(
                    dst_cur, f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})", values,
                )
        def _run(sql):
            dst_cur.execute(sql)
            try:
                return dst_cur.fetchall()
            except psycopg2.ProgrammingError:
                return []
        _sync_sequences(_run)
        dst.commit()
        return True
    finally:
        src.close()
        dst.close()




def pending_deadline_tasks(chat_id: int):
    """Undone tasks (cached until tasks / task_done change) — what the
    per-minute deadline check scans."""
    return cached_read(
        ("tasks_undone", chat_id), ("tasks", "task_done"),
        lambda: get_tasks(chat_id, True),
    )


# --- Activity log (who did what) -------------------------------------------
def insert_activity(rows):
    """rows: [(ts, user_id, chat_id, chat_type, chat_title, kind, name)] in one transaction."""
    if not rows:
        return
    conn = db()
    for r in rows:
        conn.execute(
            "INSERT INTO activity_log (ts, user_id, chat_id, chat_type, chat_title, kind, name) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", r,
        )
    conn.commit()
    conn.close()


def recent_activity(limit: int = 30, user_id: int = None):
    conn = db()
    if user_id is None:
        rows = conn.execute("SELECT * FROM activity_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM activity_log WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
        ).fetchall()
    conn.close()
    return rows


def activity_stats(since_iso: str):
    """[(user_id, count, last_ts)] since the given ISO time, busiest first."""
    conn = db()
    rows = conn.execute(
        "SELECT user_id, COUNT(*) AS c, MAX(ts) AS last_ts FROM activity_log "
        "WHERE ts >= ? GROUP BY user_id ORDER BY c DESC", (since_iso,),
    ).fetchall()
    conn.close()
    return rows


def prune_activity(before_iso: str):
    conn = db()
    conn.execute("DELETE FROM activity_log WHERE ts < ?", (before_iso,))
    conn.commit()
    conn.close()


# --- Grade calculator (Mini App "Баллы"): each person's scores per subject ----
def get_grades(user_id: int) -> dict:
    """{subject: {component key: score}} for one person."""
    import json

    def load():
        conn = db()
        rows = conn.execute("SELECT subject, data FROM grades WHERE user_id = ?", (user_id,)).fetchall()
        conn.close()
        return rows
    out = {}
    for r in cached_read(("grades", user_id), ("grades",), load):
        try:
            out[r["subject"]] = json.loads(r["data"])
        except Exception:
            continue
    return out


def save_grades(user_id: int, subject: str, scores: dict):
    import json

    conn = db()
    if not scores:
        conn.execute("DELETE FROM grades WHERE user_id = ? AND subject = ?", (user_id, subject))
    else:
        conn.execute(
            "INSERT INTO grades (user_id, subject, data, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(user_id, subject) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at",
            (user_id, subject, json.dumps(scores, ensure_ascii=False), now_kz().isoformat()),
        )
    conn.commit()
    conn.close()


# --- Bot-wide settings (key/value) ------------------------------------------
def get_setting(key: str, default=None):
    def load():
        conn = db()
        row = conn.execute("SELECT value FROM bot_settings WHERE key = ?", (key,)).fetchone()
        conn.close()
        return row["value"] if row else None
    value = cached_read(("setting", key), ("bot_settings",), load)
    return default if value is None else value


def set_setting(key: str, value):
    """value=None deletes the key."""
    conn = db()
    if value is None:
        conn.execute("DELETE FROM bot_settings WHERE key = ?", (key,))
    else:
        conn.execute(
            "INSERT INTO bot_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
    conn.commit()
    conn.close()


# --- Per-chat switches for what the bot sends on its own (admin, /audience) ------
def chat_send_overrides() -> dict:
    """{(chat_id, kind): 1 | 0} — explicit admin choices; a missing key means "by default"."""
    def load():
        conn = db()
        rows = conn.execute("SELECT chat_id, kind, value FROM chat_send").fetchall()
        conn.close()
        return {(r["chat_id"], r["kind"]): int(r["value"]) for r in rows}
    return cached_read("chat_send", ("chat_send",), load)


def set_chat_send(chat_id: int, kind: str, value):
    """value True/False = force on/off, None = back to the default."""
    conn = db()
    if value is None:
        conn.execute("DELETE FROM chat_send WHERE chat_id = ? AND kind = ?", (chat_id, kind))
    else:
        conn.execute(
            "INSERT INTO chat_send (chat_id, kind, value) VALUES (?, ?, ?) "
            "ON CONFLICT(chat_id, kind) DO UPDATE SET value = excluded.value",
            (chat_id, kind, 1 if value else 0),
        )
    conn.commit()
    conn.close()


def ignored_chats() -> set:
    raw = get_setting("ignored_chats") or ""
    return {int(x) for x in raw.split(",") if x.strip().lstrip("-").isdigit()}


def set_chat_ignored(chat_id: int, on: bool):
    ids = ignored_chats()
    (ids.add if on else ids.discard)(chat_id)
    set_setting("ignored_chats", ",".join(str(i) for i in sorted(ids)) or None)


_CHAT_TABLES = ["schedule", "room_photos", "group_members", "report_chats", "report_settings", "reminders",
                "chat_threads", "chat_topics", "group_settings", "group_flags", "group_roles", "chat_send", "chats"]


def delete_chat(chat_id: int):
    """Removes a chat (a group, normally) from the list together with its own settings, timetable,
    reminders and room photos. Shared tasks, grades and the activity history stay."""
    conn = db()
    for table in _CHAT_TABLES:
        conn.execute(f"DELETE FROM {table} WHERE chat_id = ?", (chat_id,))
    conn.commit()
    conn.close()
    _chat_seen.pop(chat_id, None)


# --- Anonymous messages -----------------------------------------------------
def anon_create(sender_id: int, target_id: int, kind: str, text: str) -> int:
    conn = db()
    row = conn.execute(
        "INSERT INTO anon_messages (ts, sender_id, target_id, target_kind, text) VALUES (?, ?, ?, ?, ?) RETURNING id",
        (now_kz().isoformat(), sender_id, target_id, kind, text),
    ).fetchone()
    conn.commit()
    conn.close()
    return row["id"]


def anon_get(msg_id: int):
    conn = db()
    row = conn.execute("SELECT * FROM anon_messages WHERE id = ?", (msg_id,)).fetchone()
    conn.close()
    return row


def anon_set_status(msg_id: int, status: str):
    conn = db()
    conn.execute("UPDATE anon_messages SET status = ? WHERE id = ?", (status, msg_id))
    conn.commit()
    conn.close()


def anon_count_since(sender_id: int, since_iso: str) -> int:
    conn = db()
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM anon_messages WHERE sender_id = ? AND ts >= ?", (sender_id, since_iso)
    ).fetchone()
    conn.close()
    return row["c"]


def anon_block(target_id: int, sender_id: int):
    conn = db()
    conn.execute(
        "INSERT INTO anon_blocks (target_id, sender_id) VALUES (?, ?) ON CONFLICT DO NOTHING", (target_id, sender_id)
    )
    conn.commit()
    conn.close()


def anon_is_blocked(target_id: int, sender_id: int) -> bool:
    conn = db()
    row = conn.execute(
        "SELECT 1 FROM anon_blocks WHERE target_id = ? AND sender_id = ?", (target_id, sender_id)
    ).fetchone()
    conn.close()
    return row is not None


def anon_set_optout(user_id: int, off: bool):
    conn = db()
    if off:
        conn.execute("INSERT INTO anon_optout (user_id) VALUES (?) ON CONFLICT DO NOTHING", (user_id,))
    else:
        conn.execute("DELETE FROM anon_optout WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()


def anon_is_optout(user_id: int) -> bool:
    conn = db()
    row = conn.execute("SELECT 1 FROM anon_optout WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()
    return row is not None


def anon_recent(limit: int = 30):
    conn = db()
    rows = conn.execute("SELECT * FROM anon_messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return rows


def anon_prune(before_iso: str):
    conn = db()
    conn.execute("DELETE FROM anon_messages WHERE ts < ?", (before_iso,))
    conn.commit()
    conn.close()


# --- Group roles ------------------------------------------------------------
def roles_enabled(chat_id: int) -> bool:
    def load():
        conn = db()
        row = conn.execute("SELECT roles_enabled FROM group_settings WHERE chat_id = ?", (chat_id,)).fetchone()
        conn.close()
        return bool(row and row["roles_enabled"])
    return cached_read(f"roles_on:{chat_id}", ("group_settings",), load)


def set_roles_enabled(chat_id: int, on: bool, by: int):
    conn = db()
    conn.execute(
        "INSERT INTO group_settings (chat_id, roles_enabled, enabled_by, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(chat_id) DO UPDATE SET roles_enabled = excluded.roles_enabled, "
        "enabled_by = excluded.enabled_by, updated_at = excluded.updated_at",
        (chat_id, 1 if on else 0, by, now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def get_group_role(chat_id: int, user_id: int):
    def load():
        conn = db()
        row = conn.execute(
            "SELECT role FROM group_roles WHERE chat_id = ? AND user_id = ?", (chat_id, user_id)
        ).fetchone()
        conn.close()
        return row["role"] if row else None
    return cached_read(f"grole:{chat_id}:{user_id}", ("group_roles",), load)


def set_group_role(chat_id: int, user_id: int, role: str, by: int):
    conn = db()
    conn.execute(
        "INSERT INTO group_roles (chat_id, user_id, role, assigned_by, ts) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(chat_id, user_id) DO UPDATE SET role = excluded.role, "
        "assigned_by = excluded.assigned_by, ts = excluded.ts",
        (chat_id, user_id, role, by, now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


def remove_group_role(chat_id: int, user_id: int):
    conn = db()
    conn.execute("DELETE FROM group_roles WHERE chat_id = ? AND user_id = ?", (chat_id, user_id))
    conn.commit()
    conn.close()


def list_group_roles(chat_id: int):
    conn = db()
    rows = conn.execute("SELECT * FROM group_roles WHERE chat_id = ? ORDER BY ts", (chat_id,)).fetchall()
    conn.close()
    return rows


def find_user_by_username(username: str):
    conn = db()
    row = conn.execute(
        "SELECT * FROM chats WHERE chat_id > 0 AND LOWER(username) = ?", (username.lstrip("@").lower(),)
    ).fetchone()
    conn.close()
    return row


# --- Permissions ---------------------------------------------------------------
def all_user_perms() -> dict:
    """{user_id: {perms}} — the whole (tiny) table, cached. Every command checks
    a permission, so this used to be a database round trip per message."""
    def load():
        conn = db()
        rows = conn.execute("SELECT user_id, perm FROM user_perms").fetchall()
        conn.close()
        out = {}
        for r in rows:
            out.setdefault(r["user_id"], set()).add(r["perm"])
        return out
    return cached_read("user_perms_all", ("user_perms",), load)


# --- Per-group switches (what the bot may send to a group) -------------------
# --- New semester ---------------------------------------------------------------
def semester_reset_preview(legacy_codes, today_iso: str, grade_codes) -> dict:
    """What /newsemester would remove: lessons (and whose they are), tasks of
    subjects no longer taught, tasks whose date has already passed, and saved
    scores of the previous trimester."""
    lessons = _all_lessons()
    legacy = set(legacy_codes)
    tasks = list(_task_index().values())
    grade_codes = set(grade_codes)
    grades = cached_read("grades_all", ("grades",), lambda: _fetch_all("SELECT user_id, subject FROM grades"))
    return {
        "lessons": len(lessons),
        "people": len({r["chat_id"] for r in lessons}),
        "old_subject_tasks": sum(1 for t in tasks if t["subject"] in legacy),
        "past_tasks": sum(1 for t in tasks if t["subject"] not in legacy and t["due_date"] < today_iso),
        "grades": sum(1 for g in grades if g["subject"] in grade_codes),
    }


def _fetch_all(sql: str):
    conn = db()
    rows = conn.execute(sql).fetchall()
    conn.close()
    return rows


def reset_schedule() -> int:
    """Deletes every lesson of every person (room photos are kept). Returns how many."""
    conn = db()
    cur = conn.execute("DELETE FROM schedule")
    n = cur.rowcount
    conn.commit()
    conn.close()
    return max(n, 0)


def _delete_tasks(where: str, params) -> int:
    """Deletes the tasks matching `where` together with their attachments and "done" marks."""
    conn = db()
    sub = f"SELECT id FROM tasks WHERE {where}"
    conn.execute(f"DELETE FROM task_done WHERE task_id IN ({sub})", params)
    conn.execute(f"DELETE FROM task_attachments WHERE task_id IN ({sub})", params)
    cur = conn.execute(f"DELETE FROM tasks WHERE {where}", params)
    n = cur.rowcount
    conn.commit()
    conn.close()
    return max(n, 0)


def delete_tasks_of_subjects(codes) -> int:
    """Tasks of the given subjects. Returns how many were removed."""
    codes = list(codes)
    if not codes:
        return 0
    return _delete_tasks(f"subject IN ({','.join('?' * len(codes))})", codes)


def delete_tasks_before(date_iso: str) -> int:
    """Tasks (any subject) whose due date is before date_iso. Returns how many were removed."""
    return _delete_tasks("due_date < ?", [date_iso])


def delete_grades_of_subjects(codes) -> int:
    """Saved calculator scores of the given subjects (all people). Returns rows removed."""
    codes = list(codes)
    if not codes:
        return 0
    conn = db()
    cur = conn.execute(f"DELETE FROM grades WHERE subject IN ({','.join('?' * len(codes))})", codes)
    n = cur.rowcount
    conn.commit()
    conn.close()
    return max(n, 0)


def _flag_table():
    def load():
        conn = db()
        rows = conn.execute("SELECT chat_id, flag, value FROM group_flags").fetchall()
        conn.close()
        return {(r["chat_id"], r["flag"]): int(r["value"]) for r in rows}
    return cached_read("group_flags", ("group_flags",), load)


def group_flag(chat_id: int, flag: str, default: bool = True) -> bool:
    v = _flag_table().get((chat_id, flag))
    return default if v is None else bool(v)


def chats_with_flag_off(flag: str, default: bool = True) -> set:
    """Chats where `flag` is explicitly off (or, for default-off flags, not explicitly on)."""
    if default:
        return {c for (c, f), v in _flag_table().items() if f == flag and not v}
    return set()


def set_group_flag(chat_id: int, flag: str, value: bool):
    conn = db()
    conn.execute(
        "INSERT INTO group_flags (chat_id, flag, value) VALUES (?, ?, ?) "
        "ON CONFLICT(chat_id, flag) DO UPDATE SET value = excluded.value",
        (chat_id, flag, 1 if value else 0),
    )
    conn.commit()
    conn.close()


def poll_enabled(chat_id: int) -> bool:
    conn = db()
    row = conn.execute("SELECT enabled FROM report_chats WHERE chat_id = ?", (chat_id,)).fetchone()
    conn.close()
    return bool(row and row["enabled"])


def set_poll_enabled(chat_id: int, on: bool):
    conn = db()
    conn.execute(
        "INSERT INTO report_chats (chat_id, enabled, created_at) VALUES (?, ?, ?) "
        "ON CONFLICT(chat_id) DO UPDATE SET enabled = excluded.enabled",
        (chat_id, 1 if on else 0, now_kz().isoformat()),
    )
    conn.commit()
    conn.close()


# --- Missed lessons ---------------------------------------------------------
def get_absences(user_id: int) -> list:
    conn = db()
    rows = conn.execute(
        "SELECT date, time, subject, kind, source FROM absences WHERE user_id = ? ORDER BY date, time", (user_id,)
    ).fetchall()
    conn.close()
    return rows


_DELETE_MARK = "DELETE FROM absences WHERE user_id = ? AND date = ? AND time = ? AND subject = ?"
_INSERT_MARK = "INSERT INTO absences (user_id, date, time, subject, kind, source) VALUES (?, ?, ?, ?, ?, ?)"


def set_absence(user_id: int, date_iso: str, time_str: str, subject: str, kind: str = None):
    """kind: "absent", "late", or None to remove the mark."""
    conn = db()
    conn.execute(_DELETE_MARK, (user_id, date_iso, time_str, subject))
    if kind:
        conn.execute(_INSERT_MARK, (user_id, date_iso, time_str, subject, kind, "manual"))
    conn.commit()
    conn.close()


def replace_poll_marks(user_id: int, date_iso: str, lessons: list, kind: str):
    """Replaces what the poll had marked that day; a lesson marked by hand keeps its mark."""
    conn = db()
    conn.execute("DELETE FROM absences WHERE user_id = ? AND date = ? AND source = 'poll'", (user_id, date_iso))
    taken = {
        (r["time"], r["subject"]) for r in conn.execute(
            "SELECT time, subject FROM absences WHERE user_id = ? AND date = ?", (user_id, date_iso)).fetchall()
    }
    for time_str, subject in dict.fromkeys(lessons):
        if (time_str, subject) not in taken:
            conn.execute(_INSERT_MARK, (user_id, date_iso, time_str, subject, kind, "poll"))
    conn.commit()
    conn.close()


def get_adjustments(user_id: int, term: str) -> list:
    conn = db()
    rows = conn.execute(
        "SELECT attestation, subject, absent, late FROM attendance_adjust WHERE user_id = ? AND term = ?",
        (user_id, term),
    ).fetchall()
    conn.close()
    return rows


def save_adjustment(user_id: int, term: str, attestation: int, subject: str, absent: int, late: int):
    conn = db()
    key = (user_id, term, attestation, subject)
    conn.execute(
        "DELETE FROM attendance_adjust WHERE user_id = ? AND term = ? AND attestation = ? AND subject = ?", key)
    conn.execute(
        "INSERT INTO attendance_adjust (user_id, term, attestation, subject, absent, late) VALUES (?, ?, ?, ?, ?, ?)",
        key + (absent, late))
    conn.commit()
    conn.close()


def save_attendance_poll(poll_id: str, date_iso: str):
    conn = db()
    conn.execute("DELETE FROM attendance_polls WHERE poll_id = ?", (poll_id,))
    conn.execute("INSERT INTO attendance_polls (poll_id, date) VALUES (?, ?)", (poll_id, date_iso))
    conn.commit()
    conn.close()


def attendance_poll_date(poll_id: str):
    conn = db()
    row = conn.execute("SELECT date FROM attendance_polls WHERE poll_id = ?", (poll_id,)).fetchone()
    conn.close()
    return row["date"] if row else None
