"""Strictly read-only Telethon listener for live @Pokeveebot battle detection.

Uses a dedicated alt Telegram account (configured via TG_API_ID, TG_API_HASH,
TG_SESSION) solely to read @Pokeveebot messages in groups and pass them to the
Bot API dispatcher so @VeeStatBot handles all pinning, unpinning, and logging.
The listener account NEVER sends, edits, or deletes any message.
"""

import asyncio
import logging
from typing import Awaitable, Callable

from app.config import settings
from app.parser import parse_pokevee_message

logger = logging.getLogger(__name__)


async def start_readonly_listener(
    on_battle_message: Callable[[int, int, str], Awaitable[dict]],
    on_guess_photo: Callable[[int, int, bytes, str], Awaitable[None]] | None = None,
    guess_group_username: str = "pokeveeguess",
) -> None:
    if not (settings.tg_api_id and settings.tg_api_hash and settings.tg_session):
        logger.info("Read-only Telethon listener disabled (TG_API_ID / TG_API_HASH / TG_SESSION not set).")
        return

    try:
        from telethon import TelegramClient, events
        from telethon.sessions import StringSession
    except Exception as exc:
        logger.warning("Telethon not available, listener disabled: %s", exc)
        return

    target_username = settings.pokevee_bot_username.lower()
    client = TelegramClient(StringSession(settings.tg_session), settings.tg_api_id, settings.tg_api_hash)
    seen_active_pins: set[tuple[int, int]] = set()
    pin_failures: dict[tuple[int, int], int] = {}

    @client.on(events.NewMessage(incoming=True))
    @client.on(events.MessageEdited(incoming=True))
    async def _on_new_message(event) -> None:
        try:
            if not event.is_group:
                return
            sender = await event.get_sender()
            if not sender:
                return
            username = (getattr(sender, "username", None) or "").lower()
            first_name = (getattr(sender, "first_name", None) or "").lower()
            if username != target_username and "pokevee" not in first_name and "pokévee" not in first_name:
                return
            text = event.raw_text or ""
            if not text.strip():
                return

            # Auto-answer /guess silhouettes strictly in Pokévee Guess Group (non-blocking)
            if on_guess_photo and event.photo and "who's that pok" in text.lower():
                try:
                    chat = await event.get_chat()
                    chat_username = (getattr(chat, "username", None) or "").lower()
                    chat_title = (getattr(chat, "title", None) or "").lower()
                    if (
                        chat_username == guess_group_username.lower()
                        or "pokevee guess" in chat_title
                        or "pokévee guess" in chat_title
                    ):
                        img_bytes = await event.download_media(file=bytes)
                        file_uid = str(getattr(event.photo, "id", event.id))
                        if img_bytes:
                            asyncio.create_task(on_guess_photo(event.chat_id, event.id, img_bytes, file_uid))
                    else:
                        logger.info("Skipped /guess photo in chat title=%r username=%r", chat_title, chat_username)
                except Exception as exc:
                    logger.warning("Guess photo listener error: %s", exc)
                return

            parsed = parse_pokevee_message(text)
            if parsed.state not in ("battle_start", "battle_end"):
                return
            key = (event.chat_id, event.id)
            if parsed.state == "battle_start":
                if key in seen_active_pins:
                    return
                res = await on_battle_message(event.chat_id, event.id, text)
                action = res.get("action") if isinstance(res, dict) else None
                if action == "pinned":
                    seen_active_pins.add(key)
                    pin_failures.pop(key, None)
                elif action == "pin_failed":
                    attempts = pin_failures.get(key, 0) + 1
                    pin_failures[key] = attempts
                    if attempts >= 2:
                        seen_active_pins.add(key)
                return
            if parsed.state == "battle_end":
                seen_active_pins.discard(key)
                pin_failures.pop(key, None)
                await on_battle_message(event.chat_id, event.id, text)
        except Exception as exc:
            logger.warning("Listener message error: %s", exc)

    while True:
        try:
            if not client.is_connected():
                await client.connect()
            if not await client.is_user_authorized():
                logger.warning("Telethon session is not authorized. Listener disabled.")
                return
            logger.info("Read-only Telethon listener started (watching @%s).", settings.pokevee_bot_username)
            await client.run_until_disconnected()
            logger.warning("Telethon listener disconnected; reconnecting in 5s...")
        except Exception as exc:
            logger.warning("Telethon listener error: %s; reconnecting in 5s...", exc)
        await asyncio.sleep(5)
