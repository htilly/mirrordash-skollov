"""Ported from MMM-Skollov's test/core.test.js, on the same real Huddinge 2026/2027 feed."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from mirrordash_skollov import core
from mirrordash_skollov.core import When

FEED = (Path(core.__file__).parent / "preview" / "huddinge.ics").read_text()
HOLIDAYS = core.to_holidays(core.parse_ics(FEED)[1])
BY_TYPE = {h.type: h for h in HOLIDAYS}


def d(text: str) -> date:
    return date.fromisoformat(text)


def view(today: str, **options):
    return core.compute_view(HOLIDAYS, d(today), **options)


def with_free(kind: str, **options) -> core.Holiday:
    """A holiday as compute_view hands it out (with its first free day)."""
    v = view("2026-08-01", max_upcoming=9, **options)
    return next(h for h in [v.next, *v.upcoming] if h.type == kind)


# ── DTEND is exclusive ──

def test_dtend_is_exclusive_in_the_real_feed():
    assert (BY_TYPE["autumn"].start, BY_TYPE["autumn"].last_day) == (d("2026-10-26"), d("2026-10-30"))
    assert (BY_TYPE["sport"].start, BY_TYPE["sport"].last_day) == (d("2027-03-01"), d("2027-03-05"))
    assert BY_TYPE["christmas"].last_day == d("2027-01-11")
    assert BY_TYPE["easter"].last_day == d("2027-04-02")


def test_the_dtend_date_itself_is_not_a_holiday():
    assert view("2027-03-05").state == "during"
    after = view("2027-03-06")
    assert after.state == "before" and after.next.type == "easter"


def test_dtend_over_month_and_leap_year_boundaries():
    def last(start, end=None):
        return core.last_day_of(When(d(start), True, None), end and When(d(end), True, None))
    assert last("2028-02-27", "2028-03-01") == d("2028-02-29")
    assert last("2027-02-27", "2027-03-01") == d("2027-02-28")
    assert last("2026-12-28", "2027-01-01") == d("2026-12-31")
    assert last("2027-06-10") == d("2027-06-10")
    assert last("2027-06-10", "2027-06-11") == d("2027-06-10")


# ── Reading the calendar ──

def test_each_holiday_has_its_emoji_and_the_big_moments_a_mark():
    assert [h.emoji for h in HOLIDAYS] == ["1f342", "1f384", "26f7", "1f423", "2600"]
    sport = view("2027-02-20").next
    assert core.phrase_before(sport, d("2027-02-26"))["mark"] == core.PARTY  # imorgon är det sportlov! 🎉
    assert core.phrase_during(sport, d("2027-03-05"))["mark"] == core.CHEER  # sista dagen! 🥳
    summer = view("2027-06-10").current
    assert core.phrase_summer(summer, d("2027-06-10"))["mark"] == core.CHEER
    assert core.phrase_summer(summer, d("2027-07-15"))["mark"] == core.WAVE
    other = core.to_holidays([{"summary": "Studiedag", "dtstart": When(d("2027-05-14"), True, None)}])[0]
    assert (other.icon, other.emoji) == ("party-popper", "1f389")


def test_reads_the_real_feed():
    name, _ = core.parse_ics(FEED)
    assert name == "Skollov Huddinge 2026/2027"
    assert [(h.type, h.name, h.icon) for h in HOLIDAYS] == [
        ("autumn", "Höstlov", "leaf"),
        ("christmas", "Jullov", "tree-pine"),
        ("sport", "Sportlov", "mountain-snow"),
        ("easter", "Påsklov", "egg"),
        ("summer", "Sommarlov", "sun"),
    ]
    assert BY_TYPE["summer"].open_ended and not BY_TYPE["sport"].open_ended


def test_lf_endings_folded_lines_escapes_and_summary_only_classification():
    ics = "\n".join([
        "BEGIN:VCALENDAR", "BEGIN:VEVENT", "DTSTART;VALUE=DATE:20270215", "DTEND;VALUE=DATE:20270220",
        "SUMMARY:Vinter", " lov – Testby", "DESCRIPTION:Rad ett\\nrad två\\, med komma", "END:VEVENT", "END:VCALENDAR",
    ])
    _, events = core.parse_ics(ics)
    assert events[0]["summary"] == "Vinterlov – Testby"
    assert events[0]["description"] == "Rad ett\nrad två, med komma"
    [h] = core.to_holidays(events)
    assert (h.type, h.name, h.icon, h.last_day) == ("sport", "Vinterlov", "mountain-snow", d("2027-02-19"))


def test_refuses_what_isnt_a_calendar():
    with pytest.raises(ValueError):
        core.parse_ics("Kommunen hittades inte.")


def test_cancelled_events_are_left_out():
    ics = "\r\n".join(["BEGIN:VCALENDAR", "BEGIN:VEVENT", "DTSTART;VALUE=DATE:20270215", "STATUS:CANCELLED",
                       "SUMMARY:Sportlov", "END:VEVENT", "END:VCALENDAR"])
    assert core.to_holidays(core.parse_ics(ics)[1]) == []


# ── The first free day (the weekend rule) ──

def test_monday_starts_are_free_from_the_saturday():
    assert with_free("autumn").free == d("2026-10-24")
    assert with_free("christmas").free == d("2026-12-18")
    assert with_free("sport").free == d("2027-02-27")
    assert with_free("easter").free == d("2027-03-30")
    assert with_free("summer").free == d("2027-06-10")


def test_the_weekend_rule_can_be_switched_off():
    assert with_free("autumn", weekend_before=False).free == d("2026-10-26")
    assert with_free("sport", weekend_before=False).free == d("2027-03-01")
    v = view("2027-02-27", weekend_before=False)
    assert v.state == "before"
    assert core.phrase_before(v.next, d("2027-02-27"))["big"] == "2"


def test_no_gap_the_weekend_before_a_monday_start_is_part_of_the_lov():
    for day in ("2027-02-27", "2027-02-28", "2027-03-01"):
        v = view(day)
        assert (v.state, v.current.type) == ("during", "sport"), day
    friday = view("2027-02-26")
    assert friday.state == "before"
    assert core.phrase_before(friday.next, d("2027-02-26"))["big"] == "1"


# ── What is shown ──

def test_before_counts_down_in_days():
    v = view("2026-11-22")
    assert (v.state, v.next.type) == ("before", "christmas")
    t = core.phrase_before(v.next, d("2026-11-22"))
    assert t == {"big": "26", "line": "dagar kvar till jullovet!", "sub": "Ledigt från fredag 18 december", "mark": None}
    assert v.stale_warning is False


def test_before_says_when_it_is_close():
    sport = view("2027-02-20").next
    assert sport.type == "sport"
    assert core.phrase_before(sport, d("2027-02-26"))["line"] == "dag kvar – imorgon är det sportlov!"
    assert core.phrase_before(sport, d("2027-02-24"))["line"] == "dagar kvar till sportlovet – på lördag!"
    assert core.phrase_before(sport, d("2027-02-14"))["line"] == "dagar kvar till sportlovet!"
    assert core.phrase_before(sport, d("2027-02-14"))["big"] == "13"


def test_the_list_to_come_counts_down_too():
    v = view("2026-11-22", max_upcoming=3)
    assert [f"{h.name} {core.phrase_until(h, d('2026-11-22'))}" for h in v.upcoming] == [
        "Sportlov om 97 dagar", "Påsklov om 128 dagar", "Sommarlov om 200 dagar"]
    sport = v.upcoming[0]
    assert core.phrase_until(sport, d("2027-02-26")) == "imorgon"
    assert core.phrase_until(sport, d("2027-02-24")) == "på lördag"
    assert view("2026-11-22", max_upcoming=0).upcoming == []


def test_during_counts_the_days_left_today_included():
    v = view("2027-03-03", max_upcoming=2)
    assert (v.state, v.current.type) == ("during", "sport")
    assert [h.type for h in v.upcoming] == ["easter", "summer"]
    t = core.phrase_during(v.current, d("2027-03-03"))
    assert t == {"banner": "Det är sportlov!", "big": "3", "line": "lovdagar kvar", "sub": "Ledigt t.o.m. fredag 5 mars",
                 "mark": None}
    first = core.phrase_during(v.current, d("2027-02-27"))
    assert (first["banner"], first["big"]) == ("Äntligen sportlov!", "7")
    assert core.phrase_during(v.current, d("2027-03-04"))["line"] == "lovdagar kvar – imorgon är sista dagen"
    last = core.phrase_during(v.current, d("2027-03-05"))
    assert (last["big"], last["line"]) == ("1", "lovdag kvar – sista dagen!")


def test_jullov_spans_the_new_year():
    v = view("2027-01-01")
    assert v.current.type == "christmas"
    assert core.phrase_during(v.current, d("2027-01-01"))["big"] == "11"


# ── The bar ──

def test_sportlov_is_seven_segments_all_lit_on_the_first_day():
    sport = view("2027-02-27").current
    first = core.bar(sport, d("2027-02-27"))
    assert (first.total, first.segments) == (7, [True] * 7)


def test_one_segment_goes_dark_a_day_and_the_lit_ones_match_the_big_number():
    sport = view("2027-02-27").current
    assert core.bar(sport, d("2027-03-01")).segments == [False, False, True, True, True, True, True]
    last = core.bar(sport, d("2027-03-05"))
    assert (last.remaining, last.segments) == (1, [False] * 6 + [True])
    for n in range(7):
        day = d("2027-02-27") + timedelta(days=n)
        assert str(sum(core.bar(sport, day).segments)) == core.phrase_during(sport, day)["big"]


def test_without_the_weekend_rule_sportlov_is_five_segments():
    sport = view("2027-03-01", weekend_before=False).current
    assert core.bar(sport, d("2027-03-01")).total == 5


def test_long_holidays_get_a_continuous_bar():
    jul = view("2027-01-01").current
    b = core.bar(jul, d("2027-01-01"))
    assert (b.total, b.segments, b.remaining, b.lit_percent) == (25, None, 11, 44.0)
    assert core.bar(jul, d("2026-12-18")).lit_percent == 100
    assert core.bar(jul, d("2027-01-11")).lit_percent == 4.0
    start = d("2027-01-01")
    two_weeks = core.Holiday("other", "Lov", "x", start, start + timedelta(days=core.MAX_SEGMENTS - 1), False)
    assert core.bar(two_weeks, start).segments is not None
    assert core.bar(replace(two_weeks, last_day=two_weeks.last_day + timedelta(days=1)), start).segments is None


# ── Summer and the sun ──

def test_summer_start_is_a_marker_then_the_sun():
    eve = view("2027-06-09")
    assert eve.state == "before"
    assert core.phrase_before(eve.next, d("2027-06-09"))["line"] == "dag kvar – imorgon är det sommarlov!"
    first = view("2027-06-10")
    assert (first.state, first.current.type) == ("summer", "summer")
    assert core.phrase_summer(first.current, d("2027-06-10"))["title"] == "Idag börjar sommarlovet!"
    assert core.phrase_summer(first.current, d("2027-07-15"))["title"] == "Glad sommar!"
    assert view("2027-07-15").state == "summer"


def test_the_sun_lasts_until_summer_sun_until():
    assert view("2027-08-20").state == "summer"
    assert view("2027-08-21").state == "none"
    assert view("2027-08-11", summer_sun_until="08-10").state == "none"
    none = view("2027-09-01")
    assert (none.current, none.next, none.upcoming) == (None, None, [])
    assert core.compute_view([], d("2027-01-01")).state == "none"


def test_a_new_school_year_replaces_the_sun_with_a_countdown():
    ics = "\r\n".join(["BEGIN:VCALENDAR", "BEGIN:VEVENT", "UID:huddinge-autumn-20271025@skollov.nu",
                       "DTSTART;VALUE=DATE:20271025", "DTEND;VALUE=DATE:20271030", "SUMMARY:Höstlov – Huddinge",
                       "END:VEVENT", "END:VCALENDAR"])
    v = core.compute_view(core.to_holidays(core.parse_ics(ics)[1]), d("2027-07-15"))
    assert (v.state, v.next.free) == ("before", d("2027-10-23"))
    assert core.phrase_before(v.next, d("2027-07-15"))["big"] == "100"


def test_a_calendar_ending_without_summer_warns_ahead():
    no_summer = [h for h in HOLIDAYS if h.type != "summer"]
    assert core.compute_view(no_summer, d("2027-02-01")).stale_warning is False
    assert core.compute_view(no_summer, d("2027-03-10")).stale_warning is True
    assert core.compute_view(no_summer, d("2027-04-10")).state == "none"
    assert view("2027-06-01").stale_warning is False


def test_one_day_start_markers():
    def one(summary):
        start, end = When(d("2027-06-10"), True, None), When(d("2027-06-11"), True, None)
        return core.to_holidays([{"summary": summary, "dtstart": start, "dtend": end}])[0]
    assert one("Sommarlovet börjar – Huddinge").open_ended
    assert one("Lovet börjar – Testby").open_ended
    assert not one("Studiedag – Testby").open_ended


def test_today_is_in_stockholm():
    assert core.today_in("Europe/Stockholm", datetime(2027, 2, 28, 23, 30, tzinfo=timezone.utc)) == d("2027-03-01")
    assert core.today_in("Europe/Stockholm", datetime(2027, 7, 1, 21, 59, tzinfo=timezone.utc)) == d("2027-07-01")
    assert core.today_in("Europe/Stockholm", datetime(2027, 7, 1, 22, 0, tzinfo=timezone.utc)) == d("2027-07-02")
    assert core.today_in("Not/AZone", datetime(2027, 7, 1, 22, 0, tzinfo=timezone.utc)) == d("2027-07-02")


# ── Length ──

def test_show_length_puts_the_length_after_the_name():
    v = view("2026-11-22", max_upcoming=3)
    assert core.phrase_before(v.next, d("2026-11-22"), True)["line"] == "dagar kvar till jullovet (25 dagar)!"
    assert [core.display_name(h, True) for h in v.upcoming] == ["Sportlov (7 dagar)", "Påsklov (4 dagar)", "Sommarlov"]
    sport = v.upcoming[0]
    assert core.phrase_before(sport, d("2027-02-26"), True)["line"] == "dag kvar – imorgon är det sportlov (7 dagar)!"
    assert core.phrase_before(sport, d("2027-02-24"), True)["line"] == "dagar kvar till sportlovet (7 dagar) – på lördag!"
    assert core.phrase_during(sport, d("2027-03-02"), True)["banner"] == "Det är sportlov (7 dagar)!"
    assert core.phrase_during(sport, d("2027-02-27"), True)["banner"] == "Äntligen sportlov (7 dagar)!"


def test_length_follows_the_weekend_rule():
    off = view("2026-11-22", max_upcoming=3, weekend_before=False)
    assert core.display_name(off.upcoming[0], True) == "Sportlov (5 dagar)"
    assert core.length_days(with_free("autumn")) == 7
    assert core.length_days(with_free("summer")) is None
    assert core.display_name(with_free("sport"), False) == "Sportlov"
    one = core.Holiday("other", "Lovdag", "x", d("2027-05-14"), d("2027-05-14"), False)
    assert core.display_name(one, True) == "Lovdag (1 dag)"


def test_slugify_matches_skollov_nu():
    assert core.slugify("Huddinge") == "huddinge"
    assert core.slugify("Upplands Väsby") == "upplands-vasby"
    assert core.slugify("Göteborg") == "goteborg"
    assert core.slugify(" Malmö ") == "malmo"
