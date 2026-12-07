"""Reads quiz deadlines off the Open edX course portal (learn.astanait.edu.kz)
using a copy of the person's own browser session cookie, since (unlike Moodle)
it has no personal calendar-export link to connect.

Each person connects their cookie once with /lmscookie — exactly the same
idea as /lms, just a different kind of credential. The cookie is a session,
not a password: it will eventually stop working (the person logs out
elsewhere, or it simply expires), at which point the next sync fails and
they're asked to send a fresh one.

What this reads: the course home page lists every quiz right in its outline.
The human-readable due date text ("до 26 нояб. 2026 г. 01:00 +06") is filled
in by client-side JS and never appears in the server HTML our scraper gets —
what's actually there is a `data-datetime="2026-11-26 19:00:00+00:00"`
attribute (plain UTC) on the same element, which is what we parse. This
module scrapes that, course by course, and hands the results to
lms_sync.apply_events(), the same function that files Moodle's calendar
events into the shared task list — so dedup, signatures and subject
matching all work identically for both sources.
"""

import re
from datetime import datetime, timedelta, timezone

from .config import EDX_HOST, TIMEZONE, logger, requests
from .db import (
    delete_edx_cookie,
    get_edx_cookie,
    list_edx_cookies,
    save_edx_cookie,
    set_edx_cookie_result,
)
from .lms_sync import apply_events, subject_for

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "ru,en;q=0.8",
}

_MONTHS = {
    "янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "июн": 6,
    "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
}
# Fallback only — kept in case some page variant ever renders the date as
# plain text instead of the JS-filled widget below.
# "до 26 нояб. 2026 г. 01:00 +06" / "до 3 мая 2027 г., 14:30 +05"
_DUE_RE = re.compile(
    r"до\s+(\d{1,2})\s+([а-яёА-ЯЁ]+)\.?\s+(\d{4})\s*г\.?,?\s*(\d{1,2}):(\d{2})\s*([+-]\d{1,2})",
)
# The real source of truth: <span class="localized-datetime subtitle-name"
# data-datetime="2026-11-26 19:00:00+00:00" data-string="Graded Quiz 1 — до
# {date}" ...>. The browser's own JS reads data-datetime, converts it to the
# viewer's timezone and fills in data-string's {date} placeholder — none of
# which happens for a plain HTTP GET, so this attribute (always UTC) is what
# we read directly instead of the (empty, at fetch time) rendered text.
_DATA_DATETIME_RE = re.compile(r'data-datetime="([^"]+)"')
_LI_RE = re.compile(r'<li class="subsection[^"]*".*?</li>', re.DOTALL)
_HREF_RE = re.compile(r'<a[^>]+href="([^"]+)"')
_TITLE_RE = re.compile(r'<h4[^>]*class="subsection-title"[^>]*>(.*?)</h4>', re.DOTALL)
_SUBTITLE_RE = re.compile(r'<span[^>]*class="subtitle"[^>]*>(.*?)</span>', re.DOTALL)
_BLOCK_ID_RE = re.compile(r"block@([0-9a-f]+)")
_TAG_RE = re.compile(r"<[^>]+>")
_COURSE_ITEM_RE = re.compile(r'<li class="course-item">.*?</li>', re.DOTALL)
_COURSE_H3_LINK_RE = re.compile(r'<h3[^>]*>\s*<a[^>]+href="(/courses/[^"]+/course/)"[^>]*>([^<]+)</a>', re.DOTALL)


def _clean_text(html_fragment: str) -> str:
    return re.sub(r"\s+", " ", _TAG_RE.sub("", html_fragment)).strip()


def parse_due_ru(text: str):
    """"до 26 нояб. 2026 г. 01:00 +06" -> aware datetime in the bot's
    timezone, or None if the subtitle has no due date in it (ungraded /
    already past the point of showing one, etc.)."""
    m = _DUE_RE.search(text)
    if not m:
        return None
    day, month_word, year, hh, mm, offset = m.groups()
    month = _MONTHS.get(month_word.lower()[:3])
    if month is None:
        return None
    try:
        naive = datetime(int(year), month, int(day), int(hh), int(mm))
    except ValueError:
        return None
    tz = timezone(timedelta(hours=int(offset)))
    return naive.replace(tzinfo=tz).astimezone(TIMEZONE)


def parse_due_attr(li_html: str):
    """Pull the due date straight from the widget's own `data-datetime="…
    +00:00"` attribute — the reliable path, independent of locale text or
    client-side JS. Returns None if the subsection has no such attribute
    (ungraded content, discussions, etc.)."""
    m = _DATA_DATETIME_RE.search(li_html)
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S%z")
    except ValueError:
        return None
    return dt.astimezone(TIMEZONE)


def _cookie_session(cookie_header: str):
    s = requests.Session()
    for part in cookie_header.split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            s.cookies.set(k.strip(), v.strip(), domain=EDX_HOST)
    s.headers.update(_HEADERS)
    return s


COOKIE_MAX_LEN = 20000  # a real document.cookie dump (analytics cookies etc.) easily runs several KB


def cookie_reject_reason(raw: str):
    """None if `raw` looks like a usable cookie string, otherwise a short
    reason to show the person (never echoes the value itself back)."""
    if not raw or "=" not in raw:
        return "нет знака «=» — это не похоже на куку"
    if len(raw) > COOKIE_MAX_LEN:
        return f"слишком длинная строка ({len(raw)} символов) — проверь, что скопировалась именно кука, а не что-то ещё"
    if "MoodleSession" in raw and "edxloggedin" not in raw and "sessionid" not in raw:
        return "это кука Moodle (lms.astanait.edu.kz), а нужна с learn.astanait.edu.kz"
    return None


def looks_like_cookie(raw: str) -> bool:
    return cookie_reject_reason(raw) is None


def _get(session, path: str):
    resp = session.get(f"https://{EDX_HOST}{path}", timeout=25, allow_redirects=True)
    if "login" in resp.url.lower() or 'name="password"' in resp.text[:6000]:
        raise RuntimeError(
            "Кука устарела (или это была кука из консоли document.cookie, без главной "
            "куки входа — её JS не видит). Залогинься заново и возьми куку через "
            f"DevTools → Network → первый запрос → Headers → Request Headers → «cookie:» "
            f"на {EDX_HOST}, затем пришли через /lmscookie."
        )
    if resp.status_code != 200:
        raise RuntimeError(f"edX ответил кодом {resp.status_code} на {path}")
    return resp.text


def list_courses(session):
    """[(course_id, course_path, name), ...] from the dashboard."""
    html = _get(session, "/dashboard")
    out = []
    for item_html in _COURSE_ITEM_RE.findall(html):
        m = _COURSE_H3_LINK_RE.search(item_html)
        if not m:
            continue
        path, name = m.groups()
        course_id = path[len("/courses/"):-len("/course/")]
        out.append((course_id, path, _clean_text(name)))
    return out


def course_events(session, course_id: str, course_path: str, course_name: str):
    """Event dicts shaped for lms_sync.apply_events() — one per quiz/graded
    item on this course's outline page that has a visible due date."""
    html = _get(session, course_path)
    events = []
    for li_html in _LI_RE.findall(html):
        title_m = _TITLE_RE.search(li_html)
        if not title_m:
            continue
        due = parse_due_attr(li_html)
        if due is None:
            # fallback for any page variant that renders the date as plain
            # text instead of the data-datetime widget
            subtitle_m = _SUBTITLE_RE.search(li_html)
            due = parse_due_ru(_clean_text(subtitle_m.group(1))) if subtitle_m else None
        if due is None:
            continue
        title = _clean_text(title_m.group(1))
        href_m = _HREF_RE.search(li_html)
        block_m = _BLOCK_ID_RE.search(href_m.group(1)) if href_m else None
        block_id = block_m.group(1) if block_m else title
        events.append({
            "uid": f"edx:{course_id}:{block_id}",
            "summary": f"{title} is due",
            "start": due,
            "all_day": False,
            "categories": course_name,
            "description": f"{course_name} (edX)",
        })
    return events


def parse_course_filter(raw: str):
    """"ADS, Cybersecurity" -> ["ads", "cybersecurity"], or [] for no filter
    (every course on the dashboard is synced)."""
    return [kw.strip().lower() for kw in (raw or "").split(",") if kw.strip()]


def _course_matches(course_name: str, keywords: list) -> bool:
    if not keywords:
        return True
    name_l = course_name.lower()
    return any(kw in name_l for kw in keywords)


def fetch_all_events(cookie_header: str, course_filter: str = None):
    """Blocking. Every course on the dashboard that matches `course_filter`
    (comma-separated keywords, substring-matched against the course name;
    None/empty = every course), every quiz with a due date."""
    session = _cookie_session(cookie_header)
    courses = list_courses(session)
    if not courses:
        raise RuntimeError("Залогинен, но на дашборде edX не видно ни одного курса.")
    keywords = parse_course_filter(course_filter)
    events, unmapped_courses, skipped_courses = [], [], []
    for course_id, course_path, course_name in courses:
        if not _course_matches(course_name, keywords):
            if course_name not in skipped_courses:
                skipped_courses.append(course_name)
            continue
        events += course_events(session, course_id, course_path, course_name)
        if subject_for(course_name) is None and course_name not in unmapped_courses:
            unmapped_courses.append(course_name)
    return events, unmapped_courses, skipped_courses


def sync_edx(user_id: int) -> dict:
    """Blocking (HTTP + DB) — run via asyncio.to_thread."""
    row = get_edx_cookie(user_id)
    if row is None:
        raise RuntimeError("кука edX не подключена — /lmscookie")
    events, unmapped_courses, skipped_courses = fetch_all_events(row["cookie"], row["course_filter"])
    report = apply_events(events)
    report["skipped_courses"] = skipped_courses
    for name in unmapped_courses:
        if name not in report["unknown_subject"]:
            report["unknown_subject"].append(f"весь курс «{name}»")
    logger.info(
        "edX sync: %s courses, %s events, %s added, %s updated",
        len({e["categories"] for e in events}), report["events"], len(report["added"]), len(report["updated"]),
    )
    return report


def sync_all_edx() -> list:
    """[(user_id, report_or_None, error_or_None), ...] for every connected cookie."""
    results = []
    for row in list_edx_cookies():
        user_id = row["user_id"]
        try:
            report = sync_edx(user_id)
            set_edx_cookie_result(user_id, ok=True)
            results.append((user_id, report, None))
        except Exception as e:
            logger.warning("edX sync failed for user %s: %s", user_id, e)
            set_edx_cookie_result(user_id, ok=False)
            results.append((user_id, None, str(e)))
    return results


def connect_cookie(user_id: int, cookie_header: str) -> dict:
    """Validates by actually syncing once, then stores it. Raises on failure
    (nothing is saved if the cookie doesn't work). Keeps whatever course
    filter was already set with /lmscookiecourses, if any."""
    existing = get_edx_cookie(user_id)
    course_filter = existing["course_filter"] if existing else None
    events, unmapped_courses, skipped_courses = fetch_all_events(cookie_header, course_filter)
    report = apply_events(events)
    report["skipped_courses"] = skipped_courses
    for name in unmapped_courses:
        if name not in report["unknown_subject"]:
            report["unknown_subject"].append(f"весь курс «{name}»")
    save_edx_cookie(user_id, cookie_header)
    set_edx_cookie_result(user_id, ok=True)
    return report


def disconnect_cookie(user_id: int) -> bool:
    return delete_edx_cookie(user_id)

