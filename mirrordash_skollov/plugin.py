import logging
from datetime import datetime, timedelta
from pathlib import Path

from mirrordash_skollov import core

logger = logging.getLogger("mirrordash.modules.mirrordash_skollov")

CALENDAR_URL = "https://skollov.nu/kalender/{slug}.ics"
HEADERS = {"User-Agent": "mirrordash-skollov (MirrorDash module; fetches at most twice a day)",
           "Accept": "text/calendar"}
FETCH_EVERY = 12 * 3600  # skollov.nu's dates change a few times a year: twice a day is plenty
CACHE_WARNING = timedelta(days=3)  # say so when the dates shown are older than this
# Twemoji (CC-BY 4.0, emoji/LICENSE.md) as inline SVG: in colour on any mirror, with no emoji font on it
EMOJI = {f.stem: f.read_text().strip() for f in (Path(__file__).parent / "emoji").glob("*.svg")}


def symbol(h: core.Holiday) -> dict:
    """What a holiday is drawn with: a Lucide icon, or its emoji (the Look setting decides)."""
    return {"icon": h.icon, "emoji": h.emoji, "type": h.type}


class SkollovModule:
    # Keeps pytest from collecting this class as a test
    __test__ = False

    def __init__(self, config):
        # The mirror adds self.render_template, self.translate, self.fetch and self.expose after __init__.
        self.config = config
        self.name = "mirrordash_skollov"
        self.interval = 900  # drawn every 15 minutes, so a new day shows soon after midnight; fetched twice a day
        self.slug = core.slugify(config["kommun"])
        self.url = config["calendar_url"].strip() or CALENDAR_URL.format(slug=self.slug)
        self.timezone = config.get("globals", {}).get("timezone", "Europe/Stockholm")
        self.shared = {}  # what Home Assistant was last sent

    def text(self, key: str, default: str, **values) -> str:
        return self.translate(key, default).format(**values)

    async def render(self) -> str:
        answer = await self.fetch(self.url, headers=HEADERS, max_age=FETCH_EVERY)
        body, error = answer
        holidays = []
        if body is not None:
            try:
                holidays = core.to_holidays(core.parse_ics(body.decode("utf-8", errors="replace"))[1])
            except ValueError:
                error = error or "invalid"
        if error:
            logger.info(f"{self.url}: {error}")
        if not holidays:
            return self.render_template("widget.html", state="error", message=self.error_message(error))

        today = core.today_in(self.timezone)
        show_length = self.config["show_length"]
        view = core.compute_view(
            holidays, today,
            max_upcoming=self.config["max_upcoming"] if self.config["show_upcoming"] else 0,
            weekend_before=self.config["include_weekend_before"],
            summer_sun_until=self.config["summer_sun_until"],
            stale_warning_days=self.config["stale_warning_days"],
        )
        await self.share(view, today)

        main, bar = {}, None
        if view.state == "before":
            main = core.phrase_before(view.next, today, show_length) | symbol(view.next)
        elif view.state == "during":
            main = core.phrase_during(view.current, today, show_length) | symbol(view.current)
            bar = core.bar(view.current, today)
        elif view.state == "summer":
            main = core.phrase_summer(view.current, today) | symbol(view.current)

        upcoming = [symbol(h) | {"name": core.display_name(h, show_length), "until": core.phrase_until(h, today)}
                    for h in view.upcoming]
        notes = []
        if view.stale_warning:
            notes.append(self.text("stale", "Next school year's holidays aren't on skollov.nu yet."))
        fetched = getattr(answer, "fetched_at", None)
        if error and fetched and datetime.now(fetched.tzinfo) - fetched >= CACHE_WARNING:
            notes.append(self.text("cached", "Can't reach skollov.nu: showing dates saved on {date}.",
                                   date=core.format_short(fetched.date())))
        return self.render_template("widget.html", state=view.state, main=main, bar=bar, upcoming=upcoming,
                                    notes=notes, show_dates=self.config["show_dates"], layout=self.config["layout"],
                                    emoji=EMOJI)

    def error_message(self, error: str | None) -> dict:
        if error == "http 404" or error is None:
            # No such kommun on skollov.nu (or a calendar with no lov in it)
            return {"icon": "map-pin-off",
                    "text": self.text("not_found", "No school holiday calendar for “{kommun}” on skollov.nu.",
                                      kommun=self.config["kommun"]),
                    "hint": self.text("check_kommun", "Check the municipality in the module's settings.")}
        return {"icon": "cloud-off", "text": self.text("offline", "Couldn't fetch the holidays from skollov.nu."),
                "hint": self.text("retry", "Trying again in a while.")}

    # ── Home Assistant (MQTT) ── once the owner shares this module under Admin → Settings → MQTT
    async def share(self, view: core.View, today) -> None:
        """Days to the next lov, its name, and whether it is lov today; sent only when they change."""
        if not hasattr(self, "expose"):  # a mirror before MirrorDash 0.10
            return
        ahead = view.next or (view.upcoming[0] if view.upcoming else None)
        values = {
            "on_holiday": view.state in ("during", "summer"),
            "next_holiday": ahead.name if ahead else "",
            "days_to_next": core.days_between(today, ahead.free) if ahead else -1,
        }
        for name, value in values.items():
            if self.shared.get(name) != value:
                await self.expose(name, value)
                self.shared[name] = value
