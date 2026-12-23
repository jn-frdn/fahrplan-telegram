"""The bot's public profile on Telegram: picture and short text.

Not part of the running bot. After changing something here, set it once (from the repo, with
its .env): ``uv run python -m fahrplanbot.profile`` (``--photo`` also sets assets/profile.jpg).
German is the default; the others are for phones set to that language.

There is no long description on purpose: Telegram keeps it at the top of the
chat ("What can this bot do?"), and as the bot keeps the chat short, it would never scroll away.
"""

import sys
from pathlib import Path

from fahrplanbot.cli import env_file
from fahrplanbot.telegram import TelegramClient
from fahrplanbot.texts import Lang

PHOTO = Path("assets/profile.jpg")
MAX_SHORT = 120  # Telegram's limit
SOURCE = "github.com/jn-frdn/fahrplan-telegram"
SHORT: dict[Lang, str] = {  # on the profile page and in shared links; the source below
    "de": f"🚆 Bus und Bahn in ganz Deutschland, mit Karte und Erinnerungen. Hobbyprojekt."
    f"\n{SOURCE}",
    "en": f"🚆 Buses and trains across Germany, with maps and reminders. Hobby project.\n{SOURCE}",
    "el": f"🚆 Λεωφορεία και τρένα σε όλη τη Γερμανία, με χάρτη και υπενθυμίσεις.\n{SOURCE}",
}


def main() -> int:
    with TelegramClient(env_file(Path(".env"))["TELEGRAM_TOKEN"]) as telegram:
        for lang, short in SHORT.items():
            telegram.set_description("", short, None if lang == "de" else lang)
        if "--photo" in sys.argv[1:]:
            telegram.set_photo(PHOTO.read_bytes())
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
