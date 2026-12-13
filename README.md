# mirrordash-skollov

A [MirrorDash](https://github.com/Menturan/MirrorDash) module that counts down to the next Swedish school
holiday (*skollov*), with dates for your kommun from [skollov.nu](https://skollov.nu).

![Skollov during sportlov](screenshot.png)

What it shows:

- **Before a lov:** days left until the first free day, e.g. *26 dagar kvar till jullovet!* A lov that starts on
  a Monday counts from the Saturday before, so the weekend is never a gap.
- **During a lov:** days left of it, today included, with a bar that loses one block a day (one continuous bar
  for lov longer than two weeks).
- **Summer:** a sun from the first day of sommarlov until 20 August (or until skollov.nu publishes the next
  school year, whichever comes first).
- **Below:** the next few lov, e.g. *Sportlov (7 dagar) – om 97 dagar*.
- A note when next year's dates aren't published yet, or when skollov.nu can't be reached and older saved
  dates are shown.

Each holiday has its emoji (🍂 🎄 ⛷️ 🐣 ☀️), in colour on any mirror: they are drawn from images in the module, so
the mirror needs no emoji font. Prefer the mirror's calm white line icons? Set **Look** to *Icons*.

The texts on the mirror are Swedish, as the holidays are.

## Setup

1. In the mirror's admin page, open **Modules**, find **Skollov** and install it.
2. Under the module's settings, set **Municipality** to your kommun, written as you would
   (*Huddinge*, *Upplands Väsby*, *Göteborg*). No account or API key is needed.

## Settings

| Setting | Default | What it does |
| :--- | :--- | :--- |
| Look | Emoji | Colour emoji, or the mirror's white line icons. |
| Municipality | Huddinge | The kommun whose holidays are shown. |
| Show Holidays to Come | on | The list below the countdown. |
| Holidays in the List | 3 | How many lov the list shows. |
| Count the Weekend Before | on | A lov starting on a Monday counts from the Saturday before. |
| Show Length | on | *Sportlov (7 dagar)*. |
| Show Dates | off | A line with the first or last free day. |
| Summer Sun Until *(Advanced)* | 08-20 | The last day of the summer sun when no newer dates exist. |
| Warn Days Ahead *(Advanced)* | 30 | When to warn that the calendar runs out (only without a summer start). |
| Calendar Address *(Advanced)* | – | Another iCalendar address instead of skollov.nu's. |

The calendar is fetched at most twice a day; the card is redrawn every 15 minutes so a new day shows soon after
midnight. Without internet it keeps showing the last dates it got.

## Home Assistant

When the module is shared under **Admin → Settings → MQTT**, it gives Home Assistant three entities:

| Entity | Example |
| :--- | :--- |
| Days to next holiday (sensor, d) | `26` (`-1` when nothing is ahead) |
| Next holiday (sensor) | `Jullov` |
| School holiday (binary sensor) | on during a lov and the summer sun |

## Development

```bash
uv run pytest
uvx mirrordash-sdk validate .
```

`mirrordash_skollov/core.py` holds the logic (reading the calendar, the countdown, the Swedish words) and is
tested against a real skollov.nu feed in `mirrordash_skollov/preview/huddinge.ics`, which is also the admin
page's preview. The emoji are [Twemoji](https://github.com/jdecked/twemoji) (CC-BY 4.0, see
`mirrordash_skollov/emoji/LICENSE.md`). Ported from [MMM-Skollov](https://github.com/htilly/MMM-Skollov), its MagicMirror² sibling.
