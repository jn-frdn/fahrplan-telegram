"""Every text the bot shows, in German (the default), English and Greek."""

from datetime import date
from typing import Literal

Lang = Literal["de", "en", "el"]
DEFAULT: Lang = "de"

EN: dict[str, str] = {
    # trip: questions
    "where_to": "🚆 Where to?",
    "from_x": "From {x}",
    "to_x": "🚆 To {x}",
    "trip": "🚆 Trip",
    "where_from": "Where from?",
    "search_help": (
        "Type an address, stop or place (e.g. a shop), send a location or a Google Maps link, or "
        "pick one:"
    ),
    "location_help": "📍 Send me your location: 📎 → Location → Send your current location.",
    "my_location": "📍 My location",
    "edit_favourites": "✏️ Favourites",
    "back": "◀ Back",
    "new_trip": "🆕 New trip",
    "searching": "⏳ Searching…",
    "search_failed": "Search failed ({e}). Try again?",
    "nothing_found": "Nothing found for “{q}”. Try another spelling or a stop name.",
    "which_to": "🔍 Where to: which one?",
    "closest": "📍 Closest to me",
    "live": "🔎 Search as you type",
    "live_open": "Open the trip planner",
    "which_from": "🔍 Where from: which one?",
    "gone": "That option isn't there anymore.",
    # locations and links
    "from_here": "📍 From here",
    "to_here": "🏁 To here",
    "got_location": "📍 Got the location. From here, or to here?",
    "your_location": "Your location",
    "pin": "Pin",
    "reading_link": "⏳ Reading the link…",
    "bad_link": "I couldn't read that link ({e}).",
    "send_location": "📍 Tap the button below to send your location.",
    "send_location_button": "📍 Send my location",
    # time
    "when": "🕐 When?",
    "time_help": (
        "Or type a time: 18:30 (leave then), arrive 18:30 (arrive by), tomorrow 7:45, "
        "fri 18:30, 24.12. 9:00, in 20 min."
    ),
    "bad_time": "I didn't get that time.",
    "now": "🕐 Now",
    "plus_min": "+{m} min",
    "plus_hour": "+1 h",
    # results
    "looking_up": "⏳ Looking up connections…",
    "looking_up_far": "⏳ Looking up connections… (across Germany this can take 1–2 minutes)",
    "same_place": "Start and destination are the same place.",
    "load_failed": "Couldn't load connections ({e}).",
    "arrive_by": "🏁 Arrive by {on}{t}",
    "leave_from": "🕐 Leave from {on}{t}",
    "leave_now": "🕐 Leave now",
    "dt_line": "🎫 Deutschlandticket only (no ICE, IC, EC, Flixbus)",
    "no_connections": "No connections found.",
    "leave_in": " · leave in {x}",
    "earlier": "⏪ Earlier",
    "later": "⏩ Later",
    "map": "🗺 Map {n}",
    "time": "🕐 Time",
    "way_back": "🔁 Way back",
    "update": "🔄 Update",
    "save": "⭐ Save",
    "dt_on": "🎫 D-Ticket only ✅",
    "dt_off": "🎫 D-Ticket only ☐",
    # favourites
    "too_many": "You have {n} favourites already. Delete one first.",
    "favourite": "Favourite",
    "save_failed": "⚠️ Couldn't save the favourite. Try again later.",
    "saved_as": "⭐ Saved as “{label}”.\n\nType a short name to rename it (e.g. Gym).",
    "keep_it": "✅ Keep it",
    "favourites_edit": "⭐ Favourites: tap one to delete it.",
    "no_favourites": "No favourites yet.",
    # a connection
    "direct": "direct",
    "change": "1 change",
    "changes": "{n} changes",
    "minutes": "{n} min",
    "hours": "{h} h {m:02d} min",
    "board_from": " from {x}",
    "get_off": "⬇️ get off at {x}",
    "stay_on": "🪑 stay on at {x}: now {line}{wait}",
    "waits": " (waits {n} min)",
    "walk_to": "🚶 {n} min to {x}",
    "walk_end": " ({n} min walk)",
    # access and help
    "private": (
        "🔒 This is a private bot. I've asked its owner to let you in; you'll get a message."
    ),
    "still_waiting": "🔒 Still waiting for the owner to let you in.",
    "welcome": "✅ You're in! Type where you want to go, e.g. Bielefeld Hbf, or open ☰ Menu.",
    "help": (
        "🚆 I find bus and train connections anywhere in Germany.\n\n"
        "Type where you want to go: an address, a stop or a place like Starbucks Bielefeld or "
        "pharmacy (📍 finds the closest). Or send a location or a Google Maps link. Then pick "
        "where from, and I show the next 2 connections and a map of the first one; 🗺 shows the "
        "other. You can save ⭐ favourites, pick a time, see the way back, and "
        "switch on 🎫 Deutschlandticket only (no ICE, IC, EC or Flixbus).\n\n"
        "Below the connections:\n"
        "🔔 reminds you before you have to leave and tells you about delays, cancellations and "
        "new platforms until you arrive\n"
        "📆 for trips you take regularly: I check them on their days and write only if "
        "something is wrong\n"
        "📤 a message to forward\n"
        "⚠️ notices about the lines, e.g. roadworks\n\n"
        "🔎 shows matches while you type.\n"
        "🏠 💼 in the menu take you home or to work from where you are.\n"
        "🚏 Departures shows what leaves next at a stop.\n\n"
        "⚙️ Settings: language, Deutschlandticket, light or dark maps, when to remind you, "
        "favourites, delete your data.\n\n"
        "/menu – the menu\n/trip – new trip\n/departures – departures at a stop\n"
        "/reminders – reminders and regular trips\n/settings – settings\n"
        "/privacy – what I store"
    ),
    "privacy": (
        "🔒 Your privacy\n"
        "\n"
        "This bot is a free hobby project. It isn't affiliated with any transport company "
        "and has no ads and no analytics services.\n"
        "\n"
        "What I store, on my own server:\n"
        "• your ⭐ favourites and saved stops, 🏠 home and 💼 work if you set them, and 🕘 last "
        "5 places\n"
        "• your settings: language, 🎫 Deutschlandticket, 🗺 maps, ⏰ when to remind you\n"
        "• the trip you're planning with the routes for its maps, or the stop you're looking at, "
        "for about a day\n"
        "• connections with a 🔔 reminder, until you arrive or stop it\n"
        "• your 📆 regular trips with their days and times, until you delete them\n"
        "• your Telegram ID, whether you may use the bot and the day you last used it\n"
        "• for up to 2 days, the IDs of the bot's messages on screen (not "
        "their text), so old ones can be deleted\n"
        "• how often each feature is used per day, as plain totals without any link to you, "
        "for 30 days\n"
        "I don't store your name. If you share your phone number, I keep only the language "
        "it points to. Your searches aren't logged.\n"
        "\n"
        "What you send is deleted from the chat once it's handled, "
        "and old screens when a new one opens.\n"
        "\n"
        "When stored data is deleted: after about 6 months without use, or right away with ⚙️ "
        "Settings → 🗑 Delete my data (or /forget).\n"
        "\n"
        "Who else sees something:\n"
        "• Telegram carries all messages between you and the bot; its own privacy policy "
        "applies: telegram.org/privacy\n"
        "{servers}"
        "The 🗺 maps and the search for shops and other places run on my own server, with data from "
        "OpenStreetMap; nobody else is asked for them.\n"
        "\n"
        "Questions? ogle-dish-observer@duck.com"
    ),
    "privacy_efa": (
        "• Your searches, locations and stops go to the timetable servers "
        "westfalenfahrplan.de (NWL) and efa-bw.de (NVBW), and a short maps link goes to "
        "Google to open it. My server sends them, through a VPN (Mullvad), without your "
        "name, Telegram ID or IP address. For 🔔 and 📆 it also asks on its own, at the times "
        "of your trips.\n"
        "• With 🔎 Search as you type, both already get what you've typed so far, before you pick "
        "a result. I keep the suggestions only in memory, for a short time.\n"
    ),
    "privacy_service": (
        "• Your searches, locations and stops go to the timetable service on my own server. It "
        "plans trips itself. For places, stops near you and live times it asks "
        "westfalenfahrplan.de (NWL), vvo-online.de (VVO) and efa-bw.de (NVBW), and for the rest "
        "too if it finds nothing itself. They get what the question needs, such as the text or "
        "a stop, through a VPN (Mullvad), without your name, Telegram ID or IP address. A short "
        "maps link goes to Google to open it. For 🔔 and 📆 my server also asks on its own, at the "
        "times of your trips.\n"
        "• With 🔎 Search as you type, they already get what you've typed so far, before you pick "
        "a result. Suggestions and other answers stay only in memory: here briefly, "
        "in the service for up to an hour or until newer ones replace them, without a link to "
        "you.\n"
    ),
    "version": "🧪 Version: {x}",
    "version_efa": "old (NWL and NVBW)",
    "version_service": "new (own timetable service)",
    "version_efa_button": "🧪 Switch to the new version",
    "version_service_button": "🧪 Switch to the old version",
    "change_missed": "⚠️ You'll probably miss this change:",
    "privacy_private": (
        "🔒 While this bot is private, your Telegram ID, your access and the day you last "
        "used it stay on the allow list when your data is deleted."
    ),
    "slow_down": "⏳ That's a lot at once. Please wait a moment and try again.",
    "forgotten": "🗑 Deleted your places, reminders, regular trips and settings.",
    # menu and settings
    "menu": "☰ Menu",
    "menu_title": "🚆 Fahrplan – what would you like to do?",
    "menu_status": "🎫 Deutschlandticket only: {dt} · 🌐 {lang}",
    "on": "on",
    "off": "off",
    "tile_trip": "🚆 Trip",
    "tile_favourites": "⭐ Favourites",
    "tile_settings": "⚙️ Settings",
    "tile_help": "❓ Help",
    "tile_privacy": "🔒 Privacy",
    "tile_users": "👥 Users",
    "tile_stats": "📊 Stats",
    "settings_title": "⚙️ Settings",
    "settings_lang": "🌐 Language: {lang}",
    "settings_dt": "🎫 Deutschlandticket only: {dt}",
    "settings_map": "🗺 Maps: {x}",
    "map_light": "light",
    "map_dark": "dark",
    "map_setting_light": "🗺 Maps: light ☀️",
    "map_setting_dark": "🗺 Maps: dark 🌙",
    "detect_lang": "📱 Language from my number",
    "dt_setting_on": "🎫 D-Ticket only: on ✅",
    "dt_setting_off": "🎫 D-Ticket only: off",
    "forget_button": "🗑 Delete my data",
    "forget_confirm": (
        "🗑 Delete your places, reminders, regular trips and settings? This can't be undone."
    ),
    "forget_yes": "🗑 Yes, delete",
    "lang_set": "🌐 Language: {lang} ✅",
    "not_own_number": "📱 Please share your own number with the button.",
    "platform": "Pl. {x}",
    "stand": "Bay {x}",
    "platform_was": " (instead of {x})",
    "cancelled": "cancelled",
    # home and work
    "home": "Home",
    "work": "Work",
    "go_home": "🏠 Go home",
    "go_work": "💼 Go to work",
    "own_ask": "Type the address or a stop, send a location or a Google Maps link:",
    "own_saved": "✅ {x} saved: {p}",
    "own_delete": "🗑 Delete it",
    "which_own": "🔍 Which one?",
    "departures_here": "🚏 Departures here",
    # one connection
    "which": "Which connection?",
    "which_regular": "📆 Which connection do you take regularly?",
    "regular": "📆 Regular",
    "share": "📤 Share",
    "share_how": "📤 Forward the message below, or copy its text.",
    "notices": "⚠️ Notices ({n})",
    "notices_title": "⚠️ What the operators say about these lines:",
    # departures
    "tile_departures": "🚏 Departures",
    "b_ask": "Which stop? Type its name, send a location, or pick one:",
    "b_nearby": "📍 Closest stop",
    "b_which": "🔍 Which stop?",
    "b_no_stops": "No stops found nearby.",
    "b_walk": "🚶 {n} min ({m} m)",
    "b_none": "No departures in the next hours.",
    "b_failed": "Couldn't load departures ({e}).",
    "b_save": "⭐ Save stop",
    "b_unsave": "✖ Remove saved stop",
    # reminders
    "tile_reminders": "🔔 Reminders",
    "r_leave": "🔔 Leave at {t} (in {x})",
    "r_leave_now": "🔔 Leave now!",
    "r_on_time": "✅ {line} is on time.",
    "r_late": "⏱ {line} is {n} min late",
    "r_no_live": "ℹ️ No live data for the first ride: times are from the timetable.",
    "r_following": "I'll write again only if something important changes.",
    "r_set": (
        "🔔 I'll write to you {on}at {t}, before you have to leave at {leave}.\n\n"
        "{x}\n\n"
        "After that I'll write only if something important changes, until you arrive."
    ),
    "r_set_now": (
        "🔔 I'm following this connection. You have to leave at {leave}.\n\n"
        "{x}\n\n"
        "I'll write if something important changes, until you arrive."
    ),
    "r_over": "That connection is over already.",
    "r_too_many": "You have {n} reminders already. Stop one first.",
    "r_ended": "That reminder has ended already.",
    "r_stopped": "⏹ Stopped: {x}",
    "stop_reminder": "⏹ Stop reminder",
    "r_lead": "⏰ I write {n} min before you have to leave.",
    "r_lead_button": "⏰ {n} min before",
    "r_lead_ask": "⏰ How long before you have to leave should I write?",
    "r_active": "Active now:",
    "r_none": (
        "None yet. Search a connection, then tap 🔔 to be reminded once, or 📆 if you take it "
        "regularly."
    ),
    "c_departs": "{line} leaves at {t} instead of {old}.",
    "c_leave": "🚶 Leave at {t} instead of {old}.",
    "c_arrive": "🏁 You arrive at {t} instead of {old}.",
    "c_platform": "↔️ {line} at {stop}: {x} instead of {old}.",
    "p_cancelled": "❌ {line} at {t} is cancelled.",
    "p_change": "⚠️ Your change at {stop} won't work: {a} arrives {ta}, {b} leaves {tb}.",
    "others": "🔍 Other connections",
    "others_from": "Other connections from {x}:",
    # regular trips
    "g_title": "Regular trips:",
    "g_explain": (
        "On these days I check the connection {n} min before you have to leave. I write only "
        "if something is wrong: a delay of 5 min or more, a cancellation, a change that won't"
        " work.\n\n"
        "Tap the days to change them."
    ),
    "g_pause": "⏸ Pause",
    "g_resume": "▶️ Resume",
    "g_delete": "🗑 Delete",
    "g_manage": "📆 Change this trip",
    "g_too_many": "You have {n} regular trips already. Delete one first.",
    "g_not_today": "This connection doesn't run as usual today.",
    "g_unchecked": (
        "I couldn't check this connection just now, please look yourself. I'll keep trying."
    ),
    "g_ended": (
        "📆 Your regular trips have ended, because you hadn't used the bot for about 6 months."
        " All your data is deleted. You can set them up again any time."
    ),
}

DE: dict[str, str] = {
    "where_to": "🚆 Wohin?",
    "from_x": "Von {x}",
    "to_x": "🚆 Nach {x}",
    "trip": "🚆 Verbindung",
    "where_from": "Von wo?",
    "search_help": (
        "Schreib eine Adresse, eine Haltestelle oder einen Ort (z. B. einen Laden), schick einen "
        "Standort oder Google-Maps-Link oder wähle:"
    ),
    "location_help": "📍 Schick mir deinen Standort: 📎 → Standort → Aktuellen Standort senden.",
    "my_location": "📍 Mein Standort",
    "edit_favourites": "✏️ Favoriten",
    "back": "◀ Zurück",
    "new_trip": "🆕 Neue Suche",
    "searching": "⏳ Suche…",
    "search_failed": "Suche fehlgeschlagen ({e}). Nochmal?",
    "nothing_found": "Nichts gefunden für „{q}“. Andere Schreibweise oder eine Haltestelle?",
    "which_to": "🔍 Wohin: welche davon?",
    "closest": "📍 In meiner Nähe",
    "live": "🔎 Suche mit Vorschlägen",
    "live_open": "Fahrplan-Bot öffnen",
    "which_from": "🔍 Von wo: welche davon?",
    "gone": "Diese Auswahl gibt es nicht mehr.",
    "from_here": "📍 Von hier",
    "to_here": "🏁 Hierhin",
    "got_location": "📍 Standort erhalten. Von hier oder hierhin?",
    "your_location": "Dein Standort",
    "pin": "Pin",
    "reading_link": "⏳ Lese den Link…",
    "bad_link": "Den Link konnte ich nicht lesen ({e}).",
    "send_location": "📍 Tipp unten auf den Knopf, um deinen Standort zu schicken.",
    "send_location_button": "📍 Standort senden",
    "when": "🕐 Wann?",
    "time_help": (
        "Oder schreib eine Zeit: 18:30 (ab), an 18:30 (Ankunft bis), morgen 7:45, Fr 18:30, "
        "24.12. 9:00, in 20 min."
    ),
    "bad_time": "Diese Zeit habe ich nicht verstanden.",
    "now": "🕐 Jetzt",
    "plus_min": "+{m} min",
    "plus_hour": "+1 Std.",
    "looking_up": "⏳ Suche Verbindungen…",
    "looking_up_far": ("⏳ Suche Verbindungen… (deutschlandweit kann das 1–2 Minuten dauern)"),
    "same_place": "Start und Ziel sind derselbe Ort.",
    "load_failed": "Verbindungen konnten nicht geladen werden ({e}).",
    "arrive_by": "🏁 Ankunft bis {on}{t}",
    "leave_from": "🕐 Abfahrt ab {on}{t}",
    "leave_now": "🕐 Abfahrt jetzt",
    "dt_line": "🎫 Nur Deutschlandticket (kein ICE, IC, EC, Flixbus)",
    "no_connections": "Keine Verbindungen gefunden.",
    "leave_in": " · los in {x}",
    "earlier": "⏪ Früher",
    "later": "⏩ Später",
    "map": "🗺 Karte {n}",
    "time": "🕐 Zeit",
    "way_back": "🔁 Rückweg",
    "update": "🔄 Aktualisieren",
    "save": "⭐ Merken",
    "dt_on": "🎫 Nur D-Ticket ✅",
    "dt_off": "🎫 Nur D-Ticket ☐",
    "too_many": "Du hast schon {n} Favoriten. Lösche zuerst einen.",
    "favourite": "Favorit",
    "save_failed": "⚠️ Favorit konnte nicht gespeichert werden. Versuch es später nochmal.",
    "saved_as": (
        "⭐ Gemerkt als „{label}“.\n\nSchreib einen kurzen Namen, um ihn umzubenennen (z. B. Oma)."
    ),
    "keep_it": "✅ So lassen",
    "favourites_edit": "⭐ Favoriten: tippe einen an, um ihn zu löschen.",
    "no_favourites": "Noch keine Favoriten.",
    "direct": "direkt",
    "change": "1 Umstieg",
    "changes": "{n} Umstiege",
    "minutes": "{n} min",
    "hours": "{h} Std. {m:02d} min",
    "board_from": " ab {x}",
    "get_off": "⬇️ aussteigen: {x}",
    "stay_on": "🪑 sitzen bleiben in {x}: jetzt {line}{wait}",
    "waits": " (wartet {n} min)",
    "walk_to": "🚶 {n} min zu {x}",
    "walk_end": " ({n} min zu Fuß)",
    "private": (
        "🔒 Das ist ein privater Bot. Ich habe den Besitzer gefragt, ob du rein darfst; "
        "du bekommst eine Nachricht."
    ),
    "still_waiting": "🔒 Warte noch darauf, dass der Besitzer dich freischaltet.",
    "welcome": (
        "✅ Du bist drin! Schreib, wohin du willst, z. B. Bielefeld Hbf, oder öffne ☰ Menü."
    ),
    "help": (
        "🚆 Ich finde Bus- und Bahnverbindungen in ganz Deutschland.\n\n"
        "Schreib, wohin du willst: eine Adresse, eine Haltestelle oder einen Ort wie Starbucks "
        "Bielefeld oder Apotheke (📍 findet die nächste). Oder schick einen Standort oder "
        "Google-Maps-Link. Dann wählst du, von wo, und ich zeige die nächsten 2 Verbindungen. "
        "Die Karte der ersten kommt gleich mit, 🗺 zeigt die der zweiten. "
        "Du kannst ⭐ Favoriten speichern, eine Zeit wählen, den Rückweg sehen und "
        "🎫 Nur Deutschlandticket einschalten (kein ICE, IC, EC oder Flixbus).\n\n"
        "Unter den Verbindungen:\n"
        "🔔 erinnert dich, bevor du los musst, und meldet bis zur Ankunft Verspätungen, "
        "Ausfälle und Gleiswechsel\n"
        "📆 für Fahrten, die du regelmäßig machst: Ich prüfe sie an ihren Tagen und schreibe "
        "nur, wenn etwas nicht stimmt\n"
        "📤 eine Nachricht zum Weiterleiten\n"
        "⚠️ Hinweise zu den Linien, z. B. Bauarbeiten\n\n"
        "🔎 zeigt schon beim Tippen Vorschläge.\n"
        "🏠 💼 im Menü bringen dich von da, wo du bist, nach Hause oder zur Arbeit.\n"
        "🚏 Abfahrten zeigt, was an einer Haltestelle als Nächstes fährt.\n\n"
        "⚙️ Einstellungen: Sprache, Deutschlandticket, helle oder dunkle Karten, wann ich dich "
        "erinnere, Favoriten, deine Daten löschen.\n\n"
        "/menu – Menü\n/trip – neue Suche\n/departures – Abfahrten\n"
        "/reminders – Erinnerungen und regelmäßige Fahrten\n/settings – Einstellungen\n"
        "/privacy – was ich speichere"
    ),
    "privacy": (
        "🔒 Datenschutz\n"
        "\n"
        "Dieser Bot ist ein kostenloses Hobbyprojekt. Er gehört zu keinem "
        "Verkehrsunternehmen, zeigt keine Werbung und nutzt keine Analysedienste.\n"
        "\n"
        "Was ich auf meinem eigenen Server speichere:\n"
        "• deine ⭐ Favoriten und gemerkten Haltestellen, 🏠 Zuhause und 💼 Arbeit, falls du sie "
        "einträgst, und 🕘 letzten 5 Orte\n"
        "• deine Einstellungen: Sprache, 🎫 Deutschlandticket, 🗺 Karten, ⏰ wann ich dich "
        "erinnere\n"
        "• die Fahrt, die du gerade planst, mit den Wegen für ihre Karten, oder die "
        "Haltestelle, die du ansiehst, etwa einen Tag lang\n"
        "• Verbindungen mit 🔔 Erinnerung, bis du ankommst oder sie beendest\n"
        "• deine 📆 regelmäßigen Fahrten mit Tagen und Uhrzeit, bis du sie löschst\n"
        "• deine Telegram-ID, ob du den Bot benutzen darfst und den Tag, an dem du ihn "
        "zuletzt benutzt hast\n"
        "• bis zu 2 Tage lang die IDs der angezeigten Bot-Nachrichten "
        "(nicht ihren Text), um alte zu löschen\n"
        "• wie oft jede Funktion pro Tag genutzt wird, als reine Summe ohne Bezug zu dir, "
        "30 Tage lang\n"
        "Deinen Namen speichere ich nicht. Wenn du deine Nummer teilst, merke ich mir nur "
        "die passende Sprache. Deine Suchen werden nicht protokolliert.\n"
        "\n"
        "Was du schickst, wird nach dem Bearbeiten aus dem Chat gelöscht, "
        "alte Ansichten, sobald eine neue erscheint.\n"
        "\n"
        "Wann Gespeichertes gelöscht wird: nach etwa 6 Monaten ohne Nutzung, oder sofort mit ⚙️ "
        "Einstellungen → 🗑 Meine Daten löschen (oder /forget).\n"
        "\n"
        "Wer sonst etwas sieht:\n"
        "• Telegram überträgt alle Nachrichten zwischen dir und dem Bot; dafür gilt die "
        "Datenschutzerklärung von Telegram: telegram.org/privacy\n"
        "{servers}"
        "Die 🗺 Karten und die Suche nach Läden und anderen Orten laufen auf meinem eigenen Server, "
        "mit Daten von OpenStreetMap; dafür wird niemand sonst gefragt.\n"
        "\n"
        "Fragen? ogle-dish-observer@duck.com"
    ),
    "privacy_efa": (
        "• Deine Suchen, Standorte und Haltestellen gehen an die Fahrplanserver "
        "westfalenfahrplan.de (NWL) und efa-bw.de (NVBW), ein kurzer Maps-Link zum Öffnen "
        "an Google. Mein Server schickt sie über ein VPN (Mullvad), ohne deinen Namen, "
        "deine Telegram-ID oder deine IP-Adresse. Für 🔔 und 📆 fragt er auch von selbst "
        "nach, zu den Zeiten deiner Fahrten.\n"
        "• Bei 🔎 Suche mit Vorschlägen bekommen beide schon beim Tippen, was du bis dahin "
        "geschrieben hast. Die Vorschläge bleiben nur kurz im Arbeitsspeicher.\n"
    ),
    "privacy_service": (
        "• Deine Suchen, Standorte und Haltestellen gehen an den Fahrplandienst auf meinem eigenen "
        "Server. Er plant Fahrten selbst. Nach Orten, Haltestellen in deiner Nähe und "
        "Echtzeitdaten fragt er westfalenfahrplan.de (NWL), vvo-online.de (VVO) und efa-bw.de "
        "(NVBW), nach allem anderen auch, wenn er selbst nichts findet. Sie bekommen, was die "
        "Frage braucht, etwa den Text oder eine Haltestelle, über ein VPN (Mullvad), ohne deinen "
        "Namen, deine Telegram-ID oder deine IP-Adresse. Ein kurzer Maps-Link geht zum Öffnen an "
        "Google. Für 🔔 und 📆 fragt mein Server auch von selbst nach, zu den Zeiten deiner "
        "Fahrten.\n"
        "• Bei 🔎 Suche mit Vorschlägen bekommen sie schon beim Tippen, was du bis dahin "
        "geschrieben hast. Vorschläge und andere Antworten bleiben nur im "
        "Arbeitsspeicher: hier kurz, im Fahrplandienst bis zu einer Stunde oder bis neuere sie "
        "ersetzen, ohne Bezug zu dir.\n"
    ),
    "version": "🧪 Version: {x}",
    "version_efa": "alt (NWL und NVBW)",
    "version_service": "neu (eigener Fahrplandienst)",
    "version_efa_button": "🧪 Zur neuen Version wechseln",
    "version_service_button": "🧪 Zur alten Version wechseln",
    "change_missed": "⚠️ Diesen Umstieg verpasst du wohl:",
    "privacy_private": (
        "🔒 Solange dieser Bot privat ist, bleiben deine Telegram-ID, deine Freischaltung "
        "und der Tag der letzten Nutzung auf der Freigabeliste, auch wenn deine Daten "
        "gelöscht werden."
    ),
    "slow_down": "⏳ Das war etwas viel auf einmal. Warte bitte kurz und versuch es dann nochmal.",
    "forgotten": (
        "🗑 Deine Orte, Erinnerungen, regelmäßigen Fahrten und Einstellungen sind gelöscht."
    ),
    "menu": "☰ Menü",
    "menu_title": "🚆 Fahrplan – was möchtest du tun?",
    "menu_status": "🎫 Nur Deutschlandticket: {dt} · 🌐 {lang}",
    "on": "an",
    "off": "aus",
    "tile_trip": "🚆 Verbindung",
    "tile_favourites": "⭐ Favoriten",
    "tile_settings": "⚙️ Einstellungen",
    "tile_help": "❓ Hilfe",
    "tile_privacy": "🔒 Datenschutz",
    "tile_users": "👥 Nutzer",
    "tile_stats": "📊 Statistik",
    "settings_title": "⚙️ Einstellungen",
    "settings_lang": "🌐 Sprache: {lang}",
    "settings_dt": "🎫 Nur Deutschlandticket: {dt}",
    "settings_map": "🗺 Karten: {x}",
    "map_light": "hell",
    "map_dark": "dunkel",
    "map_setting_light": "🗺 Karten: hell ☀️",
    "map_setting_dark": "🗺 Karten: dunkel 🌙",
    "detect_lang": "📱 Sprache aus meiner Nummer",
    "dt_setting_on": "🎫 Nur D-Ticket: an ✅",
    "dt_setting_off": "🎫 Nur D-Ticket: aus",
    "forget_button": "🗑 Meine Daten löschen",
    "forget_confirm": (
        "🗑 Deine Orte, Erinnerungen, regelmäßigen Fahrten und Einstellungen löschen? Das lässt "
        "sich nicht rückgängig machen."
    ),
    "forget_yes": "🗑 Ja, löschen",
    "lang_set": "🌐 Sprache: {lang} ✅",
    "not_own_number": "📱 Bitte teile deine eigene Nummer mit dem Knopf.",
    "platform": "Gl. {x}",
    "stand": "Steig {x}",
    "platform_was": " (statt {x})",
    "cancelled": "fällt aus",
    "home": "Zuhause",
    "work": "Arbeit",
    "go_home": "🏠 Nach Hause",
    "go_work": "💼 Zur Arbeit",
    "own_ask": (
        "Schreib die Adresse oder eine Haltestelle, schick einen Standort oder Google-Maps-Link:"
    ),
    "own_saved": "✅ {x} gespeichert: {p}",
    "own_delete": "🗑 Löschen",
    "which_own": "🔍 Welche davon?",
    "departures_here": "🚏 Abfahrten hier",
    "which": "Welche Verbindung?",
    "which_regular": "📆 Welche Verbindung nimmst du regelmäßig?",
    "regular": "📆 Regelmäßig",
    "share": "📤 Teilen",
    "share_how": "📤 Leite die Nachricht unten weiter oder kopiere ihren Text.",
    "notices": "⚠️ Hinweise ({n})",
    "notices_title": "⚠️ Hinweise der Verkehrsunternehmen zu diesen Linien:",
    "tile_departures": "🚏 Abfahrten",
    "b_ask": "Welche Haltestelle? Schreib ihren Namen, schick einen Standort oder wähle:",
    "b_nearby": "📍 Nächste Haltestelle",
    "b_which": "🔍 Welche Haltestelle?",
    "b_no_stops": "Keine Haltestellen in der Nähe gefunden.",
    "b_walk": "🚶 {n} min ({m} m)",
    "b_none": "Keine Abfahrten in den nächsten Stunden.",
    "b_failed": "Abfahrten konnten nicht geladen werden ({e}).",
    "b_save": "⭐ Haltestelle merken",
    "b_unsave": "✖ Nicht mehr merken",
    "tile_reminders": "🔔 Erinnerungen",
    "r_leave": "🔔 Los um {t} (in {x})",
    "r_leave_now": "🔔 Jetzt los!",
    "r_on_time": "✅ {line} ist pünktlich.",
    "r_late": "⏱ {line} hat {n} min Verspätung",
    "r_no_live": "ℹ️ Keine Live-Daten für die erste Fahrt: Zeiten laut Fahrplan.",
    "r_following": "Ich melde mich nur noch, wenn sich etwas Wichtiges ändert.",
    "r_set": (
        "🔔 Ich schreibe dir {on}um {t}, bevor du um {leave} los musst.\n\n"
        "{x}\n\n"
        "Danach melde ich mich bis zur Ankunft nur, wenn sich etwas Wichtiges ändert."
    ),
    "r_set_now": (
        "🔔 Ich behalte diese Verbindung im Blick. Du musst um {leave} los.\n\n"
        "{x}\n\n"
        "Ich melde mich bis zur Ankunft, wenn sich etwas Wichtiges ändert."
    ),
    "r_over": "Diese Verbindung ist schon vorbei.",
    "r_too_many": "Du hast schon {n} Erinnerungen. Beende zuerst eine.",
    "r_ended": "Diese Erinnerung ist schon beendet.",
    "r_stopped": "⏹ Beendet: {x}",
    "stop_reminder": "⏹ Erinnerung beenden",
    "r_lead": "⏰ Ich schreibe dir {n} min, bevor du los musst.",
    "r_lead_button": "⏰ {n} min vorher",
    "r_lead_ask": "⏰ Wie lange vor dem Losgehen soll ich dir schreiben?",
    "r_active": "Gerade aktiv:",
    "r_none": (
        "Noch keine. Such eine Verbindung und tipp auf 🔔 für eine einmalige Erinnerung oder "
        "auf 📆, wenn du sie regelmäßig nimmst."
    ),
    "c_departs": "{line} fährt um {t} statt {old}.",
    "c_leave": "🚶 Los um {t} statt {old}.",
    "c_arrive": "🏁 Ankunft um {t} statt {old}.",
    "c_platform": "↔️ {line} ab {stop}: {x} statt {old}.",
    "p_cancelled": "❌ {line} um {t} fällt aus.",
    "p_change": "⚠️ Dein Umstieg in {stop} klappt nicht: {a} kommt um {ta} an, {b} fährt um {tb}.",
    "others": "🔍 Andere Verbindungen",
    "others_from": "Andere Verbindungen ab {x}:",
    "g_title": "Regelmäßige Fahrten:",
    "g_explain": (
        "An diesen Tagen prüfe ich die Verbindung {n} min, bevor du los musst. Ich schreibe "
        "nur, wenn etwas nicht stimmt: ab 5 min Verspätung, bei einem Ausfall oder wenn ein "
        "Umstieg nicht klappt.\n\n"
        "Tipp auf die Tage, um sie zu ändern."
    ),
    "g_pause": "⏸ Pausieren",
    "g_resume": "▶️ Fortsetzen",
    "g_delete": "🗑 Löschen",
    "g_manage": "📆 Fahrt ändern",
    "g_too_many": "Du hast schon {n} regelmäßige Fahrten. Lösche zuerst eine.",
    "g_not_today": "Diese Verbindung fährt heute nicht wie gewohnt.",
    "g_unchecked": (
        "Ich konnte diese Verbindung gerade nicht prüfen, schau bitte selbst nach. Ich "
        "versuche es weiter."
    ),
    "g_ended": (
        "📆 Deine regelmäßigen Fahrten sind beendet, weil du den Bot etwa 6 Monate nicht "
        "benutzt hast. Alle deine Daten sind gelöscht. Du kannst sie jederzeit neu "
        "einrichten."
    ),
}

EL: dict[str, str] = {
    "where_to": "🚆 Πού πας;",
    "from_x": "Από {x}",
    "to_x": "🚆 Προς {x}",
    "trip": "🚆 Διαδρομή",
    "where_from": "Από πού;",
    "search_help": (
        "Γράψε μια διεύθυνση, μια στάση ή ένα μέρος (π.χ. κατάστημα), στείλε μια τοποθεσία ή "
        "έναν σύνδεσμο Google Maps ή διάλεξε:"
    ),
    "location_help": (
        "📍 Στείλε μου την τοποθεσία σου: 📎 → Τοποθεσία → Αποστολή τρέχουσας τοποθεσίας."
    ),
    "my_location": "📍 Η τοποθεσία μου",
    "edit_favourites": "✏️ Αγαπημένα",
    "back": "◀ Πίσω",
    "new_trip": "🆕 Νέα αναζήτηση",
    "searching": "⏳ Αναζήτηση…",
    "search_failed": "Η αναζήτηση απέτυχε ({e}). Ξανά;",
    "nothing_found": "Δεν βρέθηκε τίποτα για «{q}». Δοκίμασε άλλη γραφή ή ένα όνομα στάσης.",
    "which_to": "🔍 Προς τα πού: ποιο από αυτά;",
    "closest": "📍 Κοντά μου",
    "live": "🔎 Αναζήτηση με προτάσεις",
    "live_open": "Άνοιξε το bot",
    "which_from": "🔍 Από πού: ποιο από αυτά;",
    "gone": "Αυτή η επιλογή δεν υπάρχει πια.",
    "from_here": "📍 Από εδώ",
    "to_here": "🏁 Προς τα εδώ",
    "got_location": "📍 Έλαβα την τοποθεσία. Από εδώ ή προς τα εδώ;",
    "your_location": "Η τοποθεσία σου",
    "pin": "Σημείο",
    "reading_link": "⏳ Διαβάζω τον σύνδεσμο…",
    "bad_link": "Δεν μπόρεσα να διαβάσω αυτόν τον σύνδεσμο ({e}).",
    "send_location": "📍 Πάτα το κουμπί παρακάτω για να στείλεις την τοποθεσία σου.",
    "send_location_button": "📍 Αποστολή τοποθεσίας",
    "when": "🕐 Πότε;",
    "time_help": (
        "Ή γράψε μια ώρα: 18:30 (αναχώρηση), άφιξη 18:30 (άφιξη έως), αύριο 7:45, "
        "Παρ 18:30, 24.12. 9:00, σε 20 λεπτά."
    ),
    "bad_time": "Δεν κατάλαβα αυτή την ώρα.",
    "now": "🕐 Τώρα",
    "plus_min": "+{m} λεπ.",
    "plus_hour": "+1 ώρα",
    "looking_up": "⏳ Ψάχνω δρομολόγια…",
    "looking_up_far": "⏳ Ψάχνω δρομολόγια… (σε όλη τη Γερμανία μπορεί να πάρει 1–2 λεπτά)",
    "same_place": "Η αφετηρία και ο προορισμός είναι το ίδιο μέρος.",
    "load_failed": "Δεν φορτώθηκαν τα δρομολόγια ({e}).",
    "arrive_by": "🏁 Άφιξη έως {on}{t}",
    "leave_from": "🕐 Αναχώρηση από {on}{t}",
    "leave_now": "🕐 Αναχώρηση τώρα",
    "dt_line": "🎫 Μόνο Deutschlandticket (χωρίς ICE, IC, EC, Flixbus)",
    "no_connections": "Δεν βρέθηκαν δρομολόγια.",
    "leave_in": " · φεύγεις σε {x}",
    "earlier": "⏪ Νωρίτερα",
    "later": "⏩ Αργότερα",
    "map": "🗺 Χάρτης {n}",
    "time": "🕐 Ώρα",
    "way_back": "🔁 Επιστροφή",
    "update": "🔄 Ανανέωση",
    "save": "⭐ Αποθήκευση",
    "dt_on": "🎫 Μόνο D-Ticket ✅",
    "dt_off": "🎫 Μόνο D-Ticket ☐",
    "too_many": "Έχεις ήδη {n} αγαπημένα. Διέγραψε πρώτα ένα.",
    "favourite": "Αγαπημένο",
    "save_failed": "⚠️ Το αγαπημένο δεν αποθηκεύτηκε. Δοκίμασε ξανά αργότερα.",
    "saved_as": (
        "⭐ Αποθηκεύτηκε ως «{label}».\n\nΓράψε ένα σύντομο όνομα για να το μετονομάσεις "
        "(π.χ. Γιαγιά)."
    ),
    "keep_it": "✅ Να μείνει έτσι",
    "favourites_edit": "⭐ Αγαπημένα: πάτα ένα για να το διαγράψεις.",
    "no_favourites": "Δεν υπάρχουν ακόμα αγαπημένα.",
    "direct": "απευθείας",
    "change": "1 αλλαγή",
    "changes": "{n} αλλαγές",
    "minutes": "{n} λεπ.",
    "hours": "{h} ώρ. {m:02d} λεπ.",
    "board_from": " από {x}",
    "get_off": "⬇️ αποβίβαση: {x}",
    "stay_on": "🪑 μένεις μέσα ({x}): τώρα {line}{wait}",
    "waits": " (περιμένει {n} λεπ.)",
    "walk_to": "🚶 {n} λεπ. με τα πόδια ως {x}",
    "walk_end": " ({n} λεπ. με τα πόδια)",
    "private": (
        "🔒 Αυτό είναι ιδιωτικό bot. Ζήτησα από τον ιδιοκτήτη να σε εγκρίνει· θα λάβεις μήνυμα."
    ),
    "still_waiting": "🔒 Περιμένω ακόμα την έγκριση του ιδιοκτήτη.",
    "welcome": ("✅ Μπήκες! Γράψε πού θέλεις να πας, π.χ. Bielefeld Hbf, ή άνοιξε το ☰ Μενού."),
    "help": (
        "🚆 Βρίσκω δρομολόγια με λεωφορείο και τρένο σε όλη τη Γερμανία.\n\n"
        "Γράψε πού θέλεις να πας: διεύθυνση, στάση ή ένα μέρος όπως Starbucks Bielefeld ή "
        "φαρμακείο (το 📍 βρίσκει το πιο κοντινό). Ή στείλε μια τοποθεσία ή έναν σύνδεσμο "
        "Google Maps. Μετά διάλεξε από πού, και σου δείχνω τα επόμενα 2 δρομολόγια. "
        "Ο χάρτης του πρώτου έρχεται αμέσως, το 🗺 δείχνει του δεύτερου. Μπορείς να αποθηκεύεις "
        "⭐ αγαπημένα, να διαλέγεις ώρα, να βλέπεις την επιστροφή και να "
        "ενεργοποιείς το 🎫 Μόνο Deutschlandticket (χωρίς ICE, IC, EC ή Flixbus).\n\n"
        "Κάτω από τα δρομολόγια:\n"
        "🔔 σου θυμίζει πότε να φύγεις και σου γράφει μέχρι την άφιξη για καθυστερήσεις, "
        "ακυρώσεις και αλλαγές αποβάθρας\n"
        "📆 για διαδρομές που κάνεις τακτικά: τις ελέγχω τις μέρες τους και γράφω μόνο αν κάτι "
        "δεν πάει καλά\n"
        "📤 ένα μήνυμα για προώθηση\n"
        "⚠️ ανακοινώσεις για τις γραμμές, π.χ. έργα\n\n"
        "Το 🔎 δείχνει προτάσεις ενώ γράφεις.\n"
        "Τα 🏠 💼 στο μενού σε πάνε στο σπίτι ή στη δουλειά από εκεί που είσαι.\n"
        "Το 🚏 Αναχωρήσεις δείχνει τι φεύγει μετά από μια στάση.\n\n"
        "⚙️ Ρυθμίσεις: γλώσσα, Deutschlandticket, φωτεινοί ή σκούροι χάρτες, πότε να σου "
        "θυμίζω, αγαπημένα, διαγραφή των δεδομένων σου.\n\n"
        "/menu – μενού\n/trip – νέα αναζήτηση\n/departures – αναχωρήσεις\n"
        "/reminders – υπενθυμίσεις και τακτικές διαδρομές\n/settings – ρυθμίσεις\n"
        "/privacy – τι αποθηκεύω"
    ),
    "privacy": (
        "🔒 Απόρρητο\n"
        "\n"
        "Αυτό το bot είναι ένα δωρεάν χόμπι. Δεν ανήκει σε καμία εταιρεία μεταφορών, δεν "
        "έχει διαφημίσεις και δεν χρησιμοποιεί υπηρεσίες ανάλυσης.\n"
        "\n"
        "Τι αποθηκεύω στον δικό μου διακομιστή:\n"
        "• τα ⭐ αγαπημένα και τις αποθηκευμένες στάσεις σου, το 🏠 σπίτι και τη 💼 δουλειά αν τα "
        "ορίσεις, και τα 🕘 τελευταία 5 μέρη\n"
        "• τις ρυθμίσεις σου: γλώσσα, 🎫 Deutschlandticket, 🗺 χάρτες, ⏰ πότε να σου θυμίζω\n"
        "• τη διαδρομή που σχεδιάζεις και ό,τι χρειάζονται οι χάρτες της, ή τη στάση που "
        "βλέπεις, για περίπου μία μέρα\n"
        "• δρομολόγια με 🔔 υπενθύμιση, μέχρι να φτάσεις ή να τη σταματήσεις\n"
        "• τις 📆 τακτικές διαδρομές σου με μέρες και ώρα, μέχρι να τις διαγράψεις\n"
        "• το Telegram ID σου, αν έχεις πρόσβαση στο bot και την ημέρα που το "
        "χρησιμοποίησες τελευταία φορά\n"
        "• για έως 2 μέρες, τα ID των μηνυμάτων του bot στην οθόνη (όχι "
        "το κείμενό τους), για να διαγράφονται τα παλιά\n"
        "• πόσο συχνά χρησιμοποιείται κάθε λειτουργία την ημέρα, μόνο ως σύνολο χωρίς σύνδεση "
        "με εσένα, για 30 μέρες\n"
        "Δεν αποθηκεύω το όνομά σου. Αν μοιραστείς τον αριθμό σου, κρατάω μόνο τη γλώσσα "
        "που του αντιστοιχεί. Οι αναζητήσεις σου δεν καταγράφονται.\n"
        "\n"
        "Ό,τι στέλνεις διαγράφεται από τη συνομιλία μόλις το επεξεργαστώ, "
        "και οι παλιές οθόνες όταν ανοίγει νέα.\n"
        "\n"
        "Πότε διαγράφονται τα αποθηκευμένα: μετά από περίπου 6 μήνες χωρίς χρήση, ή αμέσως "
        "με ⚙️ Ρυθμίσεις → 🗑 Διαγραφή δεδομένων (ή /forget).\n"
        "\n"
        "Ποιος άλλος βλέπει κάτι:\n"
        "• Το Telegram μεταφέρει όλα τα μηνύματα ανάμεσα σε σένα και το bot· ισχύει η δική "
        "του πολιτική απορρήτου: telegram.org/privacy\n"
        "{servers}"
        "Οι 🗺 χάρτες και η αναζήτηση για καταστήματα και άλλα μέρη τρέχουν στον δικό μου "
        "διακομιστή, με δεδομένα από το OpenStreetMap, χωρίς να ρωτηθεί κανείς άλλος.\n"
        "\n"
        "Ερωτήσεις; ogle-dish-observer@duck.com"
    ),
    "privacy_efa": (
        "• Οι αναζητήσεις, οι τοποθεσίες και οι στάσεις σου πηγαίνουν στους διακομιστές "
        "δρομολογίων westfalenfahrplan.de (NWL) και efa-bw.de (NVBW), και ένας σύντομος "
        "σύνδεσμος χάρτη στη Google για να ανοίξει. Τα στέλνει ο διακομιστής μου μέσω VPN "
        "(Mullvad), χωρίς το όνομά σου, το Telegram ID σου ή τη διεύθυνση IP σου. Για 🔔 και 📆 "
        "ρωτάει και μόνος του, τις ώρες των διαδρομών σου.\n"
        "• Με το 🔎 Αναζήτηση με προτάσεις, και οι δύο λαμβάνουν ό,τι έχεις γράψει ήδη ενώ "
        "πληκτρολογείς. Οι προτάσεις μένουν μόνο για λίγο στη μνήμη.\n"
    ),
    "privacy_service": (
        "• Οι αναζητήσεις, οι τοποθεσίες και οι στάσεις σου πηγαίνουν στην υπηρεσία δρομολογίων "
        "στον δικό μου διακομιστή. Σχεδιάζει τις διαδρομές μόνη της. Για μέρη, στάσεις κοντά σου "
        "και ζωντανούς χρόνους ρωτά τις westfalenfahrplan.de (NWL), vvo-online.de (VVO) και "
        "efa-bw.de (NVBW), και για τα υπόλοιπα επίσης, αν δεν βρει τίποτα η ίδια. Λαμβάνουν ό,τι "
        "χρειάζεται η ερώτηση, όπως το κείμενο ή μια στάση, μέσω VPN (Mullvad), χωρίς το όνομά "
        "σου, το "
        "Telegram ID σου ή τη διεύθυνση IP σου. Ένας σύντομος σύνδεσμος χάρτη πηγαίνει στη Google "
        "για να ανοίξει. Για 🔔 και 📆 ο διακομιστής μου ρωτάει και μόνος του, τις ώρες των "
        "διαδρομών σου.\n"
        "• Με το 🔎 Αναζήτηση με προτάσεις λαμβάνουν ό,τι έχεις γράψει ήδη ενώ πληκτρολογείς. Οι "
        "προτάσεις και οι άλλες απαντήσεις μένουν μόνο στη μνήμη: εδώ για "
        "λίγο, στην υπηρεσία έως μία ώρα ή μέχρι να τις αντικαταστήσουν νεότερες, "
        "χωρίς σύνδεση με εσένα.\n"
    ),
    "version": "🧪 Έκδοση: {x}",
    "version_efa": "παλιά (NWL και NVBW)",
    "version_service": "νέα (δική μου υπηρεσία δρομολογίων)",
    "version_efa_button": "🧪 Αλλαγή στη νέα έκδοση",
    "version_service_button": "🧪 Αλλαγή στην παλιά έκδοση",
    "change_missed": "⚠️ Μάλλον θα χάσεις αυτή την ανταπόκριση:",
    "privacy_private": (
        "🔒 Όσο αυτό το bot είναι ιδιωτικό, το Telegram ID σου, η έγκρισή σου και η ημέρα "
        "τελευταίας χρήσης μένουν στη λίστα πρόσβασης, ακόμα και όταν διαγράφονται τα "
        "δεδομένα σου."
    ),
    "slow_down": "⏳ Πάρα πολλά μαζί. Περίμενε λίγο και δοκίμασε ξανά.",
    "forgotten": (
        "🗑 Τα μέρη, οι υπενθυμίσεις, οι τακτικές διαδρομές και οι ρυθμίσεις σου διαγράφηκαν."
    ),
    "menu": "☰ Μενού",
    "menu_title": "🚆 Fahrplan – τι θέλεις να κάνεις;",
    "menu_status": "🎫 Μόνο Deutschlandticket: {dt} · 🌐 {lang}",
    "on": "ναι",
    "off": "όχι",
    "tile_trip": "🚆 Διαδρομή",
    "tile_favourites": "⭐ Αγαπημένα",
    "tile_settings": "⚙️ Ρυθμίσεις",
    "tile_help": "❓ Βοήθεια",
    "tile_privacy": "🔒 Απόρρητο",
    "tile_users": "👥 Χρήστες",
    "tile_stats": "📊 Στατιστικά",
    "settings_title": "⚙️ Ρυθμίσεις",
    "settings_lang": "🌐 Γλώσσα: {lang}",
    "settings_dt": "🎫 Μόνο Deutschlandticket: {dt}",
    "settings_map": "🗺 Χάρτες: {x}",
    "map_light": "φωτεινοί",
    "map_dark": "σκούροι",
    "map_setting_light": "🗺 Χάρτες: φωτεινοί ☀️",
    "map_setting_dark": "🗺 Χάρτες: σκούροι 🌙",
    "detect_lang": "📱 Γλώσσα από τον αριθμό μου",
    "dt_setting_on": "🎫 Μόνο D-Ticket: ναι ✅",
    "dt_setting_off": "🎫 Μόνο D-Ticket: όχι",
    "forget_button": "🗑 Διαγραφή δεδομένων",
    "forget_confirm": (
        "🗑 Να διαγραφούν τα μέρη, οι υπενθυμίσεις, οι τακτικές διαδρομές και οι ρυθμίσεις σου; "
        "Δεν αναιρείται."
    ),
    "forget_yes": "🗑 Ναι, διαγραφή",
    "lang_set": "🌐 Γλώσσα: {lang} ✅",
    "not_own_number": "📱 Μοιράσου τον δικό σου αριθμό με το κουμπί.",
    "platform": "Αποβ. {x}",
    "stand": "Θέση {x}",
    "platform_was": " (αντί για {x})",
    "cancelled": "ακυρώθηκε",
    "home": "Σπίτι",
    "work": "Δουλειά",
    "go_home": "🏠 Προς το σπίτι",
    "go_work": "💼 Προς τη δουλειά",
    "own_ask": "Γράψε τη διεύθυνση ή μια στάση, στείλε μια τοποθεσία ή έναν σύνδεσμο Google Maps:",
    "own_saved": "✅ {x} αποθηκεύτηκε: {p}",
    "own_delete": "🗑 Διαγραφή",
    "which_own": "🔍 Ποιο από αυτά;",
    "departures_here": "🚏 Αναχωρήσεις εδώ",
    "which": "Ποιο δρομολόγιο;",
    "which_regular": "📆 Ποιο δρομολόγιο παίρνεις τακτικά;",
    "regular": "📆 Τακτικά",
    "share": "📤 Κοινοποίηση",
    "share_how": "📤 Προώθησε το παρακάτω μήνυμα ή αντίγραψε το κείμενό του.",
    "notices": "⚠️ Ανακοινώσεις ({n})",
    "notices_title": "⚠️ Ανακοινώσεις των εταιρειών για αυτές τις γραμμές:",
    "tile_departures": "🚏 Αναχωρήσεις",
    "b_ask": "Ποια στάση; Γράψε το όνομά της, στείλε μια τοποθεσία ή διάλεξε:",
    "b_nearby": "📍 Κοντινότερη στάση",
    "b_which": "🔍 Ποια στάση;",
    "b_no_stops": "Δεν βρέθηκαν στάσεις κοντά.",
    "b_walk": "🚶 {n} λεπ. ({m} μ.)",
    "b_none": "Καμία αναχώρηση τις επόμενες ώρες.",
    "b_failed": "Δεν φορτώθηκαν οι αναχωρήσεις ({e}).",
    "b_save": "⭐ Αποθήκευση στάσης",
    "b_unsave": "✖ Αφαίρεση στάσης",
    "tile_reminders": "🔔 Υπενθυμίσεις",
    "r_leave": "🔔 Φύγε στις {t} (σε {x})",
    "r_leave_now": "🔔 Φύγε τώρα!",
    "r_on_time": "✅ {line}: στην ώρα του.",
    "r_late": "⏱ {line}: καθυστέρηση {n} λεπ.",
    "r_no_live": "ℹ️ Δεν υπάρχουν ζωντανά δεδομένα για την πρώτη διαδρομή: ώρες από το πρόγραμμα.",
    "r_following": "Θα ξαναγράψω μόνο αν αλλάξει κάτι σημαντικό.",
    "r_set": (
        "🔔 Θα σου γράψω {on}στις {t}, πριν φύγεις στις {leave}.\n\n"
        "{x}\n\n"
        "Μετά θα γράφω μέχρι την άφιξη μόνο αν αλλάξει κάτι σημαντικό."
    ),
    "r_set_now": (
        "🔔 Παρακολουθώ αυτό το δρομολόγιο. Πρέπει να φύγεις στις {leave}.\n\n"
        "{x}\n\n"
        "Θα γράψω μέχρι την άφιξη αν αλλάξει κάτι σημαντικό."
    ),
    "r_over": "Αυτό το δρομολόγιο έχει ήδη τελειώσει.",
    "r_too_many": "Έχεις ήδη {n} υπενθυμίσεις. Σταμάτησε πρώτα μία.",
    "r_ended": "Αυτή η υπενθύμιση έχει ήδη τελειώσει.",
    "r_stopped": "⏹ Σταμάτησε: {x}",
    "stop_reminder": "⏹ Διακοπή υπενθύμισης",
    "r_lead": "⏰ Σου γράφω {n} λεπ. πριν πρέπει να φύγεις.",
    "r_lead_button": "⏰ {n} λεπ. πριν",
    "r_lead_ask": "⏰ Πόση ώρα πριν φύγεις να σου γράψω;",
    "r_active": "Ενεργές τώρα:",
    "r_none": (
        "Καμία ακόμα. Ψάξε ένα δρομολόγιο και πάτα 🔔 για μία υπενθύμιση ή 📆 αν το παίρνεις "
        "τακτικά."
    ),
    "c_departs": "{line}: αναχώρηση στις {t} αντί για {old}.",
    "c_leave": "🚶 Φύγε στις {t} αντί για {old}.",
    "c_arrive": "🏁 Άφιξη στις {t} αντί για {old}.",
    "c_platform": "↔️ {line} από {stop}: {x} αντί για {old}.",
    "p_cancelled": "❌ {line} στις {t} ακυρώθηκε.",
    "p_change": "⚠️ Η αλλαγή σου ({stop}) δεν προλαβαίνει: {a} φτάνει {ta}, {b} φεύγει {tb}.",
    "others": "🔍 Άλλα δρομολόγια",
    "others_from": "Άλλα δρομολόγια από {x}:",
    "g_title": "Τακτικές διαδρομές:",
    "g_explain": (
        "Αυτές τις μέρες ελέγχω το δρομολόγιο {n} λεπ. πριν πρέπει να φύγεις. Γράφω μόνο αν "
        "κάτι δεν πάει καλά: καθυστέρηση από 5 λεπ., ακύρωση ή αλλαγή που δεν "
        "προλαβαίνεις.\n\n"
        "Πάτα τις μέρες για να τις αλλάξεις."
    ),
    "g_pause": "⏸ Παύση",
    "g_resume": "▶️ Συνέχεια",
    "g_delete": "🗑 Διαγραφή",
    "g_manage": "📆 Αλλαγή διαδρομής",
    "g_too_many": "Έχεις ήδη {n} τακτικές διαδρομές. Διέγραψε πρώτα μία.",
    "g_not_today": "Αυτό το δρομολόγιο δεν εκτελείται σήμερα όπως συνήθως.",
    "g_unchecked": (
        "Δεν μπόρεσα να ελέγξω τώρα αυτό το δρομολόγιο, έλεγξέ το κι εσύ. Θα συνεχίσω να προσπαθώ."
    ),
    "g_ended": (
        "📆 Οι τακτικές διαδρομές σου σταμάτησαν, γιατί δεν χρησιμοποίησες το bot για περίπου "
        "6 μήνες. Όλα τα δεδομένα σου διαγράφηκαν. Μπορείς να τις ξαναφτιάξεις όποτε θέλεις."
    ),
}

TEXTS: dict[Lang, dict[str, str]] = {"en": EN, "de": DE, "el": EL}
WEEKDAYS: dict[Lang, tuple[str, ...]] = {
    "en": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
    "de": ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"),
    "el": ("Δευ", "Τρι", "Τετ", "Πεμ", "Παρ", "Σαβ", "Κυρ"),
}
# Each language by its own name, in the order the buttons show them.
LANG_NAMES: dict[Lang, str] = {"de": "🇩🇪 Deutsch", "el": "🇬🇷 Ελληνικά", "en": "🇬🇧 English"}
# The first time: ask in all three, as nobody's language is known yet.
LANG_PROMPT = (
    "🌐 Welche Sprache? Teile deine Nummer oder wähle unten.\n"
    "🌐 Ποια γλώσσα; Μοιράσου τον αριθμό σου ή διάλεξε παρακάτω.\n"
    "🌐 Which language? Share your number or pick one below."
)
SHARE_BUTTON = "📱 Nummer teilen · Αριθμός · Share number"


def lang_from_phone(phone: str) -> Lang:
    """German for a German number (+49), Greek for a Greek one (+30), else English."""
    digits = "".join(c for c in phone if c.isdigit()).lstrip("0")
    if digits.startswith("49"):
        return "de"
    if digits.startswith("30"):
        return "el"
    return "en"


def lang_named(text: str) -> Lang | None:
    """The language whose button label this is (the reply keyboard sends it as text)."""
    return next((lang for lang, name in LANG_NAMES.items() if name == text.strip()), None)


def as_lang(value: object) -> Lang:
    return next((lang for lang in TEXTS if lang == value), DEFAULT)


def tr(lang: Lang, key: str, /, **values: object) -> str:
    text = TEXTS[lang][key]
    return text.format(**values) if values else text


def fmt_day(lang: Lang, day: date) -> str:
    return f"{WEEKDAYS[lang][day.weekday()]} {day:%d.%m.}"
