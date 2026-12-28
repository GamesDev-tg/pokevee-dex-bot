"""Strictly read-only Telethon listener for live @Pokeveebot battle detection.

Uses a dedicated alt Telegram account (configured via TG_API_ID, TG_API_HASH,
TG_SESSION) solely to read @Pokeveebot messages in groups and pass them to the
Bot API dispatcher so @VeeStatBot handles all pinning, unpinning, and logging.
The listener account NEVER sends, edits, or deletes any message.
"""

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import Awaitable, Callable

from app.config import settings
from app.parser import parse_pokevee_message

logger = logging.getLogger(__name__)


def _load_guess_cache() -> dict[str, str]:
    path = Path(__file__).resolve().parent.parent / "data" / "guess_cache.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Could not load guess_cache.json: %s", exc)
        return {}


async def start_readonly_listener(
    on_battle_message: Callable[[int, int, str], Awaitable[dict]],
    on_guess_photo: Callable[[int, int, bytes, str], Awaitable[None]] | None = None,
    guess_group_username: str = "pokeveeguess",
    on_pd_received: Callable[[int, int, str | None, str, int], Awaitable[None]] | None = None,
    on_guess_match: Callable[[int, int, str], Awaitable[None]] | None = None,
    learned_guess_cache: dict[str, str] | None = None,
    on_guess_learn: Callable[[str, str], Awaitable[None]] | None = None,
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
    guess_cache = _load_guess_cache()
    if learned_guess_cache:
        guess_cache.update(learned_guess_cache)
    if guess_cache:
        logger.info("Loaded %d total /guess Pokémon hashes.", len(guess_cache))
    last_guess_photo_hash: dict[int, str] = {}
    seen_active_pins: set[tuple[int, int]] = set()
    seen_ended_battles: set[tuple[int, int]] = set()
    seen_pd_events: set[tuple[int, int]] = set()
    pin_failures: dict[tuple[int, int], int] = {}

    def _prune_set(s: set[tuple[int, int]], max_size: int = 500) -> None:
        if len(s) > max_size:
            for item in list(s)[: len(s) - max_size // 2]:
                s.discard(item)

    @client.on(events.NewMessage(incoming=True))
    @client.on(events.MessageEdited(incoming=True))
    async def _on_new_message(event) -> None:
        try:
            if not event.is_group:
                return
            text = event.raw_text or getattr(event.message, "message", "") or ""
            if not text.strip() and not event.photo:
                return
            sender = await event.get_sender()
            if not sender:
                return
            username = (getattr(sender, "username", None) or "").lower()
            first_name = (getattr(sender, "first_name", None) or "").lower()
            if username != target_username and "pokevee" not in first_name and "pokévee" not in first_name:
                return

            # Cheat-proof auto lottery ticket selling on verified @Pokeveebot "Poke dollars sent"
            if (
                on_pd_received
                and isinstance(event, events.NewMessage.Event)
                and "poke dollars sent" in text.lower()
            ):
                pd_key = (event.chat_id, event.id)
                if pd_key in seen_pd_events:
                    return
                try:
                    import re

                    give_msg = await event.get_reply_message()
                    if not give_msg or give_msg.edit_date is not None:
                        return
                    m = re.match(r"^/give\s+(\d+)\s*$", (give_msg.raw_text or "").strip(), re.IGNORECASE)
                    if not m:
                        return
                    amount = int(m.group(1))
                    if amount <= 0:
                        return
                    recv_msg = await give_msg.get_reply_message()
                    if not recv_msg or recv_msg.sender_id != settings.owner_telegram_id:
                        return
                    giver = await give_msg.get_sender()
                    if not giver:
                        return
                    seen_pd_events.add(pd_key)
                    _prune_set(seen_pd_events)
                    giver_username = getattr(giver, "username", None)
                    giver_name = " ".join(
                        p for p in (getattr(giver, "first_name", ""), getattr(giver, "last_name", "")) if p
                    ).strip() or f"User {giver.id}"
                    asyncio.create_task(on_pd_received(event.chat_id, giver.id, giver_username, giver_name, amount))
                except Exception as exc:
                    logger.warning("PD transfer listener error: %s", exc)
                return

            # Silently index /guess PhotoStrippedSize matches for manual /answer lookup (no auto-reply spam)
            if event.photo:
                try:
                    sizes = getattr(event.photo, "sizes", None) or []
                    matched = False
                    for sz in sizes:
                        raw_bytes = getattr(sz, "bytes", None)
                        if raw_bytes:
                            h = hashlib.sha256(bytes(raw_bytes)).hexdigest()
                            last_guess_photo_hash[event.chat_id] = h
                            if h in guess_cache:
                                matched_name = guess_cache[h]
                                matched = True
                                logger.info("Cached /guess match: %s (chat=%s msg=%s)", matched_name, event.chat_id, event.id)
                                if on_guess_match:
                                    asyncio.create_task(on_guess_match(event.chat_id, event.id, matched_name))
                            break
                    if not matched:
                        logger.info("Seen @Pokeveebot photo (no cache match) chat=%s msg=%s sizes=%d", event.chat_id, event.id, len(sizes))
                except Exception as exc:
                    logger.warning("Guess cache index error: %s", exc)

            # Auto-learn exact answer from @Pokeveebot "The pokemon was <Name>."
            if text and "the pokemon was" in text.lower():
                import re
                m_ans = re.search(r"the pokemon was\s+([A-Za-z0-9' .-]+?)(?:[\.\!\n]|$)", text, re.IGNORECASE)
                if m_ans:
                    learned_name = m_ans.group(1).strip().title()
                    h_last = last_guess_photo_hash.pop(event.chat_id, None)
                    if h_last and learned_name:
                        guess_cache[h_last] = learned_name
                        logger.info("Auto-learned /guess: %s (hash=%s...)", learned_name, h_last[:10])
                        if on_guess_learn:
                            asyncio.create_task(on_guess_learn(h_last, learned_name))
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
                        matched_name: str | None = None
                        for sz in getattr(event.photo, "sizes", None) or []:
                            raw_bytes = getattr(sz, "bytes", None)
                            if raw_bytes:
                                h = hashlib.sha256(bytes(raw_bytes)).hexdigest()
                                if h in guess_cache:
                                    matched_name = guess_cache[h]
                                    break
                        if matched_name:
                            logger.info("Instant /guess cache hit: %s (chat=%s msg=%s)", matched_name, event.chat_id, event.id)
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
                # Auto-pin disabled for all groups per @Pokeveebot owner request.
                # Manual /tpin and /unpin commands remain available.
                return
            if parsed.state == "battle_end":
                if key in seen_ended_battles:
                    return
                seen_ended_battles.add(key)
                _prune_set(seen_ended_battles)
                seen_active_pins.discard(key)
                pin_failures.pop(key, None)
                await on_battle_message(event.chat_id, event.id, text)
        except Exception as exc:
            logger.warning("Listener message error: %s", exc)

    backoff = 5
    while True:
        try:
            if not client.is_connected():
                await client.connect()
            if not await client.is_user_authorized():
                logger.warning("Telethon session is not authorized. Listener disabled.")
                return
            logger.info("Read-only Telethon listener started (watching @%s).", settings.pokevee_bot_username)
            backoff = 5
            await client.run_until_disconnected()
            logger.warning("Telethon listener disconnected; reconnecting in %ss...", backoff)
        except Exception as exc:
            logger.warning("Telethon listener error: %s; reconnecting in %ss...", exc, backoff)
        await asyncio.sleep(backoff)
        backoff = min(60, backoff * 2)
