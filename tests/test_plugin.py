import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from jinja2 import Environment, FileSystemLoader

from mirrordash_skollov import core, plugin
from mirrordash_skollov.plugin import SkollovModule

PACKAGE = Path(plugin.__file__).parent
FEED = (PACKAGE / "preview" / "huddinge.ics").read_bytes()
SCHEMA = json.loads((PACKAGE / "config_schema.json").read_text())
DEFAULTS = {key: prop["default"] for key, prop in SCHEMA["properties"].items() if "default" in prop}
SV = json.loads((PACKAGE / "translations" / "sv.json").read_text())


class Answer(tuple):
    """What the mirror's fetch gives: (data, error), and .fetched_at, when the data was downloaded."""
    fetched_at = datetime.now(timezone.utc)


def make_module(answer=(FEED, None), fetched_at=None, **settings):
    module = SkollovModule({**DEFAULTS, **settings})
    module.render_template = MagicMock(side_effect=lambda name, **context: context)
    module.translate = lambda key, default=None: SV.get(key, default)
    reply = Answer(answer)
    if fetched_at:
        reply.fetched_at = fetched_at
    module.fetch = AsyncMock(return_value=reply)
    module.expose = AsyncMock()
    return module


async def render_on(module, day: str):
    with patch.object(core, "today_in", return_value=date.fromisoformat(day)):
        return await module.render()


@pytest.mark.asyncio
async def test_fetches_the_kommuns_calendar_twice_a_day_at_most():
    module = make_module(kommun="Upplands Väsby")
    await render_on(module, "2026-11-22")
    module.fetch.assert_awaited_once()
    assert module.fetch.await_args.args[0] == "https://skollov.nu/kalender/upplands-vasby.ics"
    assert module.fetch.await_args.kwargs["max_age"] == 12 * 3600


@pytest.mark.asyncio
async def test_another_calendar_address_wins():
    module = make_module(calendar_url=" https://example.com/lov.ics ")
    await render_on(module, "2026-11-22")
    assert module.fetch.await_args.args[0] == "https://example.com/lov.ics"


@pytest.mark.asyncio
async def test_counts_down_to_jullovet():
    shown = await render_on(make_module(), "2026-11-22")
    assert shown["state"] == "before"
    assert shown["main"]["big"] == "26"
    assert shown["main"]["line"] == "dagar kvar till jullovet (25 dagar)!"
    assert shown["main"]["icon"] == "tree-pine"
    assert [u["name"] for u in shown["upcoming"]] == ["Sportlov (7 dagar)", "Påsklov (4 dagar)", "Sommarlov"]
    assert shown["bar"] is None and shown["notes"] == []


@pytest.mark.asyncio
async def test_during_sportlov_with_the_bar():
    shown = await render_on(make_module(max_upcoming=1), "2027-03-01")
    assert shown["state"] == "during"
    assert shown["main"]["big"] == "5"
    assert shown["bar"].segments == [False, False, True, True, True, True, True]
    assert [u["name"] for u in shown["upcoming"]] == ["Påsklov (4 dagar)"]


@pytest.mark.asyncio
async def test_the_list_to_come_can_be_turned_off():
    shown = await render_on(make_module(show_upcoming=False), "2026-11-22")
    assert shown["upcoming"] == []


@pytest.mark.asyncio
async def test_the_summer_sun():
    shown = await render_on(make_module(), "2027-07-01")
    assert shown["state"] == "summer"
    assert shown["main"]["title"] == "Glad sommar!"


@pytest.mark.asyncio
async def test_an_unknown_kommun_says_so():
    shown = await render_on(make_module(answer=(None, "http 404"), kommun="Ingenstans"), "2026-11-22")
    assert shown["state"] == "error"
    assert shown["message"]["text"] == "Hittade ingen lovkalender för ”Ingenstans” på skollov.nu."


@pytest.mark.asyncio
async def test_offline_without_saved_dates():
    shown = await render_on(make_module(answer=(None, "offline")), "2026-11-22")
    assert shown["state"] == "error"
    assert shown["message"]["icon"] == "cloud-off"


@pytest.mark.asyncio
async def test_an_answer_that_isnt_a_calendar():
    shown = await render_on(make_module(answer=(b"<html>Underhall</html>", None)), "2026-11-22")
    assert shown["state"] == "error"


@pytest.mark.asyncio
async def test_old_saved_dates_are_shown_with_a_note():
    old = datetime.now(timezone.utc) - timedelta(days=4)
    shown = await render_on(make_module(answer=(FEED, "offline"), fetched_at=old), "2026-11-22")
    assert shown["state"] == "before"
    assert shown["notes"] == [f"Når inte skollov.nu – visar sparade datum från {core.format_short(old.date())}."]

    recent = datetime.now(timezone.utc) - timedelta(days=1)
    shown = await render_on(make_module(answer=(FEED, "offline"), fetched_at=recent), "2026-11-22")
    assert shown["notes"] == []


@pytest.mark.asyncio
async def test_home_assistant_gets_the_countdown_once_per_change():
    module = make_module()
    await render_on(module, "2026-11-22")
    sent = {call.args[0]: call.args[1] for call in module.expose.await_args_list}
    assert sent == {"on_holiday": False, "next_holiday": "Jullov", "days_to_next": 26}

    module.expose.reset_mock()
    await render_on(module, "2026-11-22")
    module.expose.assert_not_awaited()

    await render_on(module, "2027-03-01")
    sent = {call.args[0]: call.args[1] for call in module.expose.await_args_list}
    assert sent == {"on_holiday": True, "next_holiday": "Påsklov", "days_to_next": 29}


@pytest.mark.asyncio
async def test_runs_on_a_mirror_without_mqtt():
    module = make_module()
    del module.expose
    assert (await render_on(module, "2026-11-22"))["state"] == "before"


# ── The template, rendered as the mirror does ──

def render_widget(**context):
    template = Environment(loader=FileSystemLoader(PACKAGE / "templates")).get_template("widget.html")
    return template.render(**{"translations": SV, "show_header": True, "heading": "", **context})


@pytest.mark.asyncio
@pytest.mark.parametrize("day", ["2026-11-22", "2027-03-01", "2027-01-01", "2027-07-01", "2027-09-01"])
async def test_every_state_renders(day):
    html = render_widget(**await render_on(make_module(show_dates=True), day))
    assert '<h2 class="module-header">Skollov</h2>' in html


@pytest.mark.asyncio
async def test_the_rendered_countdown():
    html = render_widget(**await render_on(make_module(), "2027-03-01"))
    assert "Det är sportlov (7 dagar)!" in html
    assert html.count("skollov-seg skollov-seg--lit") == 5


def test_every_emoji_is_shipped_and_has_no_script_or_link():
    codes = {e for _, _, e in core.TYPES.values()} | {core.OTHER_EMOJI, core.PARTY, core.CHEER, core.WAVE}
    assert codes <= set(plugin.EMOJI)
    for svg in plugin.EMOJI.values():
        assert svg.startswith("<svg") and "<script" not in svg and "href" not in svg and " on" not in svg


@pytest.mark.asyncio
async def test_emoji_is_the_default_look():
    html = render_widget(**await render_on(make_module(), "2027-03-05"))  # sportlov's last day
    assert html.count('class="skollov-emoji skollov-icon"') == 1
    assert plugin.EMOJI["26f7"] in html  # ⛷️ in the hero
    assert plugin.EMOJI["1f973"] in html  # 🥳 after "sista dagen!"
    assert plugin.EMOJI["1f423"] in html  # 🐣 in the list
    assert "data-lucide=\"mountain-snow\"" not in html


@pytest.mark.asyncio
async def test_the_icon_look_has_no_emoji():
    html = render_widget(**await render_on(make_module(layout="icons"), "2027-03-05"))
    assert 'data-lucide="mountain-snow"' in html and 'data-lucide="egg"' in html
    assert "skollov-emoji" not in html.split("<style>")[0]


def test_heading_text_replaces_the_title():
    html = render_widget(state="error", message={"icon": "x", "text": "", "hint": ""}, heading="Lov")
    assert '<h2 class="module-header">Lov</h2>' in html
