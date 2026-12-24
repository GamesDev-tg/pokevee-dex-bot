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
            parsed = parse_pokevee_message(text)
            if parsed.state not in ("battle_start", "battle_end"):
                return
            key = (event.chat_id, event.id)
            if parsed.state == "battle_start":
                if key in seen_active_pins:
                    return
                res = await on_battle_message(event.chat_id, event.id, text)
                if isinstance(res, dict) and res.get("action") == "pinned":
                    seen_active_pins.add(key)
                return
            if parsed.state == "battle_end":
                seen_active_pins.discard(key)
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
