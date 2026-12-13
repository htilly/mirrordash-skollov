"""Skollov's logic, without side effects: reading the calendar, deciding what to show, and the Swedish words.

Ported from MMM-Skollov's skollov-core.js. Every date is a plain calendar date (datetime.date), so a change to
or from summer time can never move a holiday by a day.
"""

import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

# ── Dates ─────────────────────────────────────────────────────────────────────────────────────────────────

WEEKDAYS = ["måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"]  # date.weekday() order
MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober",
          "november", "december"]
MONTHS_SHORT = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]


def days_between(a: date, b: date) -> int:
    """Whole days from a to b (b - a)."""
    return (b - a).days


def format_long(day: date) -> str:
    """'fredag 18 december'"""
    return f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]}"


def format_short(day: date) -> str:
    """'18 dec'"""
    return f"{day.day} {MONTHS_SHORT[day.month - 1]}"


def today_in(timezone: str, now: datetime | None = None) -> date:
    """Today's date in the given IANA time zone (Stockholm when it is unknown)."""
    try:
        zone = ZoneInfo(timezone or "Europe/Stockholm")
    except (KeyError, ValueError):
        zone = ZoneInfo("Europe/Stockholm")
    return (now or datetime.now(zone)).astimezone(zone).date()


# ── iCalendar ─────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class When:
    day: date
    all_day: bool
    time: str | None  # "HHMMSS" for a date-time


def _unescape(value: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m[1] in "nN" else m[1], value)


def _when(value: str, params: dict) -> When | None:
    """An iCalendar DATE or DATE-TIME. Time zones are ignored: only the calendar date counts."""
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})Z?)?", value.strip())
    if not m:
        return None
    try:
        day = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None
    all_day = params.get("VALUE") == "DATE" or m[4] is None
    return When(day, all_day, None if all_day else m[4] + m[5] + m[6])


def parse_ics(text: str) -> tuple[str | None, list[dict]]:
    """(calendar name, events) from an iCalendar document: CRLF or LF, folded lines, parameters and escapes.
    Only VEVENTs and the calendar's name are kept. Raises ValueError for anything that isn't a calendar."""
    if not isinstance(text, str) or "BEGIN:VCALENDAR" not in text:
        raise ValueError("Not an iCalendar document")
    lines = re.sub(r"\n[ \t]", "", re.sub(r"\r\n|\r", "\n", text)).split("\n")
    name, events, current = None, [], None
    for raw in lines:
        head, colon, value = raw.partition(":")
        if not colon:
            continue
        prop, *parts = head.split(";")
        prop = prop.upper()
        params = {}
        for part in parts:
            key, eq, val = part.partition("=")
            if eq and key:
                params[key.upper()] = val.strip('"')
        if prop == "BEGIN" and value.upper() == "VEVENT":
            current = {}
        elif prop == "END" and value.upper() == "VEVENT":
            if current is not None:
                events.append(current)
            current = None
        elif current is not None:
            if prop in ("DTSTART", "DTEND"):
                current[prop.lower()] = _when(value, params)
            elif prop in ("UID", "SUMMARY", "DESCRIPTION", "URL", "STATUS"):
                current[prop.lower()] = _unescape(value)
        elif prop == "X-WR-CALNAME":
            name = _unescape(value)
    return name, events


# ── Holidays ──────────────────────────────────────────────────────────────────────────────────────────────

# type -> (name, Lucide icon, emoji: a file in emoji/, named by its code point)
TYPES = {
    "autumn": ("Höstlov", "leaf", "1f342"),          # 🍂
    "christmas": ("Jullov", "tree-pine", "1f384"),   # 🎄
    "sport": ("Sportlov", "mountain-snow", "26f7"),  # ⛷️
    "easter": ("Påsklov", "egg", "1f423"),           # 🐣
    "summer": ("Sommarlov", "sun", "2600"),          # ☀️
}
OTHER_ICON, OTHER_EMOJI = "party-popper", "1f389"  # 🎉
# After a line, in the emoji look
PARTY, CHEER, WAVE = "1f389", "1f973", "1f30a"  # 🎉 🥳 🌊


@dataclass(frozen=True)
class Holiday:
    type: str
    name: str
    icon: str
    start: date
    last_day: date
    open_ended: bool  # skollov.nu's "Sommarlovet börjar": a start with no end to count towards
    emoji: str = OTHER_EMOJI
    free_from: date | None = None  # set by compute_view: the first free day, counted towards

    @property
    def free(self) -> date:
        return self.free_from or self.start


def classify(event: dict) -> str:
    if m := re.search(r"-(autumn|christmas|sport|easter|summer)-\d{8}@", event.get("uid") or ""):
        return m[1]
    summary = (event.get("summary") or "").lower()
    for word, kind in (("höstlov", "autumn"), ("jullov", "christmas"), ("sportlov", "sport"),
                       ("vinterlov", "sport"), ("påsklov", "easter"), ("sommarlov", "summer")):
        if word in summary:
            return kind
    return "other"


def clean_summary(summary: str | None) -> str:
    """'Sportlov – Huddinge' -> 'Sportlov'"""
    return re.sub(r"\s+[–—-]\s+[^–—-]+$", "", summary or "").strip()


def last_day_of(start: When, end: When | None) -> date:
    """For an all-day event DTEND is the first day after it (RFC 5545 3.6.1): DTSTART 20270301 / DTEND 20270306
    is 1–5 March. Without DTEND an event lasts one day."""
    if end is None:
        return start.day
    if end.all_day or end.time == "000000":
        return max(start.day, end.day - timedelta(days=1))
    return max(start.day, end.day)


def to_holidays(events: list[dict]) -> list[Holiday]:
    holidays = []
    for e in events:
        start = e.get("dtstart")
        if not start or (e.get("status") or "").upper() == "CANCELLED":
            continue
        kind = classify(e)
        summary = e.get("summary") or ""
        cleaned = clean_summary(summary)
        last = last_day_of(start, e.get("dtend"))
        open_ended = last == start.day and (kind == "summer" or "börjar" in summary.lower())
        if kind in TYPES:
            name, icon, emoji = TYPES[kind]
            # Keep the calendar's own word when it differs ("Vinterlov" for sportlov)
            if kind != "summer" and cleaned.lower().endswith("lov") and cleaned.lower() != name.lower():
                name = cleaned
        else:
            name, icon, emoji = cleaned or "Lov", OTHER_ICON, OTHER_EMOJI
        holidays.append(Holiday(kind, name, icon, start.day, last, open_ended, emoji))
    return sorted(holidays, key=lambda h: h.start)


# ── What to show ──────────────────────────────────────────────────────────────────────────────────────────

def free_from(h: Holiday, weekend_before: bool) -> date:
    """The first free day. A lov that starts on a Monday is free from the Saturday before, so the weekend
    belongs to the lov and not to nothing: the countdown, the lov and the bar all start there."""
    return h.start - timedelta(days=2) if weekend_before and h.start.weekday() == 0 else h.start


@dataclass(frozen=True)
class View:
    state: str  # "before", "during", "summer" or "none"
    current: Holiday | None
    next: Holiday | None
    upcoming: list[Holiday]
    stale_warning: bool
    last_data_day: date | None


def compute_view(holidays: list[Holiday], today: date, *, max_upcoming: int = 3, weekend_before: bool = True,
                 summer_sun_until: str = "08-20", stale_warning_days: int = 30) -> View:
    """What the mirror shows today:
    before  a lov lies ahead (next): the countdown.
    during  today is in a lov with an end (current): days left of it.
    summer  summer has started and nothing newer is in the calendar: the sun, until summer_sun_until (MM-DD).
    none    nothing now or ahead: the calendar has run out.
    It depends only on dates in the calendar, never on whether the last fetch worked."""
    items = sorted((replace(h, free_from=free_from(h, weekend_before)) for h in holidays), key=lambda h: h.free)
    last_data_day = max((h.last_day for h in items), default=None)
    last = next((h for h in items if h.last_day == last_data_day), None)
    current = next((h for h in items if not h.open_ended and h.free <= today <= h.last_day), None)
    future = [h for h in items if h.free > today]
    count = max(0, max_upcoming)
    ends_in_summer = bool(last and last.open_ended)

    def finish(state, cur, nxt, upcoming):
        # Warn ahead only when the calendar runs out without a summer to cover the gap
        stale = (state in ("before", "during") and not ends_in_summer and last_data_day is not None
                 and days_between(today, last_data_day) <= stale_warning_days)
        return View(state, cur, nxt, upcoming, stale, last_data_day)

    if current:
        return finish("during", current, None, future[:count])
    if future:
        return finish("before", None, future[0], future[1:1 + count])
    if ends_in_summer and last.free <= today:
        try:
            month, day = (int(part) for part in summer_sun_until.split("-"))
            cutoff = date(last.start.year, month, day)
        except ValueError:
            cutoff = date(last.start.year, 8, 20)
        if today <= cutoff:
            return finish("summer", last, None, [])
    return finish("none", None, None, [])


# ── The bar ───────────────────────────────────────────────────────────────────────────────────────────────

# Above two weeks the bar is one continuous bar, not one block per day: nobody counts 25 blocks.
MAX_SEGMENTS = 14


@dataclass(frozen=True)
class Bar:
    total: int
    remaining: int
    segments: list[bool] | None  # one per day, lit for today and the days after it; None when continuous
    lit_percent: float


def bar(h: Holiday, today: date) -> Bar:
    total = days_between(h.free, h.last_day) + 1
    remaining = min(total, max(0, days_between(today, h.last_day) + 1))
    elapsed = total - remaining
    segments = [i >= elapsed for i in range(total)] if total <= MAX_SEGMENTS else None
    return Bar(total, remaining, segments, round(100 * remaining / total, 2) if total > 0 else 0)


# ── Words ─────────────────────────────────────────────────────────────────────────────────────────────────

def definite(name: str) -> str:
    """'jullovet', 'sommarlovet'; anything not ending in -lov is just lowercased."""
    lower = name.lower()
    return lower + "et" if lower.endswith("lov") else lower


def length_days(h: Holiday) -> int | None:
    """A lov's length, counted like the bar from its first free day. None for the summer start."""
    return None if h.open_ended else days_between(h.free, h.last_day) + 1


def length_suffix(h: Holiday, show_length: bool) -> str:
    n = length_days(h) if show_length else None
    return "" if n is None else f" ({n} {'dag' if n == 1 else 'dagar'})"


def display_name(h: Holiday, show_length: bool) -> str:
    """'Sportlov (7 dagar)'"""
    return h.name + length_suffix(h, show_length)


def phrase_before(h: Holiday, today: date, show_length: bool = False) -> dict:
    """The countdown: the big number and what it counts."""
    days = days_between(today, h.free)
    length = length_suffix(h, show_length)
    sub = f"Ledigt från {format_long(h.free)}"
    if days == 1:
        return {"big": "1", "line": f"dag kvar – imorgon är det {h.name.lower()}{length}!", "sub": sub, "mark": PARTY}
    line = f"dagar kvar till {definite(h.name)}{length}"
    line += f" – på {WEEKDAYS[h.free.weekday()]}!" if days <= 6 else "!"
    return {"big": str(days), "line": line, "sub": sub, "mark": None}


def phrase_during(h: Holiday, today: date, show_length: bool = False) -> dict:
    """During a lov: days left of it, today included, said so it can't be read as a countdown."""
    remaining = days_between(today, h.last_day) + 1
    name = h.name.lower() + length_suffix(h, show_length)
    banner = f"Äntligen {name}!" if today == h.free else f"Det är {name}!"
    line, mark = "lovdagar kvar", None
    if remaining == 1:
        mark = CHEER
        line = "lovdag kvar – sista dagen!"
    elif remaining == 2:
        line = "lovdagar kvar – imorgon är sista dagen"
    return {"banner": banner, "big": str(remaining), "line": line, "sub": f"Ledigt t.o.m. {format_long(h.last_day)}",
            "mark": mark}


def phrase_summer(h: Holiday, today: date) -> dict:
    if today == h.free:
        return {"title": f"Idag börjar {definite(h.name)}!", "line": "Äntligen – njut av ledigheten!", "mark": CHEER}
    return {"title": "Glad sommar!", "line": "Sommarlovet är här – njut av ledigheten", "mark": WAVE}


def phrase_until(h: Holiday, today: date) -> str:
    """For the list of lov to come: 'om 128 dagar', 'imorgon', 'på lördag'."""
    days = days_between(today, h.free)
    if days == 1:
        return "imorgon"
    if days < 7:
        return f"på {WEEKDAYS[h.free.weekday()]}"
    return f"om {days} dagar"


def slugify(kommun: str) -> str:
    """skollov.nu's name for a kommun: 'Upplands Väsby' -> 'upplands-vasby'."""
    text = str(kommun or "").strip().lower().replace("å", "a").replace("ä", "a").replace("ö", "o")
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")
