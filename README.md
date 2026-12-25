# Fahrplan bot

A Telegram bot that finds bus and train connections anywhere in Germany, in German, English and
Greek. Try it: [@de_fahrplan_bot](https://t.me/de_fahrplan_bot).

This is a hobby project, not an official service of any transport company or association. Parts of
it were written with AI assistance.

## What it does

- **Shops and other places:** "Starbucks Bielefeld", "Apotheke in Köln", or just "Rewe" and
  📍 Closest to me (asks for the location, which is then also the start). Searched in an index
  on this server, made from the Germany map tiles (OpenStreetMap data; see Run).
- **Search as you type:** 🔎 on the question screens puts `@bot` into the text field; stops,
  addresses and places appear above it while typing (Telegram's inline mode, `live.py`), with
  nothing typed 🏠 💼 ⭐ 🕘. Only in the person's own chat with the bot. Needs `/setinline` at
  @BotFather; the bot notices within a minute, and hides 🔎 while it's off.
- **Where to / where from:** a typed address or stop, a shared location, a Google/Apple Maps
  link, ⭐ favourites or 🕘 recent places (per person). 🏠 Home and 💼 Work are the menu's top
  buttons: they plan a trip there and ask for the location right away.
- **Results:** the next 2 connections step by step, ⏪ Earlier, ⏩ Later, 🕐 Time (buttons or
  typed: `18:30`, `an 18:30`, `morgen 7:45`, `Fr 18:30`, `in 20 min`), 🔁 Way back, ⭐ Save. With
  platforms, also changed ones ("Gl. 9 (statt 8)").
- **🔔 Reminder** for a connection: 15 minutes (each person can pick 5 to 60) before they have
  to leave, a message with sound says when to go and whether it's on time. Until the arrival
  it then writes only when leaving or arriving moves by 5 minutes or more, a platform changes,
  a ride is cancelled or a change won't work (with other connections from there). Up to 3.
- **📆 Regular trips** ("Mon–Fri 07:40", up to 5, can be paused): checked on their days at the
  same time before leaving; writes only if something is wrong, also when it doesn't run or
  couldn't be checked.
- **📤 Share:** a plain message to forward, from the first stop to the last (no addresses).
- **⚠️ Notices:** what the operators say about the lines shown (roadworks, strikes, …).
- **🚏 Departures:** the next 10 at the closest stop or any stop, with live delays; stops can
  be saved.
- **🗺 Map:** the route of the first connection is a 3:2 picture above the results, in the same
  message; buttons switch to the other. Light or dark (⚙️ Settings; Telegram tells bots
  nothing about a phone's dark mode). Every ride has a
  badge with its vehicle and line number (where there's room) and its
  colour, walks in grey, start, changes and end named. Drawn by our own renderer
  (tileserver-gl, compose service `map`) with a Protomaps style and Germany tiles.
- **🎫 Deutschlandticket only:** leaves out ICE/IC/EC/… and special fares (Flixbus,
  FlixTrain); remembered per person.
- **Servers:** westfalenfahrplan.de (NWL) when both ends are in NRW, else efa-bw.de (NVBW,
  all of Germany); searches ask both.
- **A service of your own (`SERVICE_SOCKET`, optional):** instead of those servers the bot can ask
  a timetable service over a Unix socket (`service.py`). `TIMETABLE` (`efa` or `service`) says
  which one everybody has; the admin can switch to the other for themselves in ⚙️ Settings, to
  try it first (`versions.py`). A reminder stays with the one that found the connection.
- **Proxies (`PROXIES=mullvad`):** each timetable request goes through a random Mullvad
  SOCKS5 proxy: German ones first; after 5 failures in a row the rest of Europe, then
  anywhere, then the tunnel's own exit; back to Germany after 15 minutes. Needs the bot
  inside a Mullvad tunnel (see compose.yaml). Telegram goes straight out
  of the tunnel.
- **Languages:** German (default), Greek, English. The first time, the bot asks with a
  📱 share-number button (+49 → German, +30 → Greek, else English; only the language is
  kept, never the number) and a button per language. ⚙️ Settings change it later.
- **Menu:** tiles (🚆 Trip, 🚏 Departures, 🔔 Reminders, ⭐ Favourites, ⚙️ Settings, ❓ Help,
  🔒 Privacy, 👥 Users for the admin); ☰ Menu on every screen.
- **⚙️ Settings:** language, language from my number, Deutschlandticket only, light or dark maps, when to remind, edit
  favourites, delete my data.
- **Access (`ACCESS` in compose.yaml):** `allowlist` (default) or `public` (anyone).
  `ADMIN_ID` is always allowed. On the allow list, anyone else gets "private bot", and
  the admin gets ✅ Allow / 🚫 Block buttons. `/users` lists who's allowed (🗑 removes).

- **📊 Stats (admin only, `/stats`):** how many people are allowed, waiting, blocked and active;
  searches, boards, reminders, alerts, shares and failed lookups today, in 7 and in 30 days;
  database size, running time, proxies in use. Only daily totals, never who.

Commands: `/menu`, `/trip [where]`, `/departures [stop]`, `/reminders`, `/settings`, `/help`, `/privacy`, `/forget` (deletes
your places, reminders and settings), `/users` and `/stats` (admin).

## Data

**The chat stays short:** one live screen (a new one deletes the old), and what people send
is deleted once it's handled. Reminders stay next to it until the trip is over. Screens go after 46 hours, as Telegram allows deleting for 48.

Stored about nobody in particular: how often each feature was used per day (30 days).

Stored per person: Telegram ID, access and the day last seen (no names), language and
settings, favourites, saved stops, home and work, last 5 places, the open trip (with its map
requests) or departure board, followed connections (until the arrival), regular trips, the IDs of messages on screen. Open trips go after a day, everything after
183 days without use (checked hourly), or at once with `/forget`. On the allow list, the ID,
access and day stay; blocked IDs always stay. Limits per person: 30 actions a minute, 300 an
hour, 3 at a time (not for the admin).

## Run

You need Docker, a bot token from [@BotFather](https://t.me/BotFather) and your Telegram user ID.
For 🔎 search as you type, switch on inline mode at @BotFather (`/setinline`).

```bash
cp .env.example .env && chmod 600 .env   # TELEGRAM_TOKEN, ADMIN_ID
mkdir -p ~/.local/state/fahrplan-bot ~/.local/state/fahrplan/tiles
docker compose up -d --build
docker compose logs -f bot
```

The containers run as user 1000. Own settings go into `compose.override.yaml`.

**Maps and shop search** need the Germany tiles (7.4 GB), cut out of a daily
[Protomaps build](https://maps.protomaps.com/builds/). Without them the bot runs without pictures,
with the timetable servers' places only. Fetch them, then make the index of shops and places
(2.1 million, 350 MB, needs [uv](https://docs.astral.sh/uv/) and about 10 minutes):

```bash
docker run --rm -u 1000:1000 -v ~/.local/state/fahrplan/tiles:/data protomaps/go-pmtiles extract \
  https://build.protomaps.com/YYYYMMDD.pmtiles /data/germany.pmtiles --bbox=5.8,47.2,15.1,55.1
docker compose restart map
nice uv run --group tools python tools/build_pois.py
```

State: `~/.local/state/fahrplan-bot/bot.sqlite3` (users, per-person meta, places, reminders, daily totals).

## Develop

```bash
uv sync
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
uv run mypy src tests
```

## Licence

[MIT](LICENSE). Map data and the outline of NRW © OpenStreetMap contributors (ODbL); map style and
icons from [Protomaps](https://protomaps.com) (BSD-3-Clause, MIT); fonts: Noto Sans (OFL, see
`map/fonts/OFL.txt`). Timetable data comes from the public interfaces of westfalenfahrplan.de (NWL)
and efa-bw.de (NVBW).
